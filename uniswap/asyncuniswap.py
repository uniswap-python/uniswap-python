import asyncio
import logging
import os
import time
from collections import namedtuple
from collections.abc import Iterable, Sequence
from typing import (
    Any,
)

from eth_typing.evm import Address, ChecksumAddress
from hexbytes import HexBytes
from web3 import AsyncWeb3, Web3
from web3._utils.abi import map_abi_data
from web3._utils.normalizers import BASE_RETURN_NORMALIZERS
from web3.contract import AsyncContract
from web3.contract.async_contract import AsyncContractFunction
from web3.exceptions import BadFunctionCallOutput, ContractLogicError
from web3.types import (
    Nonce,
    TxParams,
    TxReceipt,
    Wei,
)

from .constants import (
    ETH_ADDRESS,
    MAX_UINT_128,
    WETH9_ADDRESS,
    _factory_contract_addresses_v1,
    _factory_contract_addresses_v2,
    _factory_contract_addresses_v3,
    _multicall2_contract_addresses_v3,
    _netid_to_name,
    _positionManager_contract_addresses_v3,
    _quoter_contract_addresses_v3,
    _router_contract_addresses_v2,
    _router_contract_addresses_v3,
    _tick_bitmap_range,
    _tick_spacing,
)
from .exceptions import InsufficientBalance, InvalidToken
from .fee import validate_fee_tier
from .token import ERC20Token
from .tokens import get_tokens
from .types import AddressLike
from .util import (
    _addr_to_str,
    _load_abi,
    _str_to_addr,
    _validate_address,
    chunks,
    default_tick_range,
    encode_sqrt_ratioX96,
    encode_v3_path,
    get_min_tick,
    is_same_address,
    nearest_tick,
    realised_fee_percentage,
)

logger = logging.getLogger(__name__)


class AsyncUniswap:
    """
    Wrapper around Uniswap contracts.
    """

    address: AddressLike
    version: int

    w3: AsyncWeb3
    netid: int
    netname: str

    default_slippage: float
    use_estimate_gas: bool

    def __init__(
        self,
        address: AddressLike | str | None,
        private_key: str | None,
        provider: str | None = None,
        web3: AsyncWeb3 | None = None,
        version: int = 3,
        default_slippage: float = 0.01,
        use_estimate_gas: bool = True,
        # use_eip1559: bool = True,
        factory_contract_addr: str | None = None,
        router_contract_addr: str | None = None,
        enable_caching: bool = False,
    ) -> None:
        """
        :param address: The public address of the ETH wallet to use.
        :param private_key: The private key of the ETH wallet to use.
        :param provider: Can be optionally set to a Web3 provider URI. If none set, will fall back to the PROVIDER environment variable, or web3 if set.
        :param web3: Can be optionally set to a custom Web3 instance.
        :param version: Which version of the Uniswap contracts to use.
        :param default_slippage: Default slippage for a trade, as a float (0.01 is 1%). WARNING: slippage is untested.
        :param use_estimate_gas: Estimate gas for each transaction (with a 20% margin). If False, use a fixed 900k gas limit. Defaults to True.
        :param factory_contract_addr: Can be optionally set to override the address of the factory contract (v1 and v2 only; ignored for v3).
        :param router_contract_addr: Can be optionally set to override the address of the router contract (v2 only).
        :param enable_caching: Optionally enables middleware caching RPC method calls.
        """
        self.address = _str_to_addr(
            address or "0x0000000000000000000000000000000000000000"
        )
        self.private_key = (
            private_key
            or "0x0000000000000000000000000000000000000000000000000000000000000000"
        )

        self.version = version
        if self.version not in [1, 2, 3]:
            raise ValueError(
                f"Invalid version '{self.version}', only 1, 2 or 3 supported"
            )

        # TODO: Write tests for slippage
        self.default_slippage = default_slippage
        self.use_estimate_gas = use_estimate_gas

        if web3:
            self.w3 = web3
            # Derive sync provider URL from the supplied async web3 so we don't
            # require PROVIDER in the environment when a web3 instance is given.
            if not provider:
                _ep = getattr(self.w3.provider, "endpoint_uri", None)
                provider = str(_ep) if _ep is not None else os.environ["PROVIDER"]
        else:
            if not provider:
                provider = os.environ["PROVIDER"]
            # Initialize web3. Extra provider for testing.
            self.w3 = AsyncWeb3(
                AsyncWeb3.AsyncHTTPProvider(provider, request_kwargs={"timeout": 60})
            )
        tmp_w3 = Web3(Web3.HTTPProvider(provider, request_kwargs={"timeout": 60}))
        self.netid = int(tmp_w3.net.version)
        if self.netid in _netid_to_name:
            self.netname = _netid_to_name[self.netid]
        else:
            raise ValueError(f"Unknown netid: {self.netid}")  # pragma: no cover
        logger.info(f"Using {self.w3} ('{self.netname}', netid: {self.netid})")

        self.last_nonce: Nonce = tmp_w3.eth.get_transaction_count(self.address)

        # This code automatically approves you for trading on the exchange.
        # max_approval is to allow the contract to exchange on your behalf.
        # max_approval_check checks that current approval is above a reasonable number
        # The program cannot check for max_approval each time because it decreases
        # with each trade.
        max_approval_hex = f"0x{64 * 'f'}"
        self.max_approval_int = int(max_approval_hex, 16)
        max_approval_check_hex = f"0x{15 * '0'}{49 * 'f'}"
        self.max_approval_check_int = int(max_approval_check_hex, 16)

        if self.version == 1:
            if factory_contract_addr is None:
                factory_contract_addr = _factory_contract_addresses_v1[self.netname]

            self.factory_contract = _load_contract(
                self.w3,
                abi_name="uniswap-v1/factory",
                address=_str_to_addr(factory_contract_addr),
            )
        elif self.version == 2:
            if router_contract_addr is None:
                router_contract_addr = _router_contract_addresses_v2[self.netname]
            self.router_address: AddressLike = _str_to_addr(router_contract_addr)

            if factory_contract_addr is None:
                factory_contract_addr = _factory_contract_addresses_v2[self.netname]
            self.factory_contract = _load_contract(
                self.w3,
                abi_name="uniswap-v2/factory",
                address=_str_to_addr(factory_contract_addr),
            )
            # Documented here: https://uniswap.org/docs/v2/smart-contracts/router02/
            self.router = _load_contract(
                self.w3,
                abi_name="uniswap-v2/router02",
                address=self.router_address,
            )
        elif self.version == 3:
            # https://github.com/Uniswap/uniswap-v3-periphery/blob/main/deploys.md
            factory_contract_address = _str_to_addr(
                _factory_contract_addresses_v3[self.netname]
            )
            self.factory_contract = _load_contract(
                self.w3, abi_name="uniswap-v3/factory", address=factory_contract_address
            )
            quoter_addr = _str_to_addr(_quoter_contract_addresses_v3[self.netname])
            self.router_address = _str_to_addr(
                _router_contract_addresses_v3[self.netname]
            )
            self.quoter = _load_contract(
                self.w3, abi_name="uniswap-v3/quoter", address=quoter_addr
            )
            if not is_same_address(self.router_address, ETH_ADDRESS):
                self.router = _load_contract(
                    self.w3, abi_name="uniswap-v3/router", address=self.router_address
                )
            else:
                logger.info("Failed to load router contract; quoting only")
            self.positionManager_addr = _str_to_addr(
                _positionManager_contract_addresses_v3[self.netname]
            )
            if not is_same_address(self.positionManager_addr, ETH_ADDRESS):
                self.nonFungiblePositionManager = _load_contract(
                    self.w3,
                    abi_name="uniswap-v3/nonFungiblePositionManager",
                    address=self.positionManager_addr,
                )
            else:
                logger.warning("Failed to load PositionManager contract; quoting only")
            multicall2_addr = _str_to_addr(
                _multicall2_contract_addresses_v3[self.netname]
            )
            if not is_same_address(multicall2_addr, ETH_ADDRESS):
                self.multicall2 = _load_contract(
                    self.w3, abi_name="uniswap-v3/multicall", address=multicall2_addr
                )
            else:
                logger.warning("Failed to load Multicall2 contract; quoting only")
        else:
            raise ValueError(
                f"Invalid version '{self.version}', only 1, 2 or 3 supported"
            )

        if hasattr(self, "factory_contract"):
            logger.info(f"Using factory contract: {self.factory_contract}")

    # ------ Market --------------------------------------------------------------------

    async def get_price_input(
        self,
        token0: AddressLike,  # input token
        token1: AddressLike,  # output token
        qty: int,
        fee: int | None = None,
        route: list[AddressLike] | None = None,
        fees: list[int] | None = None,
    ) -> int:
        """Given `qty` amount of the input `token0`, returns the maximum output amount of output `token1`."""
        fee = validate_fee_tier(fee=fee, version=self.version)

        if route:
            if is_same_address(token0, ETH_ADDRESS) and not (
                is_same_address(route[0], await self.get_weth_address())
            ):
                raise ValueError("route[0] must be wrapped ETH when input_token is ETH")
            if is_same_address(token1, ETH_ADDRESS) and not (
                is_same_address(route[-1], await self.get_weth_address())
            ):
                raise ValueError(
                    "route[-1] must be wrapped ETH when output_token is ETH"
                )

        if is_same_address(token0, ETH_ADDRESS) and self.version == 2:
            return await self._get_eth_token_input_price(
                token1, Wei(qty), fee, route, fees
            )
        elif is_same_address(token1, ETH_ADDRESS) and self.version == 2:
            return await self._get_token_eth_input_price(token0, qty, fee, route, fees)
        else:
            if is_same_address(token0, ETH_ADDRESS):
                token0 = await self.get_weth_address()
            if is_same_address(token1, ETH_ADDRESS):
                token1 = await self.get_weth_address()
            return await self._get_token_token_input_price(
                token0, token1, qty, fee, route, fees
            )

    async def get_price_output(
        self,
        token0: AddressLike,
        token1: AddressLike,
        qty: int,
        fee: int | None = None,
        route: list[AddressLike] | None = None,
        fees: list[int] | None = None,
    ) -> int:
        """Returns the minimum amount of `token0` required to buy `qty` amount of `token1`."""
        fee = validate_fee_tier(fee=fee, version=self.version)

        if route:
            if is_same_address(token0, ETH_ADDRESS) and not (
                is_same_address(route[0], await self.get_weth_address())
            ):
                raise ValueError("route[0] must be wrapped ETH when input_token is ETH")
            if is_same_address(token1, ETH_ADDRESS) and not (
                is_same_address(route[-1], await self.get_weth_address())
            ):
                raise ValueError(
                    "route[-1] must be wrapped ETH when output_token is ETH"
                )

        if is_same_address(token0, ETH_ADDRESS) and self.version == 2:
            return await self._get_eth_token_output_price(token1, qty, fee, route, fees)
        elif is_same_address(token1, ETH_ADDRESS) and self.version == 2:
            return await self._get_token_eth_output_price(
                token0, Wei(qty), fee, route, fees
            )
        else:
            if is_same_address(token0, ETH_ADDRESS):
                token0 = await self.get_weth_address()
            if is_same_address(token1, ETH_ADDRESS):
                token1 = await self.get_weth_address()
            return await self._get_token_token_output_price(
                token0, token1, qty, fee, route, fees
            )

    async def _get_eth_token_input_price(
        self,
        token: AddressLike,  # output token
        qty: Wei,
        fee: int,
        route: list[AddressLike] | None = None,
        fees: list[int] | None = None,
    ) -> Wei:
        """Public price (i.e. amount of output token received) for ETH to token trades with an exact input."""
        if self.version == 1:
            ex = await self._exchange_contract(token)
            price: Wei = await ex.functions.getEthToTokenInputPrice(qty).call()
        elif self.version == 2:
            if route is None:
                path = [await self.get_weth_address(), token]
            else:
                path = route
            price = (await self.router.functions.getAmountsOut(qty, path).call())[-1]
        elif self.version == 3:
            if route and fees:
                encoded_v3_path = encode_v3_path(route, fees)
                price = (
                    await self.quoter.functions.quoteExactInput(
                        encoded_v3_path, qty
                    ).call()
                )[0]
            else:
                price = await self._get_token_token_input_price(
                    await self.get_weth_address(), token, qty, fee=fee
                )  # type: ignore
        else:
            raise ValueError  # pragma: no cover
        return price

    async def _get_token_eth_input_price(
        self,
        token: AddressLike,  # input token
        qty: int,
        fee: int,
        route: list[AddressLike] | None = None,
        fees: list[int] | None = None,
    ) -> int:
        """Public price (i.e. amount of ETH received) for token to ETH trades with an exact input."""
        if self.version == 1:
            ex = await self._exchange_contract(token)
            price: int = await ex.functions.getTokenToEthInputPrice(qty).call()
        elif self.version == 2:
            if route is None:
                path = [token, await self.get_weth_address()]
            else:
                path = route
            price = (await self.router.functions.getAmountsOut(qty, path).call())[-1]
        elif self.version == 3:
            if route and fees:
                encoded_v3_path = encode_v3_path(route, fees)
                price = (
                    await self.quoter.functions.quoteExactInput(
                        encoded_v3_path, qty
                    ).call()
                )[0]
            else:
                price = await self._get_token_token_input_price(
                    token, await self.get_weth_address(), qty, fee=fee
                )
        else:
            raise ValueError  # pragma: no cover
        return price

    async def _get_token_token_input_price(
        self,
        token0: AddressLike,  # input token
        token1: AddressLike,  # output token
        qty: int,
        fee: int,
        route: list[AddressLike] | None = None,
        fees: list[int] | None = None,
    ) -> int:
        """
        Public price (i.e. amount of output token received) for token to token trades with an exact input.

        :param fee: (v3 only) The pool's fee in hundredths of a bip, i.e. 1e-6 (3000 is 0.3%)
        """
        if route is None and self.version == 2:
            # If one of the tokens are WETH, delegate to appropriate call.
            # See: https://github.com/shanefontaine/uniswap-python/issues/22
            if is_same_address(token0, await self.get_weth_address()):
                return int(await self._get_eth_token_input_price(token1, Wei(qty), fee))
            elif is_same_address(token1, await self.get_weth_address()):
                return int(await self._get_token_eth_input_price(token0, qty, fee))

            route = [token0, await self.get_weth_address(), token1]
            logger.warning(f"No route specified, assuming route: {route}")

        if self.version == 2:
            price: int = (await self.router.functions.getAmountsOut(qty, route).call())[
                -1
            ]
        elif self.version == 3:
            if route and fees:
                encoded_v3_path = encode_v3_path(route, fees)
                price = (
                    await self.quoter.functions.quoteExactInput(
                        encoded_v3_path, qty
                    ).call()
                )[0]
            else:
                sqrtPriceLimitX96 = 0
                price = (
                    await self.quoter.functions.quoteExactInputSingle(
                        (token0, token1, qty, fee, sqrtPriceLimitX96)
                    ).call()
                )[0]
        else:
            raise ValueError("function not supported for this version of Uniswap")
        return price

    async def _get_eth_token_output_price(
        self,
        token: AddressLike,  # output token
        qty: int,
        fee: int | None = None,
        route: list[AddressLike] | None = None,
        fees: list[int] | None = None,
    ) -> Wei:
        """Public price (i.e. amount of ETH needed) for ETH to token trades with an exact output."""
        fee = validate_fee_tier(fee=fee, version=self.version)
        if self.version == 1:
            ex = await self._exchange_contract(token)
            price: Wei = await ex.functions.getEthToTokenOutputPrice(qty).call()
        elif self.version == 2:
            if route is None:
                path = [await self.get_weth_address(), token]
            else:
                path = route
            price = (await self.router.functions.getAmountsIn(qty, path).call())[0]
        elif self.version == 3:
            if route and fees:
                encoded_v3_path = encode_v3_path(route, fees, is_exact_out=True)
                price = (
                    await self.quoter.functions.quoteExactOutput(
                        encoded_v3_path, qty
                    ).call()
                )[0]
            else:
                price = Wei(
                    await self._get_token_token_output_price(
                        await self.get_weth_address(), token, qty, fee=fee
                    )
                )
        else:
            raise ValueError  # pragma: no cover
        return price

    async def _get_token_eth_output_price(
        self,
        token: AddressLike,
        qty: Wei,
        fee: int | None = None,  # input token
        route: list[AddressLike] | None = None,
        fees: list[int] | None = None,
    ) -> int:
        """Public price (i.e. amount of input token needed) for token to ETH trades with an exact output."""
        fee = validate_fee_tier(fee=fee, version=self.version)
        if self.version == 1:
            ex = await self._exchange_contract(token)
            price: int = await ex.functions.getTokenToEthOutputPrice(qty).call()
        elif self.version == 2:
            if route is None:
                path = [token, await self.get_weth_address()]
            else:
                path = route
            price = (await self.router.functions.getAmountsIn(qty, path).call())[0]
        elif self.version == 3:
            if route and fees:
                encoded_v3_path = encode_v3_path(route, fees, is_exact_out=True)
                price = (
                    await self.quoter.functions.quoteExactOutput(
                        encoded_v3_path, qty
                    ).call()
                )[0]
            else:
                price = await self._get_token_token_output_price(
                    token, await self.get_weth_address(), qty, fee=fee
                )
        else:
            raise ValueError  # pragma: no cover
        return price

    async def _get_token_token_output_price(
        self,
        token0: AddressLike,  # input token
        token1: AddressLike,  # output token
        qty: int,
        fee: int | None = None,
        route: list[AddressLike] | None = None,
        fees: list[int] | None = None,
    ) -> int:
        """
        Public price (i.e. amount of input token needed) for token to token trades with an exact output.

        :param fee: (v3 only) The pool's fee in hundredths of a bip, i.e. 1e-6 (3000 is 0.3%)
        """
        fee = validate_fee_tier(fee=fee, version=self.version)
        if not route and self.version == 2:
            # If one of the tokens are WETH, delegate to appropriate call.
            # See: https://github.com/shanefontaine/uniswap-python/issues/22
            if is_same_address(token0, await self.get_weth_address()):
                return int(await self._get_eth_token_output_price(token1, qty, fee))
            elif is_same_address(token1, await self.get_weth_address()):
                return int(
                    await self._get_token_eth_output_price(token0, Wei(qty), fee)
                )

            route = [token0, await self.get_weth_address(), token1]
            logger.warning(f"No route specified, assuming route: {route}")

        if self.version == 2:
            price: int = (await self.router.functions.getAmountsIn(qty, route).call())[
                0
            ]
        elif self.version == 3:
            if route and fees:
                encoded_v3_path = encode_v3_path(route, fees, is_exact_out=True)
                price = (
                    await self.quoter.functions.quoteExactOutput(
                        encoded_v3_path, qty
                    ).call()
                )[0]
            else:
                sqrtPriceLimitX96 = 0
                price = (
                    await self.quoter.functions.quoteExactOutputSingle(
                        (token0, token1, qty, fee, sqrtPriceLimitX96)
                    ).call()
                )[0]
        else:
            raise ValueError  # pragma: no cover
        return price

    # ------ Make Trade ----------------------------------------------------------------
    async def make_trade(
        self,
        input_token: AddressLike,
        output_token: AddressLike,
        qty: int | Wei,
        recipient: AddressLike | None = None,
        fee: int | None = None,
        slippage: float | None = None,
        fee_on_transfer: bool = False,
        route: list[AddressLike] | None = None,
        fees: list[int] | None = None,
    ) -> HexBytes:
        """Make a trade by defining the qty of the input token."""
        if not isinstance(qty, int):
            raise TypeError("swapped quantity must be an integer")

        fee = validate_fee_tier(fee=fee, version=self.version)

        if slippage is None:
            slippage = self.default_slippage

        if input_token == output_token:
            raise ValueError

        if self.version != 3 and fees:
            fees = None

        if route:
            if is_same_address(input_token, ETH_ADDRESS) and not (
                is_same_address(route[0], await self.get_weth_address())
            ):
                raise ValueError("route[0] must be wrapped ETH when input_token is ETH")
            if is_same_address(output_token, ETH_ADDRESS) and not (
                is_same_address(route[-1], await self.get_weth_address())
            ):
                raise ValueError(
                    "route[-1] must be wrapped ETH when output_token is ETH"
                )

        if input_token == ETH_ADDRESS:
            return await self._eth_to_token_swap_input(
                output_token,
                Wei(qty),
                recipient,
                fee,
                slippage,
                fee_on_transfer,
                route,
                fees,
            )
        elif output_token == ETH_ADDRESS:
            return await self._token_to_eth_swap_input(
                input_token,
                qty,
                recipient,
                fee,
                slippage,
                fee_on_transfer,
                route,
                fees,
            )
        else:
            # if is_same_address(input_token, ETH_ADDRESS):
            #     input_token = await self.get_weth_address()
            # if is_same_address(output_token, ETH_ADDRESS):
            #     output_token = await self.get_weth_address()
            return await self._token_to_token_swap_input(
                input_token,
                output_token,
                qty,
                recipient,
                fee,
                slippage,
                fee_on_transfer,
                route,
                fees,
            )

    async def make_trade_output(
        self,
        input_token: AddressLike,
        output_token: AddressLike,
        qty: int | Wei,
        recipient: AddressLike | None = None,
        fee: int | None = None,
        slippage: float | None = None,
        route: list[AddressLike] | None = None,
        fees: list[int] | None = None,
    ) -> HexBytes:
        """Make a trade by defining the qty of the output token."""
        fee = validate_fee_tier(fee=fee, version=self.version)

        if slippage is None:
            slippage = self.default_slippage

        if input_token == output_token:
            raise ValueError

        if self.version != 3 and fees:
            fees = None

        if route:
            if is_same_address(input_token, ETH_ADDRESS) and not (
                is_same_address(route[0], await self.get_weth_address())
            ):
                raise ValueError("route[0] must be wrapped ETH when input_token is ETH")
            if is_same_address(output_token, ETH_ADDRESS) and not (
                is_same_address(route[-1], await self.get_weth_address())
            ):
                raise ValueError(
                    "route[-1] must be wrapped ETH when output_token is ETH"
                )

        if input_token == ETH_ADDRESS:
            balance = await self.get_eth_balance()
            need = await self._get_eth_token_output_price(
                output_token, qty, fee, route, fees
            )
            if balance < need:
                raise InsufficientBalance(balance, need)
            return await self._eth_to_token_swap_output(
                output_token, qty, recipient, fee, slippage, route, fees
            )
        elif output_token == ETH_ADDRESS:
            return await self._token_to_eth_swap_output(
                input_token, Wei(qty), recipient, fee, slippage, route, fees
            )
        else:
            # if is_same_address(input_token, ETH_ADDRESS):
            #     input_token = await self.get_weth_address()
            # if is_same_address(output_token, ETH_ADDRESS):
            #     output_token = await self.get_weth_address()
            return await self._token_to_token_swap_output(
                input_token, output_token, qty, recipient, fee, slippage, route, fees
            )

    async def _eth_to_token_swap_input(
        self,
        output_token: AddressLike,
        qty: Wei,
        recipient: AddressLike | None,
        fee: int,
        slippage: float,
        fee_on_transfer: bool = False,
        route: list[AddressLike] | None = None,
        fees: list[int] | None = None,
    ) -> HexBytes:
        """Convert ETH to tokens given an input amount."""
        if output_token == ETH_ADDRESS:
            raise ValueError

        eth_balance = await self.get_eth_balance()
        if qty > eth_balance:
            raise InsufficientBalance(eth_balance, qty)

        if self.version == 1:
            token_funcs = (await self._exchange_contract(output_token)).functions
            tx_params = await self._get_tx_params(qty)
            func_params: list[Any] = [qty, self._deadline()]
            if not recipient:
                function = token_funcs.ethToTokenSwapInput(*func_params)
            else:
                func_params.append(recipient)
                function = token_funcs.ethToTokenTransferInput(*func_params)
            return await self._build_and_send_tx(function, tx_params)

        elif self.version == 2:
            if recipient is None:
                recipient = self.address
            amount_out_min = int(
                (1 - slippage)
                * await self._get_eth_token_input_price(
                    output_token, qty, fee, route, fees
                )
            )
            if fee_on_transfer:
                func = self.router.functions.swapExactETHForTokensSupportingFeeOnTransferTokens
            else:
                func = self.router.functions.swapExactETHForTokens
            if route is None:
                path = [await self.get_weth_address(), output_token]
            else:
                path = route
            return await self._build_and_send_tx(
                func(
                    amount_out_min,
                    path,
                    recipient,
                    self._deadline(),
                ),
                await self._get_tx_params(qty),
            )
        elif self.version == 3:
            if recipient is None:
                recipient = self.address

            if fee_on_transfer:
                raise ValueError("fee on transfer not supported by Uniswap v3")

            min_tokens_bought = int(
                (1 - slippage)
                * await self._get_eth_token_input_price(
                    output_token, qty, fee=fee, route=route, fees=fees
                )
            )
            sqrtPriceLimitX96 = 0

            if route and fees:
                encoded_v3_path = encode_v3_path(route, fees)
                return await self._build_and_send_tx(
                    self.router.functions.exactInput(
                        {
                            "path": encoded_v3_path,
                            "recipient": recipient,
                            "deadline": self._deadline(),
                            "amountIn": qty,
                            "amountOutMinimum": min_tokens_bought,
                        }
                    ),
                    await self._get_tx_params(value=qty),
                )
            else:
                return await self._build_and_send_tx(
                    self.router.functions.exactInputSingle(
                        {
                            "tokenIn": await self.get_weth_address(),
                            "tokenOut": output_token,
                            "fee": fee,
                            "recipient": recipient,
                            "deadline": self._deadline(),
                            "amountIn": qty,
                            "amountOutMinimum": min_tokens_bought,
                            "sqrtPriceLimitX96": sqrtPriceLimitX96,
                        }
                    ),
                    await self._get_tx_params(value=qty),
                )
        else:
            raise ValueError  # pragma: no cover

    async def _token_to_eth_swap_input(
        self,
        input_token: AddressLike,
        qty: int,
        recipient: AddressLike | None,
        fee: int,
        slippage: float,
        fee_on_transfer: bool = False,
        route: list[AddressLike] | None = None,
        fees: list[int] | None = None,
    ) -> HexBytes:
        """Convert tokens to ETH given an input amount."""
        if input_token == ETH_ADDRESS:
            raise ValueError

        # Balance check
        input_balance = await self.get_token_balance(input_token)
        if qty > input_balance:
            raise InsufficientBalance(input_balance, qty)

        if self.version == 1:
            token_funcs = (await self._exchange_contract(input_token)).functions
            func_params: list[Any] = [qty, 1, self._deadline()]
            if not recipient:
                function = token_funcs.tokenToEthSwapInput(*func_params)
            else:
                func_params.append(recipient)
                function = token_funcs.tokenToEthTransferInput(*func_params)
            return await self._build_and_send_tx(function)
        elif self.version == 2:
            if recipient is None:
                recipient = self.address
            amount_out_min = int(
                (1 - slippage)
                * await self._get_token_eth_input_price(
                    input_token, qty, fee, route, fees
                )
            )
            if fee_on_transfer:
                func = self.router.functions.swapExactTokensForETHSupportingFeeOnTransferTokens
            else:
                func = self.router.functions.swapExactTokensForETH
            if route is None:
                path = [input_token, await self.get_weth_address()]
            else:
                path = route
            return await self._build_and_send_tx(
                func(
                    qty,
                    amount_out_min,
                    path,
                    recipient,
                    self._deadline(),
                ),
            )
        elif self.version == 3:
            if recipient is None:
                recipient = self.address

            if fee_on_transfer:
                raise ValueError("fee on transfer not supported by Uniswap v3")

            output_token = await self.get_weth_address()
            min_tokens_bought = int(
                (1 - slippage)
                * await self._get_token_eth_input_price(
                    input_token, qty, fee=fee, route=route, fees=fees
                )
            )
            sqrtPriceLimitX96 = 0

            if route and fees:
                encoded_v3_path = encode_v3_path(route, fees)
                swap_data = self.router.encode_abi(
                    "exactInput",
                    args=[
                        (
                            encoded_v3_path,
                            ETH_ADDRESS,
                            self._deadline(),
                            qty,
                            min_tokens_bought,
                        )
                    ],
                )
            else:
                swap_data = self.router.encode_abi(
                    "exactInputSingle",
                    args=[
                        (
                            input_token,
                            output_token,
                            fee,
                            ETH_ADDRESS,
                            self._deadline(),
                            qty,
                            min_tokens_bought,
                            sqrtPriceLimitX96,
                        )
                    ],
                )

            unwrap_data = self.router.encode_abi(
                "unwrapWETH9", args=[min_tokens_bought, recipient]
            )

            # Multicall
            return await self._build_and_send_tx(
                self.router.functions.multicall([swap_data, unwrap_data]),
                await self._get_tx_params(),
            )
        else:
            raise ValueError  # pragma: no cover

    async def _token_to_token_swap_input(
        self,
        input_token: AddressLike,
        output_token: AddressLike,
        qty: int,
        recipient: AddressLike | None,
        fee: int,
        slippage: float,
        fee_on_transfer: bool = False,
        route: list[AddressLike] | None = None,
        fees: list[int] | None = None,
    ) -> HexBytes:
        """Convert tokens to tokens given an input amount."""
        # Balance check
        input_balance = await self.get_token_balance(input_token)
        if qty > input_balance:
            raise InsufficientBalance(input_balance, qty)

        if recipient is None:
            recipient = self.address

        if (input_token == ETH_ADDRESS or output_token == ETH_ADDRESS) and (
            route is None or fees is None
        ):
            raise ValueError

        if self.version == 1:
            token_funcs = (await self._exchange_contract(input_token)).functions
            # TODO: This might not be correct
            min_tokens_bought, min_eth_bought = await self._calculate_max_output_token(
                input_token, qty, output_token
            )
            func_params = [
                qty,
                min_tokens_bought,
                min_eth_bought,
                self._deadline(),
                output_token,
            ]
            if not recipient:
                function = token_funcs.tokenToTokenSwapInput(*func_params)
            else:
                func_params.insert(len(func_params) - 1, recipient)
                function = token_funcs.tokenToTokenTransferInput(*func_params)
            return await self._build_and_send_tx(function)
        elif self.version == 2:
            if fee_on_transfer:
                func = self.router.functions.swapExactTokensForTokensSupportingFeeOnTransferTokens
            else:
                func = self.router.functions.swapExactTokensForTokens
            if route is None:
                weth_address = await self.get_weth_address()
                if is_same_address(input_token, weth_address) or is_same_address(
                    output_token, weth_address
                ):
                    path = [input_token, output_token]
                else:
                    path = [input_token, weth_address, output_token]
            else:
                path = route
            min_tokens_bought = int(
                (1 - slippage)
                * await self._get_token_token_input_price(
                    input_token, output_token, qty, fee=fee, route=path, fees=fees
                )
            )
            return await self._build_and_send_tx(
                func(
                    qty,
                    min_tokens_bought,
                    path,
                    recipient,
                    self._deadline(),
                ),
            )
        elif self.version == 3:
            if fee_on_transfer:
                raise ValueError("fee on transfer not supported by Uniswap v3")

            min_tokens_bought = int(
                (1 - slippage)
                * await self._get_token_token_input_price(
                    input_token, output_token, qty, fee=fee, route=route, fees=fees
                )
            )
            sqrtPriceLimitX96 = 0
            if route and fees:
                encoded_v3_path = encode_v3_path(route, fees)
                return await self._build_and_send_tx(
                    self.router.functions.exactInput(
                        {
                            "path": encoded_v3_path,
                            "recipient": recipient,
                            "deadline": self._deadline(),
                            "amountIn": qty,
                            "amountOutMinimum": min_tokens_bought,
                        }
                    ),
                    await self._get_tx_params(),
                )
            else:
                return await self._build_and_send_tx(
                    self.router.functions.exactInputSingle(
                        {
                            "tokenIn": input_token,
                            "tokenOut": output_token,
                            "fee": fee,
                            "recipient": recipient,
                            "deadline": self._deadline(),
                            "amountIn": qty,
                            "amountOutMinimum": min_tokens_bought,
                            "sqrtPriceLimitX96": sqrtPriceLimitX96,
                        }
                    ),
                    await self._get_tx_params(),
                )
        else:
            raise ValueError  # pragma: no cover

    async def _eth_to_token_swap_output(
        self,
        output_token: AddressLike,
        qty: int,
        recipient: AddressLike | None,
        fee: int,
        slippage: float,
        route: list[AddressLike] | None = None,
        fees: list[int] | None = None,
    ) -> HexBytes:
        """Convert ETH to tokens given an output amount."""
        if output_token == ETH_ADDRESS:
            raise ValueError

        # Balance check
        eth_balance = await self.get_eth_balance()
        cost = await self._get_eth_token_output_price(
            output_token, qty, fee, route, fees
        )
        amount_in_max = Wei(int((1 + slippage) * cost))

        # We check balance against amount_in_max rather than cost to be conservative
        if amount_in_max > eth_balance:
            raise InsufficientBalance(eth_balance, amount_in_max)

        if self.version == 1:
            token_funcs = (await self._exchange_contract(output_token)).functions
            eth_qty = await self._get_eth_token_output_price(output_token, qty)
            tx_params = await self._get_tx_params(eth_qty)
            func_params: list[Any] = [qty, self._deadline()]
            if not recipient:
                function = token_funcs.ethToTokenSwapOutput(*func_params)
            else:
                func_params.append(recipient)
                function = token_funcs.ethToTokenTransferOutput(*func_params)
            return await self._build_and_send_tx(function, tx_params)
        elif self.version == 2:
            if recipient is None:
                recipient = self.address
            eth_qty = int(
                (1 + slippage)
                * await self._get_eth_token_output_price(
                    output_token, qty, fee, route, fees
                )
            )  # type: ignore
            if route is None:
                path = [await self.get_weth_address(), output_token]
            else:
                path = route
            return await self._build_and_send_tx(
                self.router.functions.swapETHForExactTokens(
                    qty,
                    path,
                    recipient,
                    self._deadline(),
                ),
                await self._get_tx_params(eth_qty),
            )
        elif self.version == 3:
            if recipient is None:
                recipient = self.address

            sqrtPriceLimitX96 = 0

            if route and fees:
                encoded_v3_path = encode_v3_path(route, fees, is_exact_out=True)
                swap_data = self.router.encode_abi(
                    "exactOutput",
                    args=[
                        (
                            encoded_v3_path,
                            recipient,
                            self._deadline(),
                            qty,
                            amount_in_max,
                        )
                    ],
                )
            else:
                swap_data = self.router.encode_abi(
                    "exactOutputSingle",
                    args=[
                        (
                            await self.get_weth_address(),
                            output_token,
                            fee,
                            recipient,
                            self._deadline(),
                            qty,
                            amount_in_max,
                            sqrtPriceLimitX96,
                        )
                    ],
                )

            refund_data = self.router.encode_abi("refundETH", args=None)

            # Multicall
            return await self._build_and_send_tx(
                self.router.functions.multicall([swap_data, refund_data]),
                await self._get_tx_params(value=amount_in_max),
            )
        else:
            raise ValueError

    async def _token_to_eth_swap_output(
        self,
        input_token: AddressLike,
        qty: Wei,
        recipient: AddressLike | None,
        fee: int,
        slippage: float,
        route: list[AddressLike] | None = None,
        fees: list[int] | None = None,
    ) -> HexBytes:
        """Convert tokens to ETH given an output amount."""
        if input_token == ETH_ADDRESS:
            raise ValueError

        # Balance check
        input_balance = await self.get_token_balance(input_token)
        cost = await self._get_token_eth_output_price(
            input_token, qty, fee, route, fees
        )
        amount_in_max = int((1 + slippage) * cost)

        # We check balance against amount_in_max rather than cost to be conservative
        if amount_in_max > input_balance:
            raise InsufficientBalance(input_balance, amount_in_max)

        if self.version == 1:
            # From https://uniswap.org/docs/v1/frontend-integration/trade-tokens/
            # Is all this really necessary? Can't we just use `cost` for max_tokens?
            outputAmount = qty
            inputReserve = await self.get_ex_token_balance(input_token)
            outputReserve = await self.get_ex_eth_balance(input_token)

            numerator = outputAmount * inputReserve * 1000
            denominator = (outputReserve - outputAmount) * 997
            inputAmount = numerator / denominator + 1

            max_tokens = int((1 + slippage) * inputAmount)

            ex = await self._exchange_contract(input_token)
            func_params: list[Any] = [qty, max_tokens, self._deadline()]
            if not recipient:
                function = ex.functions.tokenToEthSwapOutput(*func_params)
            else:
                func_params.append(recipient)
                function = ex.functions.tokenToEthTransferOutput(*func_params)
            return await self._build_and_send_tx(function)
        elif self.version == 2:
            if recipient is None:
                recipient = self.address

            max_tokens = int((1 + slippage) * cost)
            if route is None:
                path = [input_token, await self.get_weth_address()]
            else:
                path = route
            return await self._build_and_send_tx(
                self.router.functions.swapTokensForExactETH(
                    qty,
                    max_tokens,
                    path,
                    recipient,
                    self._deadline(),
                ),
            )
        elif self.version == 3:
            if recipient is None:
                recipient = self.address

            sqrtPriceLimitX96 = 0

            if route and fees:
                encoded_v3_path = encode_v3_path(route, fees, is_exact_out=True)
                swap_data = self.router.encode_abi(
                    "exactOutput",
                    args=[
                        (
                            encoded_v3_path,
                            ETH_ADDRESS,
                            self._deadline(),
                            qty,
                            amount_in_max,
                        )
                    ],
                )
            else:
                swap_data = self.router.encode_abi(
                    "exactOutputSingle",
                    args=[
                        (
                            input_token,
                            await self.get_weth_address(),
                            fee,
                            ETH_ADDRESS,
                            self._deadline(),
                            qty,
                            amount_in_max,
                            sqrtPriceLimitX96,
                        )
                    ],
                )

            unwrap_data = self.router.encode_abi("unwrapWETH9", args=[qty, recipient])

            # Multicall
            return await self._build_and_send_tx(
                self.router.functions.multicall([swap_data, unwrap_data]),
                await self._get_tx_params(),
            )
        else:
            raise ValueError

    async def _token_to_token_swap_output(
        self,
        input_token: AddressLike,
        output_token: AddressLike,
        qty: int,
        recipient: AddressLike | None,
        fee: int,
        slippage: float,
        route: list[AddressLike] | None = None,
        fees: list[int] | None = None,
    ) -> HexBytes:
        """Convert tokens to tokens given an output amount.

        :param fee: TODO
        """
        if (input_token == ETH_ADDRESS or output_token == ETH_ADDRESS) and (
            route is None or fees is None
        ):
            raise ValueError

        # Balance check
        input_balance = await self.get_token_balance(input_token)
        cost = await self._get_token_token_output_price(
            input_token, output_token, qty, fee, route, fees
        )
        amount_in_max = int((1 + slippage) * cost)
        if (
            amount_in_max > input_balance
        ):  # We check balance against amount_in_max rather than cost to be conservative
            raise InsufficientBalance(input_balance, amount_in_max)

        if self.version == 1:
            token_funcs = (await self._exchange_contract(input_token)).functions
            max_tokens_sold, max_eth_sold = await self._calculate_max_input_token(
                input_token, qty, output_token
            )
            tx_params = await self._get_tx_params()
            func_params = [
                qty,
                max_tokens_sold,
                max_eth_sold,
                self._deadline(),
                output_token,
            ]
            if not recipient:
                function = token_funcs.tokenToTokenSwapOutput(*func_params)
            else:
                func_params.insert(len(func_params) - 1, recipient)
                function = token_funcs.tokenToTokenTransferOutput(*func_params)
            return await self._build_and_send_tx(function, tx_params)
        elif self.version == 2:
            if recipient is None:
                recipient = self.address
            if route is None:
                weth = await self.get_weth_address()
                path = (
                    [input_token, output_token]
                    if is_same_address(input_token, weth)
                    or is_same_address(output_token, weth)
                    else [input_token, weth, output_token]
                )
            else:
                path = route
            cost = await self._get_token_token_output_price(
                input_token, output_token, qty, fee=fee, route=path, fees=fees
            )
            amount_in_max = int((1 + slippage) * cost)
            return await self._build_and_send_tx(
                self.router.functions.swapTokensForExactTokens(
                    qty,
                    amount_in_max,
                    path,
                    recipient,
                    self._deadline(),
                ),
            )
        elif self.version == 3:
            if recipient is None:
                recipient = self.address

            sqrtPriceLimitX96 = 0

            if route and fees:
                encoded_v3_path = encode_v3_path(route, fees, is_exact_out=True)
                return await self._build_and_send_tx(
                    self.router.functions.exactOutput(
                        {
                            "path": encoded_v3_path,
                            "recipient": recipient,
                            "deadline": self._deadline(),
                            "amountOut": qty,
                            "amountInMaximum": amount_in_max,
                        }
                    ),
                    await self._get_tx_params(),
                )
            else:
                return await self._build_and_send_tx(
                    self.router.functions.exactOutputSingle(
                        {
                            "tokenIn": input_token,
                            "tokenOut": output_token,
                            "fee": fee,
                            "recipient": recipient,
                            "deadline": self._deadline(),
                            "amountOut": qty,
                            "amountInMaximum": amount_in_max,
                            "sqrtPriceLimitX96": sqrtPriceLimitX96,
                        },
                    ),
                    await self._get_tx_params(),
                )
        else:
            raise ValueError

    # ------ Wallet balance ------------------------------------------------------------
    async def get_eth_balance(self) -> Wei:
        """Get the balance of ETH for your address."""
        return await self.w3.eth.get_balance(self.address)

    async def get_token_balance(self, token: AddressLike) -> int:
        """Get the balance of a token for your address."""
        _validate_address(token)
        if _addr_to_str(token) == ETH_ADDRESS:
            return await self.get_eth_balance()
        erc20 = _load_contract_erc20(self.w3, token)
        balance: int = await erc20.functions.balanceOf(self.address).call()
        return balance

    # ------ ERC20 Pool ----------------------------------------------------------------
    async def get_ex_eth_balance(self, token: AddressLike) -> int:
        """Get the balance of ETH in an exchange contract."""
        ex_addr: AddressLike = await self._exchange_address_from_token(token)
        return await self.w3.eth.get_balance(ex_addr)

    async def get_ex_token_balance(self, token: AddressLike) -> int:
        """Get the balance of a token in an exchange contract."""
        erc20 = _load_contract_erc20(self.w3, token)
        balance: int = await erc20.functions.balanceOf(
            await self._exchange_address_from_token(token)
        ).call()
        return balance

    # TODO: ADD TOTAL SUPPLY
    async def get_exchange_rate(self, token: AddressLike) -> float:
        """Get the current ETH/token exchange rate of the token."""
        eth_reserve = await self.get_ex_eth_balance(token)
        token_reserve = await self.get_ex_token_balance(token)
        return float(token_reserve / eth_reserve)

    # ------ Liquidity -----------------------------------------------------------------
    async def add_liquidity(
        self, token: AddressLike, max_eth: Wei, min_liquidity: int = 1
    ) -> HexBytes:
        """Add liquidity to the pool."""
        tx_params = await self._get_tx_params(max_eth)
        # Add 1 to avoid rounding errors, per
        # https://hackmd.io/hthz9hXKQmSyXfMbPsut1g#Add-Liquidity-Calculations
        max_token = int(max_eth * await self.get_exchange_rate(token)) + 10
        func_params = [min_liquidity, max_token, self._deadline()]
        function = (await self._exchange_contract(token)).functions.addLiquidity(
            *func_params
        )
        return await self._build_and_send_tx(function, tx_params)

    async def remove_liquidity(self, token: str, max_token: int) -> HexBytes:
        """Remove liquidity from the pool."""
        func_params = [int(max_token), 1, 1, self._deadline()]
        function = (
            await self._exchange_contract(self.w3.to_checksum_address(token))
        ).functions.removeLiquidity(*func_params)
        return await self._build_and_send_tx(function)

    async def mint_liquidity(
        self,
        pool: AsyncContract,
        amount_0: int,
        amount_1: int,
        tick_lower: int,
        tick_upper: int,
        deadline: int = 2**64,
    ) -> TxReceipt:
        """
        add liquidity to pool and mint position nft
        """

        token_0 = await pool.functions.token0().call()
        token_1 = await pool.functions.token1().call()
        token_0_instance = _load_contract(self.w3, abi_name="erc20", address=token_0)
        token_1_instance = _load_contract(self.w3, abi_name="erc20", address=token_1)

        balance_0 = await self.get_token_balance(token_0)
        balance_1 = await self.get_token_balance(token_1)

        assert balance_0 > amount_0, f"Have {balance_0}, need {amount_0}: {token_0}"
        assert balance_1 > amount_1, f"Have {balance_1}, need {amount_1}: {token_1}"

        fee = await pool.functions.fee().call()
        tick_lower = nearest_tick(tick_lower, fee)
        tick_upper = nearest_tick(tick_upper, fee)
        assert tick_lower < tick_upper, "Invalid tick range"

        *_, isInit = await pool.functions.slot0().call()
        # If pool is not initialized, init pool w/ sqrt_price_x96 encoded from amount_0 & amount_1
        if isInit is False:
            sqrt_pricex96 = encode_sqrt_ratioX96(amount_0, amount_1)
            await pool.functions.initialize(sqrt_pricex96).transact(
                {"from": _addr_to_str(self.address)}
            )

        nft_manager = self.nonFungiblePositionManager
        await token_0_instance.functions.approve(
            nft_manager.address, amount_0
        ).transact({"from": _addr_to_str(self.address)})
        await token_1_instance.functions.approve(
            nft_manager.address, amount_1
        ).transact({"from": _addr_to_str(self.address)})

        # TODO: add slippage param
        tx_hash = await nft_manager.functions.mint(
            (
                token_0,
                token_1,
                fee,
                tick_lower,
                tick_upper,
                amount_0,
                amount_1,
                0,
                0,
                self.address,
                deadline,
            )
        ).transact({"from": _addr_to_str(self.address)})
        receipt = await self.w3.eth.wait_for_transaction_receipt(tx_hash)
        return receipt

    # TODO: should this be multiple functions?
    async def close_position(
        self,
        tokenId: int,
        amount0Min: int = 0,
        amount1Min: int = 0,
        deadline: int | None = None,
    ) -> TxReceipt:
        """
        remove all liquidity from the position associated w/ tokenId, collect fees, and burn token.
        """
        position = await self.nonFungiblePositionManager.functions.positions(
            tokenId
        ).call()

        if deadline is None:
            deadline = self._deadline()

        # If collecting fees in ETH, fees must be precomputed to protect against reentrancy
        # source: https://docs.uniswap.org/sdk/guides/liquidity/removing

        if position[2] == WETH9_ADDRESS or position[3] == WETH9_ADDRESS:
            (
                amount0Min,
                amount1Min,
            ) = await self.nonFungiblePositionManager.functions.collect(
                (tokenId, _addr_to_str(self.address), MAX_UINT_128, MAX_UINT_128)
            ).call()

        tx_remove_liquidity = await (
            self.nonFungiblePositionManager.functions.decreaseLiquidity(
                (tokenId, position[7], amount0Min, amount1Min, deadline)
            ).transact({"from": _addr_to_str(self.address)})
        )
        await self.w3.eth.wait_for_transaction_receipt(tx_remove_liquidity)

        tx_collect_fees = await self.nonFungiblePositionManager.functions.collect(
            (tokenId, _addr_to_str(self.address), MAX_UINT_128, MAX_UINT_128)
        ).transact({"from": _addr_to_str(self.address)})
        await self.w3.eth.wait_for_transaction_receipt(tx_collect_fees)

        tx_burn = await self.nonFungiblePositionManager.functions.burn(
            tokenId
        ).transact({"from": _addr_to_str(self.address)})
        receipt = await self.w3.eth.wait_for_transaction_receipt(tx_burn)

        return receipt

    # Below two functions derived from: https://stackoverflow.com/questions/71814845/how-to-calculate-uniswap-v3-pools-total-value-locked-tvl-on-chain
    def get_token0_in_pool(
        self,
        liquidity: float,
        sqrtPrice: float,
        sqrtPriceLow: float,
        sqrtPriceHigh: float,
    ) -> float:
        """
        Amount of ``token0`` held by ``liquidity`` within a tick range, given the current price.

        The current price is clamped into the range. Prices are plain square roots
        of the price (``1.0001 ** (tick / 2)``), not X96-scaled. The result is in
        raw token units (not adjusted for decimals).

        :param liquidity: Liquidity of the range.
        :param sqrtPrice: Square root of the current price.
        :param sqrtPriceLow: Square root of the price at the lower tick.
        :param sqrtPriceHigh: Square root of the price at the upper tick.
        """
        sqrtPrice = max(min(sqrtPrice, sqrtPriceHigh), sqrtPriceLow)
        return liquidity * (sqrtPriceHigh - sqrtPrice) / (sqrtPrice * sqrtPriceHigh)

    def get_token1_in_pool(
        self,
        liquidity: float,
        sqrtPrice: float,
        sqrtPriceLow: float,
        sqrtPriceHigh: float,
    ) -> float:
        """
        Amount of ``token1`` held by ``liquidity`` within a tick range, given the current price.

        Same arguments and units as :meth:`get_token0_in_pool`.
        """
        sqrtPrice = max(min(sqrtPrice, sqrtPriceHigh), sqrtPriceLow)
        return liquidity * (sqrtPrice - sqrtPriceLow)

    #  Find maximum tick of the word at the largest index (wordPos) in the tickBitmap that contains an initialized tick
    def get_max_tick_from_wordpos(
        self, wordPos: int, bitmap: str, tick_spacing: int, fee: int
    ) -> int:
        """
        Approximate upper bound of the initialized ticks in a tickBitmap word,
        not the end of the word's full range.

        :param wordPos: Index of the word in the pool's ``tickBitmap``.
        :param bitmap: Binary string of the word, as returned by ``bin(word)``. Its length scales the result.
        :param tick_spacing: Tick spacing of the pool.
        :param fee: Fee tier of the pool.
        """
        compressed_tick = wordPos << 8
        # The lowest word starts below the lowest usable tick, so this may be out of bounds
        min_tick_in_word = compressed_tick * tick_spacing
        max_tick_in_word = min_tick_in_word + (len(bitmap) * tick_spacing)
        return max_tick_in_word

    # Find minimum tick of word at the smallest index (wordPos) in the tickBitmap that contains an initialized tick
    def get_min_tick_from_wordpos(
        self, wordPos: int, tick_spacing: int, fee: int
    ) -> int:
        """
        Lower bound of the usable ticks covered by a tickBitmap word.

        :param wordPos: Index of the word in the pool's ``tickBitmap``.
        :param tick_spacing: Tick spacing of the pool.
        :param fee: Fee tier of the pool.
        """
        compressed_tick = wordPos << 8
        # The lowest word starts below the lowest usable tick
        min_tick_in_word = max(compressed_tick * tick_spacing, get_min_tick(fee))
        return min_tick_in_word

    # Find min or max tick in initialized tick range using the tickBitmap
    async def find_tick_from_bitmap(
        self,
        bitmap_spacing: tuple[int, int],
        pool: AsyncContract,
        tick_spacing: int,
        fee: int,
        left: bool = True,
    ) -> int | bool:
        """
        Compute approximate bounds of a pool's initialized tick range using its tickBitmap.

        :param bitmap_spacing: ``(min, max)`` range of word positions to scan.
        :param pool: Pool contract instance.
        :param tick_spacing: Tick spacing of the pool.
        :param fee: Fee tier of the pool.
        :param left: If True, compute the upper scan bound; otherwise the lower scan bound.
        :return: An approximate scan bound, not necessarily an initialized tick, or
            ``False`` if the scan finds no tick.

        .. warning::
            The current scan skips words with a single initialized tick because it
            ignores the leading set bit. It can return ``False`` even when such ticks exist.
        """
        # searching to the left (finding max tick)
        if left:
            min_wordPos = bitmap_spacing[1]
            max_wordPos = bitmap_spacing[0]
            step = -1
        # searching to the right (finding min tick)
        else:
            min_wordPos = bitmap_spacing[0]
            max_wordPos = bitmap_spacing[1]
            step = 1

        # Some fun tickBitmap hacks below.
        # Iterate thru each possible wordPos (based on tick_spacing), get the bitmap "word" (basically a sub-array of the full bitmap),
        # check if there is an initialized tick, derive largest (or smallest) tick in this word
        #
        # Since wordPos (int16 index of tickBitmap mapping) are calculated by (tick/tickspacing) >> 8, deriving tick from wordPos
        # is done by (wordPos << 8)*tickSpacing. This however does not find the precise tick (only a possible tick that could map to that bitmap sub-array, or word),
        # thus we use the first tick of the word, raised to the lowest usable tick when searching for the minimum tick.
        # If searching for the maximum tick, we must then add-back len(bitmap)*tick_spacing as each bit in the bitmap should correspond to a tick.

        for wordPos in range(min_wordPos, max_wordPos, step):
            word = await pool.functions.tickBitmap(wordPos).call()
            bitmap = bin(word)
            for bit in bitmap[3:]:
                if int(bit) == 1:
                    if left:
                        _max_tick = self.get_max_tick_from_wordpos(
                            wordPos, bitmap, tick_spacing, fee
                        )
                        return _max_tick
                    else:
                        _min_tick = self.get_min_tick_from_wordpos(
                            wordPos, tick_spacing, fee
                        )
                        return _min_tick
        return False

    async def get_tvl_in_pool(self, pool: AsyncContract) -> tuple[float, float]:
        """
        Iterate through each tick in a pool and calculate the TVL on-chain

        Note: the output of this function may differ from what is returned by the
        UniswapV3 subgraph api (https://github.com/Uniswap/v3-subgraph/issues/74)

        :param pool: Pool contract instance to find TVL for.
        """
        pool_tick_output_types = (
            "uint128",
            "int128",
            "uint256",
            "uint256",
            "int56",
            "uint160",
            "uint32",
            "bool",
        )

        pool_immutables = await self.get_pool_immutables(pool)
        pool_state = await self.get_pool_state(pool)
        fee = pool_immutables["fee"]
        sqrtPrice = pool_state["sqrtPriceX96"] / (1 << 96)

        token0_liquidity = 0.0
        token1_liquidity = 0.0
        liquidity_total = 0.0

        TICK_SPACING = _tick_spacing[fee]
        BITMAP_SPACING = _tick_bitmap_range[fee]

        _max_tick = await self.find_tick_from_bitmap(
            BITMAP_SPACING, pool, TICK_SPACING, fee, True
        )
        _min_tick = await self.find_tick_from_bitmap(
            BITMAP_SPACING, pool, TICK_SPACING, fee, False
        )
        assert _max_tick is not False, "Error finding max tick"
        assert _min_tick is not False, "Error finding min tick"

        Batch = namedtuple("Batch", "ticks batchResults")
        ticks = []
        # Batching pool.functions.tick() calls as these are the major bottleneck to performance
        for batch in list(chunks(range(_min_tick, _max_tick, TICK_SPACING), 100)):
            _batch = []
            _ticks = []
            for tick in batch:
                _batch.append(
                    (
                        pool.address,
                        HexBytes(pool.functions.ticks(tick)._encode_transaction_data()),
                    )
                )
                _ticks.append(tick)
            ticks.append(
                Batch(_ticks, await self.multicall(_batch, pool_tick_output_types))
            )

        for tickBatch in ticks:
            tick_arr = tickBatch.ticks
            for i in range(len(tick_arr)):
                tick = tick_arr[i]
                tickData = tickBatch.batchResults[i]
                # source: https://stackoverflow.com/questions/71814845/how-to-calculate-uniswap-v3-pools-total-value-locked-tvl-on-chain
                liquidityNet = tickData[1]
                liquidity_total += liquidityNet
                sqrtPriceLow = 1.0001 ** (tick / 2)
                sqrtPriceHigh = 1.0001 ** ((tick + TICK_SPACING) / 2)
                token0_liquidity += self.get_token0_in_pool(
                    liquidity_total, sqrtPrice, sqrtPriceLow, sqrtPriceHigh
                )
                token1_liquidity += self.get_token1_in_pool(
                    liquidity_total, sqrtPrice, sqrtPriceLow, sqrtPriceHigh
                )

        # Correcting for each token's respective decimals
        token0_decimals = await (
            _load_contract_erc20(self.w3, pool_immutables["token0"])
            .functions.decimals()
            .call()
        )
        token1_decimals = await (
            _load_contract_erc20(self.w3, pool_immutables["token1"])
            .functions.decimals()
            .call()
        )
        token0_liquidity = token0_liquidity // (10**token0_decimals)
        token1_liquidity = token1_liquidity // (10**token1_decimals)
        return (token0_liquidity, token1_liquidity)

    # ------ Approval Utils ------------------------------------------------------------
    async def approve(
        self, token: AddressLike, max_approval: int | None = None
    ) -> TxReceipt:
        """Give an exchange/router max approval of a token."""
        max_approval = self.max_approval_int if not max_approval else max_approval
        contract_addr = (
            self._exchange_address_from_token(token)
            if self.version == 1
            else self.router_address
        )
        function = _load_contract_erc20(self.w3, token).functions.approve(
            contract_addr, max_approval
        )
        logger.warning(f"Approving {_addr_to_str(token)}...")
        tx = await self._build_and_send_tx(function)
        receipt = await self.w3.eth.wait_for_transaction_receipt(tx, timeout=6000)

        # Add extra sleep to let tx propagate correctly
        await asyncio.sleep(1)
        return receipt

    async def _is_approved(self, token: AddressLike) -> bool:
        """Check to see if the exchange and token is approved."""
        _validate_address(token)
        if self.version == 1:
            contract_addr = await self._exchange_address_from_token(token)
        elif self.version in [2, 3]:
            contract_addr = self.router_address
        else:
            raise ValueError
        amount = await (
            _load_contract_erc20(self.w3, token)
            .functions.allowance(self.address, contract_addr)
            .call()
        )
        return bool(amount >= self.max_approval_check_int)

    # ------ Tx Utils ------------------------------------------------------------------
    def _deadline(self) -> int:
        """Get a predefined deadline. 10min by default (same as the Uniswap SDK)."""
        return int(time.time()) + 10 * 60

    async def _build_and_send_tx(
        self,
        function: AsyncContractFunction,
        tx_params: TxParams | None = None,
        force_estimate: bool = False,
    ) -> HexBytes:
        """Build and send a transaction.

        ``force_estimate`` estimates gas even when ``use_estimate_gas`` is False, for
        calls the fixed 900k limit cannot cover (e.g. minting a position).
        """
        if not tx_params:
            tx_params = await self._get_tx_params()

        # Pre-populate gas BEFORE build_transaction to prevent web3 from calling
        # eth_estimateGas internally. web3 calls eth_estimateGas during
        # build_transaction when no gas is provided, which fails for contracts
        # with computed jumps (e.g. Vyper v1 exchange contracts) under Anvil's
        # strict EVM. use_estimate_gas=True for networks like Arbitrum where 500k
        # is not a safe default.
        if "gas" not in tx_params and not (self.use_estimate_gas or force_estimate):
            tx_params["gas"] = Wei(900_000)

        transaction = await function.build_transaction(tx_params)

        if "gas" not in tx_params:
            # use_estimate_gas=True: run explicit estimate with 20% margin
            # The Uniswap V3 UI uses 20% margin for transactions
            transaction["gas"] = Wei(
                int(await self.w3.eth.estimate_gas(transaction) * 1.2)
            )

        signed_txn = self.w3.eth.account.sign_transaction(
            transaction, private_key=self.private_key
        )
        # TODO: This needs to get more complicated if we want to support replacing a transaction
        # FIXME: This does not play nice if transactions are sent from other places using the same wallet.
        try:
            return await self.w3.eth.send_raw_transaction(signed_txn.raw_transaction)
        finally:
            logger.debug(f"nonce: {tx_params['nonce']}")
            self.last_nonce = Nonce(tx_params["nonce"] + 1)

    async def _get_tx_params(
        self, value: Wei = Wei(0), gas: Wei | None = None
    ) -> TxParams:
        """Get generic transaction parameters."""
        params: TxParams = {
            "from": _addr_to_str(self.address),
            "value": value,
            "nonce": max(
                self.last_nonce, await self.w3.eth.get_transaction_count(self.address)
            ),
        }

        if gas:
            params["gas"] = gas

        return params

    # ------ Price Calculation Utils ---------------------------------------------------
    async def _calculate_max_input_token(
        self, input_token: AddressLike, qty: int, output_token: AddressLike
    ) -> tuple[int, int]:
        """
        For buy orders (exact output), the cost (input) is calculated.
        Calculate the max input and max eth sold for a token to token output swap.
        Equation from:
         - https://hackmd.io/hthz9hXKQmSyXfMbPsut1g
         - https://uniswap.org/docs/v1/frontend-integration/trade-tokens/
        """
        # Buy TokenB with ETH
        output_amount_b = qty
        input_reserve_b = await self.get_ex_eth_balance(output_token)
        output_reserve_b = await self.get_ex_token_balance(output_token)

        # Cost
        numerator_b = output_amount_b * input_reserve_b * 1000
        denominator_b = (output_reserve_b - output_amount_b) * 997
        input_amount_b = numerator_b / denominator_b + 1

        # Buy ETH with TokenA
        output_amount_a = input_amount_b
        input_reserve_a = await self.get_ex_token_balance(input_token)
        output_reserve_a = await self.get_ex_eth_balance(input_token)

        # Cost
        numerator_a = output_amount_a * input_reserve_a * 1000
        denominator_a = (output_reserve_a - output_amount_a) * 997
        input_amount_a = numerator_a / denominator_a - 1

        return int(input_amount_a), int(1.2 * input_amount_b)

    async def _calculate_max_output_token(
        self, output_token: AddressLike, qty: int, input_token: AddressLike
    ) -> tuple[int, int]:
        """
        For sell orders (exact input), the amount bought (output) is calculated.
        Similar to _calculate_max_input_token, but for an exact input swap.
        """
        # TokenA (ERC20) to ETH conversion
        inputAmountA = qty
        inputReserveA = await self.get_ex_token_balance(input_token)
        outputReserveA = await self.get_ex_eth_balance(input_token)

        # Cost
        numeratorA = inputAmountA * outputReserveA * 997
        denominatorA = inputReserveA * 1000 + inputAmountA * 997
        outputAmountA = numeratorA / denominatorA

        # ETH to TokenB conversion
        inputAmountB = outputAmountA
        inputReserveB = await self.get_ex_token_balance(output_token)
        outputReserveB = await self.get_ex_eth_balance(output_token)

        # Cost
        numeratorB = inputAmountB * outputReserveB * 997
        denominatorB = inputReserveB * 1000 + inputAmountB * 997
        outputAmountB = numeratorB / denominatorB

        return int(outputAmountB), int(1.2 * outputAmountA)

    # ------ Helpers ------------------------------------------------------------

    # Batch contract function calls to speed up large on-chain data queries
    async def multicall(
        self,
        encoded_functions: Sequence[tuple[ChecksumAddress, bytes]],
        output_types: Sequence[str],
    ) -> list[Any]:
        """
        Calls aggregate() on Uniswap Multicall2 contract

        :param encoded_functions: Tuples of contract address and byte-encoded call data.
        :param output_types: Solidity output types for decoding (e.g. uint256, bool).
        :return: The decoded results.
        """
        params = [
            {"target": target, "callData": callData}
            for target, callData in encoded_functions
        ]
        _, results = await self.multicall2.functions.aggregate(params).call(
            block_identifier="latest"
        )
        decoded_results = [
            self.w3.codec.decode(output_types, multicall_result)
            for multicall_result in results
        ]
        normalized_results = [
            map_abi_data(BASE_RETURN_NORMALIZERS, output_types, decoded_result)
            for decoded_result in decoded_results
        ]
        return normalized_results

    async def get_token(
        self, address: AddressLike, abi_name: str = "erc20"
    ) -> ERC20Token:
        """
        Retrieves metadata from the ERC20 contract of a given token, like its name, symbol, and decimals.
        """
        # FIXME: This function should always return the same output for the same input
        #        and would therefore benefit from caching
        if address == "0x0000000000000000000000000000000000000000":
            # This isn't exactly right, but for all intents and purposes,
            # ETH is treated as a ERC20 by Uniswap.
            return ERC20Token(
                address=address,
                name="ETH",
                symbol="ETH",
                decimals=18,
            )
        token_contract = _load_contract(self.w3, abi_name, address=address)
        try:
            _name = await token_contract.functions.name().call()
            _symbol = await token_contract.functions.symbol().call()
            decimals = await token_contract.functions.decimals().call()
        except ValueError as e:
            logger.warning(
                f"Exception occurred while trying to get token {_addr_to_str(address)}: {e}"
            )
            raise InvalidToken(address)
        try:
            name = _name.decode()
        except (ValueError, AttributeError):
            name = _name
        try:
            symbol = _symbol.decode()
        except (ValueError, AttributeError):
            symbol = _symbol
        return ERC20Token(symbol, address, name, decimals)

    async def get_weth_address(self) -> ChecksumAddress:
        """Retrieves the WETH address from the contracts (which may vary between chains)."""
        if self.version == 1:
            address: ChecksumAddress = self.w3.to_checksum_address(WETH9_ADDRESS)
        elif self.version == 2:
            # Contract calls should always return checksummed addresses
            address = await self.router.functions.WETH().call()
        elif self.version == 3:
            try:
                address = await self.router.functions.WETH9().call()
            except Exception:
                address = get_tokens(self.netname)["WETH"]
        else:
            raise ValueError  # pragma: no cover

        # Mainnet WETH9 address
        # WETH9_ADDRESS = "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2"
        # assert address == WETH9_ADDRESS, "WETH address mismatch"

        return address

    async def get_pool_instance(
        self, token_0: AddressLike, token_1: AddressLike, fee: int = 3_000
    ) -> AsyncContract:
        """
        Returns an instance of a pool contract for a given token pair and fee.
        Requires pair [token_in, token_out, fee] has a direct pool.
        Raises ``AssertionError`` if the pool does not exist.
        """

        assert token_0 != token_1, "Token addresses cannot be the same"
        fee = validate_fee_tier(fee=fee, version=self.version)

        pool_address = await self.factory_contract.functions.getPool(
            token_0, token_1, fee
        ).call()
        assert pool_address != ETH_ADDRESS, "0 address returned. Pool does not exist"
        pool_instance = _load_contract(
            self.w3, abi_name="uniswap-v3/pool", address=pool_address
        )

        return pool_instance

    async def create_pool_instance(
        self, token_0: AddressLike, token_1: AddressLike, fee: int = 3_000
    ) -> AsyncContract:
        """
        Creates and returns UniswapV3 Pool instance. Requires that fee is valid and no similar pool already exists.
        """
        address = _addr_to_str(self.address)
        assert token_0 != token_1, "Token addresses cannot be the same"
        fee = validate_fee_tier(fee=fee, version=self.version)

        tx = await self.factory_contract.functions.createPool(
            token_0, token_1, fee
        ).transact({"from": address})
        receipt = await self.w3.eth.wait_for_transaction_receipt(tx)

        event_logs = await self.factory_contract.events.PoolCreated().process_receipt(
            receipt
        )
        pool_address = event_logs[0]["args"]["pool"]
        pool_instance = _load_contract(
            self.w3, abi_name="uniswap-v3/pool", address=pool_address
        )

        return pool_instance

    async def get_pool_immutables(self, pool: AsyncContract) -> dict:
        """
        Fetch on-chain pool data.
        """
        pool_immutables = {
            "factory": await pool.functions.factory().call(),
            "token0": await pool.functions.token0().call(),
            "token1": await pool.functions.token1().call(),
            "fee": await pool.functions.fee().call(),
            "tickSpacing": await pool.functions.tickSpacing().call(),
            "maxLiquidityPerTick": await pool.functions.maxLiquidityPerTick().call(),
        }

        return pool_immutables

    async def get_pool_state(self, pool: AsyncContract) -> dict:
        """
        Fetch on-chain pool state.
        """
        liquidity = await pool.functions.liquidity().call()
        slot = await pool.functions.slot0().call()
        pool_state = {
            "liquidity": liquidity,
            "sqrtPriceX96": slot[0],
            "tick": slot[1],
            "observationIndex": slot[2],
            "observationCardinality": slot[3],
            "observationCardinalityNext": slot[4],
            "feeProtocol": slot[5],
            "unlocked": slot[6],
        }

        return pool_state

    async def get_liquidity_positions(self) -> list[int]:
        """
        Enumerates liquidity position tokens owned by address.
        Returns array of token IDs.
        """
        positions: list[int] = []
        number_of_positions = await self.nonFungiblePositionManager.functions.balanceOf(
            _addr_to_str(self.address)
        ).call()
        if number_of_positions > 0:
            for idx in range(number_of_positions):
                position = (
                    await self.nonFungiblePositionManager.functions.tokenOfOwnerByIndex(
                        _addr_to_str(self.address), idx
                    ).call()
                )
                positions.append(position)
        return positions

    async def mint_position(
        self, pool: AsyncContract, amount0: int, amount1: int
    ) -> HexBytes:
        """
        Mint a full-range liquidity position.

        Approves ``amount0`` of ``token0`` and ``amount1`` of ``token1`` to the
        position manager, then mints over the widest tick range the pool's fee tier
        allows, with zero minimum amounts and a 10 minute deadline. The mint is signed
        locally and its gas is always estimated, even with ``use_estimate_gas=False``, because
        a full-range mint needs more than the fixed limit. It also
        prints the encoded call and the transaction hash.

        :param pool: Pool contract instance.
        :param amount0: Desired amount of ``token0``, in raw token units.
        :param amount1: Desired amount of ``token1``, in raw token units.
        :return: Hash of the mint transaction.
        """
        pool_immutables = await self.get_pool_immutables(pool)

        token0 = pool_immutables["token0"]
        token1 = pool_immutables["token1"]
        fee = pool_immutables["fee"]

        # The pool rejects ticks that are not multiples of its tick spacing.
        tick_lower, tick_upper = default_tick_range(fee)

        positionManager = self.nonFungiblePositionManager

        approve0 = _load_contract_erc20(self.w3, token0).functions.approve(
            self.positionManager_addr, amount0
        )
        logger.warning(f"Approving {_addr_to_str(token0)}...")
        tx0 = await self._build_and_send_tx(approve0)
        await self.w3.eth.wait_for_transaction_receipt(tx0, timeout=6000)

        approve1 = _load_contract_erc20(self.w3, token1).functions.approve(
            self.positionManager_addr, amount1
        )
        logger.warning(f"Approving {_addr_to_str(token1)}...")
        tx1 = await self._build_and_send_tx(approve1)
        await self.w3.eth.wait_for_transaction_receipt(tx1, timeout=6000)

        # tx_mint = pool.functions.mint(self.address, MIN_TICK, MAX_TICK, amount0,'').transact();

        position = positionManager.encode_abi(
            "mint",
            args=[
                {
                    "token0": token0,
                    "token1": token1,
                    "fee": fee,
                    "tickLower": tick_lower,
                    "tickUpper": tick_upper,
                    "amount0Desired": amount0,
                    "amount1Desired": amount1,
                    "amount0Min": 0,
                    "amount1Min": 0,
                    "recipient": _addr_to_str(self.address),
                    "deadline": self._deadline(),
                }
            ],
        )
        print(position)

        multicall = await self._build_and_send_tx(
            positionManager.functions.multicall([position]), force_estimate=True
        )

        print(multicall)
        # mint_position = positionManager.functions.mint({'token0':token0,'token1':token1,'fee':fee,'tickLower':MIN_TICK,'tickUpper':MAX_TICK,
        # 'amount0Desired':amount0,'amount1Desired':amount1,'amount0Min':0,'amount1Min':0,'recipient':_addr_to_str(self.address),'deadline':self._deadline()
        # })

        # mint_tx = self._build_and_send_tx(mint_position)
        # self.w3.eth.wait_for_transaction_receipt(mint_tx, timeout=6000)
        #
        # tx2 = self._build_and_send_tx(multicall,)
        # self.w3.eth.wait_for_transaction_receipt(tx2, timeout=6000)

        # position = positionManager.functions.mint().buildTransaction()
        # print(position['data'])

        return multicall

    async def get_raw_price(
        self, token_in: AddressLike, token_out: AddressLike, fee: int | None = None
    ) -> float:
        """
        Returns current price for pair of tokens [token_in, token_out] regrading liquidity that is being locked in the pool
        Parameter `fee` is required for V3 only, can be omitted for V2
        Requires pair [token_in, token_out] having direct pool
        """
        fee = validate_fee_tier(fee=fee, version=self.version)

        if token_in == ETH_ADDRESS:
            token_in = await self.get_weth_address()
        if token_out == ETH_ADDRESS:
            token_out = await self.get_weth_address()

        if self.version == 2:
            params: Iterable[ChecksumAddress | int | None] = [
                self.w3.to_checksum_address(token_in),
                self.w3.to_checksum_address(token_out),
            ]
            pair_token = await self.factory_contract.functions.getPair(*params).call()
            token_in_erc20 = _load_contract_erc20(
                self.w3, self.w3.to_checksum_address(token_in)
            )
            token_in_balance = int(
                await token_in_erc20.functions.balanceOf(
                    self.w3.to_checksum_address(pair_token)
                ).call()
            )
            token_in_decimals = (await self.get_token(token_in)).decimals
            token_in_balance = token_in_balance / (10**token_in_decimals)

            token_out_erc20 = _load_contract_erc20(
                self.w3, self.w3.to_checksum_address(token_out)
            )
            token_out_balance = int(
                await token_out_erc20.functions.balanceOf(
                    self.w3.to_checksum_address(pair_token)
                ).call()
            )
            token_out_decimals = (await self.get_token(token_out)).decimals
            token_out_balance = token_out_balance / (10**token_out_decimals)

            raw_price = token_out_balance / token_in_balance
        else:
            params = [
                self.w3.to_checksum_address(token_in),
                self.w3.to_checksum_address(token_out),
                fee,
            ]
            pool_address = await self.factory_contract.functions.getPool(*params).call()
            pool_contract = _load_contract(
                self.w3, abi_name="uniswap-v3/pool", address=pool_address
            )
            # t0 = pool_contract.functions.token0().call()
            t1 = await pool_contract.functions.token1().call()
            if t1.lower() == token_in.lower():
                den0 = (await self.get_token(token_in)).decimals
                den1 = (await self.get_token(token_out)).decimals
            else:
                den0 = (await self.get_token(token_out)).decimals
                den1 = (await self.get_token(token_in)).decimals
            sqrtPriceX96 = (await pool_contract.functions.slot0().call())[0]
            raw_price = (sqrtPriceX96 * sqrtPriceX96 * 10**den1) / (
                (1 << 192) * 10**den0
            )
            if t1.lower() == token_in.lower():
                raw_price = 1 / raw_price
        return raw_price

    async def estimate_price_impact(
        self,
        token_in: AddressLike,
        token_out: AddressLike,
        amount_in: int,
        fee: int,
        route: list[AddressLike] | None = None,
    ) -> float:
        """
        Returns the estimated price impact as a positive float (0.01 = 1%).

        NOTE: Work-in-progress.

        See ``examples/price_impact.py`` for an example which uses this.
        """
        try:
            price_small = await self.get_raw_price(
                token_in,
                token_out,
                fee=fee,
            )
        except (ArithmeticError, BadFunctionCallOutput):
            # ArithmeticError is raised when `token_in` amount in the pool equals 0.
            # BadFunctionCallOutput is raised when the pool's contract for given `(token_in, token_out, fee)` hasn't been deployed
            return 1

        if price_small == 0:
            # Occurs when `token_out` amount in the pool equals 0
            return 1
        try:
            cost_amount = await self.get_price_input(
                token_in, token_out, amount_in, fee=fee, route=route
            )
        except ContractLogicError:
            # ContractLogicError is raised when the pool's contract for given `(token_in, token_out, fee)` hasn't been deployed.
            # As `get_price_input()` uses UniswapV3Quoter for getting prices, that contract raises such exception in this situation.
            return 1
        price_amount = (
            cost_amount
            / (amount_in / (10 ** (await self.get_token(token_in)).decimals))
        ) / 10 ** (await self.get_token(token_out)).decimals

        # calculate and subtract the realised fees from the price impact. See:
        # https://github.com/uniswap-python/uniswap-python/issues/310
        # The fee calculation will need to be updated when adding support for the AutoRouter.
        price_impact_with_fees = float((price_small - price_amount) / price_small)
        fee_realised_percentage = realised_fee_percentage(fee, amount_in)
        price_impact_real = price_impact_with_fees - fee_realised_percentage

        return price_impact_real

    # ------ Exchange ------------------------------------------------------------------
    def get_fee_maker(self) -> float:
        """Get the maker fee."""
        return 0

    def get_fee_taker(self) -> float:
        """Get the taker fee."""
        return 0.003

    # ---- Old v1 utils ----

    async def _exchange_address_from_token(
        self, token_addr: AddressLike
    ) -> AddressLike:
        ex_addr: AddressLike = await self.factory_contract.functions.getExchange(
            token_addr
        ).call()
        # TODO: What happens if the token doesn't have an exchange/doesn't exist?
        #       Should probably raise an Exception (and test it)
        return ex_addr

    async def _token_address_from_exchange(self, exchange_addr: AddressLike) -> Address:
        token_addr: Address = await (
            (await self._exchange_contract(ex_addr=exchange_addr))
            .functions.tokenAddress(exchange_addr)
            .call()
        )
        return token_addr

    async def _exchange_contract(
        self,
        token_addr: AddressLike | None = None,
        ex_addr: AddressLike | None = None,
    ) -> AsyncContract:
        if not ex_addr and token_addr:
            ex_addr = await self._exchange_address_from_token(token_addr)
        if ex_addr is None:
            raise InvalidToken(token_addr)
        abi_name = "uniswap-v1/exchange"
        contract = _load_contract(self.w3, abi_name=abi_name, address=ex_addr)
        logger.info(f"Loaded exchange contract {contract} at {contract.address}")
        return contract

    async def _get_all_tokens(self) -> list[ERC20Token]:
        """
        Retrieves all token pairs.

        Note: This is a *very* expensive operation and might therefore not work properly.
        """
        # FIXME: This is a very expensive operation, would benefit greatly from caching.
        tokenCount = await self.factory_contract.functions.tokenCount().call()
        tokens = []
        for i in range(tokenCount):
            address = await self.factory_contract.functions.getTokenWithId(i).call()
            if address == "0x0000000000000000000000000000000000000000":
                # Token is ETH
                continue
            token = await self.get_token(address)
            tokens.append(token)
        return tokens


def _load_contract(w3: AsyncWeb3, abi_name: str, address: AddressLike) -> AsyncContract:
    address = Web3.to_checksum_address(address)
    return w3.eth.contract(address=address, abi=_load_abi(abi_name))


def _load_contract_erc20(w3: AsyncWeb3, address: AddressLike) -> AsyncContract:
    return _load_contract(w3, "erc20", address)
