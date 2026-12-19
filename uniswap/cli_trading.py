"""Trading commands for unipy. Only explicit process settings can enable signing."""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from typing import Any

import click
from eth_typing.evm import ChecksumAddress
from web3 import Web3

from .constants import ETH_ADDRESS as ETH
from .constants import _netid_to_name
from .tokens import get_tokens

# Chains the CLI will BROADCAST on without explicit mainnet opt-in.
# Read-only operations are allowed on any chain.
TESTNET_CHAIN_IDS = {
    11155111: "sepolia",
    421614: "arbitrum-sepolia",
    84532: "base-sepolia",
    11155420: "optimism-sepolia",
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


def _token_decimals(w3: Any, token: str) -> int | None:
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


def _decimal(text: str) -> Fraction:
    # Parse the original digits without float rounding or a decimal context.
    if not re.fullmatch(r"(?:[0-9]+|[0-9]*\.[0-9]+)", text):
        raise click.BadParameter("use an integer or a decimal such as 0.001")
    return Fraction(text)


def parse_amount(text: str) -> Fraction:
    value = _decimal(text)
    if value <= 0:
        raise click.BadParameter("amount must be positive")
    return value


def _parse_quantity(text: str, base_units: bool) -> int | Fraction:
    if base_units:
        if not re.fullmatch(r"[0-9]+", text) or int(text) == 0:
            raise click.BadParameter(
                "base units must be a positive integer", param_hint="QTY"
            )
        return int(text)
    return parse_amount(text)


def to_base_units(quantity: int | Fraction, decimals: int | None) -> int:
    """Scale token amounts exactly. Explicit raw integers need no metadata."""
    if isinstance(quantity, int):
        return quantity
    if decimals is None:
        raise SafetyError(
            "Cannot read input token decimals. Supply an integer with --base-units."
        )
    scaled: Fraction = quantity * 10**decimals
    if scaled.denominator != 1:
        raise click.BadParameter(
            f"input token supports only {decimals} decimal places",
            param_hint="quantity",
        )
    return scaled.numerator


def parse_fee(text: str) -> int:
    """Convert 0.3%, 0.003 or 3000 to the same integer pool fee."""
    fee = _decimal(text.removesuffix("%"))
    if text.endswith("%"):
        fee *= 10_000
    elif "." in text:
        if fee >= 1:
            raise click.BadParameter("use a fraction below 1 or an explicit percentage")
        fee *= 1_000_000
    if fee.denominator != 1 or not 0 <= fee <= 1_000_000:
        raise click.BadParameter("use a fee from 0% to 100% in whole millionths")
    return fee.numerator


def _humanize(
    amounts: dict[str, Any],
    w3: Any,
    tokens: dict[str, str],
    *,
    known_decimals: dict[str, int | None] | None = None,
) -> None:
    """Annotate an output dict with decimals + human-readable amounts.

    ``tokens`` maps an existing amount key (e.g. "qty_in") to the token
    address it is denominated in. Adds ``<key>_human`` and ``decimals_<key>``
    fields; skips silently when decimals can't be read (advisory data must
    never break the machine-readable core)."""
    cache = known_decimals or {}
    for key, token in tokens.items():
        if token not in cache:
            cache[token] = _token_decimals(w3, token)
        decimals = cache[token]
        if decimals is None or key not in amounts:
            continue
        add_units(amounts, key, decimals)


def add_units(amounts: dict[str, Any], key: str, decimals: int) -> None:
    """Preserve exact base units, including amounts beyond float precision."""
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


def check_broadcast_allowed(broadcast: bool, private_key: str | None) -> None:
    if broadcast and not private_key:
        raise SafetyError(
            "--broadcast requires UNISWAP_AGENT_PRIVATE_KEY; "
            "without it only dry-run is available."
        )


def require_wallet_address(address: str | None) -> str:
    if not address:
        raise SafetyError(
            "balance requires UNISWAP_AGENT_ADDRESS to identify the wallet"
        )
    if not address.startswith("0x") or not Web3.is_address(address) or address == ETH:
        raise SafetyError("UNISWAP_AGENT_ADDRESS must be a non-zero EVM address")
    return Web3.to_checksum_address(address)


# get_tokens also contains substitute assets for cross-chain tests. Only
# expose the original skill's shortcuts to commands that prepare trades.
TRADE_SYMBOLS = {
    "mainnet": {"ETH", "WETH", "USDC", "DAI"},
    "sepolia": {"ETH", "WETH", "USDC"},
}


def resolve_token(
    symbol_or_addr: str, network: str, *, use_token_db: bool = False
) -> ChecksumAddress:
    if symbol_or_addr.startswith("0x"):
        if not Web3.is_address(symbol_or_addr):
            raise SafetyError("Invalid token address")
        return Web3.to_checksum_address(symbol_or_addr)
    symbol = symbol_or_addr.upper()
    try:
        if not use_token_db and symbol not in TRADE_SYMBOLS.get(network, set()):
            raise KeyError(symbol)
        return get_tokens(network)[symbol]
    except (ValueError, KeyError) as exc:
        raise SafetyError(
            f"unknown token symbol {symbol_or_addr!r} on {network}; "
            "pass a 0x address instead."
        ) from exc


@dataclass
class Config:
    provider: str
    address: str | None
    private_key: str | None
    allow_mainnet: bool
    max_slippage: float

    @classmethod
    def from_env(cls) -> Config:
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


def _connect(cfg: Config, version: int, broadcast: bool = False) -> Any:
    """Instantiate the right uniswap-python client for the chain/version."""
    if version == 4:
        from uniswap import Uniswap4

        return Uniswap4(
            address=cfg.address or ETH,
            private_key=cfg.private_key if broadcast else None,
            provider=cfg.provider,
        )
    from uniswap import Uniswap

    return Uniswap(
        address=cfg.address,
        private_key=cfg.private_key if broadcast else None,
        provider=cfg.provider,
        version=version,
    )


def _config(version: int) -> Config:
    if version not in (2, 3, 4):
        raise SafetyError("This command requires --version 2, 3 or 4")
    return Config.from_env()


def _network(chain_id: int) -> str:
    return _netid_to_name.get(chain_id, str(chain_id))


def _trade_args(func: Callable[..., Any]) -> Callable[..., Any]:
    func = click.option(
        "--tick-spacing",
        type=int,
        default=60,
        show_default=True,
        help="Pool tick spacing (v4 only).",
    )(func)
    func = click.option(
        "--fee",
        type=parse_fee,
        metavar="FEE",
        default="0.3%",
        show_default=True,
        help="Pool fee (v3/v4). Use 0.3%, 0.003 or 3000 millionths.",
    )(func)
    func = click.option(
        "--base-units",
        is_flag=True,
        help="Read QTY as an integer in base units (wei for ETH).",
    )(func)
    func = click.argument("qty")(func)
    func = click.argument("token_out")(func)
    return click.argument("token_in")(func)


def _broadcast_options(func: Callable[..., Any]) -> Callable[..., Any]:
    func = click.option(
        "--allow-mainnet",
        is_flag=True,
        help="Also requires UNISWAP_AGENT_ALLOW_MAINNET=1 outside testnets.",
    )(func)
    return click.option(
        "--broadcast",
        is_flag=True,
        help="Sign and send. Without this flag, only preview the transaction.",
    )(func)


def quote_input(
    client: Any,
    version: int,
    token_in: str,
    token_out: str,
    qty: int,
    fee: int,
    tick_spacing: int,
) -> int:
    if version == 4:
        return int(
            client.get_price_input(
                token_in, token_out, qty=qty, fee=fee, tick_spacing=tick_spacing
            )
        )
    return int(client.get_price_input(token_in, token_out, qty=qty, fee=fee))


@click.command()
@click.pass_obj
def status(version: int) -> dict[str, Any]:
    """Show chain ID, wallet and connectivity information."""
    cfg = _config(version)
    client = _connect(cfg, version)
    chain_id = int(client.w3.eth.chain_id)
    out: dict[str, Any] = {
        "chain_id": chain_id,
        "network": TESTNET_CHAIN_IDS.get(chain_id, "non-testnet"),
        "version": version,
        "address": cfg.address,
        "can_broadcast": bool(cfg.private_key),
    }
    if cfg.address:
        out["eth_balance_wei"] = int(client.w3.eth.get_balance(cfg.address))
    return out


@click.command()
@_trade_args
@click.pass_obj
def quote(
    version: int,
    token_in: str,
    token_out: str,
    qty: str,
    base_units: bool,
    fee: int,
    tick_spacing: int,
) -> dict[str, Any]:
    """Quote QTY input tokens (for example 1 or 0.001)."""
    quantity = _parse_quantity(qty, base_units)
    cfg = _config(version)
    client = _connect(cfg, version)
    chain_id = int(client.w3.eth.chain_id)
    check_version_supported(version, chain_id)
    token_in = resolve_token(token_in, _network(chain_id))
    token_out = resolve_token(token_out, _network(chain_id))
    decimals = _token_decimals(client.w3, token_in)
    qty_in = to_base_units(quantity, decimals)
    amount_out = quote_input(
        client, version, token_in, token_out, qty_in, fee, tick_spacing
    )
    result = {
        "chain_id": chain_id,
        "version": version,
        "token_in": token_in,
        "token_out": token_out,
        "qty_in": qty_in,
        "amount_out": amount_out,
    }
    _humanize(
        result,
        client.w3,
        {"qty_in": token_in, "amount_out": token_out},
        known_decimals={token_in: decimals},
    )
    return result


@click.command()
@_trade_args
@click.option(
    "--slippage",
    type=float,
    default=0.01,
    show_default=True,
    help="Fraction of the quoted output to tolerate as slippage.",
)
@_broadcast_options
@click.pass_obj
def swap(
    version: int,
    token_in: str,
    token_out: str,
    qty: str,
    base_units: bool,
    fee: int,
    tick_spacing: int,
    slippage: float,
    broadcast: bool,
    allow_mainnet: bool,
) -> dict[str, Any]:
    """Preview a swap of QTY input tokens. Pass --broadcast to send."""
    quantity = _parse_quantity(qty, base_units)
    cfg = _config(version)
    check_broadcast_allowed(broadcast, cfg.private_key)
    check_slippage(slippage, cfg.max_slippage)
    client = _connect(cfg, version, broadcast)
    chain_id = int(client.w3.eth.chain_id)
    check_version_supported(version, chain_id)
    if broadcast:
        check_broadcast_chain_allowed(chain_id, cfg.allow_mainnet, allow_mainnet)
    token_in = resolve_token(token_in, _network(chain_id))
    token_out = resolve_token(token_out, _network(chain_id))
    decimals = _token_decimals(client.w3, token_in)
    qty_in = to_base_units(quantity, decimals)

    quoted = quote_input(
        client, version, token_in, token_out, qty_in, fee, tick_spacing
    )
    tolerance = Fraction(str(slippage))
    min_out = (
        quoted * (tolerance.denominator - tolerance.numerator) // tolerance.denominator
    )
    minimum_key = "min_out" if version == 4 else "estimated_min_out"

    plan = {
        "chain_id": chain_id,
        "version": version,
        "token_in": token_in,
        "token_out": token_out,
        "qty_in": qty_in,
        "quoted_out": quoted,
        minimum_key: min_out,
        "slippage": slippage,
        "broadcast": broadcast,
    }
    _humanize(
        plan,
        client.w3,
        {"qty_in": token_in, "quoted_out": token_out, minimum_key: token_out},
        known_decimals={token_in: decimals},
    )
    if version != 4:
        plan["minimum_note"] = (
            "v2/v3 requotes at execution; estimated_min_out is advisory"
        )
    if not broadcast:
        plan["note"] = "dry-run: pass --broadcast to sign and send"
        return plan

    if version == 4:
        # Single-hop v4 swap; fee + tick_spacing identify the pool.
        from uniswap.types import PoolKey

        c0, c1 = sorted([token_in, token_out], key=str.lower)
        pool_key = PoolKey(
            currency0=c0,
            currency1=c1,
            fee=fee,
            tick_spacing=tick_spacing,
            hooks=ETH,
        )
        # The CLI already applied slippage; do not reduce the minimum twice.
        client.set_max_slippage(0)
        tx_hash = client.make_swap_input(
            token_in, token_out, qty_in, min_out, swap_pool_key=pool_key
        )
    else:
        tx_hash = client.make_trade(
            token_in, token_out, qty_in, fee=fee, slippage=slippage
        )
    plan["tx_hash"] = tx_hash.hex() if hasattr(tx_hash, "hex") else str(tx_hash)
    return plan


@click.command()
@click.argument("token")
@click.pass_obj
def balance(version: int, token: str) -> dict[str, Any]:
    """Check the balance of TOKEN for UNISWAP_AGENT_ADDRESS."""
    cfg = _config(version)
    address = require_wallet_address(cfg.address)
    client = _connect(cfg, version)
    chain_id = int(client.w3.eth.chain_id)
    token = resolve_token(token, _network(chain_id))
    if token == ETH:
        balance = int(client.w3.eth.get_balance(address))
    elif version == 4:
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


@click.command()
@click.argument("token")
@_broadcast_options
@click.pass_obj
def approve(
    version: int, token: str, broadcast: bool, allow_mainnet: bool
) -> dict[str, Any]:
    """Preview a token approval. Pass --broadcast to send."""
    cfg = _config(version)
    check_broadcast_allowed(broadcast, cfg.private_key)
    client = _connect(cfg, version, broadcast)
    chain_id = int(client.w3.eth.chain_id)
    check_version_supported(version, chain_id)
    if broadcast:
        check_broadcast_chain_allowed(chain_id, cfg.allow_mainnet, allow_mainnet)
    token = resolve_token(token, _network(chain_id))
    if not broadcast:
        return {
            "chain_id": chain_id,
            "token": token,
            "broadcast": False,
            "note": "dry-run: pass --broadcast to send the approval tx",
        }
    result = client.approve(token)
    if version == 4:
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
