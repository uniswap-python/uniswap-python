Cross-chain tests
=================

See :doc:`supported-deployments` for the network matrix and coverage limits.
The integration tests use Anvil to fork the selected network locally.

The `regular test workflow <https://github.com/uniswap-python/uniswap-python/blob/master/.github/workflows/test.yml>`_
runs v2, v3 and v4 on Ethereum mainnet and v4 on Arbitrum One.
The manual workflows extend this coverage to the other networks in the table.

* `v2 and v3 cross-chain tests <https://github.com/uniswap-python/uniswap-python/blob/master/.github/workflows/pre-commit_v2_3.yml>`_
* `v4 cross-chain tests <https://github.com/uniswap-python/uniswap-python/blob/master/.github/workflows/pre-commit_v4.yml>`_
