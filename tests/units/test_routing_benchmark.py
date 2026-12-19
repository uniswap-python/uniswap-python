"""Offline checks for the same-block Uniswap Trading API comparison."""

import json
from unittest.mock import Mock

import pytest

from scripts import benchmark_routing as bench
from uniswap.tokens import tokens_mainnet

ETH, USDC = tokens_mainnet["ETH"], tokens_mainnet["USDC"]


@pytest.fixture
def api(monkeypatch):
    result = {
        "routing": "CLASSIC",
        "quote": {
            "tradeType": "EXACT_INPUT",
            "chainId": 1,
            "blockNumber": "12345678",
            "input": {"token": ETH, "amount": str(10**16)},
            "output": {"token": USDC, "amount": "20000000"},
            "gasUseEstimate": "130000",
            "gasFeeQuote": "50000",
            "routeString": "ETH -> USDC",
        },
    }
    conn = Mock()
    response = conn.getresponse.return_value
    response.status = 200
    response.read.side_effect = lambda: json.dumps(result).encode()
    monkeypatch.setattr(bench, "HTTPSConnection", lambda host, timeout: conn)
    monkeypatch.setenv("UNISWAP_API_KEY", "test-only")
    return conn, result


def test_api_comparison_pins_block_and_preserves_exact_amounts(monkeypatch, api):
    def measure(url, chain, src, dst, qty, block, *, batch, gas):
        assert block == 12345678
        assert qty == 10**16
        return {
            "version": 3,
            "fees": [500],
            "path": [src, dst],
            "output": 20_000_123,
            "net": 19_949_999 if gas else None,
        }

    monkeypatch.setattr(bench, "measure", measure)
    fresh = bench.api_quote(1, ETH, USDC, 10**16)
    row = bench.compare("offline", 1, ETH, USDC, 10**16, fresh["block"], api=fresh)
    assert row["gross_delta"] == 123
    assert row["net_delta"] == -1
    assert "test-only" not in json.dumps(row)
    conn, _ = api
    conn.request.assert_called_once()
    method, path, body, headers = conn.request.call_args.args
    assert (method, path) == ("POST", "/v1/quote")
    assert headers["x-api-key"] == "test-only"
    request = json.loads(body)
    assert request["tokenInChainId"] == request["tokenOutChainId"] == 1
    assert request["protocols"] == ["V2", "V3", "V4"]
    assert request["hooksOptions"] == "V4_NO_HOOKS"
    assert request["amount"] == str(10**16)
    assert request["routingPreference"] == "BEST_PRICE"


@pytest.mark.parametrize(
    "key,value",
    [
        ("chainId", 10),
        ("tradeType", "EXACT_OUTPUT"),
        ("blockNumber", "0"),
        ("input", {"amount": "1", "token": ETH}),
        ("output", {"token": ETH, "amount": "123"}),
    ],
)
def test_unrelated_quotes_are_rejected(api, key, value):
    _, result = api
    result["quote"][key] = value
    with pytest.raises(ValueError):
        bench.api_quote(1, ETH, USDC, 10**16)


def test_missing_api_gas_is_not_zero(api):
    _, result = api
    del result["quote"]["gasFeeQuote"]
    assert bench.api_quote(1, ETH, USDC, 10**16)["net"] is None


def test_api_error_does_not_expose_headers_or_body(api):
    conn, _ = api
    conn.getresponse.return_value.status = 401
    with pytest.raises(RuntimeError, match="HTTP 401"):
        bench.api_quote(1, ETH, USDC, 10**16)
    conn.getresponse.return_value.read.assert_not_called()
    conn.close.assert_called_once()


def test_local_run_never_requires_api_and_detects_batch_mismatch(monkeypatch, api):
    conn, _ = api
    monkeypatch.delenv("UNISWAP_API_KEY")

    def measure(*args, batch, gas):
        return {
            "version": 3,
            "path": [ETH, USDC],
            "fees": [500],
            "output": 1 if batch else 2,
        }

    monkeypatch.setattr(bench, "measure", measure)
    with pytest.raises(ValueError, match="parity"):
        bench.compare("offline", 1, ETH, USDC, 10**16, 100, reverse=True)
    conn.request.assert_not_called()


@pytest.mark.parametrize("replay", [False, True])
def test_keyless_benchmarks(monkeypatch, capsys, replay):
    monkeypatch.delenv("UNISWAP_API_KEY", raising=False)
    monkeypatch.setenv("PROVIDER", "http://localhost")
    args = ["--replay"] if replay else ["--case", "ETH", "USDC", "1"]
    monkeypatch.setattr(bench.sys, "argv", ["benchmark", *args])
    w3 = Mock()
    w3.eth.chain_id = 1
    w3.eth.block_number = 123
    monkeypatch.setattr(bench, "Web3", lambda provider: w3)
    monkeypatch.setattr(bench, "_token_decimals", lambda w3, src: 8 if replay else 18)
    monkeypatch.setattr(bench, "HTTPSConnection", Mock(side_effect=AssertionError))

    def measure(url, chain, src, dst, qty, block, *, batch, gas):
        assert block == (22483653 if replay else 123)
        assert qty == (2516 if replay else 10**18)
        return {
            "version": 4,
            "path": [src, dst],
            "fees": [500],
            "output": 996320746321162,
            "net": 500000000000000,
        }

    monkeypatch.setattr(bench, "measure", measure)
    assert bench.main() == 0
    row = json.loads(capsys.readouterr().out)
    if replay:
        assert row["api"]["source"] == "OpenAPI QuoteSuccess200"
        assert "ms" not in row["api"]
        assert row["gas_aware_gross_delta"] == 0
        assert row["net_delta"] == -7212159511162
    else:
        assert row["api"] is None


@pytest.mark.parametrize(
    "args",
    [
        ["--replay", "--block", "1"],
        ["--replay", "--case", "ETH", "USDC", "1"],
        ["--live-api"],
        ["--live-api", "--replay"],
    ],
)
def test_invalid_benchmark_options_fail_before_rpc(monkeypatch, args):
    monkeypatch.delenv("UNISWAP_API_KEY", raising=False)
    monkeypatch.setenv("PROVIDER", "http://localhost")
    monkeypatch.setattr(bench.sys, "argv", ["benchmark", *args])
    monkeypatch.setattr(bench, "Web3", Mock(side_effect=AssertionError))
    with pytest.raises(SystemExit, match="^2$"):
        bench.main()
