"""Offline route comparisons through the public CLI."""

import json
from unittest.mock import Mock

import pytest
from click.testing import CliRunner
from web3.exceptions import ContractLogicError

from uniswap import Uniswap, Uniswap4, cli
from uniswap.constants import ETH_ADDRESS
from uniswap.tokens import tokens_mainnet

WETH, DAI, USDC = (tokens_mainnet[symbol] for symbol in ("WETH", "DAI", "USDC"))


@pytest.fixture
def clients(monkeypatch):
    monkeypatch.delenv("UNISWAP_VERSION", raising=False)
    monkeypatch.setenv("PROVIDER", "offline")
    w3 = Mock()
    w3.eth.chain_id = 1
    w3.eth.block_number = 123456
    w3.net.version = "1"
    monkeypatch.setattr(cli, "Web3", Mock(return_value=w3))
    clients = {}
    for version in (2, 3, 4):
        client = Mock(spec=Uniswap4 if version == 4 else Uniswap)
        client.w3 = w3
        client.netname = "mainnet"
        client.get_token.return_value.decimals = 6
        client.get_price_input.return_value = 0
        if version != 4:
            client.get_weth_address.return_value = WETH
        clients[version] = client
    monkeypatch.setattr(cli, "Uniswap", lambda *a, version, **kw: clients[version])
    monkeypatch.setattr(cli, "Uniswap4", lambda *a, **kw: clients[4])
    return clients


def price(*args, expected=0):
    result = CliRunner().invoke(cli.main, ["--json", *args])
    assert result.exit_code == expected, result.output
    return json.loads(result.output)


def test_default_compares_versions_and_fees_at_same_block(clients):
    clients[2].get_price_input.return_value = 11
    clients[3].get_price_input.return_value = 12

    def v4(src, dst, qty, fee, tick_spacing):
        assert clients[4].w3.eth.default_block == 123456
        assert (src, dst, qty) == (ETH_ADDRESS, USDC, 10**18)
        if fee == 100:
            raise ContractLogicError("missing pool")
        return 13 if (fee, tick_spacing) == (500, 10) else 5

    clients[4].get_price_input.side_effect = v4
    result = price("price", "ETH", "USDC")
    assert result["amount_out"] == 13
    assert result["block_number"] == 123456
    assert result["version"] == 4
    assert result["fees"] == [500]
    assert result["tick_spacings"] == [10]
    assert result["route"] == [ETH_ADDRESS, USDC]
    assert clients[2].get_price_input.call_args.kwargs["route"] == [WETH, USDC]
    assert clients[3].get_price_input.call_count == 4
    assert clients[4].get_price_input.call_count == 4


def test_amount_can_change_winner(clients):
    clients[2].get_price_input.return_value = 5
    clients[3].get_price_input.side_effect = lambda *a, qty, **kw: (
        8 if qty == 10**18 else 4
    )
    assert price("price", "ETH", "USDC", "1")["version"] == 3
    small = price("price", "ETH", "USDC", "0.001")
    assert small["version"] == 2
    assert small["qty_in"] == 10**15
    assert small == price("price", "ETH", "USDC", "--amount", "0.001")
    assert small == price("price", "ETH", "USDC", "--quantity", str(10**15))
    assert (
        price("price", "ETH", "USDC", "1", "--amount", "2", expected=2)["kind"]
        == "usage"
    )


def test_v3_mixed_fee_route_beats_direct_and_uses_full_path(clients):
    def v3(src, dst, qty, fee, route=None, fees=None):
        assert qty == 10**18
        if route:
            assert route == [WETH, USDC, DAI]
            assert fees[0] == 500
            return 25 if fees[1] == 100 else 18
        if dst == USDC:
            return 800 if fee == 500 else 600
        return 20

    clients[3].get_price_input.side_effect = v3
    result = price("price", "ETH", "DAI")
    assert result["version"] == 3
    assert result["route"] == [WETH, USDC, DAI]
    assert result["fees"] == [500, 100]
    assert result["amount_out"] == 25


def test_v4_two_hop_pool_keys_and_tie_break(clients):
    def v4(src, dst, qty, fee=None, tick_spacing=None, route=None):
        if route:
            assert len(route) == 2
            assert route[0].currency0 == route[1].currency0 == ETH_ADDRESS
            assert route[0].currency1 == DAI and route[1].currency1 == USDC
            assert route[0].fee == 3000
            return 50 if route[1].tick_spacing == 10 else 1
        return 10 if fee == 3000 else 1

    clients[4].get_price_input.side_effect = v4
    result = price("price", "DAI", "USDC")
    assert result["route"] == [DAI, ETH_ADDRESS, USDC]
    assert result["fees"] == [3000, 500]
    assert result["tick_spacings"] == [60, 10]
    clients[2].get_price_input.return_value = 50
    assert price("price", "DAI", "USDC")["route"] == [DAI, USDC]


def test_explicit_fee_and_version_narrow_search(clients, monkeypatch):
    for version, client in clients.items():
        client.get_price_input.return_value = version
    result = price("price", "ETH", "DAI", "--fee", "0.05%")
    assert result["fees"] == [500]
    assert result["version"] == 4
    clients[2].get_price_input.assert_not_called()
    assert (
        clients[3].get_price_input.call_count
        == clients[4].get_price_input.call_count
        == 1
    )
    monkeypatch.setenv("UNISWAP_VERSION", "3")
    assert price("price", "ETH", "USDC")["version"] == 3
    assert price("--version", "2", "price", "ETH", "USDC")["version"] == 2


def test_all_routes_missing_or_rpc_failure(clients):
    clients[4].get_price_input.side_effect = ContractLogicError("missing pool")
    assert "No positive quote" in price("price", "ETH", "USDC", expected=1)["error"]
    clients[2].get_price_input.return_value = 7
    clients[4].get_price_input.side_effect = TimeoutError("provider down")
    assert "provider down" in price("price", "ETH", "USDC", expected=1)["error"]
