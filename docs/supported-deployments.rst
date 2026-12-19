Supported deployments
=====================

Choose an RPC endpoint for your network. The client looks up contract
addresses using the network ID returned by the provider. Use
:class:`~uniswap.Uniswap` or :class:`~uniswap.AsyncUniswap` with
``version=1``, ``2`` or ``3``. For v4 pools and UniversalRouter swaps, use
:class:`~uniswap.Uniswap4` or :class:`~uniswap.AsyncUniswap4`.
See the :doc:`v4` guide for setup and the :ref:`universal-router-routes`
example for routing through v2 or v3 pools.

Network coverage
----------------

The table shows which networks the fork tests cover. **Partial** means
the v4 suite skips some quote and swap tests. **No** means the test matrix
omits that combination. Check that the pools on your route have liquidity
before trading.

.. csv-table::
   :header: "Network", "Chain ID", "v2", "v3", "v4"
   :widths: 32, 20, 14, 14, 20

   Ethereum, 1, Yes, Yes, Yes
   Arbitrum One, 42161, Yes, Yes, Yes
   Avalanche, 43114, No, Yes, Yes
   Base, 8453, Yes, Yes, Yes
   BNB Chain, 56, Yes, Yes, Yes
   Celo, 42220, No, Yes, Yes
   Ink, 57073, Yes, Yes, Yes
   MegaETH, 4326, No, No, Partial
   Monad, 143, Yes, Yes, Yes
   Optimism, 10, Yes, Yes, Yes
   Polygon, 137, Yes, Yes, Yes
   Robinhood, 4663, Yes, Yes, Yes
   Soneium, 1868, No, No, Yes
   Unichain, 130, Yes, Yes, Yes
   World Chain, 480, No, Yes, Yes
   X Layer, 196, No, Yes, Partial
   Zora, 7777777, Yes, Yes, Partial

The `contract address maps <https://github.com/uniswap-python/uniswap-python/blob/master/uniswap/constants.py>`_
also include v4 entries for Arc (5042), Elysium (99901), HyperEVM (999)
and Tempo (4217). These networks are outside the fork test matrix.
For legacy v1, the library includes the Ethereum mainnet factory.

See :doc:`tests` for the fork tests behind the network coverage table.

Sepolia testnet
---------------

The `agent skill README <https://github.com/uniswap-python/uniswap-python/blob/master/skills/uniswap-trading/README.md>`_
walks through v2 and v4 swaps on Ethereum Sepolia (11155111). Both demos
default to a dry run. The v4 client warns about the missing
``PositionDescriptor`` on Sepolia. The demo can quote and swap without it.

Using forks and other chains
-----------------------------

For ABI-compatible forks on recognized networks, the v1 and v2 clients
accept ``factory_contract_addr``. The v2 client also accepts
``router_contract_addr``. Check the addresses and ABI on your target chain.
Forks such as SushiSwap, Honeyswap and PancakeSwap are outside the
coverage shown above.
