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
    client.w3.eth.block_number = 123
    client.get_weth_address.return_value = tokens_mainnet["WETH"]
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
    quote = invoke_json("quote", "ETH", "USDC", "1")
    preview = invoke_json("swap", "ETH", "USDC", "1")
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
    terminal = CliRunner().invoke(cli.main, ["quote", "ETH", "USDC", "1"])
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


@pytest.mark.parametrize("value", ["3000", "0.003", "0.30%", ".3%"])
def test_equivalent_fee_inputs(client, value):
    invoke_json("price", "ETH", "USDC", "--fee", value)
    assert client.get_price_input.call_args.kwargs["fee"] == 3000


@pytest.mark.parametrize(
    "value", ["nan", "1e-3", "0.00001%", "0.0000001", "101%", "0.3%%"]
)
def test_invalid_fee_fails_before_network(client, value):
    error = invoke_json("price", "ETH", "USDC", "--fee", value, expected=2)
    assert error["kind"] == "usage"
    client.constructor.assert_not_called()


def test_price_requires_standard_fee(client):
    error = invoke_json("price", "ETH", "USDC", "--fee", "0.1234%", expected=2)
    assert error["kind"] == "usage"
    client.constructor.assert_not_called()


@pytest.mark.parametrize("command", ["quote", "swap"])
@pytest.mark.parametrize("token,decimals", [("ETH", 18), ("USDC", 6)])
def test_whole_tokens_are_independent_of_decimal_point(
    client, command, token, decimals
):
    pair = [command, token, "DAI"]
    one = invoke_json(*pair, "1")
    assert one["qty_in"] == 10**decimals
    assert one == invoke_json(*pair, "1.0")
    assert one == invoke_json(*pair, str(10**decimals), "--base-units")
    assert invoke_json(*pair, "1", "--base-units")["qty_in"] == 1


@pytest.mark.parametrize("command", ["quote", "swap"])
def test_quantity_and_pool_fee_are_exact(client, command):
    pair = [command, "USDC", "ETH"]
    decimal = invoke_json(*pair, "12345678901234567890123.000001", "--fee", "0.05%")
    raw = 12345678901234567890123000001
    assert client.get_price_input.call_args.kwargs == {"qty": raw, "fee": 500}
    assert decimal["qty_in"] == raw
    assert decimal == invoke_json(*pair, str(raw), "--base-units", "--fee", "500")
    assert decimal == invoke_json(*pair, str(raw), "--base-units", "--fee", "0.0005")


@pytest.mark.parametrize(
    "args", [["1.0", "--base-units"], ["1.0000001"], ["1e6"], ["NaN"], ["0.0"]]
)
def test_bad_amount_never_reaches_quote_or_send(client, args):
    error = invoke_json("swap", "USDC", "ETH", *args, expected=2)
    assert error["kind"] == "usage"
    client.get_price_input.assert_not_called()
    client.make_trade.assert_not_called()


def test_missing_decimals_requires_explicit_base_units(client, monkeypatch):
    monkeypatch.setattr(cli_trading, "_token_decimals", lambda *_: None)
    error = invoke_json("quote", "USDC", "ETH", "1", expected=2)
    assert error["kind"] == "safety"
    assert "--base-units" in error["error"]
    client.get_price_input.assert_not_called()
    assert invoke_json("quote", "USDC", "ETH", "1", "--base-units")["qty_in"] == 1


def test_price_amount_and_legacy_quantity(client):
    args = ["price", "USDC", "ETH"]
    assert invoke_json(*args, "--amount", "1.000001")["qty_in"] == 1000001
    assert invoke_json(*args, "--amount", "1")["qty_in"] == 10**6
    assert invoke_json(*args, "--quantity", "1")["qty_in"] == 1
    error = invoke_json(*args, "--quantity", "1", "--amount", "1", expected=2)
    assert error["kind"] == "usage"
