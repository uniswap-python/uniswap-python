"""Offline checks for the unipy price command; no RPC or transactions."""

from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from click.testing import CliRunner

from uniswap import cli
from uniswap.constants import ETH_ADDRESS
from uniswap.tokens import tokens_mainnet

DECIMALS = {tokens_mainnet["USDC"]: 6, tokens_mainnet["WBTC"]: 8}


def _get_token(address):
    return NS(decimals=18 if address == ETH_ADDRESS else DECIMALS[address])


@pytest.mark.parametrize(
    "token_in,token_out,raw_price,expected",
    [
        ("eth", "usdc", 3000 * 10**6, 3000.0),
        ("usdc", "eth", 10**18 // 3000, 10**18 // 3000 / 10**18),
        ("wbtc", "usdc", 90000 * 10**6, 90000.0),
    ],
)
def test_price_normalizes_by_output_token_decimals(
    monkeypatch, token_in, token_out, raw_price, expected
):
    uni = Mock()
    uni.netname = "mainnet"
    uni.get_token.side_effect = _get_token
    uni.get_price_input.return_value = raw_price
    monkeypatch.setattr(cli, "Uniswap", lambda *a, **k: uni)

    # pin the version: the default comes from UNISWAP_VERSION, and CI also runs with 4
    result = CliRunner().invoke(
        cli.main, ["--version", "3", "price", token_in, token_out]
    )

    assert result.exit_code == 0, result.exception
    assert float(result.stdout) == pytest.approx(expected)
