"""Trading commands for unipy. Only explicit process settings can enable signing."""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from typing import Any

import click
from eth_typing.evm import ChecksumAddress
from web3 import Web3

from .constants import ETH_ADDRESS as ETH
from .constants import (
    _netid_to_name,
    _router_contract_addresses_v2,
    _router_contract_addresses_v4,
    _tick_spacing,
)
from .price_routes import RouteQuote, best_price, quote_clients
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
    """Keep the CLI's existing testnet restriction on v3 trades."""
    if version == 3 and chain_id in TESTNET_CHAIN_IDS:
        raise SafetyError(
            f"v3 trades are disabled on {TESTNET_CHAIN_IDS[chain_id]}; "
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


def parse_quantity(text: str, base_units: bool) -> int | Fraction:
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
    whole, fraction = divmod(abs(amounts[key]), 10**decimals)
    amounts[f"{key}_human"] = ("-" if amounts[key] < 0 else "") + str(whole)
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
        raise SafetyError("Set UNISWAP_AGENT_ADDRESS to identify the wallet")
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


def _gas_price_wei(text: str) -> int:
    value = _decimal(text) * 10**9
    if value.denominator != 1:
        raise click.BadParameter("use whole wei per gas")
    return value.numerator


def routing_options(func: Callable[..., Any]) -> Callable[..., Any]:
    func = click.option(
        "--no-batch", is_flag=True, help="Send individual RPC requests."
    )(func)
    func = click.option(
        "--gas-price-gwei",
        "gas_price_wei",
        type=_gas_price_wei,
        metavar="GWEI",
        help="Rank with this price instead of block fee history. Does not set transaction fees.",
    )(func)
    return click.option(
        "--gas-aware",
        is_flag=True,
        help="Rank by estimated output after execution gas. The quoted output stays gross.",
    )(func)


def _trade_args(func: Callable[..., Any]) -> Callable[..., Any]:
    func = click.option(
        "--tick-spacing",
        type=click.IntRange(1, 32767),
        help="Pin a custom v4 pool with --version 4 and --fee.",
    )(func)
    func = click.option(
        "--fee",
        type=parse_fee,
        metavar="FEE",
        help="Pin a direct pool fee, e.g. 0.3%, 0.003 or 3000 millionths.",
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


def route_fields(route: RouteQuote) -> dict[str, Any]:
    """The same route metadata for price, quote and swap."""
    result: dict[str, Any] = {
        "chain_id": route.chain_id,
        "block_number": route.block_number,
        "version": route.version,
        "route": route.path,
        "fees": route.fees,
        "token_in": route.input_token,
        "token_out": route.output_token,
        "qty_in": route.amount_in,
    }
    if route.gas_cost_out is not None:
        result.update(
            gas_estimate=route.gas_estimate,
            gas_price_wei=route.gas_price_wei,
            gas_cost_out=route.gas_cost_out,
            amount_out_after_gas=route.amount_out_after_gas,
        )
    if route.version == 4:
        result["tick_spacings"] = [
            route.tick_spacing or _tick_spacing[f] for f in route.fees
        ]
    return result


def _lookup(
    cfg: Config,
    token_in: str,
    token_out: str,
    quantity: int | Fraction,
    fee: int | None,
    tick_spacing: int | None,
    gas_aware: bool,
    gas_price_wei: int | None,
    no_batch: bool,
    *,
    broadcast: bool = False,
    allow_mainnet: bool = False,
    confirm: str | None = None,
) -> tuple[RouteQuote, Web3, int | None]:
    version = click.get_current_context().meta["protocol"]
    if version == 2 and fee not in (None, 3000):
        raise click.UsageError("Uniswap v2 only supports a 0.3% fee.")
    if tick_spacing is not None and (version != 4 or fee is None):
        raise click.UsageError("--tick-spacing requires --version 4 and --fee.")
    if fee is not None and fee not in _tick_spacing and tick_spacing is None:
        raise click.UsageError(
            "Nonstandard fees require --version 4 and --tick-spacing."
        )
    if version is None:
        w3 = Web3(Web3.HTTPProvider(cfg.provider, request_kwargs={"timeout": 30}))
        clients, network = quote_clients(w3, None, fee)
        w3 = next(iter(clients.values())).w3
    else:
        client = _connect(cfg, version)
        w3 = client.w3
        network = _network(w3.eth.chain_id)
        check_version_supported(version, w3.eth.chain_id)
        clients = {version: client}
    chain_id = w3.eth.chain_id
    if broadcast:
        check_broadcast_chain_allowed(chain_id, cfg.allow_mainnet, allow_mainnet)
        if not confirm or not re.fullmatch(r"[0-9]{1,20}\.[a-f0-9]{32}", confirm):
            raise SafetyError(
                "Preview the swap first, then pass --confirm PREVIEW_ID with --broadcast."
            )
        block = int(confirm.split(".")[0])
    else:
        block = w3.eth.block_number
    w3.eth.default_block = block
    src = resolve_token(token_in, network)
    dst = resolve_token(token_out, network)
    decimals = _token_decimals(w3, src)
    qty = to_base_units(quantity, decimals)
    route = best_price(
        clients,
        network,
        src,
        dst,
        qty,
        fee,
        tick_spacing,
        gas_aware=gas_aware,
        gas_price_wei=gas_price_wei,
        batch=not no_batch,
    )
    return route, w3, decimals


def _preview_id(plan: dict[str, Any]) -> str:
    # A comparison with the reviewed plan, not an authorization credential.
    data = json.dumps(plan, sort_keys=True, separators=(",", ":")).encode()
    return f"{plan['block_number']}.{hashlib.sha256(data).hexdigest()[:32]}"


def _set_swap_gas_fees(client: Any) -> None:
    """Use the signing client's current network fees, independent of the quote block."""
    eth = client.w3.eth
    base_fee = eth.get_block("latest").get("baseFeePerGas")
    if base_fee is None:
        client.post_merge = False
        client.set_gas_price(Web3.from_wei(eth.gas_price, "gwei"))
        return
    priority_fee = eth.max_priority_fee
    client.set_gas_priorityfee(Web3.from_wei(priority_fee, "gwei"))
    client.set_gas_price(Web3.from_wei(2 * base_fee + priority_fee, "gwei"))


def _send_sepolia_v2(
    client: Any, route: RouteQuote, wallet: str, minimum: int
) -> bytes:
    """Sepolia's v2 pair must be executed on the router that quoted it."""
    if client.netid != route.chain_id or client.w3.eth.chain_id != route.chain_id:
        raise SafetyError("The signing client is on a different network.")
    functions = client.router.functions
    args = (minimum, list(route.path), wallet, client._deadline())
    value = 0
    if route.input_token == ETH:
        fn = functions.swapExactETHForTokens(*args)
        value = route.amount_in
    elif route.output_token == ETH:
        fn = functions.swapExactTokensForETH(route.amount_in, *args)
    else:
        fn = functions.swapExactTokensForTokens(route.amount_in, *args)
    return bytes(
        client._build_and_send_tx(fn, client._get_tx_params(value), force_estimate=True)
    )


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
@routing_options
@click.pass_obj
def quote(
    version: int,
    token_in: str,
    token_out: str,
    qty: str,
    base_units: bool,
    fee: int | None,
    tick_spacing: int | None,
    gas_aware: bool,
    gas_price_wei: int | None,
    no_batch: bool,
) -> dict[str, Any]:
    """Compare exact-input routes for QTY tokens (for example 1 or 0.001)."""
    quantity = parse_quantity(qty, base_units)
    route, w3, decimals = _lookup(
        _config(version),
        token_in,
        token_out,
        quantity,
        fee,
        tick_spacing,
        gas_aware,
        gas_price_wei,
        no_batch,
    )
    result = route_fields(route)
    result["amount_out"] = route.amount_out
    _humanize(
        result,
        w3,
        {
            "qty_in": route.input_token,
            "amount_out": route.output_token,
            "gas_cost_out": route.output_token,
            "amount_out_after_gas": route.output_token,
        },
        known_decimals={route.input_token: decimals},
    )
    return result


@click.command()
@_trade_args
@routing_options
@click.option(
    "--slippage",
    type=float,
    default=0.01,
    show_default=True,
    help="Fraction of the quoted output to tolerate as slippage.",
)
@_broadcast_options
@click.option(
    "--confirm",
    metavar="PREVIEW_ID",
    help="Require this reviewed swap preview when broadcasting.",
)
@click.pass_obj
def swap(
    version: int,
    token_in: str,
    token_out: str,
    qty: str,
    base_units: bool,
    fee: int | None,
    tick_spacing: int | None,
    gas_aware: bool,
    gas_price_wei: int | None,
    no_batch: bool,
    slippage: float,
    broadcast: bool,
    allow_mainnet: bool,
    confirm: str | None,
) -> dict[str, Any]:
    """Preview a swap of QTY tokens. Sending requires --broadcast and --confirm."""
    quantity = parse_quantity(qty, base_units)
    cfg = _config(version)
    check_broadcast_allowed(broadcast, cfg.private_key)
    check_slippage(slippage, cfg.max_slippage)
    if confirm is not None and not broadcast:
        raise click.UsageError("--confirm requires --broadcast.")
    route, w3, decimals = _lookup(
        cfg,
        token_in,
        token_out,
        quantity,
        fee,
        tick_spacing,
        gas_aware,
        gas_price_wei,
        no_batch,
        broadcast=broadcast,
        allow_mainnet=allow_mainnet,
        confirm=confirm,
    )
    tolerance = Fraction(str(slippage))
    min_out = (
        route.amount_out
        * (tolerance.denominator - tolerance.numerator)
        // tolerance.denominator
    )
    if min_out <= 0:
        raise SafetyError("The swap would have no positive minimum output.")
    sepolia_v2 = route.chain_id == 11155111 and route.version == 2
    router = (
        _router_contract_addresses_v2["sepolia"]
        if sepolia_v2
        else _router_contract_addresses_v4.get(_network(route.chain_id))
    )
    if not router:
        raise SafetyError("No Universal Router configured for this chain.")
    plan = route_fields(route)
    plan.update(
        router=router,
        wallet=cfg.address,
        quoted_out=route.amount_out,
        min_out=min_out,
        slippage=slippage,
    )
    plan["preview_id"] = _preview_id(plan)
    plan["broadcast"] = broadcast
    _humanize(
        plan,
        w3,
        {
            "qty_in": route.input_token,
            "quoted_out": route.output_token,
            "min_out": route.output_token,
            "gas_cost_out": route.output_token,
            "amount_out_after_gas": route.output_token,
        },
        known_decimals={route.input_token: decimals},
    )
    if not broadcast:
        plan["note"] = (
            "dry-run: review the route and minimum before using --broadcast --confirm PREVIEW_ID"
        )
        return plan

    if confirm != plan["preview_id"]:
        raise SafetyError(
            "Swap differs from the reviewed preview. Review a new preview."
        )
    wallet = require_wallet_address(cfg.address)
    if w3.eth.account.from_key(cfg.private_key).address != wallet:
        raise SafetyError("Signing key does not match UNISWAP_AGENT_ADDRESS.")
    # Use a fresh signing client. Its nonce and gas reads must use the latest block.
    client = _connect(cfg, 2 if sepolia_v2 else 4, True)
    age = time.time() - client.w3.eth.get_block(route.block_number)["timestamp"]
    if not 0 <= age <= 300:
        raise SafetyError("Swap preview is stale. Review a new preview.")
    if sepolia_v2:
        tx_hash = _send_sepolia_v2(client, route, wallet, min_out)
    else:
        params = route.swap_kwargs(client)
        _set_swap_gas_fees(client)
        # Integer zero keeps the multiplication exact even above 2**53.
        client.set_max_slippage(0)
        params["qtycap"] = min_out
        tx_hash = client.make_swap_input(**params)
    plan["tx_hash"] = Web3.to_hex(tx_hash)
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
