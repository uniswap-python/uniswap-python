Command line interface
======================

Use ``unipy`` to check a price, inspect a token, look up a balance or
preview a swap. Add ``--json`` before any command to use the same result
in a script or an :doc:`agent skill <agent-skill>`.

The expanded CLI requires a newer checkout than PyPI 0.9.2. From the
repository root, install it in your active virtual environment with
``python3 -m pip install .``. Run ``unipy --help`` offline to see the commands.

Find a price
------------

Set ``PROVIDER`` to an Ethereum mainnet RPC endpoint. Run ``unipy price ETH USDC``
for the estimated USDC output of one ETH. Add an amount to quote a different
trade size. The result includes pool fees and price impact. A one-token
quote is only an approximation of the spot price.

.. literalinclude:: _build/routes.txt
   :language: console

With no version or fee set, ``price`` compares exact-input quotes at the same
block and prints the largest output before gas. The examples use fixed
sample data. Use ``--json`` to see the winning version, block, token path,
fees in millionths and, for v4, tick spacings.

* The search checks direct v2 pools and standard 0.01%, 0.05%, 0.3% and
  1% tiers on v3 and v4. V4 uses standard tick spacing and zero hooks.
* It also tries a two-hop path through the wrapped native token on v2/v3
  or native currency on v4. If that token is an endpoint, it tries USDC
  on Ethereum, Arbitrum, Base, Optimism and Unichain unless USDC is already
  in the pair. For each protocol it takes the highest-output first leg
  and quotes the full path at each final fee tier.
* ``--version`` or ``UNISWAP_VERSION`` limits the search to one protocol.
  ``--fee`` selects direct pools at that tier. To query one pool, set
  both, for example ``unipy --version 3 price ETH USDC --fee 0.05%``.
* The search skips reverting pools and prefers fewer hops on ties.
  It does not split trades, mix protocols or subtract gas costs. Each
  route adds RPC calls, so a pinned lookup is faster.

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

Only ``price`` searches routes. ``quote`` and ``swap`` still use the selected
protocol and their own defaults (v3, 0.3% fee, tick spacing 60 on v4).
They do not automatically execute the route shown by ``price``.
The :ref:`Universal Router example <universal-router-routes>` shows how
to inspect a route in Python and prepare its swap parameters.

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
v2 demo. The WETH shortcut points to a different deployment.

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
  overrides ``UNISWAP_VERSION``. Other than ``price``, commands default to v3. Use v2 or v4 for Sepolia. Only ``price``,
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
  On v4 the swap uses the previewed minimum for that invocation. On v2
  and v3 the library requests another quote when executing the swap.

With ``--json``, read one object from stdout on success. On failure check
stderr for ``error`` and ``kind``. Exit code 2 indicates incorrect usage or
a safety refusal. Exit code 1 indicates a runtime error. Always check
the transaction receipt before retrying a broadcast.

Command reference
-----------------

.. click:: uniswap.cli:main
   :prog: unipy
   :nested: full
