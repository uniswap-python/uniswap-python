# uniswap-trading agent skill

Use [`uniswap-trading`](SKILL.md) to get quotes, check balances, and preview
swaps. The skill uses [`unipy --json`](https://uniswap-python.com/cli.html). Sending a
transaction requires `--broadcast`. Production chains also require both
mainnet opt-ins.

## Install

Use a repository checkout containing this directory and install the current checkout
from its root with `python3 -m pip install .` in a virtual environment. The
Python wheel does not install the skill files.

If your agent supports `SKILL.md`, copy or symlink the whole
`uniswap-trading` directory into its skills directory. Make sure the agent
can run `unipy --help` in the same environment.

Any agent that can run commands and read JSON can invoke `unipy --json`
from any directory. The old `scripts/uniswap_agent.py` entry point forwards
to the installed CLI and keeps its v3 default and integer base-unit inputs.
When migrating `quote` or `swap` to `unipy`, **add `--base-units` to keep
the same input amount** or convert it to tokens. For example, use
`unipy --version 4 quote ETH USDC 0.001 --fee 0.3%` on Sepolia.

On success, the CLI writes a JSON object to stdout and exits with code 0.
On failure, it writes the error to stderr and exits with code 1 for a
runtime error or 2 for invalid usage or a safety refusal.

## Sepolia demo

From this directory, with the virtual environment active:

```bash
./demo_sepolia.sh
```

This checks chain ID 11155111, quotes 0.001 native ETH to USDC through v2,
and prints a dry-run swap plan. It needs no wallet or private key.

To send the same swap, provision a **dedicated Sepolia-only wallet** with
0.001 testnet ETH plus gas. Set `UNISWAP_AGENT_ADDRESS` and its matching
`UNISWAP_AGENT_PRIVATE_KEY` securely in the environment, then explicitly run:

```bash
DEMO_BROADCAST=1 ./demo_sepolia.sh
```

The script prints balances before and after, the transaction hash, and the
mined receipt's status, block number, and gas used. A reverted transaction
exits nonzero. If waiting for the receipt times out, inspect the printed hash
on the same RPC before retrying; do not blindly send another swap.
`SEPOLIA_RPC` overrides the default public endpoint.

### Sepolia v4 demo

The equivalent synchronous `Uniswap4` demo is:

```bash
./demo_sepolia_v4.sh
# Only with a dedicated funded Sepolia wallet and explicit authorization:
DEMO_BROADCAST=1 ./demo_sepolia_v4.sh
```

It uses the same 0.001 native ETH input, USDC output, 1% slippage, chain check,
receipt check, and before/after balances as the v2 script. The single-hop v4
PoolKey is native ETH / USDC, **fee 0.3%, tick spacing 60, zero hooks**.
No WETH wrapping or ERC-20/Permit2 approval is needed for native input.
The demo uses the library's Sepolia deployments. The missing
PositionDescriptor is optional for quoting and swapping.
There are no library contract or constructor changes in this demo.

Read-only quoting and the default dry-run succeeded against public Sepolia
on 2026-12-17. The complete script also succeeded on a local Sepolia fork;
see the replay below. **No public v4 transaction is claimed.** To publish one,
run the broadcast command with your dedicated funded Sepolia wallet, then
record the public hash, source revision, and approximate setup/review effort.

### Why v2 works without the v3 library changes

The existing library configures this Sepolia v2 deployment:

| Contract | Address |
|---|---|
| Router | `0xC532a74256D3Db42D0Bf7a0400fEFDbad7694008` |
| Factory | `0x7E0987E5b3a30e3f2828572Bb659A548460a3003` |
| Router's WETH | `0x7b79995e5f793A07Bc00c21412e50Ecae098E7f9` |
| USDC | `0x1c7D4B196Cb0C7B01d743Fbc6116a902379C7238` |
| WETH/USDC pair | `0x6c1bBfD6330CA6c3f27C29b3a3330dB2B6B0980a` |

These are the **library-configured contracts**, not the separate v2 deployment
currently listed in the [Uniswap deployment documentation](https://developers.uniswap.org/docs/protocols/v2/deployments).
Their router/factory/WETH linkage and positive quote were checked directly on
Sepolia on 2026-11-27. This demo uses only testnet assets.

Use native `ETH` input: the library resolves WETH from the router and needs
no approval transaction. The skill's `WETH` alias points to the separate v3
WETH deployment; substituting that alias changes the route. The previous demo
used v3 on Sepolia, which `unipy` deliberately refuses for swaps. v3's address/ABI
work remains separate from these v2 and v4 demonstrations.

### Fork replay and acceptance boundary

Run a local Sepolia fork bound to loopback:

```bash
anvil --fork-url https://ethereum-sepolia-rpc.publicnode.com \
  --chain-id 11155111 --host 127.0.0.1 --port 18574
```

Use one of that fork's funded development accounts in the environment, then:

```bash
SEPOLIA_RPC=http://127.0.0.1:18574 DEMO_BROADCAST=1 ./demo_sepolia.sh
```

Never use a public Anvil development key for a funded public-chain wallet.
A local fork shares Sepolia's chain ID, so chain ID alone does **not** establish
that a transaction was published on Sepolia.

Replay on 2026-11-27, library master `16614e1cad120ac8836d6c549f33685cc48491fe`:

- Unmodified wrapper trading path, v2 native ETH input: 1,000,000,000,000,000 wei.
- Receipt status 1, gas used 113,656, local block 12,219,864.
- USDC base-unit balance: 65,200,247 → 110,303,356; received 45,103,109.
- **Local fork hash only:**
  `0x8f5169e7e540933f7943400edd399d84cb43a329b70a12e64ce9e4f1ba333358`.

The v2 public acceptance receipt was supplied by liquid-8 on 2026-12-17:
[Sepolia transaction](https://sepolia.etherscan.io/tx/0xd044639a3f749e671fab966385de8201d80b573fe1e40e5fe73c2522626ee24e),
status 1, block 12,354,012, 0.001 ETH → 39.891926 USDC. The maintainer
confirmed the README demo, installation from current head, and approximately
3 minutes overall setup/review effort on
[uniswap-python/uniswap-python#497](https://github.com/uniswap-python/uniswap-python/issues/497).
The observed repository head was `1a07a699fffc43c7c0eaf5cce06911ce38b7f585`;
this is maintainer-reported source provenance, not on-chain proof of a revision.

For the v4 fork replay, use the same local setup but run `demo_sepolia_v4.sh`.
The fork's source state was block 12,354,265 on 2026-12-17. A fresh account
funded **only locally** completed the script with status 1 and 125,661 gas,
receiving 39.891349 USDC for 0.001 ETH. This is fork verification, **not** a
public v4 acceptance receipt. Chain ID alone cannot distinguish the two.

## Tests and prior dogfood

```bash
python3 -m pytest skills/uniswap-trading/tests/ -q
```

The offline tests cover safety gates, CLI results, exact amount formatting,
the real v4 calldata minimum, v4 raw balances, and both demos' actual CLI
invocations. They also check that the CLI reports a missing broadcast key or
excessive slippage as a JSON safety error on stderr with exit code 2.

The v4 CI jobs run the CLI against local Anvil forks of Ethereum and Arbitrum.
The test requests a quote, previews the same swap and checks the amounts,
slippage minimum and unchanged block height. The subprocess gets only the
local provider and the path to this checkout. To run it from the repository
root, install Anvil and set `PROVIDER` to a mainnet RPC endpoint, then run

```bash
NETWORK=mainnet UNISWAP_VERSION=4 python3 -m pytest -q \
  tests/test_uniswap4.py::test_unipy_v4_quote_and_dry_run
```

Prior dogfood (2026-08-27): Gordon installed the skill and verified mainnet
v3/v4 and Polygon v3 quoting. His corrections are included: human-readable
amounts, deterministic v3-testnet refusal, and double-armed mainnet broadcast.
This establishes trial use; production trading adoption is not claimed.
