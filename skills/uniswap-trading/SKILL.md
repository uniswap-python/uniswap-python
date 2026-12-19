---
name: uniswap-trading
description: Quote prices and execute Uniswap v2/v3/v4 swaps via uniswap-python. Use when asked to check on-chain token prices, get swap quotes, or trade tokens on Uniswap. Testnet-first — mainnet requires explicit opt-in. Do NOT use for CEX trading, fiat, or chains without Uniswap deployments.
---

# Uniswap Trading

Use `unipy --json` for quotes, balances and swap previews. Transactions
are **dry-run unless `--broadcast` is passed**. Only send a transaction
with explicit user authorization.

## Setup

Install the current [uniswap-python](https://github.com/uniswap-python/uniswap-python)
checkout with `python3 -m pip install .` from its root. Verify that
`unipy --help` lists `quote` and `swap` in the agent's environment.

```bash
export PROVIDER=https://ethereum-sepolia-rpc.publicnode.com  # any JSON-RPC endpoint
```

Only the operator should supply `UNISWAP_AGENT_PRIVATE_KEY` for a broadcast.
Never echo it or write it to disk. Set `UNISWAP_AGENT_ADDRESS` for wallet
balances and sends. Status, quotes and previews need only `PROVIDER`.

## Commands

For a read-only price comparison, use `unipy --json price ETH USDC 0.001`.
Omit the amount for one input token. Unless pinned by `--version` or
`UNISWAP_VERSION`, this checks direct and selected two-hop v2/v3/v4
routes before gas costs. Report the winning version, path and fees.
Never assume `swap` will execute that route. Preview the intended swap
separately before requesting approval.

Use input tokens for `quote` and `swap`. Both `1` and `1.0` mean one token.
When reusing an integer from JSON, pass `--base-units` to avoid scaling it
again. Never round a rejected amount. A fee of `0.3%` can also be written
as `0.003` or `3000` millionths.

```bash
# Connectivity + wallet overview on Sepolia
unipy --json --version 2 status

# Sepolia quote and dry-run: 0.001 native ETH to USDC, no approval needed
unipy --json --version 2 quote ETH USDC 0.001
unipy --json --version 2 swap ETH USDC 0.001

# Check the configured wallet's balance
unipy --json --version 2 balance USDC

# Send only when the user authorizes this testnet transaction and funds the wallet
unipy --json --version 2 swap ETH USDC 0.001 --broadcast

# Uniswap v4 on a supported production network (set PROVIDER accordingly)
# Single-hop; pool identified by fee + tick spacing
unipy --json --version 4 \
    quote WETH USDC 0.01 --fee 0.3% --tick-spacing 60
```

On Sepolia use native `ETH` for this v2 demo. The `WETH` alias names the v3
deployment, which differs from the v2 router's WETH; do not substitute it.
`USDC` resolves automatically. On other chains pass token addresses when an
alias is unavailable.

## Safety rules (enforced by the CLI, exit code 2 on refusal)

1. Broadcasting outside known testnets (Sepolia, Arbitrum/Base/Optimism Sepolia) is
   **double-armed**: it requires BOTH `UNISWAP_AGENT_ALLOW_MAINNET=1` in the
   environment AND `--allow-mainnet` on the specific call. Never set the
   environment arm yourself — that is the human operator's standing decision;
   the flag is your per-call confirmation.
2. Nothing is signed or sent without `--broadcast`.
3. Slippage above 5% is refused (`UNISWAP_AGENT_MAX_SLIPPAGE` to override).
4. v3 `quote`, `swap` and `approve` on known testnets are refused (exit 2). The v3
   contracts are mainnet-hardcoded; use v2 with native ETH for Sepolia.

## Sepolia demo

Run `./demo_sepolia.sh` from this directory for a quote and dry-run. With a
funded, dedicated Sepolia wallet, `DEMO_BROADCAST=1 ./demo_sepolia.sh` sends
one v2 native-ETH swap and checks its mined receipt. See [README.md](README.md)
for the tested deployment, fork replay, and public-testnet acceptance evidence.

For the equivalent synchronous v4 path, run `./demo_sepolia_v4.sh` (dry-run)
or, with explicit authorization and a funded dedicated Sepolia wallet,
`DEMO_BROADCAST=1 ./demo_sepolia_v4.sh`. It uses native ETH → USDC with fee
0.3%, tick spacing 60, and zero hooks; no approval is required. Sepolia's
missing PositionDescriptor is non-critical for this path. Both balance reads
and swapping use `Uniswap4`.

The v3 Sepolia library gaps do not block these paths. Protocol/network
support still depends on the library's contracts and available liquidity;
an accepted chain ID alone does not establish support.

## Interpreting output

With `--json`, results are a single JSON object on stdout. Errors go to
stderr with `error` and `kind` fields. Exit code 2 means invalid usage
(`usage`) or a safety refusal (`safety`). Report refusals to the human.
Exit code 1 indicates a runtime error (`runtime`). Never retry a broadcast
automatically.

JSON amounts are integers in the token's base units (wei for ETH/WETH: 1 ETH =
10^18). Where token decimals are readable on-chain, outputs also carry
advisory `<field>_human` (decimal string) and `decimals_<field>` companions —
prefer those when showing humans, but treat the integer fields as the source
of truth (the human fields are omitted when a decimals lookup fails).

A broadcast result contains a submitted hash, not proof of success. Check the
receipt on the same chain before reporting completion or retrying. A receipt
timeout means pending/unknown; do not send a second swap automatically.

For v2/v3, `estimated_min_out` is advisory: the library requotes when it
builds the swap. For v4, `min_out` is passed to the transaction with no second
slippage reduction.

An approval response with `status: submitted` is not confirmed success. v4
returns the final Permit2 transaction hash; inspect its receipt and both the
ERC-20-to-Permit2 and Permit2-to-router allowances before trading. v2/v3
return `approved: true` only after a successful mined receipt; a reverted
approval exits nonzero and includes its transaction hash in the error.
