"""Offline tests for unipy's safety gates and argument surface."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from uniswap import cli
from uniswap import cli_trading as agent

_SCRIPT = Path(__file__).parent.parent / "scripts" / "uniswap_agent.py"


def run_json(monkeypatch, cfg, args, expected=0):
    monkeypatch.setattr(agent.Config, "from_env", lambda: cfg)
    monkeypatch.delenv("UNISWAP_VERSION", raising=False)
    result = CliRunner().invoke(cli.main, ["--json", *args])
    assert result.exit_code == expected, result.output
    return json.loads(result.output)


class TestBroadcastChainGate:
    def test_sepolia_allowed_without_arms(self):
        agent.check_broadcast_chain_allowed(11155111, False, False)

    def test_mainnet_refused_by_default(self):
        with pytest.raises(agent.SafetyError, match="not a known testnet"):
            agent.check_broadcast_chain_allowed(1, False, False)

    def test_mainnet_env_alone_refused(self):
        with pytest.raises(agent.SafetyError, match="--allow-mainnet"):
            agent.check_broadcast_chain_allowed(1, True, False)

    def test_mainnet_flag_alone_refused(self):
        with pytest.raises(agent.SafetyError, match="UNISWAP_AGENT_ALLOW_MAINNET"):
            agent.check_broadcast_chain_allowed(1, False, True)

    def test_mainnet_allowed_with_both_arms(self):
        agent.check_broadcast_chain_allowed(1, True, True)

    def test_unknown_chain_refused(self):
        with pytest.raises(agent.SafetyError):
            agent.check_broadcast_chain_allowed(56, True, False)


class TestVersionGate:
    def test_v3_on_sepolia_refused_deterministically(self):
        with pytest.raises(agent.SafetyError, match="v3 trades are disabled"):
            agent.check_version_supported(3, 11155111)

    def test_v3_on_mainnet_ok(self):
        agent.check_version_supported(3, 1)

    def test_v3_on_polygon_ok(self):
        agent.check_version_supported(3, 137)

    def test_v4_on_sepolia_ok(self):
        agent.check_version_supported(4, 11155111)


class TestHumanize:
    class _FailingW3:
        class eth:
            @staticmethod
            def contract(*a, **k):
                raise RuntimeError("no network in tests")

    def test_eth_gets_18_decimals_offline(self):
        out = {"qty_in": 1500000000000000000}
        agent._humanize(out, self._FailingW3(), {"qty_in": agent.ETH})
        assert out["decimals_qty_in"] == 18
        assert out["qty_in_human"] == "1.5"

    def test_unknown_decimals_skips_silently(self):
        out = {"amount_out": 123}
        token = "0x1c7D4B196Cb0C7B01d743Fbc6116a902379C7238"
        agent._humanize(out, self._FailingW3(), {"amount_out": token})
        assert "amount_out_human" not in out
        assert out["amount_out"] == 123


class TestSlippageGate:
    def test_default_ok(self):
        agent.check_slippage(0.01, agent.DEFAULT_MAX_SLIPPAGE)

    def test_above_ceiling_refused(self):
        with pytest.raises(agent.SafetyError, match="slippage"):
            agent.check_slippage(0.10, agent.DEFAULT_MAX_SLIPPAGE)

    def test_zero_refused(self):
        with pytest.raises(agent.SafetyError):
            agent.check_slippage(0.0, agent.DEFAULT_MAX_SLIPPAGE)

    def test_raised_ceiling(self):
        agent.check_slippage(0.10, 0.15)


class TestBroadcastGate:
    def test_dry_run_needs_no_key(self):
        agent.check_broadcast_allowed(False, None)

    def test_broadcast_without_key_refused(self):
        with pytest.raises(agent.SafetyError, match="broadcast"):
            agent.check_broadcast_allowed(True, None)

    def test_broadcast_with_key_ok(self):
        agent.check_broadcast_allowed(True, "0xdeadbeef")


class TestTokenResolution:
    def test_address_passthrough(self):
        addr = "0x1c7D4B196Cb0C7B01d743Fbc6116a902379C7238"
        assert agent.resolve_token(addr, "sepolia") == addr

    def test_sepolia_symbols(self):
        assert agent.resolve_token("weth", "sepolia").startswith("0x")
        assert agent.resolve_token("USDC", "sepolia").startswith("0x")
        assert agent.resolve_token("ETH", "sepolia") == agent.ETH

    def test_unknown_symbol_refused(self):
        with pytest.raises(agent.SafetyError, match="unknown token symbol"):
            agent.resolve_token("DOGE", "sepolia")


class TestCLI:
    @pytest.mark.parametrize(
        "address",
        [
            None,
            "not-an-address",
            "0x0000000000000000000000000000000000000000",
        ],
    )
    def test_balance_rejects_invalid_address_before_connecting(
        self, monkeypatch, address
    ):
        monkeypatch.setenv("PROVIDER", "http://localhost:1")
        if address is None:
            monkeypatch.delenv("UNISWAP_AGENT_ADDRESS", raising=False)
        else:
            monkeypatch.setenv("UNISWAP_AGENT_ADDRESS", address)
        assert CliRunner().invoke(cli.main, ["balance", "ETH"]).exit_code == 2

    @pytest.mark.parametrize(
        "command",
        ["price", "token", "tokendb", "quote", "balance", "status", "swap", "approve"],
    )
    def test_help_needs_no_provider(self, monkeypatch, command):
        monkeypatch.delenv("PROVIDER", raising=False)
        monkeypatch.delenv("UNISWAP_AGENT_RPC", raising=False)
        result = CliRunner().invoke(cli.main, [command, "--help"])
        assert result.exit_code == 0
        assert command in result.output

    def test_missing_provider_is_safety_error(self, monkeypatch):
        monkeypatch.delenv("PROVIDER", raising=False)
        monkeypatch.delenv("UNISWAP_AGENT_RPC", raising=False)
        assert CliRunner().invoke(cli.main, ["--json", "status"]).exit_code == 2

    @pytest.mark.parametrize("command", ["quote", "swap"])
    def test_legacy_script_keeps_integer_base_units(self, monkeypatch, command):
        import runpy
        from unittest.mock import Mock

        client = Mock()
        client.w3.eth.chain_id = 1
        client.w3.eth.block_number = 123
        client.get_weth_address.return_value = "0x" + "11" * 20
        client.get_price_input.return_value = 10
        monkeypatch.setenv("PROVIDER", "offline")
        monkeypatch.setenv("UNISWAP_VERSION", "4")
        monkeypatch.setattr(agent, "_connect", lambda *a: client)
        monkeypatch.setattr(agent, "_token_decimals", lambda *_: 18)
        monkeypatch.setattr(
            sys, "argv", [str(_SCRIPT), "--json", command, "ETH", "USDC", "1"]
        )
        with pytest.raises(SystemExit) as exc:
            runpy.run_path(str(_SCRIPT), run_name="__main__")
        assert exc.value.code == 0
        assert client.get_price_input.call_args.kwargs["qty"] == 1

    def test_broadcast_without_key_exits_2(self, monkeypatch):
        monkeypatch.setenv("PROVIDER", "http://localhost:1")
        monkeypatch.delenv("UNISWAP_AGENT_PRIVATE_KEY", raising=False)
        assert (
            CliRunner()
            .invoke(cli.main, ["swap", "WETH", "USDC", "1000", "--broadcast"])
            .exit_code
            == 2
        )

    @pytest.mark.parametrize(
        "flags,reason",
        [
            (["--broadcast"], "UNISWAP_AGENT_PRIVATE_KEY"),
            (["--slippage", "0.06"], "slippage"),
        ],
    )
    @pytest.mark.parametrize("entry", [["-m", "uniswap"], [str(_SCRIPT)]])
    def test_swap_refusal_json(self, flags, reason, entry):
        """A caller can distinguish a policy refusal from a retryable RPC error."""
        result = subprocess.run(
            [
                sys.executable,
                *entry,
                "--json",
                "--version",
                "4",
                "swap",
                "ETH",
                "USDC",
                "1000000000000000" if entry == [str(_SCRIPT)] else "0.001",
                *flags,
            ],
            env={
                "PROVIDER": "http://127.0.0.1:1",
                "PYTHONPATH": str(_SCRIPT.parents[3]),
            },
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert result.returncode == 2, result.stderr
        assert result.stdout == ""
        error = json.loads(result.stderr)
        assert error["kind"] == "safety"
        assert reason in error["error"]


class TestTransactionResults:
    @staticmethod
    def config():
        return agent.Config("http://unused", agent.ETH, "test-key", False, 0.05)

    @pytest.mark.parametrize("quote", [10000, 10**30 + 123])
    def test_v4_encoded_minimum_matches_reported_limit(self, monkeypatch, quote):
        from types import SimpleNamespace

        from eth_abi import decode
        from hexbytes import HexBytes

        from uniswap import Uniswap4
        from uniswap.constants import v4_actions_abis

        client = object.__new__(Uniswap4)
        client.max_slippage = 0.01
        client.net_name = "sepolia"
        cfg = self.config()
        cfg.address = "0x" + "11" * 20
        client.net_id = 11155111
        client.w3 = SimpleNamespace(
            eth=SimpleNamespace(
                chain_id=11155111,
                block_number=123,
                account=SimpleNamespace(
                    from_key=lambda _: SimpleNamespace(address=cfg.address)
                ),
                get_block=lambda _: {
                    "timestamp": int(agent.time.time()),
                    "baseFeePerGas": 5_000_000_000,
                },
                max_priority_fee=1_000_000_000,
            )
        )
        client.get_price_input = lambda *a, **k: quote
        client._get_tx_params = lambda **k: {}
        client.router = SimpleNamespace(
            functions=SimpleNamespace(
                execute=lambda commands, inputs, deadline: inputs[0]
            )
        )
        encoded = []

        def capture(payload, *a, **k):
            encoded.append(payload)
            return HexBytes("0x" + "11" * 32)

        client._build_and_send_tx = capture
        monkeypatch.setattr(agent, "_connect", lambda *a: client)
        args = ["--version", "4", "swap", "ETH", "USDC", "0.001", "--fee", "0.3%"]
        preview = run_json(monkeypatch, cfg, args)
        assert not encoded
        result = run_json(
            monkeypatch, cfg, [*args, "--broadcast", "--confirm", preview["preview_id"]]
        )
        assert result["min_out"] == preview["min_out"]
        _, params = decode(["bytes", "bytes[]"], encoded[0])
        swap = decode(v4_actions_abis["SWAP_EXACT_IN_SINGLE"], params[0])[0]
        assert swap[0][2] == 3000
        assert swap[2] == result["qty_in"] == 10**15
        assert swap[3] == result["min_out"] == quote * 99 // 100

    @pytest.mark.parametrize("version", [2, 3])
    @pytest.mark.parametrize("status", [0, 1])
    def test_approval_receipt_status(self, monkeypatch, version, status):
        from types import SimpleNamespace

        from hexbytes import HexBytes

        tx_hash = HexBytes("0x" + "22" * 32)
        client = SimpleNamespace(
            w3=SimpleNamespace(eth=SimpleNamespace(chain_id=1)),
            approve=lambda token: {"status": status, "transactionHash": tx_hash},
        )
        monkeypatch.setattr(agent, "_connect", lambda *a: client)
        cfg = self.config()
        cfg.allow_mainnet = True
        args = [
            "--version",
            str(version),
            "approve",
            "USDC",
            "--broadcast",
            "--allow-mainnet",
        ]
        if status == 0:
            error = run_json(monkeypatch, cfg, args, expected=1)
            assert error["kind"] == "runtime"
            assert "reverted" in error["error"]
        else:
            result = run_json(monkeypatch, cfg, args)
            assert result["approved"] is True
            assert result["tx_hash"] == "0x" + "22" * 32
            assert result["status"] == "confirmed"

    def test_v4_approval_hash_is_submission_not_success(self, monkeypatch):
        from types import SimpleNamespace

        from hexbytes import HexBytes

        client = SimpleNamespace(
            w3=SimpleNamespace(eth=SimpleNamespace(chain_id=11155111)),
            approve=lambda token: HexBytes("0x" + "33" * 32),
        )
        monkeypatch.setattr(agent, "_connect", lambda *a: client)
        result = run_json(
            monkeypatch,
            self.config(),
            ["--version", "4", "approve", "USDC", "--broadcast"],
        )
        assert result["status"] == "submitted"
        assert result["tx_hash"] == "0x" + "33" * 32
        assert not result.get("approved")

    def test_v3_sepolia_approval_refused_without_sending(self, monkeypatch):
        from types import SimpleNamespace

        def forbidden(token):
            pytest.fail("unsupported approval must not be sent")

        client = SimpleNamespace(
            w3=SimpleNamespace(eth=SimpleNamespace(chain_id=11155111)),
            approve=forbidden,
        )
        monkeypatch.setattr(agent, "_connect", lambda *a: client)
        error = run_json(
            monkeypatch, self.config(), ["approve", "USDC", "--broadcast"], expected=2
        )
        assert error["kind"] == "safety"
        assert "v3 trades are disabled" in error["error"]

    def test_sepolia_v2_plan_uses_quoted_router_and_minimum(self, monkeypatch):
        from types import SimpleNamespace

        client = SimpleNamespace(
            w3=SimpleNamespace(
                eth=SimpleNamespace(chain_id=11155111, block_number=123)
            ),
            get_weth_address=lambda: "0x" + "11" * 20,
            get_price_input=lambda *a, **k: 10000,
        )
        monkeypatch.setattr(agent, "_connect", lambda *a: client)
        result = run_json(
            monkeypatch,
            self.config(),
            ["--version", "2", "swap", "ETH", "USDC", "1000"],
        )
        assert result["router"] == agent._router_contract_addresses_v2["sepolia"]
        assert result["min_out"] == 9900
        assert result["fees"] == [3000]


@pytest.mark.parametrize(
    "amount,decimals,expected",
    [
        (1, 18, "0.000000000000000001"),
        (9007199254740993000001, 6, "9007199254740993.000001"),
        (42, 0, "42"),
        (1000000, 6, "1"),
    ],
)
def test_human_amount_preserves_base_units(monkeypatch, amount, decimals, expected):
    monkeypatch.setattr(agent, "_token_decimals", lambda *a: decimals)
    out = {"amount": amount}
    agent._humanize(out, None, {"amount": agent.ETH})
    assert out["amount_human"] == expected


def test_v4_demo_balance_uses_v4_and_raw_base_units(monkeypatch):
    from types import SimpleNamespace

    from web3 import Web3

    versions = []
    seen = []
    # The CLI takes the token and wallet exactly as typed; web3 rejects
    # lowercase addresses, which erc20_contract()/balanceOf() pass through.
    token = "0x" + "ab" * 20
    wallet = "0x" + "11" * 20

    def require_checksum(addr):
        assert Web3.is_checksum_address(addr), f"web3 rejects {addr}"
        return addr

    def connect(cfg, version):
        versions.append(version)

        def get_token_balance(*a, **k):
            raise AssertionError("must not call decimals() for raw v4 balances")

        def balance_of(addr):
            seen.append(require_checksum(addr))
            return SimpleNamespace(call=lambda: 39891349)

        contract = SimpleNamespace(functions=SimpleNamespace(balanceOf=balance_of))

        def erc20_contract(addr):
            seen.append(require_checksum(addr))
            return contract

        return SimpleNamespace(
            w3=SimpleNamespace(
                eth=SimpleNamespace(chain_id=11155111),
                to_checksum_address=Web3.to_checksum_address,
            ),
            get_token_balance=get_token_balance,
            erc20_contract=erc20_contract,
        )

    monkeypatch.setattr(agent, "_connect", connect)
    monkeypatch.setattr(agent, "_token_decimals", lambda *a: 6)
    cfg = agent.Config("http://unused", wallet, None, False, 0.05)
    result = run_json(monkeypatch, cfg, ["--version", "4", "balance", token])
    assert versions == [4]
    assert seen == [Web3.to_checksum_address(token), Web3.to_checksum_address(wallet)]
    assert result["balance"] == 39891349
    assert result["balance_human"] == "39.891349"
