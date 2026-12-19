"""Bounded, read-only exact-input route search for unipy price."""

from collections.abc import Iterator
from dataclasses import dataclass

from eth_typing.evm import ChecksumAddress
from web3 import Web3
from web3.exceptions import BadFunctionCallOutput, ContractLogicError

from .constants import ETH_ADDRESS, ZERO_HOOK, _tick_spacing
from .tokens import get_tokens
from .types import PoolKey
from .uniswap import Uniswap
from .uniswap4 import Uniswap4


@dataclass(frozen=True)
class PriceRoute:
    version: int
    path: tuple[ChecksumAddress, ...]
    fees: tuple[int, ...]
    amount_out: int


def _quote(
    client: Uniswap | Uniswap4,
    version: int,
    path: tuple[ChecksumAddress, ...],
    fees: tuple[int, ...],
    qty: int,
) -> PriceRoute | None:
    try:
        if isinstance(client, Uniswap4):
            if len(fees) == 1:
                amount = client.get_price_input(
                    path[0],
                    path[1],
                    qty=qty,
                    fee=fees[0],
                    tick_spacing=_tick_spacing[fees[0]],
                )
            else:
                pools = []
                for a, b, fee in zip(path[:-1], path[1:], fees, strict=True):
                    c0, c1 = sorted([a, b], key=str.lower)
                    pools.append(PoolKey(c0, c1, fee, _tick_spacing[fee], ZERO_HOOK))
                amount = client.get_price_input(path[0], path[-1], qty=qty, route=pools)
        elif version == 2 or len(fees) > 1:
            # A v2 token pair otherwise defaults to a path through WETH.
            amount = client.get_price_input(
                path[0],
                path[-1],
                qty=qty,
                fee=fees[0],
                route=list(path),
                fees=list(fees) if version == 3 else None,
            )
        else:
            amount = client.get_price_input(path[0], path[-1], qty=qty, fee=fees[0])
    except (ContractLogicError, BadFunctionCallOutput):
        # A missing pool or insufficient liquidity normally reverts. Let RPC
        # and programming errors propagate rather than present a partial search.
        return None
    return PriceRoute(version, path, fees, amount) if amount > 0 else None


def _routes(
    client: Uniswap | Uniswap4,
    version: int,
    network: str,
    src: ChecksumAddress,
    dst: ChecksumAddress,
    qty: int,
    fee: int | None,
) -> Iterator[PriceRoute]:
    if version == 1:
        result = _quote(client, version, (src, dst), (3000,), qty)
        if result:
            yield result
        return

    if isinstance(client, Uniswap4):
        bridge = Web3.to_checksum_address(ETH_ADDRESS)
    else:
        try:
            bridge = client.get_weth_address()
        except (ContractLogicError, BadFunctionCallOutput):
            return
        src = bridge if src == ETH_ADDRESS else src
        dst = bridge if dst == ETH_ADDRESS else dst
    if src == dst:
        return

    tiers = (3000,) if version == 2 else ((fee,) if fee else tuple(_tick_spacing))
    for tier in tiers:
        direct = _quote(client, version, (src, dst), (tier,), qty)
        if direct:
            yield direct

    # An explicit fee limits the search to direct pools.
    if fee is not None:
        return
    if bridge in (src, dst):
        if network not in {"mainnet", "arbitrum", "base", "optimism", "unichain"}:
            return
        bridge = get_tokens(network)["USDC"]
        if bridge in (src, dst):
            return

    # For exact input to distinct pools, a better first leg supplies more
    # input to every second leg. Requote the whole path for each final tier.
    first_fee = tiers[0]
    if len(tiers) > 1:
        first_legs = (
            _quote(client, version, (src, bridge), (tier,), qty) for tier in tiers
        )
        first = max(
            (leg for leg in first_legs if leg is not None),
            key=lambda leg: leg.amount_out,
            default=None,
        )
        if first is None:
            return
        first_fee = first.fees[0]
    for tier in tiers:
        via = _quote(client, version, (src, bridge, dst), (first_fee, tier), qty)
        if via:
            yield via


def best_price(
    clients: dict[int, Uniswap | Uniswap4],
    network: str,
    src: ChecksumAddress,
    dst: ChecksumAddress,
    qty: int,
    fee: int | None,
) -> PriceRoute:
    """Compare gross output, preferring fewer hops for equal amounts."""
    candidates = (
        route
        for version, client in clients.items()
        for route in _routes(client, version, network, src, dst, qty, fee)
    )
    best = max(
        candidates, key=lambda route: (route.amount_out, -len(route.path)), default=None
    )
    if best is None:
        raise ValueError(
            "No positive quote for this pair and amount on the routes checked"
        )
    return best
