"""Keep documented limitations tied to offline sync/async reproductions."""

import asyncio
import inspect
from unittest.mock import AsyncMock, Mock

import pytest
from web3 import Web3
from web3.types import Nonce

from uniswap import AsyncUniswap, Uniswap
from units.test_v4_gas import ADDRESS, _async_client, _sync_client


@pytest.mark.parametrize("is_async", [False, True])
@pytest.mark.parametrize("gas_price", [2.1, 0.9])
def test_drop_txn_documents_whole_gwei_truncation(is_async, gas_price):
    client = (_async_client if is_async else _sync_client)(gas_limit=21_000)
    if is_async:
        asyncio.run(
            client.drop_txn(ADDRESS, gas_price, priority_fee=0, custom_nonce=Nonce(7))
        )
    else:
        client.drop_txn(ADDRESS, gas_price, priority_fee=0, custom_nonce=Nonce(7))

    signed = [c.args[0] for c in client.w3.eth.account.sign_transaction.call_args_list]
    assert signed[0]["gasPrice"] == Web3.to_wei(gas_price, "gwei")
    assert signed[1]["maxFeePerGas"] == Web3.to_wei(int(gas_price), "gwei")
    assert "truncated to whole gwei" in (inspect.getdoc(client.drop_txn) or "")


@pytest.mark.parametrize("client_class", [Uniswap, AsyncUniswap])
@pytest.mark.parametrize("left", [False, True])
def test_bitmap_documents_skipped_single_bit_words(client_class, left):
    client = object.__new__(client_class)
    pool = Mock()
    if client_class is AsyncUniswap:
        pool.functions.tickBitmap.return_value.call = AsyncMock(return_value=8)
        result = asyncio.run(client.find_tick_from_bitmap((0, 1), pool, 1, 100, left))
    else:
        pool.functions.tickBitmap.return_value.call.return_value = 8
        result = client.find_tick_from_bitmap((0, 1), pool, 1, 100, left)

    assert result is False
    assert "single initialized tick" in (
        inspect.getdoc(client.find_tick_from_bitmap) or ""
    )


@pytest.mark.parametrize("client_class", [Uniswap, AsyncUniswap])
@pytest.mark.parametrize("left,expected", [(False, 0), (True, 300)])
def test_bitmap_documents_approximate_bounds(client_class, left, expected):
    client = object.__new__(client_class)
    pool = Mock()
    word_range = (-1, 0) if left else (0, 1)
    if client_class is AsyncUniswap:
        pool.functions.tickBitmap.return_value.call = AsyncMock(return_value=0b110)
        result = asyncio.run(
            client.find_tick_from_bitmap(word_range, pool, 60, 3000, left)
        )
    else:
        pool.functions.tickBitmap.return_value.call.return_value = 0b110
        result = client.find_tick_from_bitmap(word_range, pool, 60, 3000, left)

    assert result is not False
    assert result == expected
    assert result not in (60, 120)
    assert "not the end of the word's full range" in (
        inspect.getdoc(client.get_max_tick_from_wordpos) or ""
    )
    assert "approximate scan bound" in (
        inspect.getdoc(client.find_tick_from_bitmap) or ""
    )
