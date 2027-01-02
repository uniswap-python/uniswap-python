"""Check exact Q96 rounding without computing a second square root."""

import pytest

from uniswap.util import encode_sqrt_ratioX96


@pytest.mark.parametrize(
    "amount_0, amount_1",
    [(1, 1), (1, 2), (1, 3), (2, 1), (10**18, 10**18 - 1), (10**18, 10**18 + 1)],
)
def test_encode_sqrt_ratio_floors(amount_0, amount_1):
    q = encode_sqrt_ratioX96(amount_0, amount_1)
    assert isinstance(q, int)
    assert q**2 * amount_0 <= (amount_1 << 192) < (q + 1) ** 2 * amount_0
