.. image:: _static/logo.png
  :width: 64
  :alt: uniswap-python logo
  :align: right


uniswap-python
==============

.. image:: https://img.shields.io/github/stars/uniswap-python/uniswap-python?style=social
   :target: https://github.com/uniswap-python/uniswap-python
   :alt: GitHub Repo stars
.. image:: https://img.shields.io/twitter/follow/UniswapPython?label=Follow&style=social
   :target: https://twitter.com/UniswapPython
   :alt: Twitter follow


Use uniswap-python to get quotes, trade tokens and manage liquidity.

Python guides
-------------

* :doc:`getting-started` covers installation and your first price quote.
* See :doc:`examples` for v2 and v3 swaps and multi-hop routes with UniversalRouter.
* The :doc:`v4` guide covers pool keys, quotes, swaps and liquidity positions.

Reference
---------

* Browse the synchronous and asynchronous clients in the :doc:`api`.
* Check :doc:`supported-deployments` for protocol versions by network.
* See :doc:`tests` for details on how we test each network on a local fork.

Tools
-----

* Use ``unipy`` to check prices, inspect tokens and preview swaps from the :doc:`command line <cli>`.
* Use the :doc:`agent-skill` to preview a swap on Sepolia without a wallet
  and read the JSON output.

.. _indices-and-tables:

Indices and search
------------------

* :ref:`genindex`
* :ref:`modindex`
* :ref:`search`

.. toctree::
   :hidden:
   :caption: Python guides

   getting-started
   examples
   v4

.. toctree::
   :hidden:
   :caption: Reference

   api
   supported-deployments
   tests

.. toctree::
   :hidden:
   :caption: Tools

   cli
   agent-skill
