"""Offline bounds checks for tickBitmap words at the edge of the usable tick range."""

import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from uniswap import AsyncUniswap, Uniswap
from uniswap.constants import _tick_bitmap_range, _tick_spacing
from uniswap.util import get_max_tick, get_min_tick


def _find_tick(client_class, words, fee, left):
    """Run find_tick_from_bitmap on a pool whose tickBitmap holds ``words``."""
    is_async = client_class is AsyncUniswap
    mock_class = AsyncMock if is_async else Mock
    pool = Mock()
    pool.functions.tickBitmap.side_effect = lambda word_pos: Mock(
        call=mock_class(return_value=words.get(word_pos, 0))
    )
    result = object.__new__(client_class).find_tick_from_bitmap(
        _tick_bitmap_range[fee], pool, _tick_spacing[fee], fee, left
    )
    return asyncio.run(result) if is_async else result


def _bitmap(ticks, fee):
    words: dict[int, int] = {}
    for tick in ticks:
        compressed = tick // _tick_spacing[fee]
        word_pos = compressed >> 8
        words[word_pos] = words.get(word_pos, 0) | 1 << (compressed % 256)
    return words


@pytest.mark.parametrize("client_class", [Uniswap, AsyncUniswap])
@pytest.mark.parametrize("fee", _tick_spacing)
def test_full_range_positions_stay_in_bounds(client_class, fee):
    # A full-range and a nearly full-range position, as in the WETH/USDC 0.3% pool
    # (#321). The lowest word starts below the lowest usable tick.
    spacing = _tick_spacing[fee]
    low, high = get_min_tick(fee), get_max_tick(fee)
    words = _bitmap([low, low + spacing, high - spacing, high], fee)

    assert _find_tick(client_class, words, fee, left=False) == low
    # The upper bound is exclusive in get_tvl_in_pool.
    assert _find_tick(client_class, words, fee, left=True) > high


@pytest.mark.parametrize("client_class", [Uniswap, AsyncUniswap])
@pytest.mark.parametrize("fee", _tick_spacing)
def test_max_tick_in_lowest_word(client_class, fee):
    spacing = _tick_spacing[fee]
    highest = get_min_tick(fee) + spacing
    ((word_pos, word),) = _bitmap([highest - spacing, highest], fee).items()

    result = object.__new__(client_class).get_max_tick_from_wordpos(
        word_pos, bin(word), spacing, fee
    )

    # Same margin above the highest initialized tick as in any other word.
    assert result == highest + 3 * spacing


@pytest.mark.parametrize("client_class", [Uniswap, AsyncUniswap])
@pytest.mark.parametrize("fee", _tick_spacing)
def test_interior_words_start_on_their_first_tick(client_class, fee):
    client = object.__new__(client_class)
    spacing = _tick_spacing[fee]
    lowest, highest = _tick_bitmap_range[fee]
    for word_pos in (lowest + 1, -1, 0, 1, highest):
        start = word_pos * 256 * spacing
        assert client.get_min_tick_from_wordpos(word_pos, spacing, fee) == start
        assert (
            client.get_max_tick_from_wordpos(word_pos, "0b110", spacing, fee)
            == start + 5 * spacing
        )
