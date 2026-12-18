"""Offline regressions for the V3 ``mint_position``; no RPC or transactions."""

import asyncio
from unittest.mock import AsyncMock, Mock, patch

import pytest

from uniswap import AsyncUniswap, Uniswap
from uniswap.util import _str_to_addr, default_tick_range

ADDRESS = "0x0000000000000000000000000000000000000001"


def _mint(cls, fee):
    """Run mint_position with sends mocked out; return the client and its mint call."""
    is_async = cls is AsyncUniswap
    mock = AsyncMock if is_async else Mock
    client = object.__new__(cls)
    client.version = 3
    client.address = _str_to_addr(ADDRESS)
    client.positionManager_addr = ADDRESS
    client.nonFungiblePositionManager = Mock()
    client.w3 = Mock()
    client.w3.eth.wait_for_transaction_receipt = mock()
    client.get_pool_immutables = mock(
        return_value={"token0": ADDRESS, "token1": ADDRESS, "fee": fee}
    )
    client._build_and_send_tx = mock(return_value=b"tx")

    with patch(f"{cls.__module__}._load_contract_erc20"):
        result = client.mint_position(Mock(), 10, 20)
        if is_async:
            result = asyncio.run(result)
    assert result == b"tx"
    return client


@pytest.mark.parametrize("cls", [Uniswap, AsyncUniswap])
def test_mint_uses_the_shared_send_path(cls):
    # The shared path estimates gas; a fixed limit cannot cover the storage a mint
    # creates on every pool and fork.
    client = _mint(cls, fee=100)

    multicall = client.nonFungiblePositionManager.functions.multicall.return_value
    multicall.transact.assert_not_called()
    client._build_and_send_tx.assert_called_with(multicall)


@pytest.mark.parametrize("cls", [Uniswap, AsyncUniswap])
@pytest.mark.parametrize(
    "fee, spacing", [(100, 1), (500, 10), (3000, 60), (10000, 200)]
)
def test_mint_ticks_match_the_pool_spacing(cls, fee, spacing):
    client = _mint(cls, fee)

    encode = client.nonFungiblePositionManager.encode_abi
    params = encode.call_args.kwargs["args"][0]
    assert (params["tickLower"], params["tickUpper"]) == default_tick_range(fee)
    assert params["tickLower"] % spacing == 0
    assert params["tickUpper"] % spacing == 0
