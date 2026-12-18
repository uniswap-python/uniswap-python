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

    with patch(f"{cls.__module__}._load_contract_erc20") as erc20:
        result = client.mint_position(Mock(), 10, 20)
        if is_async:
            result = asyncio.run(result)
    assert result == b"tx"
    client.erc20 = erc20
    return client


@pytest.mark.parametrize("cls", [Uniswap, AsyncUniswap])
def test_mint_uses_the_shared_send_path(cls):
    # The shared path estimates gas; a fixed limit cannot cover the storage a mint
    # creates on every pool and fork.
    client = _mint(cls, fee=100)

    multicall = client.nonFungiblePositionManager.functions.multicall.return_value
    multicall.transact.assert_not_called()
    client._build_and_send_tx.assert_called_with(multicall, force_estimate=True)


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


@pytest.mark.parametrize("cls", [Uniswap, AsyncUniswap])
def test_mint_approves_exactly_the_requested_amounts(cls):
    # A 1000x token1 allowance stays non-zero after a mint, and USDT's approve
    # reverts on a second non-zero approval, so the next mint would fail.
    client = _mint(cls, fee=500)

    approve = client.erc20.return_value.functions.approve
    assert [c.args for c in approve.call_args_list] == [(ADDRESS, 10), (ADDRESS, 20)]


@pytest.mark.parametrize("cls", [Uniswap, AsyncUniswap])
def test_mint_estimates_gas_when_use_estimate_gas_is_off(cls):
    # The client default of use_estimate_gas=False means a fixed 900k limit, below
    # the ~1.3M a mint needs after the Glamsterdam repricing. Run the real send path
    # with the exact call mint_position makes.
    is_async = cls is AsyncUniswap
    mock = AsyncMock if is_async else Mock
    client = object.__new__(cls)
    client.use_estimate_gas = False
    client.private_key = "0x" + "11" * 32
    client.last_nonce = 0
    client.w3 = Mock()
    client.w3.eth.estimate_gas = mock(return_value=1_000_000)
    function = Mock()
    function.build_transaction = mock(side_effect=dict)
    tx_params = {"nonce": 0}
    client._get_tx_params = mock(return_value=tx_params)
    if is_async:
        client.w3.eth.account.sign_transaction = Mock()
        client.w3.eth.send_raw_transaction = AsyncMock(return_value=b"tx")
        run = asyncio.run
    else:
        run = lambda r: r  # noqa: E731

    run(client._build_and_send_tx(function, force_estimate=True))

    assert client.w3.eth.account.sign_transaction.call_args.args[0]["gas"] == 1_200_000
