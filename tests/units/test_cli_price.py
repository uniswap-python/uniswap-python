"""Offline checks for the unipy price command; no RPC or transactions."""

from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from click.testing import CliRunner

from uniswap import cli
from uniswap.constants import ETH_ADDRESS
from uniswap.tokens import tokens_mainnet
from uniswap.uniswap4 import Uniswap4

DECIMALS = {tokens_mainnet["USDC"]: 6, tokens_mainnet["WBTC"]: 8}


@pytest.fixture(autouse=True)
def offline_provider(monkeypatch):
    monkeypatch.setenv("PROVIDER", "offline")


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
    uni.w3.eth.block_number = 123
    uni.get_weth_address.return_value = tokens_mainnet["WETH"]
    uni.get_token.side_effect = _get_token
    uni.get_price_input.return_value = raw_price
    monkeypatch.setattr(cli, "Uniswap", lambda *a, **k: uni)

    # pin the version: the default comes from UNISWAP_VERSION, and CI also runs with 4
    result = CliRunner().invoke(
        cli.main, ["--version", "3", "price", token_in, token_out]
    )

    assert result.exit_code == 0, result.exception
    assert float(result.stdout) == pytest.approx(expected)


@pytest.mark.parametrize(
    "fee,tick_spacing", [("100", 1), ("500", 10), ("3000", 60), ("10000", 200)]
)
def test_price_v4_uses_fee_and_standard_tick_spacing(monkeypatch, fee, tick_spacing):
    calls: dict = {}

    class FakeUniswap4(Uniswap4):
        def __init__(self, address, *a, **k):
            self.w3 = Mock()
            self.w3.eth.chain_id = 1
            self.w3.eth.block_number = 123

        def get_token(self, address, abi_name="erc20"):
            return _get_token(address)

        def get_price_input(
            self,
            token0,
            token1,
            qty,
            fee=None,
            tick_spacing=None,
            hooks=None,
            hook_data=b"",
            route=None,
        ):
            calls.update(
                token0=token0,
                token1=token1,
                qty=qty,
                fee=fee,
                tick_spacing=tick_spacing,
            )
            return 3000 * 10**6

    monkeypatch.setattr(cli, "Uniswap4", FakeUniswap4)

    result = CliRunner().invoke(
        cli.main, ["--version", "4", "price", "eth", "usdc", "--fee", fee]
    )

    assert result.exit_code == 0, result.exception
    assert float(result.stdout) == pytest.approx(3000.0)
    assert calls == {
        "token0": ETH_ADDRESS,
        "token1": tokens_mainnet["USDC"],
        "qty": 10**18,
        "fee": int(fee),
        "tick_spacing": tick_spacing,
    }


@pytest.mark.parametrize("version", ["1", "2"])
def test_price_rejects_impossible_fee_before_rpc(version):
    result = CliRunner().invoke(
        cli.main, ["--version", version, "price", "ETH", "USDC", "--fee", "0.05%"]
    )
    assert result.exit_code == 2
    assert "only supports a 0.3% fee" in result.output


def test_price_fee_option_reaches_v3(monkeypatch):
    uni = Mock()
    uni.netname = "mainnet"
    uni.w3.eth.block_number = 123
    uni.get_weth_address.return_value = tokens_mainnet["WETH"]
    uni.version = 3
    uni.get_token.side_effect = _get_token
    uni.get_price_input.return_value = 10**6
    monkeypatch.setattr(cli, "Uniswap", lambda *a, **k: uni)

    result = CliRunner().invoke(
        cli.main, ["--version", "3", "price", "eth", "usdc", "--fee", "500"]
    )

    assert result.exit_code == 0, result.exception
    assert uni.get_price_input.call_args.kwargs["fee"] == 500


def test_price_explicit_quantity_is_an_int(monkeypatch):
    uni = Mock()
    uni.netname = "mainnet"
    uni.w3.eth.block_number = 123
    uni.get_weth_address.return_value = tokens_mainnet["WETH"]
    uni.version = 3
    uni.get_token.side_effect = _get_token
    uni.get_price_input.return_value = 6000 * 10**6
    monkeypatch.setattr(cli, "Uniswap", lambda *a, **k: uni)

    result = CliRunner().invoke(
        cli.main,
        ["--version", "3", "price", "eth", "usdc", "--quantity", str(2 * 10**18)],
    )

    assert result.exit_code == 0, result.exception
    qty = uni.get_price_input.call_args.kwargs["qty"]
    assert qty == 2 * 10**18 and isinstance(qty, int)
    assert float(result.stdout) == pytest.approx(6000.0)
