Command line interface
======================

Use ``unipy`` to check a price, inspect a token, look up a balance or
preview a swap. Add ``--json`` before any command to use the same result
in a script or an :doc:`agent skill <agent-skill>`.

These examples use the CLI introduced in 0.10.0. To try it from a source
checkout, run ``python3 -m pip install .`` in a virtual environment.
Run ``unipy --help`` offline to see the commands.

Find a price
------------

Set ``PROVIDER`` to an Ethereum mainnet RPC endpoint. Run ``unipy price ETH USDC``
for the estimated USDC output of one ETH. Add an amount to quote a different
trade size. The result includes pool fees and price impact. A one-token
quote is only an approximation of the spot price.

.. literalinclude:: _build/routes.txt
   :language: console

The three commands share one search. With no version or fee set, each
compares exact-input quotes at one block and picks the largest output before
gas. Use ``price`` for a number, ``quote`` to inspect the route and ``swap``
to preview the transaction. Separate calls can observe different blocks. The examples use fixed
sample data. Use ``--json`` to see the winning version, block, token path,
fees in millionths and, for v4, tick spacings.

* The search checks direct v2 pools and standard 0.01%, 0.05%, 0.3% and
  1% tiers on v3 and v4. V4 uses standard tick spacing and zero hooks.
* It also tries a two-hop path through the wrapped native token on v2/v3
  or native currency on v4. If that token is an endpoint, it tries USDC
  on Ethereum, Arbitrum, Base, Optimism and Unichain unless USDC is already
  in the pair. For each protocol it takes the highest-output first leg
  and quotes the full path at each final fee tier in gross mode.
* ``--version`` or ``UNISWAP_VERSION`` limits the search to one protocol.
  ``--fee`` selects direct pools at that tier. To query one pool, set
  both, for example ``unipy --version 3 price ETH USDC --fee 0.05%``.
* The search skips reverting pools and prefers fewer hops on ties.
  It does not split trades or mix protocols. HTTP providers receive groups
  of up to ten independent quote calls at the same block. The router retries
  serially for JSON-RPC errors -32600 and -32601. Use ``--no-batch``
  on providers that reject JSON-RPC batches or require custom middleware.

Ranking routes after gas
~~~~~~~~~~~~~~~~~~~~~~~~

Use ``unipy quote ETH USDC 0.001 --gas-aware`` to rank by estimated output
after execution gas. This can favor a cheaper route with a slightly smaller
gross output. The search compares every first and second fee combination
for each supported two-hop path. More comparisons cost more RPC calls.

``price``, ``quote`` and ``swap`` accept the same flags. The default ranks by
gross output. With either ranking, ``price`` prints the selected pool output.
In JSON, ``amount_out_after_gas`` deducts ``gas_cost_out`` in output base units.
It may be negative. The swap minimum still applies to the gross output.
Use the same options to confirm a preview.

The example below fixes the gas price at 1 gwei for ranking. Compare it
with the preceding 0.001 ETH example. These are generated sample quotes.

.. literalinclude:: _build/gas.txt
   :language: console

* The model uses the quote block's base fee plus median priority fee from
  ``eth_feeHistory``. ``--gas-price-gwei`` supplies a rate and implies
  ``--gas-aware``. It does not override the signing client's gas settings.
* V2 uses 155,000 gas plus 60,000 for a second hop. V3 and v4 add 75,000
  and 90,000 gas respectively to the on-chain quoter's pool estimates.
  These are heuristics based on Ethereum fork simulations. Wallet state,
  token behavior and deployments can change execution cost. Approvals
  and L2 data fees are excluded.
* Native and wrapped native output use a one-to-one conversion. For other
  tokens the router uses the best direct quote for 0.01 native currency
  at the same block among the active clients. It rounds gas costs up.
  Missing conversion liquidity fails the lookup. A thin pool may distort
  this estimate. It is not a price oracle.

Benchmarking against Uniswap
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Set ``PROVIDER`` to an RPC URL after installing the checkout. The default
benchmark compares serial, batched and gas-aware routing at a single block
per case. It needs no Uniswap API key or wallet. Use Ethereum, Arbitrum,
Base, Optimism or Unichain. Pass ``--block`` to pick a historical block.

.. code-block:: bash

   python scripts/benchmark_routing.py --case ETH USDC 0.01 --repeat 3

For a reproducible comparison against Uniswap's
`published quote <https://trade-api.gateway.uniswap.org/v1/api.json>`_
(``QuoteSuccess200``), use an Ethereum archive RPC. The script replays
0.00002516 WBTC to ETH at block 22483653 against a bundled reference.
It reports the reference source and omits API latency for this replay.

.. code-block:: bash

   python scripts/benchmark_routing.py --replay

Optionally request fresh
`Uniswap quotes <https://developers.uniswap.org/docs/api-reference/aggregator_quote>`_
with ``--live-api`` and ``UNISWAP_API_KEY`` in the environment. This mode
requests BEST_PRICE for exact input on v2/v3/v4 without hooks using a
placeholder swapper. Local routes use the block returned by the API.

.. code-block:: bash

   python scripts/benchmark_routing.py --live-api --case USDC ETH 100

Each JSON line records one case. Serial and batched gross quotes must agree.
Compare ``ms`` (elapsed milliseconds), ``requests`` (provider dispatches),
``rpc_calls`` (individual RPC operations), paths and gas. Timing excludes
initial case setup. Repetitions alternate the order of local modes.

For API comparisons, ``gross_delta`` and ``gas_aware_gross_delta`` subtract
the API's gross output from each local winner's gross output in base units.
``net_delta`` compares the gas-aware route with the API after subtracting
each side's own gas estimate. It is null if the API omits ``gasFeeQuote``.
Different gas models can produce a difference even on identical routes.
The API can also search additional paths and split orders.

Migrating from 0.9.2
~~~~~~~~~~~~~~~~~~~~

The output of ``price`` is still a number. The pool behind it can change.
To reproduce the previous v3 default, use
``unipy --version 3 price ETH USDC --fee 0.3%``. Setting only the version
still compares fees and routes. With v2, the old token-to-token lookup
usually went through WETH. The search also considers a direct pair.
Use an explicit Python path to require a particular intermediate token.
For v1 and v2, remove any fee other than 0.3%. These versions previously
ignored the requested fee. An unsupported fee now raises an error.

The ``--quantity`` option still takes integer base units. The new positional
amount is in tokens. The ``tokendb --metadata`` text output now uses hexadecimal
addresses. For scripts, use ``unipy --json tokendb --metadata``.

For the Python equivalent, see the
:ref:`Universal Router example <universal-router-routes>`.

Quotes and swap previews
------------------------

Set ``PROVIDER`` to a JSON-RPC endpoint. Try these commands on Sepolia
without a wallet or private key.

.. code-block:: bash

   export PROVIDER=https://ethereum-sepolia-rpc.publicnode.com

Use ``quote`` to see how much USDC you could get for 0.001 ETH. The docs
build runs the commands with fixed sample data, so live quotes will vary.

.. literalinclude:: _build/preview.txt
   :language: console

Both ``quote`` and ``swap`` take amounts in input tokens. For ETH, ``1``
and ``1.0`` both mean one ETH. Pass ``--base-units`` to enter an integer
in the smallest unit instead. For example, ``1 --base-units`` means one
wei. The CLI rejects amounts that would require rounding.

Specify the pool fee as a percentage (``0.3%``), a decimal fraction
(``0.003``) or an integer in millionths (``3000``). All three select the
same fee. On v4 the tick spacing also identifies the pool.

Add ``--json`` to get the same quote as structured data. The ``swap``
preview also shows the minimum output after 1% slippage.

.. literalinclude:: _build/agent.txt
   :language: console

For ``quote``, ``balance``, ``swap`` and ``approve``, use ETH, WETH or USDC
on Ethereum mainnet and Sepolia, or DAI on mainnet. For other tokens
and networks, pass the contract address. Use native ETH for the Sepolia
v2 demo. Use ``--base-units`` with a positional amount on any of the three
commands to supply an exact integer quantity.

Reviewing a swap
~~~~~~~~~~~~~~~~

Set ``UNISWAP_AGENT_ADDRESS`` before previewing a swap you intend to send.
Check the wallet, chain, router, input, path, fees and ``min_out``. A preview
without a wallet is useful for exploration. Generate a fresh one with the
wallet set before sending.

After review, repeat the same swap command with ``--broadcast --confirm PREVIEW_ID``,
using the ``preview_id`` from that preview. The CLI repeats the search at
the original block and checks that the plan matches. It rejects a block more
than five minutes old, a changed plan or a different signing wallet. If your
RPC cannot read recent historical state, try a fresh preview on another RPC.
The ID identifies a plan and can be reused during that window. Never resubmit
a transaction without checking the original receipt.

The preview minimum covers token output. Network gas is separate. At send
time the Universal Router client uses the RPC priority fee and a maximum
fee of twice the current base fee plus that tip. On networks without a
base fee, it uses the RPC gas price.

Swaps use the Universal Router for v2, v3 and v4. Sepolia v2 uses its own
v2 router. Native input needs no approval. For ERC-20 input, check allowances
for the router shown in the preview. Use ``--version 4 approve`` for Permit2
and the Universal Router even when the winning pools are v2 or v3.
For Sepolia v2 use ``--version 2 approve``. Approvals are separate transactions.


Pinned prices and token metadata
--------------------------------

Switch ``PROVIDER`` to an Ethereum mainnet RPC URL for these examples.
Use ``price`` for a single number. By default it quotes one whole input
token. Compare the first two commands to see the same quote in DAI and
in base units (``--raw``). To change the input, use ``--amount 0.001`` for
0.001 tokens or the existing ``--quantity`` option for integer base units.

.. literalinclude:: _build/unipy.txt
   :language: console

Configuration and safety
------------------------

* Select a protocol with ``--version`` before the command. An explicit version
  overrides ``UNISWAP_VERSION``. On Sepolia, automatic routing considers
  v2 and v4. Commands outside the route search default to v3. Only ``price``,
  ``token`` and ``tokendb`` support v1.
* ``UNISWAP_AGENT_RPC`` is a fallback for ``PROVIDER``. Only ``price``,
  ``token`` and ``tokendb`` also look for ``PROVIDER`` in a ``.env`` file.
* Set ``UNISWAP_AGENT_ADDRESS`` to check a wallet balance. Keep private
  keys out of command arguments and shell history.
* ``swap`` and ``approve`` only preview by default. Sending requires
  ``--broadcast`` and ``UNISWAP_AGENT_PRIVATE_KEY`` in the environment.
  Outside the recognized testnets, sending also requires both
  ``UNISWAP_AGENT_ALLOW_MAINNET=1`` and ``--allow-mainnet`` on that call.
* The default slippage ceiling is 5% (``UNISWAP_AGENT_MAX_SLIPPAGE=0.05``).
  For every protocol, the CLI encodes the reviewed minimum in base units.
  A swap with a minimum that rounds down to zero is refused.

With ``--json``, read one object from stdout on success. On failure check
stderr for ``error`` and ``kind``. Exit code 2 indicates incorrect usage or
a safety refusal. Exit code 1 indicates a runtime error. Always check
the transaction receipt before retrying a broadcast.

Command reference
-----------------

.. click:: uniswap.cli:main
   :prog: unipy
   :nested: full
