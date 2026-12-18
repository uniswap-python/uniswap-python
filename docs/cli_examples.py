"""Generate console transcripts with the real parsers and offline chain data."""

import io
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from click.testing import CliRunner
from web3 import Web3

import uniswap_agent as agent
from uniswap import cli
from uniswap.token import ERC20Token
from uniswap.tokens import tokens_mainnet


class Mainnet:
    """Only the mainnet pairs and metadata used in the CLI examples."""

    netname = "mainnet"

    def __init__(self, *args, version=3, **kwargs):
        self.version = version
        self.symbols = {addr: symbol for symbol, addr in tokens_mainnet.items()}

    def get_token(self, address):
        symbol = self.symbols[Web3.to_checksum_address(address)]
        decimals = {"WBTC": 8, "USDC": 6, "USDT": 6}.get(symbol, 18)
        return ERC20Token(symbol, address, symbol, decimals)

    def get_price_input(self, token_in, token_out, qty, **kwargs):
        pair = self.symbols[token_in], self.symbols[token_out]
        if qty != 10**18:
            raise ValueError("These sample quotes require exactly one input token")
        return {
            ("WETH", "DAI"): 3125 * 10**18,
            ("WETH", "USDT"): 3124 * 10**6,
            ("ETH", "USDC"): 3125 * 10**6,
            ("DAI", "USDC"): 999900,
        }[pair]


class MainnetV4(Mainnet):
    def __init__(self, *args, **kwargs):
        super().__init__(version=4)
        self.w3 = SimpleNamespace(eth=SimpleNamespace(chain_id=1))


def unipy_examples():
    runner = CliRunner()
    with (
        patch.object(cli, "Uniswap", Mainnet),
        patch.object(cli, "Uniswap4", MainnetV4),
        patch.object(cli, "_netname", None),
        patch.object(cli, "load_dotenv"),
    ):
        for args in (
            "--version 3 price WETH DAI",
            "--version 3 price --raw WETH DAI",
            "--version 3 price WETH 0xdac17f958d2ee523a2206206994597c13d831ec7",
            "--version 3 price --fee 500 ETH USDC",
            "--version 4 price --fee 100 DAI USDC",
            "--version 3 token 0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2",
            "--version 3 tokendb --metadata",
        ):
            result = runner.invoke(cli.main, args.split(), prog_name="unipy")
            if result.exit_code:
                raise RuntimeError(
                    f"unipy {args}: {result.output}"
                ) from result.exception
            yield f"$ unipy {args}\n{result.stdout.rstrip()}"


def agent_examples():
    # Ignore ambient wallet, provider and policy settings, including during local builds.
    config = agent.Config("offline", None, None, False, agent.DEFAULT_MAX_SLIPPAGE)
    with (
        patch.object(agent.Config, "from_env", return_value=config),
        patch.object(agent, "_connect") as connect,
        patch.object(
            agent,
            "_token_decimals",
            side_effect=lambda _, t: 18 if t == agent.ETH else 6,
        ),
    ):
        client = connect.return_value
        client.w3.eth.chain_id = 11155111
        client.get_price_input.return_value = 3_125_000
        options = "--json --version 4"
        for command in ("quote", "swap"):
            args = f"{command} ETH USDC 1000000000000000 --fee 3000 --tick-spacing 60"
            with redirect_stdout(io.StringIO()) as out:
                if agent.main([*options.split(), *args.split()]):
                    raise RuntimeError(
                        f"Failed to generate agent example for {command}"
                    )
            yield (
                f"$ python3 skills/uniswap-trading/scripts/uniswap_agent.py {options} \\\n"
                f"    {args}\n{out.getvalue().rstrip()}"
            )


def generate_examples(app):
    directory = Path(app.srcdir) / "_build"
    directory.mkdir(exist_ok=True)
    for name, examples in (("unipy", unipy_examples), ("agent", agent_examples)):
        path = directory / f"{name}.txt"
        text = "\n\n".join(examples()) + "\n"
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            path.write_text(text, encoding="utf-8")
