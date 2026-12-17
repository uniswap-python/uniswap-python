"""Exercise the demo's actual CLI invocations without an RPC or private key."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

SKILL = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("version", [2, 4])
@pytest.mark.parametrize("chain_id", [11155111, 1])
@pytest.mark.parametrize("broadcast", ["0", "1"])
def test_demo_cli_and_safety(tmp_path, version, chain_id, broadcast):
    shim = tmp_path / "python3"
    shim.write_text(
        f"#!{sys.executable}\n"
        "import json, os, subprocess, sys\n"
        "args = sys.argv[1:]\n"
        "if args[0].endswith('uniswap_agent.py'):\n"
        "    with open(os.environ['CALL_LOG'], 'a') as log:\n"
        "        log.write(json.dumps(args[1:]) + '\\n')\n"
        "    print(json.dumps({'chain_id': int(os.environ['FAKE_CHAIN']), 'amount_out': 12345}))\n"
        "else:\n"
        "    raise SystemExit(subprocess.call([sys.executable, *args]))\n"
    )
    shim.chmod(0o755)
    log = tmp_path / "calls.jsonl"
    script = "demo_sepolia_v4.sh" if version == 4 else "demo_sepolia.sh"
    env = {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "CALL_LOG": str(log),
        "DEMO_BROADCAST": broadcast,
        "FAKE_CHAIN": str(chain_id),
    }
    env.pop("UNISWAP_AGENT_ADDRESS", None)
    env.pop("UNISWAP_AGENT_PRIVATE_KEY", None)
    result = subprocess.run(
        ["bash", str(SKILL / script)], env=env, capture_output=True, text=True
    )
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    if chain_id != 11155111:
        assert result.returncode != 0
        assert "requires Sepolia" in result.stderr
        assert [call[3] for call in calls] == ["status"]
        return
    if broadcast == "1":
        assert result.returncode != 0
        assert "Set the dedicated Sepolia wallet address" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
    assert [call[3] for call in calls] == ["status", "quote", "swap"]
    assert all(call[:3] == ["--json", "--version", str(version)] for call in calls)
    assert "--broadcast" not in sum(calls, [])
    assert calls[1][4:7] == ["ETH", "USDC", "1000000000000000"]
    if version == 4:
        assert calls[1][7:] == ["--fee", "3000", "--tick-spacing", "60"]
        assert calls[2][7:] == calls[1][7:]


@pytest.mark.parametrize("receipt", ["ok", "revert", "timeout"])
def test_demo_v4_broadcast_receipt_handling(tmp_path, receipt):
    """Dummy wallet + fake web3: one broadcast, nonzero exit unless the receipt succeeds."""
    fake_web3 = tmp_path / "fakepath" / "web3.py"
    fake_web3.parent.mkdir()
    fake_web3.write_text(
        "import os\n"
        "class _Eth:\n"
        "    chain_id = 11155111\n"
        "    def wait_for_transaction_receipt(self, tx_hash, timeout):\n"
        "        mode = os.environ['FAKE_RECEIPT']\n"
        "        if mode == 'timeout':\n"
        "            raise TimeoutError('no receipt')\n"
        "        return {'transactionHash': tx_hash, 'blockNumber': 7,\n"
        "                'status': 0 if mode == 'revert' else 1, 'gasUsed': 21000}\n"
        "class Web3:\n"
        "    HTTPProvider = staticmethod(lambda *a, **k: None)\n"
        "    to_hex = staticmethod(lambda v: v)\n"
        "    def __init__(self, provider):\n"
        "        self.eth = _Eth()\n"
    )
    shim = tmp_path / "python3"
    shim.write_text(
        f"#!{sys.executable}\n"
        "import json, os, subprocess, sys\n"
        "args = sys.argv[1:]\n"
        "if args[0].endswith('uniswap_agent.py'):\n"
        "    with open(os.environ['CALL_LOG'], 'a') as log:\n"
        "        log.write(json.dumps(args[1:]) + '\\n')\n"
        "    print(json.dumps({'chain_id': 11155111, 'amount_out': 1, 'tx_hash': '0xabc', 'balance': 5}))\n"
        "else:\n"
        "    raise SystemExit(subprocess.call([sys.executable, *args]))\n"
    )
    shim.chmod(0o755)
    log = tmp_path / "calls.jsonl"
    env = {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "PYTHONPATH": str(fake_web3.parent),
        "CALL_LOG": str(log),
        "DEMO_BROADCAST": "1",
        "FAKE_RECEIPT": receipt,
        "UNISWAP_AGENT_ADDRESS": "0x" + "11" * 20,
        "UNISWAP_AGENT_PRIVATE_KEY": "0x" + "22" * 32,
    }
    result = subprocess.run(
        ["bash", str(SKILL / "demo_sepolia_v4.sh")],
        env=env,
        capture_output=True,
        text=True,
    )
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert sum("--broadcast" in call for call in calls) == 1
    commands = [call[3] for call in calls]
    if receipt == "ok":
        assert result.returncode == 0, result.stderr
        assert commands == ["status", "quote", "swap", "balance", "swap", "balance"]
    else:
        assert result.returncode != 0
        assert commands == ["status", "quote", "swap", "balance", "swap"]
        if receipt == "revert":
            assert "Swap reverted" in result.stderr
