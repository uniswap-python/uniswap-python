Examples
========

For v4 pools, see the :doc:`v4` guide. For a v4 client trading through
v2 or v3 pools, see :ref:`universal-router-routes` below.

.. contents:: Table of contents
    :local:
    :depth: 2

Uniswap v2
----------

Initialization
``````````````

.. code:: python

    from uniswap import Uniswap

    ETH = "0x0000000000000000000000000000000000000000"
    USDC = "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48"
    DAI  = "0x6B175474E89094C44Da98b954EedeAC495271d0F"

    uni = Uniswap(
        address="0xYOUR_ADDRESS",
        private_key="0xYOUR_PRIVATE_KEY",  # or None for read-only
        version=2,
        provider="https://mainnet.infura.io/v3/YOUR_PROJECT_ID",
    )

Getting prices
``````````````

.. code:: python

    ONE_ETH = 10**18

    # How much USDC do I get for 1 ETH?
    usdc_out = uni.get_price_input(ETH, USDC, ONE_ETH)
    print(f"1 ETH → {usdc_out / 10**6:.2f} USDC")

    # How much ETH do I need to buy exactly 1000 USDC?
    eth_needed = uni.get_price_output(ETH, USDC, 1000 * 10**6)
    print(f"ETH needed for 1000 USDC: {eth_needed / ONE_ETH:.4f}")

Making swaps
````````````

.. code:: python

    # Sell 0.1 ETH, receive USDC (exact input)
    tx = uni.make_trade(ETH, USDC, ONE_ETH // 10)

    # Buy exactly 100 USDC, pay in ETH (exact output)
    tx = uni.make_trade_output(ETH, USDC, 100 * 10**6)

    # Sell ETH → DAI with a custom recipient
    tx = uni.make_trade(ETH, DAI, ONE_ETH // 10, recipient="0xSOME_OTHER_ADDRESS")

Multi-hop swaps
```````````````

To quote a two-hop v2 trade, include the intermediate token in ``route``:

.. code:: python

    from uniswap.constants import WETH9_ADDRESS

    WBTC = "0x2260FAC5E5542a773Aa44fBCfeDf7C193bc2C599"

    # ETH → USDC → WBTC
    wbtc_out = uni.get_price_input(
        ETH, WBTC, ONE_ETH // 10, route=[WETH9_ADDRESS, USDC, WBTC],
    )

Uniswap v3
----------

v3 adds concentrated liquidity pools at multiple fee tiers. Always specify
``fee`` to select the pool — the right tier depends on the pair's volatility.

Initialize the v3 client
````````````````````````

.. code:: python

    from uniswap import Uniswap

    ETH = "0x0000000000000000000000000000000000000000"
    USDC = "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48"
    WBTC = "0x2260FAC5E5542a773Aa44fBCfeDf7C193bc2C599"
    DAI  = "0x6B175474E89094C44Da98b954EedeAC495271d0F"

    uni = Uniswap(
        address="0xYOUR_ADDRESS",
        private_key="0xYOUR_PRIVATE_KEY",
        version=3,
        provider="https://mainnet.infura.io/v3/YOUR_PROJECT_ID",
    )

Fee tiers
`````````

Common v3 fee tiers:

- ``500`` — 0.05% (stablecoin pairs, e.g. USDC/USDT)
- ``3000`` — 0.30% (most pairs, e.g. ETH/USDC)
- ``10000`` — 1.00% (exotic/volatile pairs)

Getting v3 prices
`````````````````

.. code:: python

    ONE_ETH = 10**18

    # Quote using the 0.30% ETH/USDC pool
    usdc_out = uni.get_price_input(ETH, USDC, ONE_ETH, fee=3000)
    print(f"1 ETH → {usdc_out / 10**6:.2f} USDC (0.30% pool)")

    # Compare with the 0.05% pool (better rate for large trades)
    usdc_out_low = uni.get_price_input(ETH, USDC, ONE_ETH, fee=500)
    print(f"1 ETH → {usdc_out_low / 10**6:.2f} USDC (0.05% pool)")

    # Exact output quote
    eth_needed = uni.get_price_output(ETH, USDC, 1000 * 10**6, fee=500)

Making v3 swaps
```````````````

.. code:: python

    # Sell 0.1 ETH for USDC via the 0.05% pool
    tx = uni.make_trade(ETH, USDC, ONE_ETH // 10, fee=500)

    # Buy exactly 100 USDC, paying in ETH
    tx = uni.make_trade_output(ETH, USDC, 100 * 10**6, fee=500)

Multi-hop swaps on v3
`````````````````````

For a custom v3 quote, pass the token path in ``route`` and one fee per
hop in ``fees``. The client also requires the ``fee`` argument. See the
:ref:`universal-router-routes` example for an ETH → USDC → DAI quote
and a swap through both pools in one transaction.

Liquidity management (v3)
`````````````````````````

.. code:: python

    from uniswap.util import default_tick_range

    ETH = "0x0000000000000000000000000000000000000000"
    USDC = "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48"
    ONE_ETH = 10**18

    # Get the pool contract instance
    pool = uni.get_pool_instance(ETH, USDC, fee=500)

    # Sensible full-range tick bounds for this fee tier
    tick_lower, tick_upper = default_tick_range(fee=500)

    # Mint a liquidity position (returns TxReceipt)
    receipt = uni.mint_liquidity(
        pool,
        amount0=ONE_ETH // 10,
        amount1=340 * 10**6,
        tick_lower=tick_lower,
        tick_upper=tick_upper,
        deadline=2**64,
    )
    assert receipt["status"]

    # Get your token IDs (ERC-721 NFTs representing positions)
    positions = uni.get_liquidity_positions()
    token_id = positions[0]

    # Close the position (collects fees + withdraws liquidity in one call)
    receipt = uni.close_position(token_id, deadline=2**64)

.. _universal-router-routes:

Uniswap v4 client with UniversalRouter
--------------------------------------

Automatic route selection
`````````````````````````

Use :func:`~uniswap.find_route` to compare exact-input quotes. The following
example asks for the output of 0.001 ETH on Ethereum mainnet. It requires
an RPC endpoint and no wallet. Quantities in Python are integer base units.

.. code:: python

    import os
    from web3 import Web3
    from uniswap import find_route
    from uniswap.constants import ETH_ADDRESS
    from uniswap.tokens import tokens_mainnet

    w3 = Web3(Web3.HTTPProvider(os.environ["PROVIDER"]))
    quote = find_route(w3, ETH_ADDRESS, tokens_mainnet["USDC"], 10**15)
    print(quote.version, quote.path, quote.fees, quote.amount_out)
    print(quote.chain_id, quote.block_number)

    # After reviewing a fresh quote and the signing client's slippage setting:
    # params = quote.swap_kwargs(uni4)
    # tx_hash = uni4.make_swap_input(**params)  # signs and sends

The search uses the same direct and two-hop candidates as :doc:`cli`.
It compares output before gas at a single block. Pass ``version=3, fee=500``
to restrict the search to one direct v3 pool. Pass ``gas_aware=True`` to
rank by ``quote.amount_out_after_gas``, or ``gas_price_wei=10**9`` to rank
at a fixed 1 gwei. ``quote.amount_out`` always gives the gross output.
Set ``batch=False`` for serial calls and ``block_number`` for historical
comparisons. A quote does not verify
balances, allowances or router deployment compatibility.

``swap_kwargs`` prepares the chosen route for a synchronous
:class:`~uniswap.Uniswap4` client on the same chain. It preserves native
endpoints, checks wrapped currency for legacy pools and passes the quoted
output as ``qtycap``. The signing client applies its slippage tolerance.
No other route is selected if execution fails. On Sepolia, v2 quotes use a
separate router and cannot be passed to ``swap_kwargs``. The CLI handles
that deployment directly.

Explicit routes
```````````````

Use :meth:`~uniswap.Uniswap4.make_swap_input` to swap ETH → USDC → DAI in
one transaction on Ethereum mainnet. Pass the token path in ``route_legacy``.
Choose either v2 or v3 for both hops.
For v2, omit ``fees_legacy`` or set it to ``None``. For v3, pass one fee
per hop (500 for 0.05%, 100 for 0.01%). For native v4 pools, use
``route`` with :class:`~uniswap.types.PoolKey` objects instead.

Set ``PROVIDER`` to a mainnet RPC URL. This example only quotes the trade.
The quote uses WETH in the pool path. The swap uses the native ETH address
so the router wraps the input.

.. code:: python

    from uniswap import Uniswap, Uniswap4
    from uniswap.constants import ETH_ADDRESS, WETH9_ADDRESS

    USDC = "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48"
    DAI = "0x6B175474E89094C44Da98b954EedeAC495271d0F"
    qty = 10**16  # 0.01 ETH in wei
    version = 3  # change to 2 for v2 pools
    fees = [500, 100] if version == 3 else None
    quoter = Uniswap(address=None, private_key=None, version=version)
    expected = quoter.get_price_input(
        ETH_ADDRESS, DAI, qty, route=[WETH9_ADDRESS, USDC, DAI],
        fee=fees[0] if fees else None, fees=fees,
    )
    print("Expected DAI in base units:", expected)

    # With a funded, signing Uniswap4 client on the same network:
    # uni4 = Uniswap4(address=address, private_key=private_key)
    # tx = uni4.make_swap_input(
    #     ETH_ADDRESS, DAI, qty, qtycap=expected,
    #     route_legacy=[ETH_ADDRESS, USDC, DAI], fees_legacy=fees,
    # )

The commented swap sends a transaction. Review a fresh quote and the
client's ``max_slippage`` before submitting. Pass the quoted output as
``qtycap``. The client applies the slippage tolerance when building the swap.

For a dry run on a testnet, follow the Sepolia demos in the
`agent skill README <https://github.com/uniswap-python/uniswap-python/blob/master/skills/uniswap-trading/README.md>`_.
