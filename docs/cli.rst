Command line interface
======================

Use ``unipy`` to check a price, inspect a token, look up a balance or
preview a swap. Add ``--json`` before any command to use the same result
in a script or an :doc:`agent skill <agent-skill>`.

The expanded CLI requires a newer checkout than PyPI 0.9.2. From the
repository root, install it in your active virtual environment with
``python3 -m pip install .``. Run ``unipy --help`` offline to see the commands.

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

Prices and token metadata
-------------------------

Switch ``PROVIDER`` to an Ethereum mainnet RPC URL for these examples.
Use ``price`` for a single number. By default it quotes one whole input
token. Compare the first two commands to see the same quote in DAI and
in base units (``--raw``). To change the input, use ``--amount 0.001`` for
0.001 tokens or the existing ``--quantity`` option for integer base units.

.. literalinclude:: _build/unipy.txt
   :language: console

Configuration and safety
------------------------

* Select a protocol with ``--version`` before the command. The default is
  ``UNISWAP_VERSION`` or 3. Use v2 or v4 for Sepolia. Only ``price``,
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
