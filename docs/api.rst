API Reference
=============

.. automodule:: uniswap

Uniswap class
-------------

.. autoclass:: Uniswap
   :members:


AsyncUniswap class
------------------

Async version of :class:`~uniswap.Uniswap` with the same methods as coroutines.

.. autoclass:: AsyncUniswap
   :members:


Uniswap4 class
--------------

.. autoclass:: Uniswap4
   :members:


AsyncUniswap4 class
-------------------

Async version of :class:`~uniswap.Uniswap4` with the same methods as coroutines.

.. autoclass:: AsyncUniswap4
   :members:


Pools cache classes
-------------------
.. automodule:: uniswap.util

.. autoclass:: V4pools
   :members:

.. autoclass:: AsyncV4pools
   :members:

Types
-----

.. automodule:: uniswap.types
   :members:

Token class
-----------

.. automodule:: uniswap.token

.. autoclass:: BaseToken
   :members:

.. autoclass:: ERC20Token
   :inherited-members:
   :members:

Exceptions
----------

.. automodule:: uniswap.exceptions

.. autoexception:: InvalidToken

.. autoexception:: InsufficientBalance

.. autoexception:: InvalidFeeTier
