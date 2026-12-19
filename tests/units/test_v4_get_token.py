"""Offline regressions for Uniswap4 / AsyncUniswap4 get_token decoding."""

import asyncio
import logging
from unittest.mock import AsyncMock, Mock, patch

import pytest
from web3 import Web3

from uniswap import AsyncUniswap4, Uniswap4
from uniswap.token import ERC20Token

DAI_ADDRESS = Web3.to_checksum_address("0x6B175474E89094C44Da98b954EedeAC495271d0F")


def _make_contract(
    name_val: object, symbol_val: object, decimals_val: int, is_async: bool
) -> Mock:
    contract = Mock()
    if is_async:
        contract.functions.name.return_value.call = AsyncMock(return_value=name_val)
        contract.functions.symbol.return_value.call = AsyncMock(return_value=symbol_val)
        contract.functions.decimals.return_value.call = AsyncMock(
            return_value=decimals_val
        )
    else:
        contract.functions.name.return_value.call.return_value = name_val
        contract.functions.symbol.return_value.call.return_value = symbol_val
        contract.functions.decimals.return_value.call.return_value = decimals_val
    return contract


def _call_get_token(is_async: bool, contract: Mock) -> ERC20Token:
    if is_async:
        async_client = object.__new__(AsyncUniswap4)
        async_client.w3 = Mock()
        with patch("uniswap.asyncuniswap4._load_contract", return_value=contract):
            return asyncio.run(async_client.get_token(DAI_ADDRESS))
    sync_client = object.__new__(Uniswap4)
    sync_client.w3 = Mock()
    with patch("uniswap.uniswap4._load_contract", return_value=contract):
        return sync_client.get_token(DAI_ADDRESS)


@pytest.mark.parametrize("is_async", [False, True])
def test_get_token_str_fields_do_not_log_warning(
    is_async: bool, caplog: pytest.LogCaptureFixture
) -> None:
    contract = _make_contract("Dai Stablecoin", "DAI", 18, is_async)
    with caplog.at_level(logging.WARNING, logger="uniswap"):
        token = _call_get_token(is_async, contract)

    assert token == ERC20Token("DAI", DAI_ADDRESS, "Dai Stablecoin", 18)
    assert caplog.records == []


@pytest.mark.parametrize("is_async", [False, True])
def test_get_token_bytes32_fields_strip_trailing_nuls(
    is_async: bool, caplog: pytest.LogCaptureFixture
) -> None:
    raw_name = b"Maker" + b"\x00" * 27
    raw_symbol = b"MKR" + b"\x00" * 29
    contract = _make_contract(raw_name, raw_symbol, 18, is_async)
    with caplog.at_level(logging.WARNING, logger="uniswap"):
        token = _call_get_token(is_async, contract)

    assert token == ERC20Token("MKR", DAI_ADDRESS, "Maker", 18)
    assert caplog.records == []


@pytest.mark.parametrize("is_async", [False, True])
def test_get_token_invalid_utf8_bytes_logs_warning_and_falls_back(
    is_async: bool, caplog: pytest.LogCaptureFixture
) -> None:
    bad_bytes = b"\xff\xfe"
    contract = _make_contract(bad_bytes, bad_bytes, 18, is_async)
    with caplog.at_level(logging.WARNING, logger="uniswap"):
        token = _call_get_token(is_async, contract)

    assert token == ERC20Token(str(bad_bytes), DAI_ADDRESS, str(bad_bytes), 18)
    assert len(caplog.records) == 2
    assert any("decoding name" in r.message for r in caplog.records)
    assert any("decoding symbol" in r.message for r in caplog.records)
