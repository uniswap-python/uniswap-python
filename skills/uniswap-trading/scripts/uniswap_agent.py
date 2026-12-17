#!/usr/bin/env python3
"""Agent-facing CLI wrapper around uniswap-python.

Designed to be invoked by AI agents (Claude Code skills, gptme tools, MCP
servers) as a plain subprocess. Every command supports ``--json`` for
machine-readable output.

Safety model (testnet-first):
- Read-only commands (status, quote, balance) work on any chain.
- Broadcasting outside known testnets requires BOTH arms: the
  ``UNISWAP_AGENT_ALLOW_MAINNET=1`` environment opt-in AND the per-call
  ``--allow-mainnet`` flag. Either alone is refused.
- All state-changing commands are dry-run by default; pass ``--broadcast``
  to actually sign and send. A private key is only required to broadcast.
- Slippage is capped at 5% unless ``UNISWAP_AGENT_MAX_SLIPPAGE`` raises it.

Environment:
    PROVIDER                     JSON-RPC endpoint (uniswap-python convention)
    UNISWAP_AGENT_ADDRESS        Wallet address; required by balance
    UNISWAP_AGENT_PRIVATE_KEY    Private key; only needed with --broadcast
    UNISWAP_AGENT_ALLOW_MAINNET  Set to 1 to allow non-testnet chains
    UNISWAP_AGENT_MAX_SLIPPAGE   Override the 0.05 slippage ceiling (float)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass
from fractions import Fraction
from typing import Any, Optional

ETH = "0x0000000000000000000000000000000000000000"

# Chains the wrapper will BROADCAST on without explicit mainnet opt-in.
# Read-only operations are allowed on any chain.
TESTNET_CHAIN_IDS = {
    11155111: "sepolia",
    421614: "arbitrum-sepolia",
    84532: "base-sepolia",
    11155420: "optimism-sepolia",
}

# Convenience symbols per chain, so agents can say WETH instead of an address.
TOKEN_ALIASES: dict[int, dict[str, str]] = {
    11155111: {
        "ETH": ETH,
        "WETH": "0xfFf9976782d46CC05630D1f6eBAb18b2324d6B14",
        "USDC": "0x1c7D4B196Cb0C7B01d743Fbc6116a902379C7238",
    },
    1: {
        "ETH": ETH,
        "WETH": "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2",
        "USDC": "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48",
        "DAI": "0x6B175474E89094C44Da98b954EedeAC495271d0F",
    },
}

DEFAULT_MAX_SLIPPAGE = 0.05


class SafetyError(Exception):
    """A guard refused the operation. Message is agent-readable."""


def check_broadcast_chain_allowed(
    chain_id: int, allow_mainnet_env: bool, allow_mainnet_flag: bool
) -> None:
    """Gate for state-changing (broadcast) operations only.

    Non-testnet broadcasting is double-armed: the environment opt-in
    (a standing decision by the operator) AND the per-call --allow-mainnet
    flag (proof this specific call means it) must both be present.
    """
    if chain_id in TESTNET_CHAIN_IDS:
        return
    missing = []
    if not allow_mainnet_env:
        missing.append("UNISWAP_AGENT_ALLOW_MAINNET=1 (environment)")
    if not allow_mainnet_flag:
        missing.append("--allow-mainnet (per-call flag)")
    if missing:
        raise SafetyError(
            f"refusing to broadcast on chain id {chain_id} (not a known testnet); "
            f"missing: {' and '.join(missing)}. Both arms are required."
        )


def check_version_supported(version: int, chain_id: int) -> None:
    """Refuse deterministically where uniswap-python cannot work.

    The v3 client hardcodes mainnet quoter/router addresses, so v3 calls on
    testnets fail with a confusing retryable-looking contract error. Refuse
    up front (exit 2, non-retryable) instead.
    """
    if version == 3 and chain_id in TESTNET_CHAIN_IDS:
        raise SafetyError(
            f"uniswap-python v3 support uses mainnet-hardcoded contract "
            f"addresses and does not work on {TESTNET_CHAIN_IDS[chain_id]}; "
            "use --version 2 on Sepolia with native ETH input, "
            "or quote on a production network."
        )


_ERC20_DECIMALS_ABI = [
    {
        "name": "decimals",
        "inputs": [],
        "outputs": [{"type": "uint8", "name": ""}],
        "stateMutability": "view",
        "type": "function",
    }
]


def _token_decimals(w3: Any, token: str) -> Optional[int]:
    """Best-effort ERC-20 decimals; None when the lookup fails."""
    if token == ETH:
        return 18
    try:
        contract = w3.eth.contract(
            address=w3.to_checksum_address(token), abi=_ERC20_DECIMALS_ABI
        )
        return int(contract.functions.decimals().call())
    except Exception:  # noqa: BLE001 — decimals are advisory, never fatal
        return None


def _humanize(amounts: dict[str, Any], w3: Any, tokens: dict[str, str]) -> None:
    """Annotate an output dict with decimals + human-readable amounts.

    ``tokens`` maps an existing amount key (e.g. "qty_in") to the token
    address it is denominated in. Adds ``<key>_human`` and ``decimals_<key>``
    fields; skips silently when decimals can't be read (advisory data must
    never break the machine-readable core)."""
    cache: dict[str, Optional[int]] = {}
    for key, token in tokens.items():
        if token not in cache:
            cache[token] = _token_decimals(w3, token)
        decimals = cache[token]
        if decimals is None or key not in amounts:
            continue
        amounts[f"decimals_{key}"] = decimals
        whole, fraction = divmod(amounts[key], 10**decimals)
        amounts[f"{key}_human"] = str(whole)
        if fraction:
            amounts[f"{key}_human"] += f".{fraction:0{decimals}d}".rstrip("0")


def check_slippage(slippage: float, ceiling: float) -> None:
    if not 0 < slippage <= ceiling:
        raise SafetyError(
            f"slippage {slippage} outside (0, {ceiling}]; "
            "raise UNISWAP_AGENT_MAX_SLIPPAGE only if you understand the risk."
        )


def check_broadcast_allowed(broadcast: bool, private_key: Optional[str]) -> None:
    if broadcast and not private_key:
        raise SafetyError(
            "--broadcast requires UNISWAP_AGENT_PRIVATE_KEY; "
            "without it only dry-run is available."
        )


def require_wallet_address(address: Optional[str]) -> str:
    if not address:
        raise SafetyError(
            "balance requires UNISWAP_AGENT_ADDRESS to identify the wallet"
        )
    if len(address) != 42 or not address.startswith("0x"):
        raise SafetyError("UNISWAP_AGENT_ADDRESS must be a non-zero EVM address")
    try:
        value = int(address[2:], 16)
    except ValueError as error:
        raise SafetyError(
            "UNISWAP_AGENT_ADDRESS must be a non-zero EVM address"
        ) from error
    if value == 0:
        raise SafetyError("UNISWAP_AGENT_ADDRESS must be a non-zero EVM address")
    return address


def resolve_token(symbol_or_addr: str, chain_id: int) -> str:
    if symbol_or_addr.startswith("0x"):
        return symbol_or_addr
    alias = TOKEN_ALIASES.get(chain_id, {}).get(symbol_or_addr.upper())
    if alias is None:
        raise SafetyError(
            f"unknown token symbol {symbol_or_addr!r} on chain {chain_id}; "
            "pass a 0x address instead."
        )
    return alias


@dataclass
class Config:
    provider: str
    address: Optional[str]
    private_key: Optional[str]
    allow_mainnet: bool
    max_slippage: float

    @classmethod
    def from_env(cls) -> "Config":
        provider = os.environ.get("PROVIDER") or os.environ.get("UNISWAP_AGENT_RPC")
        if not provider:
            raise SafetyError("PROVIDER (JSON-RPC endpoint) is not set.")
        return cls(
            provider=provider,
            address=os.environ.get("UNISWAP_AGENT_ADDRESS"),
            private_key=os.environ.get("UNISWAP_AGENT_PRIVATE_KEY"),
            allow_mainnet=os.environ.get("UNISWAP_AGENT_ALLOW_MAINNET") == "1",
            max_slippage=float(
                os.environ.get("UNISWAP_AGENT_MAX_SLIPPAGE", DEFAULT_MAX_SLIPPAGE)
            ),
        )


def _connect(cfg: Config, version: int) -> Any:
    """Instantiate the right uniswap-python client for the chain/version."""
    os.environ["PROVIDER"] = cfg.provider
    if version == 4:
        from uniswap import Uniswap4

        return Uniswap4(
            address=cfg.address or ETH,
            private_key=cfg.private_key,
            provider=cfg.provider,
        )
    from uniswap import Uniswap

    return Uniswap(
        address=cfg.address,
        private_key=cfg.private_key,
        provider=cfg.provider,
        version=version,
    )


def _chain_id(client: Any) -> int:
    return int(client.w3.eth.chain_id)


def cmd_status(cfg: Config, args: argparse.Namespace) -> dict[str, Any]:
    client = _connect(cfg, args.version)
    chain_id = _chain_id(client)
    out: dict[str, Any] = {
        "chain_id": chain_id,
        "network": TESTNET_CHAIN_IDS.get(chain_id, "non-testnet"),
        "version": args.version,
        "address": cfg.address,
        "can_broadcast": bool(cfg.private_key),
    }
    if cfg.address:
        out["eth_balance_wei"] = int(client.w3.eth.get_balance(cfg.address))
    return out


def cmd_quote(cfg: Config, args: argparse.Namespace) -> dict[str, Any]:
    client = _connect(cfg, args.version)
    chain_id = _chain_id(client)
    check_version_supported(args.version, chain_id)
    token_in = resolve_token(args.token_in, chain_id)
    token_out = resolve_token(args.token_out, chain_id)
    if args.version == 4:
        amount_out = client.get_price_input(
            token_in,
            token_out,
            args.qty,
            fee=args.fee,
            tick_spacing=args.tick_spacing,
        )
    else:
        amount_out = client.get_price_input(token_in, token_out, args.qty, fee=args.fee)
    result = {
        "chain_id": chain_id,
        "version": args.version,
        "token_in": token_in,
        "token_out": token_out,
        "qty_in": args.qty,
        "amount_out": int(amount_out),
    }
    _humanize(result, client.w3, {"qty_in": token_in, "amount_out": token_out})
    return result


def cmd_swap(cfg: Config, args: argparse.Namespace) -> dict[str, Any]:
    check_broadcast_allowed(args.broadcast, cfg.private_key)
    check_slippage(args.slippage, cfg.max_slippage)
    client = _connect(cfg, args.version)
    chain_id = _chain_id(client)
    check_version_supported(args.version, chain_id)
    if args.broadcast:
        check_broadcast_chain_allowed(chain_id, cfg.allow_mainnet, args.allow_mainnet)
    token_in = resolve_token(args.token_in, chain_id)
    token_out = resolve_token(args.token_out, chain_id)

    if args.version == 4:
        quoted = int(
            client.get_price_input(
                token_in,
                token_out,
                args.qty,
                fee=args.fee,
                tick_spacing=args.tick_spacing,
            )
        )
    else:
        quoted = int(
            client.get_price_input(token_in, token_out, args.qty, fee=args.fee)
        )
    slippage = Fraction(str(args.slippage))
    min_out = (
        quoted * (slippage.denominator - slippage.numerator) // slippage.denominator
    )
    minimum_key = "min_out" if args.version == 4 else "estimated_min_out"

    plan = {
        "chain_id": chain_id,
        "version": args.version,
        "token_in": token_in,
        "token_out": token_out,
        "qty_in": args.qty,
        "quoted_out": quoted,
        minimum_key: min_out,
        "slippage": args.slippage,
        "broadcast": args.broadcast,
    }
    _humanize(
        plan,
        client.w3,
        {"qty_in": token_in, "quoted_out": token_out, minimum_key: token_out},
    )
    if args.version != 4:
        plan["minimum_note"] = (
            "v2/v3 requotes at execution; estimated_min_out is advisory"
        )
    if not args.broadcast:
        plan["note"] = "dry-run: pass --broadcast to sign and send"
        return plan

    if args.version == 4:
        # Single-hop v4 swap; fee + tick_spacing identify the pool.
        from uniswap.types import PoolKey

        c0, c1 = sorted([token_in, token_out], key=str.lower)
        pool_key = PoolKey(
            currency0=c0,
            currency1=c1,
            fee=args.fee,
            tick_spacing=args.tick_spacing,
            hooks=ETH,
        )
        # The wrapper already applied slippage; do not reduce the minimum twice.
        client.set_max_slippage(0)
        tx_hash = client.make_swap_input(
            token_in, token_out, args.qty, min_out, swap_pool_key=pool_key
        )
    else:
        tx_hash = client.make_trade(
            token_in, token_out, args.qty, fee=args.fee, slippage=args.slippage
        )
    plan["tx_hash"] = tx_hash.hex() if hasattr(tx_hash, "hex") else str(tx_hash)
    return plan


def cmd_balance(cfg: Config, args: argparse.Namespace) -> dict[str, Any]:
    address = require_wallet_address(cfg.address)
    cfg.address = address
    client = _connect(cfg, args.version)
    chain_id = _chain_id(client)
    token = resolve_token(args.token, chain_id)
    if token == ETH:
        balance = int(client.w3.eth.get_balance(address))
    elif args.version == 4:
        # balanceOf() only: Uniswap4.get_token_balance() also requires decimals().
        # erc20_contract() hands the address to web3 unchanged, which rejects
        # lowercase input; v3 normalised both addresses, so do the same here.
        contract = client.erc20_contract(client.w3.to_checksum_address(token))
        balance = int(
            contract.functions.balanceOf(client.w3.to_checksum_address(address)).call()
        )
    else:
        balance = int(client.get_token_balance(token))
    result = {"chain_id": chain_id, "token": token, "balance": balance}
    _humanize(result, client.w3, {"balance": token})
    return result


def cmd_approve(cfg: Config, args: argparse.Namespace) -> dict[str, Any]:
    check_broadcast_allowed(args.broadcast, cfg.private_key)
    client = _connect(cfg, args.version)
    chain_id = _chain_id(client)
    check_version_supported(args.version, chain_id)
    if args.broadcast:
        check_broadcast_chain_allowed(chain_id, cfg.allow_mainnet, args.allow_mainnet)
    token = resolve_token(args.token, chain_id)
    if not args.broadcast:
        return {
            "token": token,
            "note": "dry-run: pass --broadcast to send the approval tx",
        }
    from web3 import Web3

    result = client.approve(token)
    if args.version == 4:
        # The library returns only the final Permit2 transaction's hash.
        return {
            "token": token,
            "tx_hash": Web3.to_hex(result),
            "status": "submitted",
            "note": "Check the receipt and ERC-20/Permit2 allowances before trading",
        }
    tx_hash = Web3.to_hex(result["transactionHash"])
    if result["status"] != 1:
        raise RuntimeError(f"approval transaction {tx_hash} reverted")
    return {"token": token, "approved": True, "status": "confirmed", "tx_hash": tx_hash}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="uniswap-agent", description=__doc__.splitlines()[0]
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument(
        "--version",
        type=int,
        default=3,
        choices=[2, 3, 4],
        help="Uniswap protocol version (default: 3)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="chain, wallet, and connectivity info")

    p_quote = sub.add_parser("quote", help="quote amount out for an exact input")
    p_quote.add_argument("token_in")
    p_quote.add_argument("token_out")
    p_quote.add_argument("qty", type=int, help="input amount in wei/base units")
    p_quote.add_argument("--fee", type=int, default=3000)
    p_quote.add_argument("--tick-spacing", type=int, default=60, help="v4 only")

    p_swap = sub.add_parser("swap", help="swap exact input (dry-run by default)")
    p_swap.add_argument("token_in")
    p_swap.add_argument("token_out")
    p_swap.add_argument("qty", type=int, help="input amount in wei/base units")
    p_swap.add_argument("--fee", type=int, default=3000)
    p_swap.add_argument("--tick-spacing", type=int, default=60, help="v4 only")
    p_swap.add_argument("--slippage", type=float, default=0.01)
    p_swap.add_argument("--broadcast", action="store_true", help="sign and send")
    p_swap.add_argument(
        "--allow-mainnet",
        action="store_true",
        help="second arm (with UNISWAP_AGENT_ALLOW_MAINNET=1) for non-testnet broadcast",
    )

    p_bal = sub.add_parser("balance", help="wallet balance of a token")
    p_bal.add_argument("token")

    p_appr = sub.add_parser("approve", help="approve the router for a token")
    p_appr.add_argument("token")
    p_appr.add_argument("--broadcast", action="store_true", help="sign and send")
    p_appr.add_argument(
        "--allow-mainnet",
        action="store_true",
        help="second arm (with UNISWAP_AGENT_ALLOW_MAINNET=1) for non-testnet broadcast",
    )

    return parser


COMMANDS = {
    "status": cmd_status,
    "quote": cmd_quote,
    "swap": cmd_swap,
    "balance": cmd_balance,
    "approve": cmd_approve,
}


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        cfg = Config.from_env()
        result = COMMANDS[args.command](cfg, args)
    except SafetyError as e:
        payload = {"error": str(e), "kind": "safety"}
        print(json.dumps(payload) if args.json else f"refused: {e}", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001 — agents need the message, not a trace
        payload = {"error": f"{type(e).__name__}: {e}", "kind": "runtime"}
        print(json.dumps(payload) if args.json else f"error: {e}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        for key, value in result.items():
            print(f"{key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
