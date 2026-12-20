"""Read-only, block-pinned quote requests for the route search."""

from collections.abc import Sequence
from dataclasses import astuple, dataclass
from itertools import batched
from typing import Any

from eth_typing.evm import ChecksumAddress
from web3 import HTTPProvider, Web3
from web3.contract.contract import ContractFunction
from web3.exceptions import BadFunctionCallOutput, ContractLogicError
from web3.types import RPCEndpoint, RPCResponse

from .constants import ZERO_HOOK, _tick_spacing
from .types import PoolKey
from .uniswap import Uniswap
from .uniswap4 import Uniswap4
from .util import encode_v3_path


def pool_keys(
    path: tuple[ChecksumAddress, ...],
    fees: tuple[int, ...],
    spacing: int | None = None,
) -> list[PoolKey]:
    pools = []
    for a, b, fee in zip(path[:-1], path[1:], fees, strict=True):
        c0, c1 = sorted([a, b], key=str.lower)
        pools.append(PoolKey(c0, c1, fee, spacing or _tick_spacing[fee], ZERO_HOOK))
    return pools


@dataclass(frozen=True)
class Request:
    version: int
    path: tuple[ChecksumAddress, ...]
    fees: tuple[int, ...]
    qty: int
    spacing: int | None = None

    def function(self, client: Uniswap | Uniswap4) -> ContractFunction:
        """Use the same contracts as get_price_input, retaining quoter gas data."""
        src, dst = self.path[0], self.path[-1]
        if isinstance(client, Uniswap4):
            pools = pool_keys(self.path, self.fees, self.spacing)
            if len(pools) == 1:
                return client.quoter.functions.quoteExactInputSingle(
                    (astuple(pools[0]), src == pools[0].currency0, self.qty, b"")
                )
            keys = client.encode_path_keys_input(pools, src)
            return client.quoter.functions.quoteExactInput(
                (src, [astuple(k) for k in keys], self.qty)
            )
        if self.version == 2:
            return client.router.functions.getAmountsOut(self.qty, list(self.path))
        if len(self.fees) == 1:
            return client.quoter.functions.quoteExactInputSingle(
                (src, dst, self.qty, self.fees[0], 0)
            )
        return client.quoter.functions.quoteExactInput(
            encode_v3_path(list(self.path), list(self.fees)), self.qty
        )


@dataclass(frozen=True)
class Result:
    amount: int
    quoter_gas: int


def _decode(fn: ContractFunction, reply: RPCResponse) -> Sequence[Any] | None:
    if "error" in reply:
        error = reply["error"]
        if (
            error.get("code") == 3
            or "execution reverted" in error.get("message", "").lower()
        ):
            return None
        raise RuntimeError(f"Quote RPC failed (code {error.get('code')})")
    data = reply.get("result")
    if data == "0x":
        return None
    if not isinstance(data, str) or not data.startswith("0x"):
        raise ValueError("Malformed eth_call response")
    types = [arg["type"] for arg in fn.abi["outputs"]]
    return fn.w3.codec.decode(types, bytes.fromhex(data[2:]))


def _batch(
    provider: HTTPProvider, functions: Sequence[ContractFunction], block: int
) -> list[Sequence[Any] | None]:
    # Separate calls keep each quoter's gas estimate independent of storage
    # warmed by earlier candidates. Bound batch sizes for hosted RPCs.
    results: list[Sequence[Any] | None] = []
    for group in batched(functions, 10):
        replies = provider.make_batch_request(
            [
                (
                    RPCEndpoint("eth_call"),
                    [
                        {"to": fn.address, "data": fn._encode_transaction_data()},
                        hex(block),
                    ],
                )
                for fn in group
            ]
        )
        if not isinstance(replies, list):
            # Some endpoints reject a JSON array with Invalid Request or
            # Method Not Found. Never turn throttling into a burst of calls.
            if replies.get("error", {}).get("code") in (-32600, -32601):
                return [_single(fn, block) for fn in functions]
            raise TypeError("RPC rejected the quote batch. Retry with --no-batch.")
        # HTTPProvider assigns increasing IDs and sorts replies by ID. Reject
        # incomplete or duplicate replies before mapping results to paths.
        ids = [r.get("id") for r in replies]
        if len(replies) != len(group) or len(set(ids)) != len(group) or None in ids:
            raise RuntimeError("Incomplete or duplicate RPC batch response")
        results.extend(
            _decode(fn, reply) for fn, reply in zip(group, replies, strict=True)
        )
    return results


def _single(fn: ContractFunction, block: int) -> Sequence[Any] | None:
    try:
        # Web3 unwraps a single ABI output, e.g. v2's uint256[].
        result = fn.call(block_identifier=block)
        return (result,) if len(fn.abi["outputs"]) == 1 else result
    except (ContractLogicError, BadFunctionCallOutput):
        return None


def read_quotes(
    w3: Web3,
    clients: dict[int, Uniswap | Uniswap4],
    requests: list[Request],
    block: int,
    batch: bool,
) -> dict[Request, Result]:
    functions = [request.function(clients[request.version]) for request in requests]
    if batch and isinstance(w3.provider, HTTPProvider) and len(functions) > 1:
        replies = _batch(w3.provider, functions, block)
    else:
        replies = [_single(fn, block) for fn in functions]
    results = {}
    for request, values in zip(requests, replies, strict=True):
        if values is None:
            continue
        if request.version == 2:
            amount, gas = values[0][-1], 0
        else:
            amount, gas = values[0], values[-1]
        if amount > 0:
            results[request] = Result(amount, gas)
    return results
