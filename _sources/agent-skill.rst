AI agent skill
==============

The `uniswap-trading skill <https://github.com/uniswap-python/uniswap-python/blob/master/skills/uniswap-trading/README.md>`_
lets an agent get quotes, check balances and preview swaps. Try a dry run
on Ethereum Sepolia first. You only need Python 3.12 or later, Git, Bash
and network access. No wallet or private key is required.

Try a swap preview
------------------

The skill scripts ship in the repository, separately from the PyPI wheel.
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
plan. A warning about the missing ``PositionDescriptor`` on Sepolia is
expected. The demo does not need that contract.

To try the same trade through v2, run this from the same directory.

.. code-block:: bash

   DEMO_BROADCAST=0 ./skills/uniswap-trading/demo_sepolia.sh

Connect an agent
----------------

* For **Claude Code**, copy or symlink the entire ``skills/uniswap-trading``
  directory to ``.claude/skills/uniswap-trading`` in your project.
* For **gptme**, add the skill directory to your configured lessons or skills path.
* For **other agents**, run the CLI as a subprocess with ``--json``. Read the
  JSON object from standard output and diagnostics from standard error.

JSON examples
-------------

From the repository root, activate the Python environment where you
installed the library and select a Sepolia RPC endpoint.

.. code-block:: bash

   export PROVIDER=https://ethereum-sepolia-rpc.publicnode.com

The first command quotes 0.001 ETH (10¹⁵ wei) in USDC. The second previews
the swap and calculates the minimum output after slippage. These examples
run the agent CLI with a fixed sample quote during the docs build. Live
quotes will vary.

.. literalinclude:: _build/agent.txt
   :language: console

The CLI requires ``--broadcast`` to sign and send a transaction.
See the `skill instructions <https://github.com/uniswap-python/uniswap-python/blob/master/skills/uniswap-trading/SKILL.md>`_
for the command reference, network restrictions and additional mainnet
safeguards.
