"""Offline InsufficientBalance checks for the V4 clients; no RPC or transactions.

Parity with the V1-V3 client: a swap the account can't fund raises
InsufficientBalance before any transaction is built, instead of failing at gas
estimation (or, with a fixed gas limit, reverting on-chain).
"""

import asyncio
from unittest.mock import AsyncMock, Mock

import pytest
from web3 import Web3

from uniswap import AsyncUniswap4, Uniswap4
from uniswap.exceptions import InsufficientBalance
from uniswap.types import PoolKey

TOKEN_IN = "0x00000000000000000000000000000000000000a1"
TOKEN_OUT = "0x00000000000000000000000000000000000000b2"
HOOKS = "0x0000000000000000000000000000000000000000"
QTY = 10**18
QTYCAP = 2 * 10**18
ROUTE = [PoolKey(TOKEN_IN, TOKEN_OUT, 3000, 60, HOOKS)]
LEGACY = [TOKEN_IN, TOKEN_OUT]
SINGLE = dict(fee=3000, tick_spacing=60, hooks=HOOKS)

# (method, kwargs, amount the check must require)
CASES = [
    (
        "token_to_token_swap_exact_input",
        dict(
            input_token=TOKEN_IN,
            qty=QTY,
            qtycap=QTYCAP,
            output_token=TOKEN_OUT,
            **SINGLE,
        ),
        "qty",
    ),
    (
        "token_to_token_swap_input",
        dict(input_token=TOKEN_IN, qty=QTY, qtycap=QTYCAP, route=ROUTE),
        "qty",
    ),
    (
        "token_to_token_swap_input_v2",
        dict(
            input_token=TOKEN_IN,
            qty=QTY,
            qtycap=QTYCAP,
            output_token=TOKEN_OUT,
            route_legacy=LEGACY,
        ),
        "qty",
    ),
    (
        "token_to_token_swap_input_v3",
        dict(
            input_token=TOKEN_IN,
            qty=QTY,
            qtycap=QTYCAP,
            output_token=TOKEN_OUT,
            route_legacy=LEGACY,
            fees_legacy=[3000],
        ),
        "qty",
    ),
    (
        "token_to_token_swap_exact_output",
        dict(
            input_token=TOKEN_IN,
            qty=QTY,
            qtycap=QTYCAP,
            output_token=TOKEN_OUT,
            **SINGLE,
        ),
        "max",
    ),
    (
        "token_to_token_swap_output",
        dict(output_token=TOKEN_OUT, qty=QTY, qtycap=QTYCAP, route=ROUTE),
        "max",
    ),
    (
        "token_to_token_swap_output_v2",
        dict(
            input_token=TOKEN_IN,
            qty=QTY,
            qtycap=QTYCAP,
            output_token=TOKEN_OUT,
            route_legacy=LEGACY,
        ),
        "max",
    ),
    (
        "token_to_token_swap_output_v3",
        dict(
            input_token=TOKEN_IN,
            qty=QTY,
            qtycap=QTYCAP,
            output_token=TOKEN_OUT,
            route_legacy=LEGACY,
            fees_legacy=[3000],
        ),
        "max",
    ),
]


def _client(cls, balance, is_async):
    client = object.__new__(cls)
    client.address = "0x0000000000000000000000000000000000000001"
    client.max_slippage = 0.1
    client.router = Mock()
    client._deadline = Mock(return_value=0)
    client._get_tx_params = (AsyncMock if is_async else Mock)(return_value={})
    client._build_and_send_tx = AsyncMock() if is_async else Mock()
    client.get_token_balance = (AsyncMock if is_async else Mock)(return_value=balance)
    client.w3 = Mock()
    client.w3.to_checksum_address = Web3.to_checksum_address
    return client


def _need(kind):
    return QTY if kind == "qty" else int(1.1 * QTYCAP)


def _call(client, method, kwargs, is_async):
    result = getattr(client, method)(**kwargs)
    return asyncio.run(result) if is_async else result


@pytest.mark.parametrize("cls,is_async", [(Uniswap4, False), (AsyncUniswap4, True)])
@pytest.mark.parametrize("method,kwargs,kind", CASES, ids=[c[0] for c in CASES])
def test_v4_swap_raises_before_building(cls, is_async, method, kwargs, kind):
    need = _need(kind)
    client = _client(cls, need - 1, is_async)

    with pytest.raises(InsufficientBalance, match=f"Had {need - 1}, needed {need}"):
        _call(client, method, kwargs, is_async)

    client._build_and_send_tx.assert_not_called()
    client.get_token_balance.assert_called_once()
    (token,), kw = client.get_token_balance.call_args
    assert Web3.to_checksum_address(token) == Web3.to_checksum_address(TOKEN_IN)
    assert kw == {"return_raw": True}


@pytest.mark.parametrize("cls,is_async", [(Uniswap4, False), (AsyncUniswap4, True)])
@pytest.mark.parametrize("method,kwargs,kind", CASES, ids=[c[0] for c in CASES])
def test_v4_swap_proceeds_with_exact_balance(cls, is_async, method, kwargs, kind):
    client = _client(cls, _need(kind), is_async)

    _call(client, method, kwargs, is_async)

    client._build_and_send_tx.assert_called_once()
