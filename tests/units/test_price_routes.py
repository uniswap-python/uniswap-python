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
    monkeypatch.setattr(
        cli,
        "quote_clients",
        lambda w3, version, fee: (
            {v: c for v, c in clients.items() if v != 2 or fee in (None, 3000)},
            "mainnet",
        ),
    )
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


def selected_quote(version, path, fees, src=ETH_ADDRESS, dst=DAI):
    from uniswap import RouteQuote

    return RouteQuote(
        version=version,
        path=path,
        fees=fees,
        amount_out=721,
        chain_id=1,
        block_number=123,
        input_token=src,
        output_token=dst,
        amount_in=10**15,
    )


@pytest.mark.parametrize("version", [2, 3])
@pytest.mark.parametrize("native_input", [True, False])
def test_legacy_router_parameters_restore_native_endpoints(
    clients, version, native_input
):
    router = clients[4]
    router.net_id = 1
    router.position_manager_get_weth9.return_value = WETH
    tokens = (ETH_ADDRESS, DAI) if native_input else (DAI, ETH_ADDRESS)
    path = (WETH, USDC, DAI) if native_input else (DAI, USDC, WETH)
    fees = (3000, 3000) if version == 2 else (500, 100)
    quote = selected_quote(version, path, fees, *tokens)
    params = quote.swap_kwargs(router)
    assert params["route_legacy"] == [tokens[0], USDC, tokens[1]]
    assert params.get("fees_legacy") == ([500, 100] if version == 3 else None)
    assert params["qty"] == quote.amount_in and params["qtycap"] == quote.amount_out
    assert quote.path == path
    router.make_swap_input.assert_not_called()


def test_v4_router_parameters_preserve_selected_pools(clients):
    router = clients[4]
    router.net_id = 1
    direct = selected_quote(4, (ETH_ADDRESS, DAI), (500,))
    pool = direct.swap_kwargs(router)["swap_pool_key"]
    assert (pool.currency0, pool.currency1, pool.fee, pool.tick_spacing) == (
        ETH_ADDRESS,
        DAI,
        500,
        10,
    )
    multi = selected_quote(4, (ETH_ADDRESS, USDC, DAI), (3000, 100))
    route = multi.swap_kwargs(router)["route"]
    assert [(p.fee, p.tick_spacing, p.hooks) for p in route] == [
        (3000, 60, ETH_ADDRESS),
        (100, 1, ETH_ADDRESS),
    ]
    assert {route[1].currency0, route[1].currency1} == {DAI, USDC}
    router.make_swap_input.assert_not_called()


def test_router_rejects_chain_and_wrapped_currency_mismatch(clients):
    quote = selected_quote(3, (WETH, DAI), (500,))
    router = clients[4]
    router.net_id = 42161
    with pytest.raises(ValueError, match="same chain"):
        quote.swap_kwargs(router)
    router.net_id = 1
    router.position_manager_get_weth9.return_value = USDC
    with pytest.raises(ValueError, match="wrapped token"):
        quote.swap_kwargs(router)
    router.make_swap_input.assert_not_called()


@pytest.mark.parametrize(
    "overrides", [{"qty": 0}, {"qty": 1.1}, {"version": 1}, {"fee": 123}]
)
def test_route_rejects_invalid_input_without_rpc(overrides):
    from uniswap import find_route

    w3 = Mock()
    params = {"qty": 1, **overrides}
    with pytest.raises(ValueError):
        find_route(w3, ETH_ADDRESS, DAI, **params)
    assert not w3.mock_calls
