Command line interface
======================

Use ``unipy`` to get price quotes and inspect token metadata from the terminal.

For JSON output, balance checks and swap previews, see the :doc:`agent-skill`
guide for the separate ``uniswap_agent.py`` command.

Example usage
-------------

Set ``PROVIDER`` to an Ethereum mainnet RPC URL to try these commands.
Use a token symbol from the built-in database or a contract address.
The docs build runs ``unipy`` with fixed sample data. Your quotes will vary.

Compare the first two commands to see the same quote in DAI and in base
units (``--raw``). The next examples use a token address, select a fee tier,
query a v4 pool, and inspect token metadata.

.. literalinclude:: _build/unipy.txt
   :language: console


Usage
-----

.. click:: uniswap.cli:main
   :prog: unipy
   :nested: full
