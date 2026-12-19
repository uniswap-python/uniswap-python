"""Generate console transcripts with the real parsers and offline chain data."""

import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from click.testing import CliRunner
from web3 import Web3

from uniswap import cli, price_routes
from uniswap import cli_trading as trading
from uniswap.route_quotes import Result
from uniswap.token import ERC20Token
from uniswap.tokens import tokens_mainnet


class Mainnet:
    """Only the mainnet pairs and metadata used in the CLI examples."""

    netname = "mainnet"

    def __init__(self, *args, version=3, **kwargs):
        self.version = version
        self.symbols = {addr: symbol for symbol, addr in tokens_mainnet.items()}

    w3 = SimpleNamespace(eth=SimpleNamespace(chain_id=1, block_number=12345678))

    def get_weth_address(self):
        return tokens_mainnet["WETH"]

    def get_token(self, address):
        symbol = self.symbols[Web3.to_checksum_address(address)]
        decimals = {"WBTC": 8, "USDC": 6, "USDT": 6}.get(symbol, 18)
        return ERC20Token(symbol, address, symbol, decimals)

    def get_price_input(self, token_in, token_out, qty, **kwargs):
        pair = self.symbols[token_in], self.symbols[token_out]
        if pair in (("ETH", "USDC"), ("WETH", "USDC")):
            # Give v3 at 0.05% the highest output for the routing example.
            rate = 3125 if self.version == 3 and kwargs.get("fee") == 500 else 3124
            return qty * rate * 10**6 // 10**18
        if qty != 10**18:
            raise ValueError("These sample quotes require exactly one input token")
        return {
            ("WETH", "DAI"): 3125 * 10**18,
            ("WETH", "USDT"): 3124 * 10**6,
            ("DAI", "USDC"): 999900,
        }.get(pair, 0)


class MainnetV4(Mainnet, cli.Uniswap4):
    def __init__(self, *args, **kwargs):
        super().__init__(version=4)


def run_unipy(args):
    result = CliRunner().invoke(cli.main, args.split(), prog_name="unipy")
    if result.exit_code:
        raise RuntimeError(f"unipy {args}: {result.output}") from result.exception
    return f"$ unipy {args}\n{result.stdout.rstrip()}"


def unipy_examples():
    with (
        patch.object(cli, "Uniswap", Mainnet),
        patch.object(cli, "Uniswap4", MainnetV4),
        patch.dict(os.environ, PROVIDER="offline"),
        patch.object(cli, "Web3"),
        patch.object(
            cli,
            "quote_clients",
            return_value=(
                {2: Mainnet(version=2), 3: Mainnet(), 4: MainnetV4()},
                "mainnet",
            ),
        ),
    ):
        os.environ.pop("UNISWAP_VERSION", None)
        for args in (
            "price ETH USDC",
            "price ETH USDC 0.001",
            "--json price ETH USDC 0.001",
            "--version 3 price WETH DAI",
            "--version 3 price --raw WETH DAI",
            "--version 3 price WETH 0xdac17f958d2ee523a2206206994597c13d831ec7",
            "--version 3 price --fee 0.05% ETH USDC",
            "--version 4 price --fee 0.01% DAI USDC",
            "--version 3 token 0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2",
            "--version 3 tokendb --metadata",
        ):
            yield run_unipy(args)

        def quotes(w3, clients, requests, block, batch):
            # The best gross route costs more to execute than the v4 route.
            return {
                r: Result(
                    clients[r.version].get_price_input(*r.path, r.qty, fee=r.fees[0]),
                    90_000 if r.version == 3 else 40_000,
                )
                for r in requests
            }

        with patch.object(price_routes, "read_quotes", quotes):
            yield run_unipy("--json price ETH USDC 0.001 --gas-price-gwei 1")


def preview_examples():
    # Ignore ambient wallet, provider and policy settings, including during local builds.
    config = trading.Config("offline", None, None, False, trading.DEFAULT_MAX_SLIPPAGE)
    with (
        patch.object(trading.Config, "from_env", return_value=config),
        patch.object(trading, "_connect") as connect,
        patch.object(
            trading,
            "_token_decimals",
            side_effect=lambda _, t: 18 if t == trading.ETH else 6,
        ),
    ):
        client = connect.return_value = MainnetV4()
        client.w3 = SimpleNamespace(
            eth=SimpleNamespace(chain_id=11155111, block_number=12345678)
        )
        client.get_price_input = lambda *a, **kw: 3_125_000
        trade = "ETH USDC 0.001 --fee 0.3% --tick-spacing 60"
        yield run_unipy(f"--version 4 quote {trade}")
        for command in ("quote", "swap"):
            yield run_unipy(f"--json --version 4 {command} {trade}")


def generate_examples(app):
    directory = Path(app.srcdir) / "_build"
    directory.mkdir(exist_ok=True)
    preview, *json_examples = preview_examples()
    prices = list(unipy_examples())
    for name, examples in (
        ("routes", prices[:3]),
        ("unipy", prices[3:-1]),
        ("gas", prices[-1:]),
        ("preview", [preview]),
        ("agent", json_examples),
    ):
        path = directory / f"{name}.txt"
        text = "\n\n".join(examples) + "\n"
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            path.write_text(text, encoding="utf-8")
