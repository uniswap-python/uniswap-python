"""The terminal and agent entry points share commands and safety checks."""

import json
from unittest.mock import Mock

import pytest
from click.testing import CliRunner

import uniswap
from uniswap import cli, cli_trading
from uniswap.token import ERC20Token
from uniswap.tokens import tokens_mainnet


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("PROVIDER", "https://rpc.invalid/example")
    monkeypatch.setenv("UNISWAP_VERSION", "3")
    for option in ("ADDRESS", "PRIVATE_KEY", "ALLOW_MAINNET", "MAX_SLIPPAGE"):
        monkeypatch.delenv(f"UNISWAP_AGENT_{option}", raising=False)
    client = Mock(netname="mainnet")
    client.w3.eth.chain_id = 1
    client.get_price_input.return_value = 10**25 + 1
    client.get_token.return_value = ERC20Token(
        "USDC", uniswap._str_to_addr(tokens_mainnet["USDC"]), "USD Coin", 6
    )
    client.constructor = Mock(return_value=client)
    monkeypatch.setattr(cli, "Uniswap", client.constructor)
    monkeypatch.setattr(uniswap, "Uniswap", client.constructor)
    monkeypatch.setattr(
        cli_trading,
        "_token_decimals",
        lambda _, token: 18 if token == cli_trading.ETH else 6,
    )
    return client


def invoke_json(*args, expected=0):
    result = CliRunner().invoke(cli.main, ["--json", *args])
    assert result.exit_code == expected, result.output
    return json.loads(result.output)


def test_quote_price_and_preview_keep_exact_base_units(client):
    price = invoke_json("price", "ETH", "USDC")
    quote = invoke_json("quote", "ETH", "USDC", str(10**18))
    preview = invoke_json("swap", "ETH", "USDC", str(10**18))
    assert (
        quote["amount_out"]
        == price["amount_out"]
        == preview["quoted_out"]
        == 10**25 + 1
    )
    assert (
        price["amount_out_human"]
        == quote["amount_out_human"]
        == "10000000000000000000.000001"
    )
    assert preview["broadcast"] is False
    client.make_trade.assert_not_called()
    terminal = CliRunner().invoke(cli.main, ["quote", "ETH", "USDC", str(10**18)])
    assert terminal.exit_code == 0
    assert (
        f"{quote['amount_out_human']} USDC ({quote['amount_out']} base units)"
        in terminal.stdout
    )


def test_token_metadata_is_json_serializable(client, monkeypatch):
    monkeypatch.setattr(cli, "get_tokens", lambda _: {"USDC": tokens_mainnet["USDC"]})
    token = invoke_json("token", "usdc")
    assert token == {
        "address": tokens_mainnet["USDC"],
        "symbol": "USDC",
        "name": "USD Coin",
        "decimals": 6,
    }
    assert invoke_json("tokendb", "--metadata") == {"tokens": [token]}


def test_read_only_client_never_gets_signing_key(client, monkeypatch):
    monkeypatch.setenv("UNISWAP_AGENT_PRIVATE_KEY", "example")
    assert invoke_json("status")["chain_id"] == 1
    assert invoke_json("approve", "USDC")["note"].startswith("dry-run")
    for call in client.constructor.call_args_list:
        assert call.kwargs["private_key"] is None
    client.approve.assert_not_called()


@pytest.mark.parametrize("env,flag", [("0", False), ("1", False), ("0", True)])
@pytest.mark.parametrize("args", [["swap", "ETH", "USDC", "10"], ["approve", "USDC"]])
def test_mainnet_requires_both_opt_ins(client, monkeypatch, env, flag, args):
    monkeypatch.setenv("UNISWAP_AGENT_PRIVATE_KEY", "example")
    monkeypatch.setenv("UNISWAP_AGENT_ALLOW_MAINNET", env)
    extra = ["--allow-mainnet"] if flag else []
    error = invoke_json(*args, "--broadcast", *extra, expected=2)
    assert error["kind"] == "safety"
    assert "missing" in error["error"]
    client.make_trade.assert_not_called()
    client.approve.assert_not_called()


def test_dotenv_cannot_arm_broadcast(client, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PROVIDER")
    monkeypatch.delenv("UNISWAP_AGENT_RPC", raising=False)
    (tmp_path / ".env").write_text(
        "PROVIDER=https://rpc.invalid\nUNISWAP_AGENT_ALLOW_MAINNET=1\nUNISWAP_AGENT_PRIVATE_KEY=example\n"
    )
    invoke_json("token", "USDC")
    assert client.constructor.call_args.kwargs["provider"] == "https://rpc.invalid"
    client.get_token.side_effect = ValueError("RPC failed at https://rpc.invalid")
    assert "rpc.invalid" not in invoke_json("token", "USDC", expected=1)["error"]
    assert "PROVIDER" in invoke_json("status", expected=2)["error"]
    monkeypatch.setenv("PROVIDER", "https://rpc.invalid")
    error = invoke_json("approve", "USDC", "--broadcast", "--allow-mainnet", expected=2)
    assert "UNISWAP_AGENT_PRIVATE_KEY" in error["error"]
    monkeypatch.setenv("UNISWAP_AGENT_PRIVATE_KEY", "example")
    error = invoke_json("approve", "USDC", "--broadcast", "--allow-mainnet", expected=2)
    assert "UNISWAP_AGENT_ALLOW_MAINNET" in error["error"]
    client.approve.assert_not_called()


@pytest.mark.parametrize(
    "args",
    [[], ["--version", "5", "status"], ["unknown"], ["quote", "ETH", "USDC", "0"]],
)
def test_usage_error_is_json(args):
    assert invoke_json(*args, expected=2)["kind"] == "usage"


def test_v1_only_supports_original_queries(client):
    assert invoke_json("--version", "1", "status", expected=2)["kind"] == "safety"
    assert invoke_json("--version", "1", "price", "ETH", "USDC")["amount_out"] > 0


def test_runtime_error_redacts_credentials(client, monkeypatch):
    monkeypatch.setenv("UNISWAP_AGENT_PRIVATE_KEY", "placeholder")
    client.get_price_input.side_effect = ValueError(
        "https://rpc.invalid/example placeholder"
    )
    error = invoke_json("quote", "ETH", "USDC", "1", expected=1)
    assert error["kind"] == "runtime"
    assert "placeholder" not in error["error"]
    assert "rpc.invalid" not in error["error"]


def test_trade_rejects_substitute_assets():
    # The Polygon test database uses another token as a stand-in for DAI.
    with pytest.raises(cli_trading.SafetyError, match="pass a 0x address"):
        cli_trading.resolve_token("DAI", "polygon")
