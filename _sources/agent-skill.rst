AI agent skill
==============

The `uniswap-trading skill <https://github.com/uniswap-python/uniswap-python/blob/master/skills/uniswap-trading/README.md>`_
teaches agents to use :doc:`unipy <cli>` to get quotes, check balances and preview swaps. Try a dry run
on Ethereum Sepolia first. You only need Python 3.12 or later, Git, Bash
and network access. No wallet or private key is required.

Try a swap preview
------------------

The repository includes two demo scripts that call ``unipy --json``.
In a Bash shell, clone the repository and install the library in a virtual
environment. If you already have a checkout, start in its root directory
and skip the first two commands.

.. code-block:: bash

   git clone https://github.com/uniswap-python/uniswap-python.git
   cd uniswap-python
   python3 -m venv .venv
   source .venv/bin/activate
   python3 -m pip install .
   DEMO_BROADCAST=0 ./skills/uniswap-trading/demo_sepolia_v4.sh

The demo checks Sepolia's chain ID (11155111), quotes 0.001 testnet ETH
in USDC and prints a swap plan. Look for ``"broadcast": false`` in the
plan. The demo does not need the ``PositionDescriptor`` contract missing
on Sepolia.

To try the same trade through v2, run this from the same directory.

.. code-block:: bash

   DEMO_BROADCAST=0 ./skills/uniswap-trading/demo_sepolia.sh

Connect an agent
----------------

Make sure the agent can run ``unipy --help`` in its environment. If it
supports ``SKILL.md``, copy or symlink ``skills/uniswap-trading`` into its
skills directory. Any agent that can run commands and read JSON can
also use ``unipy --json`` directly.

See :doc:`cli` for the generated Sepolia quote and swap preview, including
the exact JSON fields and exit codes. The
`skill instructions <https://github.com/uniswap-python/uniswap-python/blob/master/skills/uniswap-trading/SKILL.md>`_
cover authorization, network restrictions and how to check receipts.
