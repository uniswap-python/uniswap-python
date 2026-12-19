"""The unipy command line for people and programs."""

import json
import logging
import os
from fractions import Fraction
from typing import Any, NoReturn

import click
from dotenv import dotenv_values, find_dotenv
from web3 import Web3

from . import cli_trading as trading
from .constants import (
    ETH_ADDRESS,
    _netid_to_name,
    _quoter_contract_addresses_v3,
    _quoter_contract_addresses_v4,
    _router_contract_addresses_v2,
    _tick_spacing,
)
from .price_routes import best_price
from .token import BaseToken, ERC20Token
from .tokens import get_tokens
from .uniswap import Uniswap
from .uniswap4 import Uniswap4


def _fail(ctx: click.Context, kind: str, message: str, json_output: bool) -> NoReturn:
    # Provider exceptions can include a URL with credentials.
    for value in (
        os.getenv("UNISWAP_AGENT_PRIVATE_KEY"),
        os.getenv("PROVIDER"),
        os.getenv("UNISWAP_AGENT_RPC"),
        ctx.meta.get("provider"),
    ):
        if value:
            message = message.replace(value, "[redacted]")
    if json_output:
        click.echo(json.dumps({"error": message, "kind": kind}), err=True)
    else:
        prefix = "refused" if kind == "safety" else "error"
        click.echo(f"{prefix}: {message}", err=True)
    ctx.exit(1 if kind == "runtime" else 2)


class UnipyGroup(click.Group):
    """Format results and errors at the CLI boundary, including Click usage errors."""

    def parse_args(self, ctx: click.Context, args: list[str]) -> list[str]:
        json_requested = "--json" in args
        try:
            return super().parse_args(ctx, args)
        except click.UsageError as exc:
            if json_requested:
                _fail(ctx, "usage", exc.format_message(), True)
            raise

    def invoke(self, ctx: click.Context) -> Any:
        json_output = ctx.params["json_output"]
        try:
            result = super().invoke(ctx)
        except (click.exceptions.Exit, click.Abort):
            raise
        except click.UsageError as exc:
            if json_output:
                _fail(ctx, "usage", exc.format_message(), True)
            raise
        except trading.SafetyError as exc:
            _fail(ctx, "safety", str(exc), json_output)
        except Exception as exc:  # noqa: BLE001 - map RPC and library failures to CLI errors
            _fail(ctx, "runtime", f"{type(exc).__name__}: {exc}", json_output)

        if result is not None:
            if json_output:
                click.echo(json.dumps(result, indent=2))
            else:
                _print_result(result)


def _print_result(result: dict[str, Any]) -> None:
    network = _netid_to_name.get(result["chain_id"]) if "chain_id" in result else None
    symbols = {}
    if network and network in trading.TRADE_SYMBOLS:
        symbols = {get_tokens(network)[s]: s for s in trading.TRADE_SYMBOLS[network]}
    for key, value in result.items():
        if key.startswith("decimals_") or key.endswith("_human"):
            continue
        human = result.get(f"{key}_human")
        if human is not None:
            token = {"qty_in": "token_in", "balance": "token"}.get(key, "token_out")
            symbol = symbols.get(result.get(token, ""))
            amount = f"{human} {symbol}" if symbol else human
            value = f"{amount} ({value} base units)"
        click.echo(f"{key}: {value}")


@click.group(cls=UnipyGroup)
@click.option("-v", "--verbose", is_flag=True)
@click.option(
    "--json",
    "json_output",
    is_flag=True,
    help="Write one JSON result to stdout or an error to stderr.",
)
@click.option(
    "--version",
    type=click.Choice(["1", "2", "3", "4"]),
    default=lambda: os.getenv("UNISWAP_VERSION"),
    help="Pin a protocol version (or set UNISWAP_VERSION). By default price compares v2-v4 and other commands use v3.",
)
@click.pass_context
def main(
    ctx: click.Context, verbose: bool, json_output: bool, version: str | None
) -> None:
    """Inspect tokens, quote prices and preview swaps. Set PROVIDER to an RPC URL."""
    level = logging.INFO if verbose else logging.WARNING
    logging.basicConfig(level=logging.ERROR if json_output else level)
    ctx.obj = int(version or "3")


for command in (
    trading.status,
    trading.quote,
    trading.balance,
    trading.swap,
    trading.approve,
):
    main.add_command(command)


def _read_provider() -> str:
    # Only the original read-only commands accept PROVIDER from .env. Never
    # load wallet or broadcast settings into the process from a local file.
    provider = (
        os.getenv("PROVIDER")
        or os.getenv("UNISWAP_AGENT_RPC")
        or dotenv_values(find_dotenv(usecwd=True)).get("PROVIDER")
    )
    if not provider:
        raise trading.SafetyError("PROVIDER (JSON-RPC endpoint) is not set.")
    click.get_current_context().meta["provider"] = provider
    return provider


def _read_client(version: int) -> tuple[Uniswap | Uniswap4, str]:
    provider = _read_provider()
    if version == 4:
        v4 = Uniswap4(ETH_ADDRESS, provider=provider)
        return v4, _netid_to_name[v4.w3.eth.chain_id]
    uni = Uniswap(None, None, version=version, provider=provider)
    return uni, uni.netname


def _token_data(token: BaseToken) -> dict[str, Any]:
    data: dict[str, Any] = {
        "symbol": token.symbol,
        "address": Web3.to_checksum_address(token.address),
    }
    if isinstance(token, ERC20Token):
        data.update(name=token.name, decimals=token.decimals)
    return data


def _price_clients(
    version: int | None, fee: int | None
) -> tuple[dict[int, Uniswap | Uniswap4], str]:
    if version is not None:
        client, network = _read_client(version)
        return {version: client}, network

    w3 = Web3(Web3.HTTPProvider(_read_provider(), request_kwargs={"timeout": 30}))
    chain = w3.eth.chain_id
    if int(w3.net.version) != chain:
        raise trading.SafetyError("RPC network ID differs from chain ID")
    network = _netid_to_name[chain]
    clients: dict[int, Uniswap | Uniswap4] = {}
    if network in _router_contract_addresses_v2 and fee in (None, 3000):
        clients[2] = Uniswap(None, None, version=2, web3=w3)
    if network in _quoter_contract_addresses_v3:
        clients[3] = Uniswap(None, None, version=3, web3=w3)
    if network in _quoter_contract_addresses_v4:
        clients[4] = Uniswap4(ETH_ADDRESS, web3=w3)
    if not clients:
        raise trading.SafetyError(
            f"No supported price clients on {network} for that fee"
        )
    return clients, network


def _standard_fee(text: str) -> int:
    fee = trading.parse_fee(text)
    if fee not in _tick_spacing:
        raise click.BadParameter("use 0.01%, 0.05%, 0.3% or 1% for price")
    return fee


@main.command()
@click.argument("token_in")
@click.argument("token_out")
@click.argument("tokens", type=trading.parse_amount, required=False, metavar="[AMOUNT]")
@click.option("--raw", is_flag=True, help="Show the output in base units only.")
@click.option(
    "--quantity",
    type=click.IntRange(min=1),
    help="Input in integer base units. Cannot be combined with --amount.",
)
@click.option(
    "--amount",
    type=trading.parse_amount,
    metavar="TOKENS",
    help="Input in tokens, e.g. 0.001. Defaults to one token.",
)
@click.option(
    "--fee",
    type=_standard_fee,
    metavar="FEE",
    help="Pin a direct pool fee (0.3%, 0.003 or 3000 millionths). Otherwise compare standard tiers.",
)
@click.pass_context
def price(
    ctx: click.Context,
    token_in: str,
    token_out: str,
    tokens: Fraction | None,
    raw: bool,
    quantity: int | None,
    amount: Fraction | None,
    fee: int | None,
) -> dict[str, Any] | None:
    """Quote AMOUNT of TOKEN_IN in TOKEN_OUT (default one token).

    Compares direct and selected two-hop routes by output before gas.
    Use --json to inspect the chosen path and fee tiers.
    """
    if sum(value is not None for value in (tokens, quantity, amount)) > 1:
        raise click.UsageError("Choose only one of AMOUNT, --amount or --quantity.")
    version = ctx.obj if ctx.find_root().params["version"] else None
    clients, network = _price_clients(version, fee)
    uni = next(iter(clients.values()))
    block = uni.w3.eth.block_number
    uni.w3.eth.default_block = block
    src = trading.resolve_token(token_in, network, use_token_db=True)
    dst = trading.resolve_token(token_out, network, use_token_db=True)
    if quantity is None:
        decimals = 18 if src == ETH_ADDRESS else uni.get_token(src).decimals
        quantity = trading.to_base_units(tokens or amount or Fraction(1), decimals)
    route = best_price(clients, network, src, dst, quantity, fee)
    amount_out = route.amount_out
    logging.getLogger(__name__).info(
        "Block %s, v%d, path %s, fees %s",
        block,
        route.version,
        " -> ".join(route.path),
        route.fees,
    )

    decimals = 18 if raw or dst == ETH_ADDRESS else uni.get_token(dst).decimals
    if ctx.find_root().params["json_output"]:
        result: dict[str, Any] = {
            "version": route.version,
            "chain_id": uni.w3.eth.chain_id,
            "block_number": block,
            "route": route.path,
            "fees": route.fees,
            "token_in": src,
            "token_out": dst,
            "qty_in": quantity,
            "amount_out": amount_out,
        }
        if route.version == 4:
            result["tick_spacings"] = [_tick_spacing[tier] for tier in route.fees]
        if not raw:
            trading.add_units(result, "amount_out", decimals)
        return result
    click.echo(amount_out if raw else amount_out / 10**decimals)
    return None


@main.command()
@click.argument("token")
@click.pass_context
def token(ctx: click.Context, token: str) -> dict[str, Any] | None:
    """Show metadata for a token symbol or address."""
    uni, network = _read_client(ctx.obj)
    data = uni.get_token(trading.resolve_token(token, network, use_token_db=True))
    if ctx.find_root().params["json_output"]:
        return _token_data(data)
    click.echo(data)
    return None


@main.command()
@click.option("--metadata", is_flag=True, help="Also fetch ERC-20 metadata.")
@click.pass_context
def tokendb(ctx: click.Context, metadata: bool) -> dict[str, Any] | None:
    """List known token addresses on the connected network."""
    uni, network = _read_client(ctx.obj)
    json_output = ctx.find_root().params["json_output"]
    rows = []
    for symbol, addr in get_tokens(network).items():
        data: BaseToken = BaseToken(symbol, addr)
        if metadata and addr != ETH_ADDRESS:
            data = uni.get_token(addr)
            if data.symbol.lower() != symbol.lower():
                raise trading.SafetyError(
                    f"Token database lists {addr} as {symbol} but it reports {data.symbol}"
                )
        if json_output:
            rows.append(_token_data(data))
        else:
            click.echo(data)
    return {"tokens": rows} if json_output else None
