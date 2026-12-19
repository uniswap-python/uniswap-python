"""Exact-input route discovery and Universal Router swap parameters."""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import NotRequired, TypedDict

from eth_typing.evm import ChecksumAddress
from web3 import Web3
from web3.exceptions import BadFunctionCallOutput, ContractLogicError

from .constants import (
    ETH_ADDRESS,
    ZERO_HOOK,
    _netid_to_name,
    _quoter_contract_addresses_v3,
    _quoter_contract_addresses_v4,
    _router_contract_addresses_v2,
    _tick_spacing,
)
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


class SwapParameters(TypedDict):
    """Keyword arguments for Uniswap4.make_swap_input."""

    input_token: str
    output_token: str
    qty: int
    qtycap: int
    swap_pool_key: NotRequired[PoolKey]
    route: NotRequired[list[PoolKey]]
    route_legacy: NotRequired[list[str]]
    fees_legacy: NotRequired[list[int]]


def _pool_keys(
    path: tuple[ChecksumAddress, ...], fees: tuple[int, ...], spacing: int | None = None
) -> list[PoolKey]:
    pools = []
    for a, b, fee in zip(path[:-1], path[1:], fees, strict=True):
        c0, c1 = sorted([a, b], key=str.lower)
        pools.append(PoolKey(c0, c1, fee, spacing or _tick_spacing[fee], ZERO_HOOK))
    return pools


@dataclass(frozen=True)
class RouteQuote(PriceRoute):
    """A fixed exact-input quote. The path uses pool currencies, including WETH."""

    chain_id: int
    block_number: int
    input_token: ChecksumAddress
    output_token: ChecksumAddress
    amount_in: int
    # Explicit nonstandard spacing is supported only for a pinned, single v4 pool.
    tick_spacing: int | None = None

    def swap_kwargs(self, client: Uniswap4) -> SwapParameters:
        """Prepare make_swap_input arguments without signing, sending or requoting.

        The client applies its max_slippage to the quoted output. Refresh stale
        quotes explicitly and check allowances before submitting a swap.
        """
        if self.chain_id != client.net_id or self.chain_id != client.w3.eth.chain_id:
            raise ValueError("Quote and Universal Router must be on the same chain")
        if self.version == 2 and self.chain_id == 11155111:
            raise ValueError("Use the Sepolia v2 router for this deployment")
        params = SwapParameters(
            input_token=self.input_token,
            output_token=self.output_token,
            qty=self.amount_in,
            qtycap=self.amount_out,
        )
        if self.version == 4:
            pools = _pool_keys(self.path, self.fees, self.tick_spacing)
            if len(pools) == 1:
                params["swap_pool_key"] = pools[0]
            else:
                params["route"] = pools
        elif self.version in (2, 3):
            # Legacy quoters use WETH, but the Universal Router needs the
            # original native endpoints to include its wrap/unwrap commands.
            path: list[str] = list(self.path)
            for index, token in ((0, self.input_token), (-1, self.output_token)):
                if token == ETH_ADDRESS:
                    wrapped = client.position_manager_get_weth9()
                    if path[index].lower() != wrapped.lower():
                        raise ValueError(
                            "Quoted wrapped token differs from the Universal Router"
                        )
                    path[index] = token
            params["route_legacy"] = path
            if self.version == 3:
                params["fees_legacy"] = list(self.fees)
        else:
            raise ValueError("Universal Router requires v2, v3 or v4")
        return params


def quote_clients(
    w3: Web3, version: int | None, fee: int | None
) -> tuple[dict[int, Uniswap | Uniswap4], str]:
    """Construct read-only clients for the configured contracts on one network."""
    chain = w3.eth.chain_id
    if int(w3.net.version) != chain:
        raise ValueError("RPC network ID differs from chain ID")
    network = _netid_to_name.get(chain)
    if not network:
        raise ValueError(f"Unknown chain ID {chain}")
    clients: dict[int, Uniswap | Uniswap4] = {}
    if (
        version in (None, 2)
        and _router_contract_addresses_v2.get(network)
        and fee in (None, 3000)
    ):
        clients[2] = Uniswap(None, None, version=2, web3=w3)
    if (
        version in (None, 3)
        and network in _quoter_contract_addresses_v3
        and (version == 3 or network != "sepolia")
    ):
        clients[3] = Uniswap(None, None, version=3, web3=w3)
    if version in (None, 4) and network in _quoter_contract_addresses_v4:
        clients[4] = Uniswap4(ETH_ADDRESS, web3=w3)
    if not clients:
        raise ValueError(
            f"No supported price clients on {network} for that version and fee"
        )
    return clients, network


def find_route(
    web3: Web3,
    input_token: str,
    output_token: str,
    qty: int,
    *,
    version: int | None = None,
    fee: int | None = None,
) -> RouteQuote:
    """Compare v2-v4 exact-input quotes at one block without sending a transaction.

    Supply addresses and a positive integer in input base units. Set version to
    restrict the search to one protocol, or fee in millionths for a direct pool.
    The highest output among the paths checked wins, before gas costs.
    """
    if type(qty) is not int or qty <= 0:
        raise ValueError("qty must be a positive integer in base units")
    if version not in (None, 2, 3, 4):
        raise ValueError("version must be 2, 3 or 4")
    if fee is not None and (type(fee) is not int or fee not in _tick_spacing):
        raise ValueError("fee must be a standard integer tier in millionths")
    src = Web3.to_checksum_address(input_token)
    dst = Web3.to_checksum_address(output_token)
    if src == dst:
        raise ValueError("Input and output currencies must differ")
    # Keep the caller's default block and wallet state untouched.
    reader = Web3(web3.provider, middleware=web3.middleware_onion.middleware)
    clients, network = quote_clients(reader, version, fee)
    reader.eth.default_block = reader.eth.block_number
    return best_price(clients, network, src, dst, qty, fee)


def _quote(
    client: Uniswap | Uniswap4,
    version: int,
    path: tuple[ChecksumAddress, ...],
    fees: tuple[int, ...],
    qty: int,
    tick_spacing: int | None = None,
) -> PriceRoute | None:
    try:
        if isinstance(client, Uniswap4):
            if len(fees) == 1:
                amount = client.get_price_input(
                    path[0],
                    path[1],
                    qty=qty,
                    fee=fees[0],
                    tick_spacing=tick_spacing or _tick_spacing[fees[0]],
                )
            else:
                pools = _pool_keys(path, fees)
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
    tick_spacing: int | None,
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

    tiers = (
        (3000,)
        if version == 2
        else ((fee,) if fee is not None else tuple(_tick_spacing))
    )
    for tier in tiers:
        direct = _quote(client, version, (src, dst), (tier,), qty, tick_spacing)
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
    tick_spacing: int | None = None,
) -> RouteQuote:
    """Compare gross output, preferring fewer hops for equal amounts."""
    if src == dst:
        raise ValueError("Input and output currencies must differ")
    if tick_spacing is not None and (set(clients) != {4} or fee is None):
        raise ValueError("Tick spacing requires a single v4 fee")
    candidates = (
        route
        for version, client in clients.items()
        for route in _routes(client, version, network, src, dst, qty, fee, tick_spacing)
    )
    best = max(
        candidates, key=lambda route: (route.amount_out, -len(route.path)), default=None
    )
    if best is None:
        raise ValueError(
            "No positive quote for this pair and amount on the routes checked"
        )
    w3 = next(iter(clients.values())).w3
    block = w3.eth.default_block
    if not isinstance(block, int):
        raise TypeError("Pin the block before comparing prices")
    return RouteQuote(
        version=best.version,
        path=best.path,
        fees=best.fees,
        amount_out=best.amount_out,
        chain_id=w3.eth.chain_id,
        block_number=block,
        input_token=src,
        output_token=dst,
        amount_in=qty,
        tick_spacing=tick_spacing,
    )
