import logging
import os

import click
from dotenv import load_dotenv
from web3 import Web3

from .constants import ETH_ADDRESS, _netid_to_name, _tick_spacing
from .fee import FeeTier
from .token import BaseToken
from .tokens import get_tokens
from .uniswap import AddressLike, Uniswap, _str_to_addr
from .uniswap4 import Uniswap4

logger = logging.getLogger(__name__)

# Network name, used in _coerce_to_checksum to look up tokens
_netname: str | None = None


def _coerce_to_checksum(addr: str) -> str:
    assert _netname
    tokens = get_tokens(_netname)
    if not addr.startswith("0x"):
        if addr.upper() in tokens:
            return tokens[addr.upper()]
        else:
            raise ValueError(
                "token was not an address, and a shorthand was not found in the token db"
            )
    if Web3.is_checksum_address(addr):
        return addr
    else:
        return Web3.to_checksum_address(addr)


@click.group()
@click.option("-v", "--verbose", is_flag=True)
@click.option(
    "--version",
    type=click.Choice(["1", "2", "3", "4"]),
    default=os.getenv("UNISWAP_VERSION", "3"),
)
@click.pass_context
def main(ctx: click.Context, verbose: bool, version: str) -> None:
    logging.basicConfig(level=logging.INFO if verbose else logging.WARNING)
    load_dotenv()

    ctx.ensure_object(dict)
    ctx.obj["VERBOSE"] = verbose
    uni: Uniswap | Uniswap4
    if version == "4":
        # Read-only (quotes and token metadata), so any address will do
        uni = Uniswap4("0x0000000000000000000000000000000000000000")
        netname = _netid_to_name[uni.w3.eth.chain_id]
    else:
        uni = Uniswap(None, None, version=int(version))
        netname = uni.netname
    ctx.obj["UNISWAP"] = uni
    ctx.obj["NETNAME"] = netname
    global _netname
    _netname = netname


@main.command()
@click.argument("token_in", type=_coerce_to_checksum)
@click.argument("token_out", type=_coerce_to_checksum)
@click.option(
    "--raw",
    is_flag=True,
    help="Don't normalize the quoted price to the output token's decimals",
)
@click.option(
    "--quantity",
    help="Quantity of input tokens (token_in) to get price of. Falls back to one full unit of the input token by default (10**18 for WETH, for example).",
)
@click.option(
    "--fee",
    type=click.Choice([str(f) for f in _tick_spacing]),
    default="3000",
    show_default=True,
    help="Pool fee tier in hundredths of a bip (3000 = 0.3%). Ignored by v1 and v2. "
    "On v4, picks the pool with the standard tick spacing for that fee and no hooks.",
)
@click.pass_context
def price(
    ctx: click.Context,
    token_in: AddressLike,
    token_out: AddressLike,
    raw: bool,
    quantity: int | None = None,
    fee: str = "3000",
) -> None:
    """Returns the price of ``quantity`` tokens of ``token_in`` quoted in ``token_out``."""
    uni: Uniswap | Uniswap4 = ctx.obj["UNISWAP"]
    if quantity is None:
        if token_in == ETH_ADDRESS:
            decimals = 18
        else:
            decimals = uni.get_token(token_in).decimals
        quantity = 10**decimals
    if isinstance(uni, Uniswap4):
        price = uni.get_price_input(
            str(token_in),
            str(token_out),
            qty=int(quantity),
            fee=int(fee),
            tick_spacing=_tick_spacing[int(fee)],
        )
    else:
        # v1/v2 have a single fee tier, so --fee only applies to v3
        price = uni.get_price_input(
            token_in,
            token_out,
            qty=int(quantity),
            fee=int(fee) if uni.version == 3 else FeeTier.TIER_3000,
        )
    if raw:
        click.echo(price)
    else:
        if token_out == ETH_ADDRESS:
            decimals = 18
        else:
            decimals = uni.get_token(token_out).decimals
        click.echo(price / 10**decimals)


@main.command()
@click.argument("token", type=_coerce_to_checksum)
@click.pass_context
def token(ctx: click.Context, token: AddressLike) -> None:
    """Show metadata for token"""
    uni: Uniswap | Uniswap4 = ctx.obj["UNISWAP"]
    t1 = uni.get_token(token)
    click.echo(t1)


@main.command()
@click.option("--metadata", is_flag=True, help="Also get metadata for tokens")
@click.pass_context
def tokendb(ctx: click.Context, metadata: bool) -> None:
    """List known token addresses"""
    uni: Uniswap | Uniswap4 = ctx.obj["UNISWAP"]
    for symbol, addr in get_tokens(ctx.obj["NETNAME"]).items():
        if metadata and addr != "0x0000000000000000000000000000000000000000":
            data = uni.get_token(_str_to_addr(addr))
            assert data.symbol.lower() == symbol.lower()
            click.echo(data)
        else:
            click.echo(BaseToken(symbol, addr))
