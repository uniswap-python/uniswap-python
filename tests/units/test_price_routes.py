"""Offline route comparisons through the public CLI."""

import json
from decimal import Decimal
from unittest.mock import Mock

import pytest
from click.testing import CliRunner
from web3.exceptions import ContractLogicError
from web3.types import Nonce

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
    assert small == price("price", "ETH", "USDC", str(10**15), "--base-units")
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
    params: dict = {"qty": 1, **overrides}
    with pytest.raises(ValueError):
        find_route(w3, ETH_ADDRESS, DAI, **params)
    assert not w3.mock_calls


@pytest.fixture
def trading_clients(clients, monkeypatch):
    from uniswap import cli_trading as trading

    cfg = trading.Config("offline", "0x" + "11" * 20, "test-only", True, 0.05)
    monkeypatch.setattr(trading.Config, "from_env", lambda: cfg)
    monkeypatch.setattr(trading, "quote_clients", cli.quote_clients)
    monkeypatch.setattr(
        trading, "_token_decimals", lambda _, token: 6 if token == USDC else 18
    )
    monkeypatch.setattr(
        trading, "_connect", lambda cfg, version, *args: clients[version]
    )
    router = clients[4]
    router.net_id = 1
    router.position_manager_get_weth9.return_value = WETH
    router.make_swap_input.return_value = bytes(32)
    router.w3.eth.get_block.return_value = {
        "timestamp": int(trading.time.time()),
        "baseFeePerGas": 8_000_000_000,
    }
    router.w3.eth.max_priority_fee = 1_234_567_891
    router.w3.eth.account.from_key.return_value.address = cfg.address
    return cfg, clients


@pytest.mark.parametrize("version", [2, 3, 4])
def test_reviewed_multihop_swap_uses_identical_route_and_minimum(
    trading_clients, version
):
    cfg, clients = trading_clients
    router = clients[4]
    output = 10**25 + 3

    def quote(src, dst, qty, route=None, **kw):
        assert qty == 10**18
        return output if route and (version == 4 or len(route) == 3) else 1000

    clients[version].get_price_input.side_effect = quote
    args = ["ETH", "DAI", "1"]
    single = price("price", *args)
    detail = price("quote", *args)
    plan = price("swap", *args)
    for key in ("version", "route", "fees", "block_number", "qty_in"):
        assert single[key] == detail[key] == plan[key]
    assert plan["version"] == version
    assert plan["route"][1] == USDC
    assert detail["amount_out"] == plan["quoted_out"] == output
    assert plan["wallet"] == cfg.address
    router.make_swap_input.assert_not_called()
    router.w3.eth.block_number += 1
    result = price(
        "swap", *args, "--broadcast", "--allow-mainnet", "--confirm", plan["preview_id"]
    )
    assert result["block_number"] == router.w3.eth.default_block == plan["block_number"]
    router.set_max_slippage.assert_called_once_with(0)
    router.w3.eth.get_block.assert_called_with("latest")
    router.set_gas_price.assert_called_once_with(Decimal("17.234567891"))
    router.set_gas_priorityfee.assert_called_once_with(Decimal("1.234567891"))
    router.make_swap_input.assert_called_once()
    params = router.make_swap_input.call_args.kwargs
    assert params["qtycap"] == plan["min_out"] == output * 99 // 100
    if version == 4:
        assert [p.fee for p in params["route"]] == plan["fees"]
    else:
        assert params["route_legacy"] == [ETH_ADDRESS, USDC, DAI]
        assert params.get("fees_legacy") == (plan["fees"] if version == 3 else None)


@pytest.mark.parametrize(
    "change",
    ["amount", "fee", "wallet", "signer", "expired", "price", "missing", "slippage"],
)
def test_swap_refuses_changed_or_expired_preview(trading_clients, change):
    cfg, clients = trading_clients
    router = clients[4]
    router.get_price_input.return_value = 10000
    args = ["swap", "ETH", "USDC", "1"]
    plan = price(*args)
    extra = ["--confirm", plan["preview_id"]]
    if change == "amount":
        args[-1] = "2"
    elif change == "fee":
        args += ["--fee", "0.05%" if plan["fees"] != [500] else "0.3%"]
    elif change == "wallet":
        cfg.address = USDC
    elif change == "signer":
        router.w3.eth.account.from_key.return_value.address = USDC
    elif change == "expired":
        router.w3.eth.get_block.return_value = {"timestamp": 1}
    elif change == "price":
        router.get_price_input.return_value += 1
    elif change == "missing":
        extra = []
    elif change == "slippage":
        args += ["--slippage", "0.02"]
    err = price(*args, "--broadcast", "--allow-mainnet", *extra, expected=2)
    assert err["kind"] == "safety"
    router.make_swap_input.assert_not_called()


def test_custom_v4_pool_is_preserved_in_swap(trading_clients):
    _, clients = trading_clients
    router = clients[4]
    router.get_price_input.return_value = 1000
    args = [
        "--version",
        "4",
        "swap",
        "ETH",
        "USDC",
        "1",
        "--fee",
        "0.1234%",
        "--tick-spacing",
        "37",
    ]
    plan = price(*args)
    assert plan["fees"] == [1234] and plan["tick_spacings"] == [37]
    assert router.get_price_input.call_args.kwargs["tick_spacing"] == 37
    price(*args, "--broadcast", "--allow-mainnet", "--confirm", plan["preview_id"])
    pool = router.make_swap_input.call_args.kwargs["swap_pool_key"]
    assert (pool.fee, pool.tick_spacing) == (1234, 37)


def test_refuse_zero_minimum(trading_clients):
    _, clients = trading_clients
    clients[2].get_price_input.return_value = 1
    assert price("swap", "ETH", "USDC", "1", expected=2)["kind"] == "safety"


def test_sepolia_v2_commits_to_the_quoted_pair(trading_clients):
    from uniswap.constants import _router_contract_addresses_v2
    from uniswap.tokens import tokens_sepolia

    cfg, clients = trading_clients
    client = clients[2]
    client.w3.eth.chain_id = client.netid = 11155111
    client.get_price_input.return_value = 1200
    client.get_weth_address.return_value = tokens_sepolia["WETH"]
    client._build_and_send_tx = Mock(return_value=bytes(32))
    client._get_tx_params = Mock(return_value={})
    client._deadline = Mock(return_value=456)
    client.router = Mock()
    args = ["--version", "2", "swap", "ETH", "USDC", "0.001"]
    preview = price(*args)
    assert preview["router"] == _router_contract_addresses_v2["sepolia"]
    result = price(*args, "--broadcast", "--confirm", preview["preview_id"])
    client.router.functions.swapExactETHForTokens.assert_called_once_with(
        1188, [tokens_sepolia["WETH"], tokens_sepolia["USDC"]], cfg.address, 456
    )
    client._get_tx_params.assert_called_once_with(10**15)
    assert result["min_out"] == preview["min_out"] == 1188
    clients[4].make_swap_input.assert_not_called()


def test_celo_skips_empty_v2_router_but_keeps_other_protocols(monkeypatch):
    from uniswap import price_routes

    w3 = Mock()
    w3.eth.chain_id = 42220
    w3.net.version = "42220"
    legacy = Mock()
    monkeypatch.setattr(price_routes, "Uniswap", legacy)
    monkeypatch.setattr(price_routes, "Uniswap4", Mock())
    clients, network = price_routes.quote_clients(w3, None, None)
    assert network == "celo" and set(clients) == {3, 4}
    legacy.assert_called_once_with(None, None, version=3, web3=w3)
    with pytest.raises(ValueError, match="No supported price clients"):
        price_routes.quote_clients(w3, 2, None)


@pytest.mark.parametrize("base_fee", [None, 0, 25_000_000_000])
def test_universal_router_gas_parameters_use_current_rpc_fees(base_fee):
    from uniswap.cli_trading import _set_swap_gas_fees

    client = object.__new__(Uniswap4)
    client.w3 = Mock()
    client.w3.eth.get_block.return_value = {"baseFeePerGas": base_fee}
    client.w3.eth.max_priority_fee = 1_000_000_007
    client.w3.eth.gas_price = 12_345_678_901
    client.w3.eth.chain_id = 1
    client.address = WETH
    client.last_nonce = Nonce(0)
    client.gas_limit = None
    client.post_merge = True
    _set_swap_gas_fees(client)
    params = client._get_tx_params()
    if base_fee is None:
        assert params["gasPrice"] == 12_345_678_901
        assert "maxFeePerGas" not in params
    else:
        assert params["maxFeePerGas"] == 2 * base_fee + 1_000_000_007
        assert params["maxPriorityFeePerGas"] == 1_000_000_007
        assert "gasPrice" not in params


def test_gas_ranking_and_reviewed_minimum(trading_clients, monkeypatch):
    from uniswap import price_routes as routing
    from uniswap.route_quotes import Result

    _, clients = trading_clients
    w3 = clients[4].w3
    w3.eth.fee_history.return_value = {
        "oldestBlock": 123456,
        "baseFeePerGas": [900_000_000],
        "reward": [[100_000_000]],
    }

    def quotes(reader, _, requests, block, batch):
        assert reader is w3 and block == 123456
        assert len(requests) == 9  # Same input size as native conversion probe.
        return {
            r: Result(
                20_000_000 if r.version == 3 else 19_990_000,
                120_000 if r.version == 3 else 40_000,
            )
            for r in requests
        }

    monkeypatch.setattr(routing, "read_quotes", quotes)
    args = ["ETH", "USDC", "0.01", "--gas-aware"]
    p, q, plan = (price(cmd, *args) for cmd in ("price", "quote", "swap"))
    assert p["version"] == q["version"] == plan["version"] == 4
    assert q["gas_estimate"] == 130_000
    assert q["gas_price_wei"] == 10**9
    assert q["gas_cost_out"] == 260_000
    assert q["amount_out_after_gas_human"] == "19.73"
    assert p["amount_out_after_gas"] == plan["amount_out_after_gas"] == 19_730_000
    assert plan["min_out"] == 19_990_000 * 99 // 100
    assert price("quote", *args, "--gas-price-gwei", "0")["version"] == 3
    error = price(
        "swap",
        *args,
        "--gas-price-gwei",
        "0",
        "--confirm",
        plan["preview_id"],
        "--broadcast",
        "--allow-mainnet",
        expected=2,
    )
    assert error["kind"] == "safety"
    clients[4].make_swap_input.assert_not_called()


def test_gas_aware_search_compares_every_first_fee(trading_clients, monkeypatch):
    from uniswap import price_routes as routing
    from uniswap.route_quotes import Result

    def quotes(reader, clients, requests, block, batch):
        assert len([r for r in requests if len(r.path) == 3]) == 16
        assert len(requests) == len(set(requests))
        return {
            r: Result(10**16, 10_000 if r.fees == (500, 3000) else 50_000)
            for r in requests
        }

    monkeypatch.setattr(routing, "read_quotes", quotes)
    result = price(
        "--version", "3", "quote", "DAI", "ETH", "1", "--gas-price-gwei", "0.000000001"
    )
    assert result["fees"] == [500, 3000]
    assert result["gas_cost_out"] == 85_000
    assert result["amount_out_after_gas"] == 10**16 - 85_000


def test_missing_gas_reference_fails_closed(trading_clients, monkeypatch):
    from uniswap import price_routes as routing
    from uniswap.route_quotes import Result

    def quotes(reader, clients, requests, block, batch):
        return {r: Result(100, 1) for r in requests if r.qty == 10**18}

    monkeypatch.setattr(routing, "read_quotes", quotes)
    err = price("quote", "ETH", "USDC", "1", "--gas-price-gwei", "1", expected=1)
    assert "Cannot convert" in err["error"]


def test_negative_net_amount_and_rounding(trading_clients, monkeypatch):
    from uniswap import price_routes as routing
    from uniswap.route_quotes import Result

    def quotes(reader, clients, requests, block, batch):
        return {r: Result(1 if r.qty == 1 else 20_000_001, 0) for r in requests}

    monkeypatch.setattr(routing, "read_quotes", quotes)
    r = price(
        "--version",
        "2",
        "quote",
        "ETH",
        "USDC",
        "1",
        "--base-units",
        "--gas-price-gwei",
        "1",
    )
    assert r["gas_cost_out"] == 310_001
    assert r["amount_out_after_gas_human"] == "-0.31"
    assert (
        price("price", "ETH", "USDC", "--gas-price-gwei", "0.0000000001", expected=2)[
            "kind"
        ]
        == "usage"
    )


@pytest.mark.parametrize("network", ["xdai", "harmony_mainnet"])
@pytest.mark.parametrize("wrapped_output", [False, True])
def test_gas_ranking_without_token_list(clients, monkeypatch, network, wrapped_output):
    from uniswap import price_routes as routing
    from uniswap.route_quotes import Result

    client = clients[2]
    client.w3.eth.default_block = 123456
    dst = WETH if wrapped_output else USDC

    def quotes(reader, _, requests, block, batch):
        probes = [r.path for r in requests if r.qty == 10**16]
        assert probes == ([] if wrapped_output else [(WETH, USDC)])
        return {r: Result(2 * r.qty, 0) for r in requests}

    monkeypatch.setattr(routing, "read_quotes", quotes)
    route = routing.best_price(
        {2: client}, network, DAI, dst, 10**18, None, gas_price_wei=1
    )
    assert route.gas_cost_out == (155_000 if wrapped_output else 310_000)
