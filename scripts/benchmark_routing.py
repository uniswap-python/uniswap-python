"""Compare read-only unipy routes with Uniswap's CLASSIC /quote at the same block.

Run after installing the checkout. See docs/cli.rst for examples and limitations.
"""

import argparse
import json
import os
import sys
from http.client import HTTPSConnection
from time import perf_counter
from typing import Any

from web3 import HTTPProvider, Web3

from uniswap import find_route
from uniswap.cli_trading import _token_decimals, parse_amount, to_base_units
from uniswap.constants import _netid_to_name
from uniswap.tokens import get_tokens

# Selected fields of QuoteSuccess200, frozen to keep the benchmark reproducible.
# https://trade-api.gateway.uniswap.org/v1/api.json
PUBLISHED_QUOTE: dict[str, Any] = {
    "routing": "CLASSIC",
    "quote": {
        "tradeType": "EXACT_INPUT",
        "chainId": 1,
        "blockNumber": "22483653",
        "input": {
            "amount": "2516",
            "token": "0x2260FAC5E5542a773Aa44fBCfeDf7C193bc2C599",
        },
        "output": {
            "amount": "996320746321162",
            "token": "0x0000000000000000000000000000000000000000",
        },
        "gasUseEstimate": "180350",
        "gasFeeQuote": "489108586810000",
        "routeString": "[V4] 100.00% = WBTC -- 0.05% [0x599326d9cd5e1ea0893305c87d5ec3199e7f05e94d72159f35dea381479a615e]ETH",
    },
}


class CountingProvider(HTTPProvider):
    """Count provider dispatches separately from logical RPC calls."""

    requests_sent = 0
    calls = 0
    batches = 0

    def make_request(self, method, params):
        self.requests_sent += 1
        self.calls += 1
        return super().make_request(method, params)

    def make_batch_request(self, requests):
        self.requests_sent += 1
        self.calls += len(requests)
        self.batches += 1
        return super().make_batch_request(requests)


def api_quote(chain: int, src: str, dst: str, qty: int) -> dict[str, Any]:
    """Never send wallet credentials, follow redirects or request a transaction."""
    body = {
        "type": "EXACT_INPUT",
        "amount": str(qty),
        "tokenInChainId": chain,
        "tokenOutChainId": chain,
        "tokenIn": src,
        "tokenOut": dst,
        "swapper": "0x" + "11" * 20,
        "protocols": ["V2", "V3", "V4"],
        "hooksOptions": "V4_NO_HOOKS",
        "routingPreference": "BEST_PRICE",
        "slippageTolerance": 1,
    }
    conn = HTTPSConnection("trade-api.gateway.uniswap.org", timeout=30)
    start = perf_counter()
    try:
        conn.request(
            "POST",
            "/v1/quote",
            json.dumps(body),
            {
                "Content-Type": "application/json",
                "x-api-key": os.environ["UNISWAP_API_KEY"],
            },
        )
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f"Uniswap quote HTTP {response.status}")
        data = json.loads(response.read())
    finally:
        conn.close()
    elapsed = round(1000 * (perf_counter() - start), 1)
    return {**parse_quote(data, chain, src, dst, qty), "source": "live", "ms": elapsed}


def parse_quote(
    data: dict[str, Any], chain: int, src: str, dst: str, qty: int
) -> dict[str, Any]:
    q = data["quote"]
    if (
        data["routing"] != "CLASSIC"
        or q["tradeType"] != "EXACT_INPUT"
        or int(q["chainId"]) != chain
        or int(q["input"]["amount"]) != qty
        or q["input"]["token"].lower() != src.lower()
        or q["output"]["token"].lower() != dst.lower()
    ):
        raise ValueError("Uniswap response does not match the requested trade")
    amount = int(q["output"]["amount"])
    gas = int(q["gasFeeQuote"]) if q.get("gasFeeQuote") is not None else None
    if amount <= 0 or (gas is not None and gas < 0) or int(q["blockNumber"]) <= 0:
        raise ValueError("Invalid quote amounts or block")
    return {
        "block": int(q["blockNumber"]),
        "output": amount,
        "gas_cost_out": gas,
        "net": amount - gas if gas is not None else None,
        "gas_units": int(q["gasUseEstimate"]) if q.get("gasUseEstimate") else None,
        "route": q.get("routeString"),
    }


def measure(
    url: str,
    chain: int,
    src: str,
    dst: str,
    qty: int,
    block: int,
    *,
    batch: bool,
    gas: bool,
) -> dict[str, Any]:
    provider = CountingProvider(url, request_kwargs={"timeout": 30})
    start = perf_counter()
    q = find_route(
        Web3(provider), src, dst, qty, gas_aware=gas, batch=batch, block_number=block
    )
    elapsed = round(1000 * (perf_counter() - start), 1)
    if q.chain_id != chain or q.block_number != block:
        raise ValueError("RPC network or quote block changed")
    return {
        "version": q.version,
        "path": q.path,
        "fees": q.fees,
        "output": q.amount_out,
        "gas_units": q.gas_estimate,
        "gas_price_wei": q.gas_price_wei,
        "gas_cost_out": q.gas_cost_out,
        "net": q.amount_out_after_gas,
        "ms": elapsed,
        "requests": provider.requests_sent,
        "rpc_calls": provider.calls,
        "batches": provider.batches,
    }


def compare(
    url: str,
    chain: int,
    src: str,
    dst: str,
    qty: int,
    block: int,
    *,
    api: dict[str, Any] | None = None,
    reverse: bool = False,
) -> dict[str, Any]:
    if api is not None and block != api["block"]:
        raise ValueError("A common block is required")
    row: dict[str, Any] = {
        "chain": chain,
        "block": block,
        "token_in": src,
        "token_out": dst,
        "qty_in": qty,
        "api": api,
    }
    variants = [
        ("serial", False, False),
        ("batched", True, False),
        ("gas_aware", True, True),
    ]
    for name, batch, gas in reversed(variants) if reverse else variants:
        row[name] = measure(url, chain, src, dst, qty, block, batch=batch, gas=gas)
    for field in ("version", "path", "fees", "output"):
        if row["serial"][field] != row["batched"][field]:
            raise ValueError(f"Batch parity failed for {field}")
    if api:
        row["gross_delta"] = row["batched"]["output"] - api["output"]
        row["gas_aware_gross_delta"] = row["gas_aware"]["output"] - api["output"]
        row["net_delta"] = (
            row["gas_aware"]["net"] - api["net"] if api["net"] is not None else None
        )
    return row


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--case",
        nargs=3,
        action="append",
        metavar=("FROM", "TO", "AMOUNT"),
        help="Repeatable symbol pair and token amount, e.g. ETH USDC 0.01",
    )
    parser.add_argument("--repeat", type=int, default=1)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--replay",
        action="store_true",
        help="Compare the published WBTC to ETH quote on an Ethereum archive RPC.",
    )
    modes.add_argument(
        "--live-api",
        action="store_true",
        help="Request fresh quotes with UNISWAP_API_KEY.",
    )
    modes.add_argument(
        "--local-only",
        action="store_true",
        help="Compare RPC modes without calling Uniswap's API (default).",
    )
    parser.add_argument("--block", type=int, help="Local-only historical block")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("Use positive repetitions.")
    if args.replay and (args.case or args.block is not None):
        parser.error("--replay fixes the trade and block. Omit --case and --block.")
    if args.block is not None and (args.live_api or args.block < 1):
        parser.error("Use a positive --block only in RPC-only mode.")
    if args.live_api and not os.getenv("UNISWAP_API_KEY"):
        parser.error("Set UNISWAP_API_KEY for --live-api.")
    url = os.getenv("PROVIDER")
    if not url:
        parser.error("Set PROVIDER to the RPC URL.")
    w3 = Web3(HTTPProvider(url, request_kwargs={"timeout": 30}))
    chain = w3.eth.chain_id
    if chain not in (1, 42161, 10, 8453, 130):
        parser.error("Use Ethereum, Arbitrum, Optimism, Base or Unichain.")
    if args.replay and chain != 1:
        parser.error("--replay needs an Ethereum archive RPC.")
    tokens = get_tokens(_netid_to_name[chain])
    cases = args.case or [
        ("ETH", "USDC", "0.01"),
        ("ETH", "USDC", "1"),
        ("USDC", "ETH", "100"),
    ]
    if args.replay:
        cases = [("WBTC", "ETH", "0.00002516")]
    for i in range(args.repeat):
        for a, b, amount in cases:
            if a.upper() not in tokens or b.upper() not in tokens:
                parser.error("Choose symbols available on the current chain.")
            src, dst = tokens[a.upper()], tokens[b.upper()]
            # Match the CLI's decimal scaling without reading a wallet.
            qty = to_base_units(parse_amount(amount), _token_decimals(w3, src))
            api = None
            if args.replay:
                api = parse_quote(PUBLISHED_QUOTE, chain, src, dst, qty)
                api["source"] = "OpenAPI QuoteSuccess200"
            elif args.live_api:
                api = api_quote(chain, src, dst, qty)
            block = api["block"] if api else (args.block or w3.eth.block_number)
            row = compare(
                url, chain, src, dst, qty, block, api=api, reverse=bool(i % 2)
            )
            print(json.dumps(row), flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 - prevent URLs or headers leaking
        # Provider errors can contain private endpoint URLs. Do not dump requests.
        detail = (
            str(exc)
            if type(exc) is RuntimeError and str(exc).startswith("Uniswap quote HTTP ")
            else type(exc).__name__
        )
        sys.exit(
            f"Benchmark failed ({detail}). Check RPC access, historical state and API configuration."
        )
