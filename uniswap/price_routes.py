"""Exact-input route discovery and Universal Router swap parameters."""

from contextlib import suppress
from dataclasses import dataclass
from itertools import product
from typing import NotRequired, TypedDict

from eth_typing.evm import BlockNumber, ChecksumAddress
from web3 import HTTPProvider, Web3
from web3.exceptions import BadFunctionCallOutput, ContractLogicError

from .constants import (
    ETH_ADDRESS,
    _netid_to_name,
    _quoter_contract_addresses_v3,
    _quoter_contract_addresses_v4,
    _router_contract_addresses_v2,
    _tick_spacing,
)
from .route_quotes import Request, Result, pool_keys, read_quotes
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

    gas_estimate: int | None = None
    gas_price_wei: int | None = None
    gas_cost_out: int | None = None

    @property
    def amount_out_after_gas(self) -> int | None:
        """Estimated net output in output base units. May be negative."""
        if self.gas_cost_out is None:
            return None
        return self.amount_out - self.gas_cost_out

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
            pools = pool_keys(self.path, self.fees, self.tick_spacing)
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
    gas_aware: bool = False,
    gas_price_wei: int | None = None,
    batch: bool = True,
    block_number: int | None = None,
) -> RouteQuote:
    """Compare v2-v4 exact-input quotes at one block without sending a transaction.

    Supply addresses and a positive integer in input base units. Set version to
    restrict the search to one protocol, or fee in millionths for a direct pool.
    By default maximize gross output. With gas_aware=True subtract estimated
    execution gas, using the specified wei per gas or the quote block's base
    fee plus median tip. The gross amount remains the swap slippage basis.
    Disable HTTP JSON-RPC batching with batch=False. Set block_number to
    reproduce a quote on a provider with historical state.
    """
    if block_number is not None and (type(block_number) is not int or block_number < 0):
        raise ValueError("block_number must be a non-negative integer")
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
    reader.eth.default_block = (
        reader.eth.block_number if block_number is None else block_number
    )
    return best_price(
        clients,
        network,
        src,
        dst,
        qty,
        fee,
        gas_aware=gas_aware,
        gas_price_wei=gas_price_wei,
        batch=batch,
    )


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
                pools = pool_keys(path, fees)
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


# A fixed probe lets all candidates share one conversion rate, independent
# of trade size. 10**16 wei is 0.01 ETH.
_PROBE = 10**16


def _gas_price(w3: Web3, block: int) -> int:
    history = w3.eth.fee_history(1, BlockNumber(block), [50])
    if (
        history["oldestBlock"] != block
        or not history.get("reward")
        or not history["reward"][0]
        or not history.get("baseFeePerGas")
    ):
        raise ValueError("No fee history for the quote block. Supply a gas price.")
    return int(history["baseFeePerGas"][0]) + int(history["reward"][0][0])


def _gas_units(request: Request, result: Result) -> int:
    """Approximate full-swap gas, calibrated against Ethereum fork estimates.

    V2 getAmountsOut returns no gas. V3 and v4 report pool work, excluding
    transaction, router and settlement overhead. See docs/cli.rst for limits.
    """
    if request.version == 2:
        return 155_000 + 60_000 * (len(request.fees) - 1)
    return result.quoter_gas + (75_000 if request.version == 3 else 90_000)


def _paths(
    clients: dict[int, Uniswap | Uniswap4],
    network: str,
    src: ChecksumAddress,
    dst: ChecksumAddress,
    qty: int,
    fee: int | None,
    spacing: int | None,
    gas_aware: bool,
) -> tuple[list[Request], list[Request], list[Request], bool]:
    direct: list[Request] = []
    via: list[Request] = []
    probes: list[Request] = []
    native = Web3.to_checksum_address(ETH_ADDRESS)
    wrapped_native = None
    for version, client in clients.items():
        if version == 1:
            direct.append(Request(1, (src, dst), (3000,), qty))
            continue
        if isinstance(client, Uniswap4):
            bridge = native
        else:
            try:
                bridge = client.get_weth_address()
                wrapped_native = bridge
            except (ContractLogicError, BadFunctionCallOutput):
                continue
        start = bridge if src == native else src
        end = bridge if dst == native else dst
        if start == end:
            continue
        standard = (3000,) if version == 2 else tuple(_tick_spacing)
        tiers = (fee,) if fee is not None else standard
        direct.extend(
            Request(version, (start, end), (tier,), qty, spacing) for tier in tiers
        )
        if gas_aware and end != bridge:
            probes.extend(
                Request(version, (bridge, end), (tier,), _PROBE) for tier in standard
            )
        if fee is not None:
            continue
        if bridge in (start, end):
            if network not in {"mainnet", "arbitrum", "base", "optimism", "unichain"}:
                continue
            bridge = get_tokens(network)["USDC"]
            if bridge in (start, end):
                continue
        via.extend(
            Request(version, (start, bridge, end), pair, qty)
            for pair in product(tiers, repeat=2)
        )
    # V2/v3 routers know the wrapped native token even on networks without
    # a symbol list. For v4 alone the list is an optional shortcut.
    if gas_aware and wrapped_native is None and 4 in clients:
        with suppress(ValueError):
            wrapped_native = get_tokens(network).get("WETH")
    native_output = dst in (native, wrapped_native)
    return direct, via, [] if native_output else probes, native_output


def best_price(
    clients: dict[int, Uniswap | Uniswap4],
    network: str,
    src: ChecksumAddress,
    dst: ChecksumAddress,
    qty: int,
    fee: int | None,
    tick_spacing: int | None = None,
    *,
    gas_aware: bool = False,
    gas_price_wei: int | None = None,
    batch: bool = True,
) -> RouteQuote:
    """Rank pinned exact-input quotes. Prefer fewer hops for equal outputs."""
    if src == dst:
        raise ValueError("Input and output currencies must differ")
    if tick_spacing is not None and (set(clients) != {4} or fee is None):
        raise ValueError("Tick spacing requires a single v4 fee")
    if gas_price_wei is not None:
        if type(gas_price_wei) is not int or gas_price_wei < 0:
            raise ValueError("Expected a non-negative integer wei per gas")
        gas_aware = True
    if gas_aware and 1 in clients:
        raise ValueError("Gas-aware routing requires v2, v3 or v4")
    w3 = next(iter(clients.values())).w3
    pinned = w3.eth.default_block
    if not isinstance(pinned, int):
        raise TypeError("Pin the block before comparing prices")
    block = int(pinned)
    use_batch = (
        batch
        and 1 not in clients
        and isinstance(getattr(w3, "provider", None), HTTPProvider)
    )
    results: dict[Request, Result] = {}

    def fetch(requests: list[Request]) -> None:
        unique = list(dict.fromkeys(r for r in requests if r not in results))
        if use_batch or gas_aware:
            results.update(read_quotes(w3, clients, unique, block, use_batch))
            return
        for r in unique:
            quote = _quote(
                clients[r.version], r.version, r.path, r.fees, r.qty, r.spacing
            )
            if quote is not None:
                results[r] = Result(quote.amount_out, 0)

    direct, via, probes, native_output = _paths(
        clients, network, src, dst, qty, fee, tick_spacing, gas_aware
    )
    if gas_aware:
        # A lower-output first hop can be cheaper. Quote every fee pair.
        fetch(direct + via + probes)
    else:
        # For gross output a better first leg supplies more to every second leg.
        first = [
            Request(r.version, r.path[:2], r.fees[:1], qty)
            for r in via
            if r.version != 2
        ]
        fetch(direct + first + [r for r in via if r.version == 2])
        winners: dict[int, Request] = {}
        for r in first:
            if r in results and (
                r.version not in winners
                or results[r].amount > results[winners[r.version]].amount
            ):
                winners[r.version] = r
        via = [
            r
            for r in via
            if r.version == 2
            or (r.version in winners and winners[r.version].fees[0] == r.fees[0])
        ]
        fetch([r for r in via if r.version != 2])

    candidates = [r for r in direct + via if r in results]
    if not candidates:
        raise ValueError(
            "No positive quote for this pair and amount on the routes checked"
        )
    costs: dict[Request, int] = {}
    if gas_aware:
        if gas_price_wei is None:
            gas_price_wei = _gas_price(w3, block)
        if gas_price_wei == 0 or native_output:
            rate = _PROBE
        else:
            rate = max((results[r].amount for r in probes if r in results), default=0)
            if not rate:
                raise ValueError(
                    "Cannot convert gas to output units. No direct native currency quote."
                )
        for r in candidates:
            cost = _gas_units(r, results[r]) * gas_price_wei * rate
            costs[r] = (cost + _PROBE - 1) // _PROBE

    best = max(
        candidates, key=lambda r: (results[r].amount - costs.get(r, 0), -len(r.path))
    )
    return RouteQuote(
        version=best.version,
        path=best.path,
        fees=best.fees,
        amount_out=results[best].amount,
        chain_id=w3.eth.chain_id,
        block_number=block,
        input_token=src,
        output_token=dst,
        amount_in=qty,
        tick_spacing=tick_spacing,
        gas_estimate=_gas_units(best, results[best]) if gas_aware else None,
        gas_price_wei=gas_price_wei,
        gas_cost_out=costs.get(best),
    )
