import logging
import os
import shutil
import socket
import subprocess
import time
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import astuple, dataclass

import pytest
import pytest_asyncio
from web3 import AsyncWeb3, Web3
from web3.middleware import ExtraDataToPOAMiddleware
from web3.types import Nonce, RPCEndpoint

from uniswap import AsyncUniswap, AsyncUniswap4
from uniswap.constants import (
    ETH_ADDRESS,
    ZERO_HOOK,
    _netid_to_name,
    universal_router_commands,
    v4_actions,
)
from uniswap.tokens import get_decimals, get_pool_data, get_tokens
from uniswap.types import AddressLike, PoolKey
from uniswap.util import (
    AsyncV4pools,
    V4pools,
    _addr_to_str,
    _str_to_addr,
    is_same_address,
)

pytestmark = pytest.mark.skipif(
    os.getenv("UNISWAP_VERSION") != "4",
    reason="This test file is for Uniswap v4. For Uniswap v1, v2, and v3 tests, see test_uniswap.py",
)

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)

RECEIPT_TIMEOUT = 15


networks = [
    "mainnet",
    "unichain",
    "arbitrum",
    "optimism",
    "base",
    "polygon",
    "zora",
    "worldchain",
    "xlayer",
    "ink",
    "soneium",
    "avalanche",
    "bnb",
    "celo",
    "monad",
    "megaeth",
    "robinhood",
]
fast_networks = ["mainnet", "arbitrum"]
skip_quotes_swaps_networks: list[str] = ["zora", "xlayer", "megaeth"]
poa_networks: list[str] = []
current_network = os.environ.get("NETWORK")
if current_network is None or current_network not in networks:
    pytest.skip(
        f"NETWORK environment variable must be set to one of {networks}",
        allow_module_level=True,
    )
tokens = get_tokens(current_network)
decimals = get_decimals(current_network)
pool_data = get_pool_data(current_network)

ETH_DECIMALS = decimals["ETH"]
USDT_DECIMALS = decimals["USDT"]
USDC_DECIMALS = decimals["USDC"]
ONE_ETH = 10**ETH_DECIMALS
ONE_USDT = 10**USDT_DECIMALS
ONE_USDC = 10**USDC_DECIMALS
USDC_ADDRESS = tokens["USDC"]
USDT_ADDRESS = tokens["USDT"]
WETH_ADDRESS = tokens["WETH"]
ETH_USDC_FEE = pool_data["ETH_USDC"][0]
ETH_USDC_TICK_SPACING = pool_data["ETH_USDC"][1]
USDC_USDT_FEE = pool_data["USDC_USDT"][0]
USDC_USDT_TICK_SPACING = pool_data["USDC_USDT"][1]


eth_usdc_poolkey: PoolKey = PoolKey(
    currency0=ETH_ADDRESS,  # ETH
    currency1=USDC_ADDRESS,  # USDC
    fee=ETH_USDC_FEE,
    tick_spacing=ETH_USDC_TICK_SPACING,
    hooks=ZERO_HOOK,
)


usdc_usdt_poolkey: PoolKey = PoolKey(
    currency0=USDC_ADDRESS,  # USDC
    currency1=USDT_ADDRESS,  # USDT
    fee=USDC_USDT_FEE,
    tick_spacing=USDC_USDT_TICK_SPACING,
    hooks=ZERO_HOOK,
)


@dataclass
class AnvilInstance:
    provider: str
    eth_address: str
    eth_privkey: str


@pytest.fixture(scope="module")
def client(web3: AsyncWeb3, anvil: AnvilInstance) -> AsyncUniswap4:
    w3 = Web3(Web3.HTTPProvider(anvil.provider, request_kwargs={"timeout": 120}))
    acc = w3.eth.account.create()
    assert w3.eth.get_code(acc.address) == b""
    balance = hex(w3.to_wei(1_000_000, "ether"))
    w3.provider.make_request(RPCEndpoint("anvil_setBalance"), [acc.address, balance])
    balance_USDC = hex(1_000_000 * ONE_USDC)
    w3.provider.make_request(
        RPCEndpoint("anvil_dealERC20"), [acc.address, USDC_ADDRESS, balance_USDC]
    )
    gas_price = w3.from_wei(w3.eth.gas_price, "gwei")
    max_priority_fee = w3.from_wei(w3.eth.max_priority_fee, "gwei")

    return AsyncUniswap4(
        acc.address,
        acc.key,
        web3=web3,
        gas_price=float(gas_price),
        priority_fee=float(max_priority_fee),
    )


@pytest.fixture(scope="module")
def client_fresh(web3: AsyncWeb3, anvil: AnvilInstance) -> AsyncUniswap4:
    w3 = Web3(Web3.HTTPProvider(anvil.provider, request_kwargs={"timeout": 120}))
    acc = w3.eth.account.create()
    assert w3.eth.get_code(acc.address) == b""
    balance = hex(w3.to_wei(1_000_000, "ether"))
    w3.provider.make_request(RPCEndpoint("anvil_setBalance"), [acc.address, balance])
    balance_USDC = hex(1_000_000 * ONE_USDC)
    w3.provider.make_request(
        RPCEndpoint("anvil_dealERC20"), [acc.address, USDC_ADDRESS, balance_USDC]
    )
    gas_price = w3.from_wei(w3.eth.gas_price, "gwei")
    max_priority_fee = w3.from_wei(w3.eth.max_priority_fee, "gwei")
    return AsyncUniswap4(
        acc.address,
        acc.key,
        web3=web3,
        gas_price=float(gas_price),
        priority_fee=float(max_priority_fee),
    )


@pytest.fixture(scope="module")
def client_legacy_v2_fresh(web3: AsyncWeb3, anvil: AnvilInstance) -> AsyncUniswap:
    return AsyncUniswap(
        anvil.eth_address,
        anvil.eth_privkey,
        web3=web3,
        version=2,
    )


@pytest.fixture(scope="module")
def client_legacy_v2(web3: AsyncWeb3, anvil: AnvilInstance) -> AsyncUniswap:
    return AsyncUniswap(
        anvil.eth_address,
        anvil.eth_privkey,
        web3=web3,
        version=2,
    )


@pytest.fixture(scope="module")
def client_legacy_v3(web3: AsyncWeb3, anvil: AnvilInstance) -> AsyncUniswap:
    return AsyncUniswap(
        anvil.eth_address,
        anvil.eth_privkey,
        web3=web3,
        version=3,
    )


@pytest.fixture(scope="module")
def pool_service(web3: AsyncWeb3) -> AsyncV4pools:
    return AsyncV4pools(web3)


@pytest_asyncio.fixture(scope="module")
async def web3(anvil: AnvilInstance) -> AsyncWeb3:
    w3 = AsyncWeb3(
        AsyncWeb3.AsyncHTTPProvider(anvil.provider, request_kwargs={"timeout": 120})
    )
    if 1 != int(await w3.net.version):
        logger.warning("PROVIDER was not a mainnet provider, which the tests require")
    if current_network in poa_networks:
        w3.middleware_onion.inject(ExtraDataToPOAMiddleware, layer=0)
    return w3


@pytest.fixture(scope="module")
def anvil() -> Generator[AnvilInstance, None, None]:
    """Fixture that runs anvil which has forked off mainnet"""
    if not shutil.which("anvil"):
        raise ValueError("anvil was not found in PATH")
    if "PROVIDER" not in os.environ:
        raise ValueError(
            "PROVIDER was not set, you need to set it to a mainnet provider (such as Infura) so that we can fork off our testnet"
        )

    port = 11998 - int(networks.index(os.environ["NETWORK"]))
    defaultGasPrice = 100_000_000_000  # 100 gwei
    chain_id: int = list(_netid_to_name.keys())[
        list(_netid_to_name.values()).index(str(current_network))
    ]
    anvil_with_params = f"""anvil
            --port {port}
            --chain-id {chain_id}
            --fork-url {os.environ["PROVIDER"]}
            --gas-price {defaultGasPrice}
            --timeout 120000
            --retries 10
            """.replace("\n", " ")
    if os.environ["NETWORK"] not in fast_networks:
        anvil_with_params += """
                        --compute-units-per-second 100
                        --fork-retry-backoff 2000
                        --fork-block-number -10
                        """.replace("\n", " ")
    if os.environ["NETWORK"] == "celo":
        anvil_with_params += """
                        --celo
                        """.replace("\n", " ")
    p = subprocess.Popen(
        anvil_with_params,
        shell=True,
    )
    # Address #1 when anvil is run with `--wallet.seed test`, it starts with 1000 ETH
    eth_address = "0xa0Ee7A142d267C1f36714E4a8F75612F20a79720"
    eth_privkey = "0x2a871d0798f97d79848a013d4936a73bf4cc922c825d33c1cf7073dff6d409c6"
    # Poll until Anvil accepts connections. Fail immediately if the process
    # exits (for example a genesis failure), rather than waiting out the deadline.
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        if p.poll() is not None:
            raise RuntimeError(
                f"Anvil exited before listening on port {port} (code {p.returncode})"
            )
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                break
        except OSError:
            time.sleep(0.5)
    else:
        p.kill()
        p.wait()
        raise RuntimeError(f"Anvil did not start on port {port} within 180s")
    yield AnvilInstance(f"http://127.0.0.1:{port}", eth_address, eth_privkey)
    p.kill()
    p.wait()


@contextmanager
def does_not_raise():
    yield


@pytest.mark.usefixtures("client", "web3")
class TestAsyncUniswap4:
    test_token_id: int = 0
    test_mint_tx_hash: str = ""
    test_tick: int = 0

    # ------ Approve/tx replacement-----------------------------------------------------
    @pytest.mark.asyncio
    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping write tests"
    )
    @pytest.mark.parametrize(
        "token, max_approval, delay_interval",
        [
            pytest.param(USDC_ADDRESS, None, 2, marks=pytest.mark.crosschain),
            pytest.param(WETH_ADDRESS, None, 1, marks=pytest.mark.crosschain),
            (USDT_ADDRESS, 1_000_000 * ONE_USDT, 1),
        ],
    )
    async def test_approve(
        self,
        client: AsyncUniswap4,
        token: str,
        max_approval: int | None,
        delay_interval: int,
    ):
        # Approve the token
        tx = await client.approve(
            _str_to_addr(token),
            max_approval,
            delay_interval=delay_interval,
            approve_position_manager=True,
        )
        assert tx
        tx_receipt = await client.w3.eth.wait_for_transaction_receipt(
            tx, timeout=RECEIPT_TIMEOUT
        )
        assert tx_receipt["status"], (
            f"Transaction failed with status {tx_receipt['status']}; tx_receipt: {tx_receipt}"
        )
        # Check that the approval was successful by calling allowance
        allowance = await client.approval(_str_to_addr(token))
        assert allowance

    @pytest.mark.asyncio
    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping write tests"
    )
    @pytest.mark.parametrize(
        "address_to, gas_price, priority_fee, custom_nonce",
        [
            pytest.param("self", 20, 10, None, marks=pytest.mark.crosschain),
            (ETH_ADDRESS, 20, 10, 0),
        ],
    )
    async def test_drop_txn(
        self,
        client: AsyncUniswap4,
        address_to: str,
        gas_price: float,
        priority_fee: int,
        custom_nonce: int | None,
    ):
        if not client.w3.is_address(address_to):
            address: AddressLike = client.address
        else:
            address = _str_to_addr(address_to)
        await client.update_last_nonce()
        if custom_nonce == 0:
            nonce: Nonce | None = client.last_nonce
        else:
            nonce = None

        tx = await client.drop_txn(
            address,
            gas_price,
            priority_fee=priority_fee,
            custom_nonce=nonce,
        )
        assert tx
        tx_receipt = await client.w3.eth.wait_for_transaction_receipt(
            tx, timeout=RECEIPT_TIMEOUT
        )
        assert tx_receipt["status"], (
            f"Transaction failed with status {tx_receipt['status']}; tx_receipt: {tx_receipt}"
        )
        await client.update_last_nonce()

    # ------ Market/price impact--------------------------------------------------------
    # Input quotes
    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping quote tests"
    )
    @pytest.mark.parametrize(
        "token0, token1, qty, fee, tick_spacing, hooks",
        [
            pytest.param(
                ETH_ADDRESS,
                USDC_ADDRESS,
                ONE_ETH // 1000,
                ETH_USDC_FEE,
                ETH_USDC_TICK_SPACING,
                ZERO_HOOK,
                marks=pytest.mark.crosschain,
            ),
            (
                USDC_ADDRESS,
                USDT_ADDRESS,
                ONE_USDC,
                USDC_USDT_FEE,
                USDC_USDT_TICK_SPACING,
                ZERO_HOOK,
            ),
        ],
    )
    @pytest.mark.asyncio
    async def test_get_quote_exact_input_single(
        self,
        client: AsyncUniswap4,
        token0: str,
        token1: str,
        qty: int,
        fee: int,
        tick_spacing: int,
        hooks: str,
    ):
        result = await client.get_quote_exact_input_single(
            token0, token1, qty, fee, tick_spacing, hooks
        )
        assert result

    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping quote tests"
    )
    @pytest.mark.parametrize(
        "token0, qty, route",
        [
            pytest.param(
                ETH_ADDRESS,
                ONE_ETH // 1000,
                [
                    eth_usdc_poolkey,
                ],
                marks=pytest.mark.crosschain,
            ),
            (
                USDC_ADDRESS,
                ONE_USDC,
                [
                    eth_usdc_poolkey,
                ],
            ),
            (
                ETH_ADDRESS,
                ONE_ETH,
                [
                    eth_usdc_poolkey,
                    usdc_usdt_poolkey,
                ],
            ),
            (
                USDT_ADDRESS,
                ONE_USDT,
                [
                    usdc_usdt_poolkey,
                    eth_usdc_poolkey,
                ],
            ),
        ],
    )
    @pytest.mark.asyncio
    async def test_get_quote_exact_input(
        self,
        client: AsyncUniswap4,
        token0: str,
        qty: int,
        route: list[PoolKey],
    ):
        result = await client.get_quote_exact_input(token0, qty, route)
        assert result

    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping quote tests"
    )
    @pytest.mark.parametrize(
        "token0, token1, qty, fee, tick_spacing, hooks, hook_data, route",
        [
            pytest.param(
                ETH_ADDRESS,
                USDC_ADDRESS,
                ONE_ETH // 1000,
                ETH_USDC_FEE,
                ETH_USDC_TICK_SPACING,
                ZERO_HOOK,
                b"",
                None,
                marks=pytest.mark.crosschain,
            ),
            (
                USDC_ADDRESS,
                ETH_ADDRESS,
                ONE_USDC,
                ETH_USDC_FEE,
                ETH_USDC_TICK_SPACING,
                ZERO_HOOK,
                b"",
                None,
            ),
            (
                ETH_ADDRESS,
                USDT_ADDRESS,
                ONE_ETH,
                None,
                None,
                None,
                None,
                [eth_usdc_poolkey, usdc_usdt_poolkey],
            ),
            (
                USDT_ADDRESS,
                ETH_ADDRESS,
                ONE_USDT,
                None,
                None,
                None,
                None,
                [usdc_usdt_poolkey, eth_usdc_poolkey],
            ),
        ],
    )
    @pytest.mark.asyncio
    async def test_get_price_input(
        self,
        client: AsyncUniswap4,
        token0: str,
        token1: str,
        qty: int,
        fee: int | None,
        tick_spacing: int | None,
        hooks: str | None,
        hook_data: bytes | None,
        route: list[PoolKey] | None,
    ):
        result = await client.get_price_input(
            token0, token1, qty, fee, tick_spacing, hooks, hook_data, route
        )
        assert result

    # Output quotes
    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping quote tests"
    )
    @pytest.mark.parametrize(
        "token0, token1, qty, fee, tick_spacing, hooks",
        [
            pytest.param(
                ETH_ADDRESS,
                USDC_ADDRESS,
                ONE_USDC,
                ETH_USDC_FEE,
                ETH_USDC_TICK_SPACING,
                ZERO_HOOK,
                marks=pytest.mark.crosschain,
            ),
            (
                USDC_ADDRESS,
                USDT_ADDRESS,
                ONE_USDC,
                USDC_USDT_FEE,
                USDC_USDT_TICK_SPACING,
                ZERO_HOOK,
            ),
        ],
    )
    @pytest.mark.asyncio
    async def test_get_quote_exact_output_single(
        self,
        client: AsyncUniswap4,
        token0: str,
        token1: str,
        qty: int,
        fee: int,
        tick_spacing: int,
        hooks: str,
    ):
        result = await client.get_quote_exact_output_single(
            token0, token1, qty, fee, tick_spacing, hooks
        )
        assert result

    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping quote tests"
    )
    @pytest.mark.parametrize(
        "token0, qty, route",
        [
            pytest.param(
                USDC_ADDRESS,
                ONE_USDC,
                [
                    eth_usdc_poolkey,
                ],
                marks=pytest.mark.crosschain,
            ),
            (
                USDT_ADDRESS,
                ONE_USDT,
                [
                    usdc_usdt_poolkey,
                ],
            ),
            (
                USDT_ADDRESS,
                ONE_USDT,
                [
                    eth_usdc_poolkey,
                    usdc_usdt_poolkey,
                ],
            ),
            (
                ETH_ADDRESS,
                ONE_ETH,
                [
                    usdc_usdt_poolkey,
                    eth_usdc_poolkey,
                ],
            ),
        ],
    )
    @pytest.mark.asyncio
    async def test_get_quote_exact_output(
        self, client: AsyncUniswap4, token0: str, qty: int, route: list[PoolKey]
    ):
        result = await client.get_quote_exact_output(token0, qty, route)
        assert result

    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping quote tests"
    )
    @pytest.mark.parametrize(
        "token0, token1, qty, fee, tick_spacing, hooks, hook_data, route",
        [
            pytest.param(
                ETH_ADDRESS,
                USDC_ADDRESS,
                ONE_USDC,
                ETH_USDC_FEE,
                ETH_USDC_TICK_SPACING,
                ZERO_HOOK,
                b"",
                None,
                marks=pytest.mark.crosschain,
            ),
            (
                USDC_ADDRESS,
                ETH_ADDRESS,
                ONE_ETH,
                ETH_USDC_FEE,
                ETH_USDC_TICK_SPACING,
                ZERO_HOOK,
                b"",
                None,
            ),
            (
                ETH_ADDRESS,
                USDT_ADDRESS,
                ONE_USDT,
                None,
                None,
                None,
                None,
                [
                    eth_usdc_poolkey,
                    usdc_usdt_poolkey,
                ],
            ),
            (
                USDT_ADDRESS,
                ETH_ADDRESS,
                ONE_ETH,
                None,
                None,
                None,
                None,
                [
                    usdc_usdt_poolkey,
                    eth_usdc_poolkey,
                ],
            ),
        ],
    )
    @pytest.mark.asyncio
    async def test_get_price_output(
        self,
        client: AsyncUniswap4,
        token0: str,
        token1: str,
        qty: int,
        fee: int | None,
        tick_spacing: int | None,
        hooks: str | None,
        hook_data: bytes | None,
        route: list[PoolKey] | None,
    ):
        result = await client.get_price_output(
            token0, token1, qty, fee, tick_spacing, hooks, hook_data, route
        )
        assert result

    # Price impact/spot price
    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping quote tests"
    )
    @pytest.mark.parametrize(
        "token0, token1, test_volume",
        [
            pytest.param(
                ETH_ADDRESS, USDC_ADDRESS, ONE_ETH, marks=pytest.mark.crosschain
            ),
            (ETH_ADDRESS, USDC_ADDRESS, 10 * ONE_ETH),
        ],
    )
    @pytest.mark.asyncio
    async def test_estimate_price_impact(
        self, client: AsyncUniswap4, token0: str, token1: str, test_volume: int
    ):
        result = await client.estimate_price_impact(token0, token1, test_volume)
        assert result

    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping quote tests"
    )
    @pytest.mark.parametrize(
        "token0, token1",
        [
            pytest.param(ETH_ADDRESS, USDC_ADDRESS, marks=pytest.mark.crosschain),
            (USDC_ADDRESS, ETH_ADDRESS),
        ],
    )
    @pytest.mark.asyncio
    async def test_get_token_token_spot_price(
        self, client: AsyncUniswap4, token0: str, token1: str
    ):
        result = await client.get_token_token_spot_price(token0, token1)
        assert result

    # ------ Swaps----------------------------------------------------------------------
    # Input swaps
    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping swaps tests"
    )
    @pytest.mark.parametrize(
        "token0, token1, qty, fee, tick_spacing, hooks, hook_data, custom_nonce",
        [
            pytest.param(
                ETH_ADDRESS,
                USDC_ADDRESS,
                ONE_ETH,
                ETH_USDC_FEE,
                ETH_USDC_TICK_SPACING,
                ZERO_HOOK,
                b"",
                None,
                marks=pytest.mark.crosschain,
            ),
            (
                USDC_ADDRESS,
                USDT_ADDRESS,
                ONE_USDC,
                USDC_USDT_FEE,
                USDC_USDT_TICK_SPACING,
                ZERO_HOOK,
                b"",
                None,
            ),
        ],
    )
    @pytest.mark.asyncio
    async def test_token_to_token_swap_exact_input(
        self,
        client: AsyncUniswap4,
        token0: str,
        token1: str,
        qty: int,
        fee: int,
        tick_spacing: int,
        hooks: str,
        hook_data: bytes,
        custom_nonce: Nonce | None,
    ):
        qtycap = await client.get_quote_exact_input_single(
            token0, token1, qty, fee, tick_spacing, hooks, hook_data
        )
        tx = await client.token_to_token_swap_exact_input(
            token0,
            qty,
            qtycap,
            token1,
            fee,
            tick_spacing,
            hooks,
            hook_data,
            0,  # min_hop_price_x_36
            custom_nonce,
        )
        assert tx
        tx_receipt = await client.w3.eth.wait_for_transaction_receipt(
            tx, timeout=RECEIPT_TIMEOUT
        )
        assert tx_receipt["status"], (
            f"Transaction failed with status {tx_receipt['status']}; tx_receipt: {tx_receipt}"
        )

    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping swaps tests"
    )
    @pytest.mark.parametrize(
        "token0, qty, route, custom_nonce",
        [
            pytest.param(
                ETH_ADDRESS,
                ONE_ETH,
                [
                    eth_usdc_poolkey,
                ],
                None,
                marks=pytest.mark.crosschain,
            ),
            (
                USDC_ADDRESS,
                ONE_USDC,
                [
                    eth_usdc_poolkey,
                ],
                None,
            ),
            (
                ETH_ADDRESS,
                ONE_ETH,
                [
                    eth_usdc_poolkey,
                    usdc_usdt_poolkey,
                ],
                None,
            ),
            (
                USDT_ADDRESS,
                ONE_USDT,
                [
                    usdc_usdt_poolkey,
                    eth_usdc_poolkey,
                ],
                None,
            ),
        ],
    )
    @pytest.mark.asyncio
    async def test_token_to_token_swap_input(
        self,
        client: AsyncUniswap4,
        token0: str,
        qty: int,
        route: list[PoolKey],
        custom_nonce: Nonce | None,
    ):
        qtycap = await client.get_quote_exact_input(token0, qty, route)

        tx = await client.token_to_token_swap_input(
            token0, qty, qtycap, route, min_hop_price_x_36=[], custom_nonce=custom_nonce
        )
        assert tx

        tx_receipt = await client.w3.eth.wait_for_transaction_receipt(
            tx, timeout=RECEIPT_TIMEOUT
        )
        assert tx_receipt["status"], (
            f"Transaction failed with status {tx_receipt['status']}; tx_receipt: {tx_receipt}"
        )

    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping swaps tests"
    )
    @pytest.mark.parametrize(
        "token0, token1, qty, pool_key, hook_data, route, custom_nonce",
        [
            pytest.param(
                ETH_ADDRESS,
                USDC_ADDRESS,
                10 * ONE_ETH,
                eth_usdc_poolkey,
                b"",
                None,
                None,
                marks=pytest.mark.crosschain,
            ),
            (
                USDC_ADDRESS,
                ETH_ADDRESS,
                ONE_USDC,
                eth_usdc_poolkey,
                b"",
                None,
                None,
            ),
            (
                ETH_ADDRESS,
                USDT_ADDRESS,
                10 * ONE_ETH,
                None,
                None,
                [eth_usdc_poolkey, usdc_usdt_poolkey],
                None,
            ),
            (
                USDT_ADDRESS,
                ETH_ADDRESS,
                ONE_USDT,
                None,
                None,
                [usdc_usdt_poolkey, eth_usdc_poolkey],
                None,
            ),
        ],
    )
    @pytest.mark.asyncio
    async def test_make_swap_input(
        self,
        client: AsyncUniswap4,
        token0: str,
        token1: str,
        qty: int,
        pool_key: PoolKey | None,
        hook_data: bytes | None,
        route: list[PoolKey] | None,
        custom_nonce: Nonce | None,
    ):
        qtycap = await client.get_price_input(
            token0,
            token1,
            qty,
            None if pool_key is None else pool_key.fee,
            None if pool_key is None else pool_key.tick_spacing,
            None if pool_key is None else pool_key.hooks,
            hook_data,
            route,
        )
        tx = await client.make_swap_input(
            token0, token1, qty, qtycap, pool_key, hook_data, route, custom_nonce
        )
        assert tx

        tx_receipt = await client.w3.eth.wait_for_transaction_receipt(
            tx, timeout=RECEIPT_TIMEOUT
        )
        assert tx_receipt["status"], (
            f"Transaction failed with status {tx_receipt['status']}; tx_receipt: {tx_receipt}"
        )

    # Output swaps
    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping swaps tests"
    )
    @pytest.mark.parametrize(
        "token0, token1, qty, fee, tick_spacing, hooks, hook_data, custom_nonce",
        [
            pytest.param(
                ETH_ADDRESS,
                USDC_ADDRESS,
                ONE_USDC,
                ETH_USDC_FEE,
                ETH_USDC_TICK_SPACING,
                ZERO_HOOK,
                b"",
                None,
                marks=pytest.mark.crosschain,
            ),
            (
                USDC_ADDRESS,
                USDT_ADDRESS,
                ONE_USDC,
                USDC_USDT_FEE,
                USDC_USDT_TICK_SPACING,
                ZERO_HOOK,
                b"",
                None,
            ),
        ],
    )
    @pytest.mark.asyncio
    async def test_token_to_token_swap_exact_output(
        self,
        client: AsyncUniswap4,
        token0: str,
        token1: str,
        qty: int,
        fee: int,
        tick_spacing: int,
        hooks: str,
        hook_data: bytes,
        custom_nonce: Nonce | None,
    ):
        qtycap = await client.get_quote_exact_output_single(
            token0, token1, qty, fee, tick_spacing, hooks, hook_data
        )
        tx = await client.token_to_token_swap_exact_output(
            token0,
            qty,
            qtycap,
            token1,
            fee,
            tick_spacing,
            hooks,
            hook_data,
            0,  # min_hop_price_x_36
            custom_nonce,
        )
        assert tx

        tx_receipt = await client.w3.eth.wait_for_transaction_receipt(
            tx, timeout=RECEIPT_TIMEOUT
        )
        assert tx_receipt["status"], (
            f"Transaction failed with status {tx_receipt['status']}; tx_receipt: {tx_receipt}"
        )

    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping swaps tests"
    )
    @pytest.mark.parametrize(
        "token0, qty, route, custom_nonce",
        [
            pytest.param(
                USDC_ADDRESS,
                ONE_USDC,
                [
                    eth_usdc_poolkey,
                ],
                None,
                marks=pytest.mark.crosschain,
            ),
            (
                USDT_ADDRESS,
                ONE_USDT,
                [
                    usdc_usdt_poolkey,
                ],
                None,
            ),
            (
                USDT_ADDRESS,
                ONE_USDT,
                [
                    eth_usdc_poolkey,
                    usdc_usdt_poolkey,
                ],
                None,
            ),
            (
                ETH_ADDRESS,
                ONE_ETH,
                [
                    usdc_usdt_poolkey,
                    eth_usdc_poolkey,
                ],
                None,
            ),
        ],
    )
    @pytest.mark.asyncio
    async def test_token_to_token_swap_output(
        self,
        client: AsyncUniswap4,
        token0: str,
        qty: int,
        route: list[PoolKey],
        custom_nonce: Nonce | None,
    ):
        qtycap = await client.get_quote_exact_output(token0, qty, route)
        tx = await client.token_to_token_swap_output(
            token0, qty, qtycap, route, min_hop_price_x_36=[], custom_nonce=custom_nonce
        )
        assert tx

        tx_receipt = await client.w3.eth.wait_for_transaction_receipt(
            tx, timeout=RECEIPT_TIMEOUT
        )
        assert tx_receipt["status"], (
            f"Transaction failed with status {tx_receipt['status']}; tx_receipt: {tx_receipt}"
        )

    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping swaps tests"
    )
    @pytest.mark.parametrize(
        "token0, token1, qty, pool_key, hook_data, route, custom_nonce",
        [
            pytest.param(
                ETH_ADDRESS,
                USDC_ADDRESS,
                ONE_USDC,
                eth_usdc_poolkey,
                b"",
                None,
                None,
                marks=pytest.mark.crosschain,
            ),
            (
                USDC_ADDRESS,
                ETH_ADDRESS,
                ONE_ETH,
                eth_usdc_poolkey,
                b"",
                None,
                None,
            ),
            (
                ETH_ADDRESS,
                USDT_ADDRESS,
                ONE_USDT,
                None,
                None,
                [
                    eth_usdc_poolkey,
                    usdc_usdt_poolkey,
                ],
                None,
            ),
            (
                USDT_ADDRESS,
                ETH_ADDRESS,
                ONE_ETH,
                None,
                None,
                [
                    usdc_usdt_poolkey,
                    eth_usdc_poolkey,
                ],
                None,
            ),
        ],
    )
    @pytest.mark.asyncio
    async def test_make_swap_output(
        self,
        client: AsyncUniswap4,
        token0: str,
        token1: str,
        qty: int,
        pool_key: PoolKey | None,
        hook_data: bytes | None,
        route: list[PoolKey] | None,
        custom_nonce: Nonce | None,
    ):
        qtycap = await client.get_price_output(
            token0,
            token1,
            qty,
            None if pool_key is None else pool_key.fee,
            None if pool_key is None else pool_key.tick_spacing,
            None if pool_key is None else pool_key.hooks,
            hook_data,
            route,
        )
        tx = await client.make_swap_output(
            token0, token1, qty, qtycap, pool_key, hook_data, route, custom_nonce
        )
        assert tx

        tx_receipt = await client.w3.eth.wait_for_transaction_receipt(
            tx, timeout=RECEIPT_TIMEOUT
        )
        assert tx_receipt["status"], (
            f"Transaction failed with status {tx_receipt['status']}; tx_receipt: {tx_receipt}"
        )

    @pytest.mark.parametrize(
        "input_token, qty, output_token, route_legacy, custom_nonce",
        [
            (ETH_ADDRESS, ONE_ETH, USDC_ADDRESS, [ETH_ADDRESS, USDC_ADDRESS], None),
            (USDC_ADDRESS, ONE_USDC, ETH_ADDRESS, [USDC_ADDRESS, ETH_ADDRESS], None),
        ],
    )
    @pytest.mark.asyncio
    async def test_make_swap_input_v2(
        self,
        client: AsyncUniswap4,
        client_legacy_v2: AsyncUniswap,
        input_token: str,
        qty: int,
        output_token: str,
        route_legacy: list[str],
        custom_nonce: Nonce,
    ):
        _route_legacy = route_legacy.copy()
        if is_same_address(input_token, ETH_ADDRESS):
            _route_legacy[0] = WETH_ADDRESS
        if is_same_address(output_token, ETH_ADDRESS):
            _route_legacy[-1] = WETH_ADDRESS
        input_token_balance0 = await client.get_token_balance(
            input_token,  # type: ignore [arg-type]
            return_raw=True,
        )
        output_token_balance0 = await client.get_token_balance(
            output_token,  # type: ignore [arg-type]
            return_raw=True,
        )
        qtycap = await client_legacy_v2.get_price_input(
            input_token,  # type: ignore[arg-type]
            output_token,  # type: ignore[arg-type]
            qty,
            route=_route_legacy,  # type: ignore[arg-type]
        )
        tx = await client.make_swap_input(
            input_token,
            output_token,
            qty,
            qtycap,
            route_legacy=route_legacy,
            custom_nonce=custom_nonce,
        )
        assert tx

        tx_receipt = await client.w3.eth.wait_for_transaction_receipt(
            tx, timeout=RECEIPT_TIMEOUT
        )
        assert tx_receipt["status"], (
            f"Transaction failed with status {tx_receipt['status']}; tx_receipt: {tx_receipt}"
        )
        input_token_balance1 = await client.get_token_balance(
            input_token,  # type: ignore [arg-type]
            return_raw=True,
        )
        output_token_balance1 = await client.get_token_balance(
            output_token,  # type: ignore [arg-type]
            return_raw=True,
        )
        input_token_balance_delta = input_token_balance0 - input_token_balance1
        output_token_balance_delta = output_token_balance1 - output_token_balance0
        tx_fee = int(tx_receipt["gasUsed"]) * int(tx_receipt["effectiveGasPrice"])
        if is_same_address(input_token, ETH_ADDRESS):
            input_token_balance_delta -= tx_fee
        if is_same_address(output_token, ETH_ADDRESS):
            output_token_balance_delta += tx_fee
        assert input_token_balance_delta == qty
        assert output_token_balance_delta >= int((1 - client.max_slippage) * qtycap)
        weth_balance = await client.get_token_balance(WETH_ADDRESS, return_raw=True)
        assert weth_balance == 0

    @pytest.mark.parametrize(
        "input_token, qty, output_token, route_legacy, custom_nonce",
        [
            (
                ETH_ADDRESS,
                ONE_USDC,
                USDC_ADDRESS,
                [ETH_ADDRESS, USDC_ADDRESS],
                None,
            ),
            (
                USDC_ADDRESS,
                ONE_ETH // 100,
                ETH_ADDRESS,
                [USDC_ADDRESS, ETH_ADDRESS],
                None,
            ),
        ],
    )
    @pytest.mark.asyncio
    async def test_make_swap_output_v2(
        self,
        client: AsyncUniswap4,
        client_legacy_v2: AsyncUniswap,
        input_token: str,
        qty: int,
        output_token: str,
        route_legacy: list[str],
        custom_nonce: Nonce,
    ):
        _route_legacy = route_legacy.copy()
        if is_same_address(input_token, ETH_ADDRESS):
            _route_legacy[0] = WETH_ADDRESS
        if is_same_address(output_token, ETH_ADDRESS):
            _route_legacy[-1] = WETH_ADDRESS
        input_token_balance0 = await client.get_token_balance(
            input_token,  # type: ignore [arg-type]
            return_raw=True,
        )
        output_token_balance0 = await client.get_token_balance(
            output_token,  # type: ignore [arg-type]
            return_raw=True,
        )
        qtycap = await client_legacy_v2.get_price_output(
            input_token,  # type: ignore[arg-type]
            output_token,  # type: ignore[arg-type]
            qty,
            route=_route_legacy,  # type: ignore[arg-type]
        )
        tx = await client.make_swap_output(
            input_token,
            output_token,
            qty,
            qtycap,
            route_legacy=route_legacy,
            custom_nonce=custom_nonce,
        )
        assert tx

        tx_receipt = await client.w3.eth.wait_for_transaction_receipt(
            tx, timeout=RECEIPT_TIMEOUT
        )
        assert tx_receipt["status"], (
            f"Transaction failed with status {tx_receipt['status']}; tx_receipt: {tx_receipt}"
        )
        input_token_balance1 = await client.get_token_balance(
            input_token,  # type: ignore [arg-type]
            return_raw=True,
        )
        output_token_balance1 = await client.get_token_balance(
            output_token,  # type: ignore [arg-type]
            return_raw=True,
        )
        input_token_balance_delta = input_token_balance0 - input_token_balance1
        output_token_balance_delta = output_token_balance1 - output_token_balance0
        tx_fee = int(tx_receipt["gasUsed"]) * int(tx_receipt["effectiveGasPrice"])
        if is_same_address(input_token, ETH_ADDRESS):
            input_token_balance_delta -= tx_fee
        if is_same_address(output_token, ETH_ADDRESS):
            output_token_balance_delta += tx_fee
        assert input_token_balance_delta <= int((1 + client.max_slippage) * qtycap)
        assert output_token_balance_delta >= qty
        weth_balance = await client.get_token_balance(WETH_ADDRESS, return_raw=True)
        assert weth_balance == 0

    @pytest.mark.parametrize(
        "input_token, qty, output_token, route_legacy, fees_legacy, custom_nonce",
        [
            (
                ETH_ADDRESS,
                ONE_ETH,
                USDC_ADDRESS,
                [ETH_ADDRESS, USDC_ADDRESS],
                [3000],
                None,
            ),
            (
                USDC_ADDRESS,
                ONE_USDC,
                ETH_ADDRESS,
                [USDC_ADDRESS, ETH_ADDRESS],
                [3000],
                None,
            ),
        ],
    )
    @pytest.mark.asyncio
    async def test_make_swap_input_v3(
        self,
        client: AsyncUniswap4,
        client_legacy_v3: AsyncUniswap,
        input_token: str,
        qty: int,
        output_token: str,
        route_legacy: list[str],
        fees_legacy: list[int],
        custom_nonce: Nonce,
    ):
        _route_legacy = route_legacy.copy()
        if is_same_address(input_token, ETH_ADDRESS):
            _route_legacy[0] = WETH_ADDRESS
        if is_same_address(output_token, ETH_ADDRESS):
            _route_legacy[-1] = WETH_ADDRESS
        input_token_balance0 = await client.get_token_balance(
            input_token,  # type: ignore [arg-type]
            return_raw=True,
        )
        output_token_balance0 = await client.get_token_balance(
            output_token,  # type: ignore [arg-type]
            return_raw=True,
        )
        qtycap = await client_legacy_v3.get_price_input(
            input_token,  # type: ignore[arg-type]
            output_token,  # type: ignore[arg-type]
            qty,
            fee=fees_legacy[0] if fees_legacy else None,
            route=_route_legacy,  # type: ignore[arg-type]
            fees=fees_legacy,
        )
        tx = await client.make_swap_input(
            input_token,
            output_token,
            qty,
            qtycap,
            route_legacy=route_legacy,
            fees_legacy=fees_legacy,
            custom_nonce=custom_nonce,
        )
        assert tx

        tx_receipt = await client.w3.eth.wait_for_transaction_receipt(
            tx, timeout=RECEIPT_TIMEOUT
        )
        assert tx_receipt["status"], (
            f"Transaction failed with status {tx_receipt['status']}; tx_receipt: {tx_receipt}"
        )
        input_token_balance1 = await client.get_token_balance(
            input_token,  # type: ignore [arg-type]
            return_raw=True,
        )
        output_token_balance1 = await client.get_token_balance(
            output_token,  # type: ignore [arg-type]
            return_raw=True,
        )
        input_token_balance_delta = input_token_balance0 - input_token_balance1
        output_token_balance_delta = output_token_balance1 - output_token_balance0
        tx_fee = int(tx_receipt["gasUsed"]) * int(tx_receipt["effectiveGasPrice"])
        if is_same_address(input_token, ETH_ADDRESS):
            input_token_balance_delta -= tx_fee
        if is_same_address(output_token, ETH_ADDRESS):
            output_token_balance_delta += tx_fee
        assert input_token_balance_delta == qty
        assert output_token_balance_delta >= int((1 - client.max_slippage) * qtycap)
        weth_balance = await client.get_token_balance(WETH_ADDRESS, return_raw=True)
        assert weth_balance == 0

    @pytest.mark.parametrize(
        "input_token, qty, output_token, route_legacy, fees_legacy, custom_nonce",
        [
            (
                ETH_ADDRESS,
                ONE_USDC,
                USDC_ADDRESS,
                [ETH_ADDRESS, USDC_ADDRESS],
                [3000],
                None,
            ),
            (
                USDC_ADDRESS,
                ONE_ETH // 100,
                ETH_ADDRESS,
                [USDC_ADDRESS, ETH_ADDRESS],
                [3000],
                None,
            ),
        ],
    )
    @pytest.mark.asyncio
    async def test_make_swap_output_v3(
        self,
        client: AsyncUniswap4,
        client_legacy_v3: AsyncUniswap,
        input_token: str,
        qty: int,
        output_token: str,
        route_legacy: list[str],
        fees_legacy: list[int],
        custom_nonce: Nonce,
    ):
        _route_legacy = route_legacy.copy()
        if is_same_address(input_token, ETH_ADDRESS):
            _route_legacy[0] = WETH_ADDRESS
        if is_same_address(output_token, ETH_ADDRESS):
            _route_legacy[-1] = WETH_ADDRESS
        input_token_balance0 = await client.get_token_balance(
            input_token,  # type: ignore [arg-type]
            return_raw=True,
        )
        output_token_balance0 = await client.get_token_balance(
            output_token,  # type: ignore [arg-type]
            return_raw=True,
        )
        qtycap = await client_legacy_v3.get_price_output(
            input_token,  # type: ignore[arg-type]
            output_token,  # type: ignore[arg-type]
            qty,
            fee=fees_legacy[0] if fees_legacy else None,
            route=_route_legacy,  # type: ignore[arg-type]
            fees=fees_legacy,
        )
        tx = await client.make_swap_output(
            input_token,
            output_token,
            qty,
            qtycap,
            route_legacy=route_legacy,
            fees_legacy=fees_legacy,
            custom_nonce=custom_nonce,
        )
        assert tx

        tx_receipt = await client.w3.eth.wait_for_transaction_receipt(
            tx, timeout=RECEIPT_TIMEOUT
        )
        assert tx_receipt["status"], (
            f"Transaction failed with status {tx_receipt['status']}; tx_receipt: {tx_receipt}"
        )
        input_token_balance1 = await client.get_token_balance(
            input_token,  # type: ignore [arg-type]
            return_raw=True,
        )
        output_token_balance1 = await client.get_token_balance(
            output_token,  # type: ignore [arg-type]
            return_raw=True,
        )
        input_token_balance_delta = input_token_balance0 - input_token_balance1
        output_token_balance_delta = output_token_balance1 - output_token_balance0
        tx_fee = int(tx_receipt["gasUsed"]) * int(tx_receipt["effectiveGasPrice"])
        if is_same_address(input_token, ETH_ADDRESS):
            input_token_balance_delta -= tx_fee
        if is_same_address(output_token, ETH_ADDRESS):
            output_token_balance_delta += tx_fee
        assert input_token_balance_delta <= int((1 + client.max_slippage) * qtycap)
        assert output_token_balance_delta >= qty
        weth_balance = await client.get_token_balance(WETH_ADDRESS, return_raw=True)
        assert weth_balance == 0

    @pytest.mark.parametrize(
        "input_token, qty, output_token, route_legacy, custom_nonce",
        [
            (
                ETH_ADDRESS,
                ONE_ETH,
                USDC_ADDRESS,
                [ETH_ADDRESS, USDC_ADDRESS],
                None,
            ),
        ],
    )
    @pytest.mark.asyncio
    async def test_make_swap_input_v2_fresh(
        self,
        client_fresh: AsyncUniswap4,
        client_legacy_v2_fresh: AsyncUniswap,
        input_token: str,
        qty: int,
        output_token: str,
        route_legacy: list[str],
        custom_nonce: Nonce,
    ):
        _route_legacy = route_legacy.copy()
        if is_same_address(input_token, ETH_ADDRESS):
            _route_legacy[0] = WETH_ADDRESS
        if is_same_address(output_token, ETH_ADDRESS):
            _route_legacy[-1] = WETH_ADDRESS
        input_token_balance0 = await client_fresh.get_token_balance(
            input_token,  # type: ignore [arg-type]
            return_raw=True,
        )
        output_token_balance0 = await client_fresh.get_token_balance(
            output_token,  # type: ignore [arg-type]
            return_raw=True,
        )
        qtycap = await client_legacy_v2_fresh.get_price_input(
            input_token,  # type: ignore[arg-type]
            output_token,  # type: ignore[arg-type]
            qty,
            route=_route_legacy,  # type: ignore[arg-type]
        )
        weth_approval = await client_fresh.approval(WETH_ADDRESS)
        assert weth_approval == 0
        tx = await client_fresh.make_swap_input(
            input_token,
            output_token,
            qty,
            qtycap,
            route_legacy=route_legacy,
            custom_nonce=custom_nonce,
        )
        assert tx

        tx_receipt = await client_fresh.w3.eth.wait_for_transaction_receipt(
            tx, timeout=RECEIPT_TIMEOUT
        )
        assert tx_receipt["status"], (
            f"Transaction failed with status {tx_receipt['status']}; tx_receipt: {tx_receipt}"
        )
        input_token_balance1 = await client_fresh.get_token_balance(
            input_token,  # type: ignore [arg-type]
            return_raw=True,
        )
        output_token_balance1 = await client_fresh.get_token_balance(
            output_token,  # type: ignore [arg-type]
            return_raw=True,
        )
        input_token_balance_delta = input_token_balance0 - input_token_balance1
        output_token_balance_delta = output_token_balance1 - output_token_balance0
        tx_fee = int(tx_receipt["gasUsed"]) * int(tx_receipt["effectiveGasPrice"])
        if is_same_address(input_token, ETH_ADDRESS):
            input_token_balance_delta -= tx_fee
        if is_same_address(output_token, ETH_ADDRESS):
            output_token_balance_delta += tx_fee
        assert input_token_balance_delta == qty
        assert output_token_balance_delta >= int(
            (1 - client_fresh.max_slippage) * qtycap
        )
        weth_balance = await client_fresh.get_token_balance(
            WETH_ADDRESS, return_raw=True
        )
        assert weth_balance == 0

    # ------ Liquidity --------------------------------------------------------------------

    @pytest.mark.parametrize(
        "pool_key, custom_nonce",
        [
            pytest.param(eth_usdc_poolkey, None, marks=pytest.mark.crosschain),
        ],
    )
    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping write tests"
    )
    @pytest.mark.asyncio
    async def test_create_pool(
        self,
        client: AsyncUniswap4,
        pool_key: PoolKey,
        custom_nonce: Nonce | None,
    ):
        sqrt_price_x96 = 1 << 96  # 1:1 price
        test_pool_key = PoolKey(
            currency0=pool_key.currency0,
            currency1=pool_key.currency1,
            fee=pool_key.fee + 100,
            tick_spacing=pool_key.tick_spacing + 500,
            hooks=pool_key.hooks,
        )
        tx = await client.create_pool(test_pool_key, sqrt_price_x96, custom_nonce)
        assert tx

        tx_receipt = await client.w3.eth.wait_for_transaction_receipt(
            tx, timeout=RECEIPT_TIMEOUT
        )
        assert tx_receipt["status"], (
            f"Transaction failed with status {tx_receipt['status']}; tx_receipt: {tx_receipt}"
        )

    @pytest.mark.parametrize(
        "pool_key, tick_lower, tick_upper, liquidity, amount0, amount1, hook_data, custom_nonce",
        [
            pytest.param(
                eth_usdc_poolkey,
                -600,
                600,
                ONE_ETH,
                ONE_ETH,
                2500 * ONE_USDC,
                b"",
                None,
                marks=pytest.mark.crosschain,
            ),
        ],
    )
    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping write tests"
    )
    @pytest.mark.asyncio
    async def test_mint_position(
        self,
        client: AsyncUniswap4,
        pool_key: PoolKey,
        tick_lower: int,
        tick_upper: int,
        liquidity: int,
        amount0: int,
        amount1: int,
        hook_data: bytes,
        custom_nonce: Nonce | None,
    ):
        recipient = _addr_to_str(client.address)
        tx = await client.mint_position(
            pool_key,
            tick_lower,
            tick_upper,
            liquidity,
            amount0,
            amount1,
            recipient,
            hook_data,
            custom_nonce,
        )
        assert tx

        tx_receipt = await client.w3.eth.wait_for_transaction_receipt(
            tx, timeout=RECEIPT_TIMEOUT
        )
        assert tx_receipt["status"], (
            f"Transaction failed with status {tx_receipt['status']}; tx_receipt: {tx_receipt}"
        )
        test_token_id_result = await client.get_minted_token_id(
            tx_receipt["transactionHash"].hex()
        )
        assert len(test_token_id_result) > 0
        TestAsyncUniswap4.test_token_id = test_token_id_result[0]
        TestAsyncUniswap4.test_mint_tx_hash = tx_receipt["transactionHash"].hex()

    @pytest.mark.asyncio
    async def test_get_minted_token_id(
        self,
        client: AsyncUniswap4,
    ):
        result = await client.get_minted_token_id(TestAsyncUniswap4.test_mint_tx_hash)
        assert result

    @pytest.mark.asyncio
    async def test_get_position_info(
        self,
        client: AsyncUniswap4,
    ):
        result = await client.get_position_info(TestAsyncUniswap4.test_token_id)
        test_pool_id_result: int = int.from_bytes(result["poolID"], byteorder="big")
        truncated_pool_id_str = f"{test_pool_id_result:x}".lower()
        pool_id_str = (
            client.get_pool_id(
                PoolKey(
                    result["currency0"],
                    result["currency1"],
                    result["fee"],
                    result["tickSpacing"],
                    result["hooks"],
                )
            )
            .hex()
            .lower()
        )
        assert truncated_pool_id_str == pool_id_str[: len(truncated_pool_id_str)]

    @pytest.mark.parametrize(
        "token0_decimals, token1_decimals",
        [(ETH_DECIMALS, USDC_DECIMALS)],
    )
    @pytest.mark.asyncio
    async def test_get_position_value(
        self,
        client: AsyncUniswap4,
        token0_decimals: int,
        token1_decimals: int,
    ):
        result = await client.get_position_value(
            TestAsyncUniswap4.test_token_id, token0_decimals, token1_decimals
        )
        assert result

    @pytest.mark.parametrize(
        "pool_key, liquidity, amount0, amount1, hook_data, custom_nonce",
        [
            pytest.param(
                eth_usdc_poolkey,
                int(0.05 * ONE_ETH),
                int(0.5 * ONE_ETH),
                1250 * ONE_USDC,
                b"",
                None,
                marks=pytest.mark.crosschain,
            ),
        ],
    )
    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping write tests"
    )
    @pytest.mark.asyncio
    async def test_increase_liquidity(
        self,
        client: AsyncUniswap4,
        pool_key: PoolKey,
        liquidity: int,
        amount0: int,
        amount1: int,
        hook_data: bytes,
        custom_nonce: Nonce | None,
    ):
        recipient = _addr_to_str(client.address)
        tx = await client.increase_liquidity(
            pool_key,
            TestAsyncUniswap4.test_token_id,
            amount0,
            amount1,
            liquidity,
            recipient,
            hook_data,
            custom_nonce,
        )
        assert tx

        tx_receipt = await client.w3.eth.wait_for_transaction_receipt(
            tx, timeout=RECEIPT_TIMEOUT
        )
        assert tx_receipt["status"], (
            f"Transaction failed with status {tx_receipt['status']}; tx_receipt: {tx_receipt}"
        )

    @pytest.mark.parametrize(
        "pool_key, hook_data, custom_nonce",
        [
            pytest.param(eth_usdc_poolkey, b"", None, marks=pytest.mark.crosschain),
        ],
    )
    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping write tests"
    )
    @pytest.mark.asyncio
    async def test_collect_fees(
        self,
        client: AsyncUniswap4,
        pool_key: PoolKey,
        hook_data: bytes,
        custom_nonce: Nonce | None,
    ):
        recipient = _addr_to_str(client.address)
        tx = await client.collect_fees(
            pool_key,
            TestAsyncUniswap4.test_token_id,
            recipient,
            hook_data,
            custom_nonce,
        )
        assert tx

        tx_receipt = await client.w3.eth.wait_for_transaction_receipt(
            tx, timeout=RECEIPT_TIMEOUT
        )
        assert tx_receipt["status"], (
            f"Transaction failed with status {tx_receipt['status']}; tx_receipt: {tx_receipt}"
        )

    @pytest.mark.parametrize(
        "pool_key, liquidity, amount0, amount1, hook_data, custom_nonce",
        [
            pytest.param(
                eth_usdc_poolkey,
                int(0.05 * ONE_ETH),
                0,
                0,
                b"",
                None,
                marks=pytest.mark.crosschain,
            ),
        ],
    )
    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping write tests"
    )
    @pytest.mark.asyncio
    async def test_decrease_liquidity(
        self,
        client: AsyncUniswap4,
        pool_key: PoolKey,
        liquidity: int,
        amount0: int,
        amount1: int,
        hook_data: bytes,
        custom_nonce: Nonce | None,
    ):
        recipient = _addr_to_str(client.address)
        tx = await client.decrease_liquidity(
            pool_key,
            TestAsyncUniswap4.test_token_id,
            amount0,
            amount1,
            liquidity,
            recipient,
            hook_data,
            custom_nonce,
        )
        assert tx

        tx_receipt = await client.w3.eth.wait_for_transaction_receipt(
            tx, timeout=RECEIPT_TIMEOUT
        )
        assert tx_receipt["status"], (
            f"Transaction failed with status {tx_receipt['status']}; tx_receipt: {tx_receipt}"
        )

    # ------ V4Pools tests ----------------------------------------------------------------
    # @pytest.mark.skip(
    #     reason="Test node issues with fetching poolkey data, skipping for now"
    # )
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "first_block",
        [
            (21688329),
        ],
    )
    async def test_fetch_poolkey_data(
        self,
        pool_service: AsyncV4pools,
        first_block: int,
    ):
        result: int = await pool_service.fetch_poolkey_data(
            first_block,
            chunk_size=5,
            clear_list=False,
            retry_attempts=1,
            minutes_between_retries=1,
            last_block=first_block + 101,
        )
        if result != 0:
            pytest.skip(
                f"Failed to fetch poolkey data, connection issues, result: {result}"
            )
        assert result == 0

    @pytest.mark.parametrize(
        "test_data_file_path",
        [
            "pool_list.test",
        ],
    )
    def test_load_poolkeys_list(
        self,
        pool_service: V4pools,
        test_data_file_path: str,
    ):
        test_data_file_full_path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)), test_data_file_path
        )
        pool_service.load_poolkeys_list(test_data_file_full_path)
        assert len(pool_service.poolkeys_list) > 0

    @pytest.mark.parametrize(
        "test_data_file_path",
        [
            "pool_list_dump.test",
        ],
    )
    def test_save_poolkeys_list(
        self,
        pool_service: V4pools,
        test_data_file_path: str,
        tmp_path,
    ):
        test_data_file_full_path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "pool_list.test"
        )
        pool_service.load_poolkeys_list(test_data_file_full_path)
        temp_dir = tmp_path / "temp"
        temp_dir.mkdir()
        test_data_dump_full_path = temp_dir / test_data_file_path
        pool_service.save_poolkeys_list(test_data_dump_full_path)
        assert len(test_data_dump_full_path.read_text()) > 0

    @pytest.mark.parametrize(
        "currecy0, currency1",
        [
            (ETH_ADDRESS, USDC_ADDRESS),
            (USDC_ADDRESS, USDT_ADDRESS),
        ],
    )
    def test_get_poolkeys_sublist(
        self,
        pool_service: V4pools,
        currecy0: str,
        currency1: str,
    ):
        if current_network != "mainnet":
            pytest.skip(
                f"Skipping test_get_poolkeys_sublist because current network is not mainnet, current_network: {current_network}"
            )
        test_data_file_full_path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "pool_list.test"
        )
        pool_service.load_poolkeys_list(test_data_file_full_path)

        result = pool_service.get_poolkeys_sublist(currecy0, currency1)
        assert len(result) > 0

    # ------ StateView tests --------------------------------------------------------------
    # Read methods
    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping read tests"
    )
    @pytest.mark.parametrize(
        "token0, token1, fee, tick_spacing, hooks",
        [
            pytest.param(
                ETH_ADDRESS,
                USDC_ADDRESS,
                ETH_USDC_FEE,
                ETH_USDC_TICK_SPACING,
                ZERO_HOOK,
                marks=pytest.mark.crosschain,
            ),
            (
                USDC_ADDRESS,
                USDT_ADDRESS,
                USDC_USDT_FEE,
                USDC_USDT_TICK_SPACING,
                ZERO_HOOK,
            ),
        ],
    )
    @pytest.mark.asyncio
    async def test_stateview_get_liquidity(
        self,
        client: AsyncUniswap4,
        token0: str,
        token1: str,
        fee: int,
        tick_spacing: int,
        hooks: str,
    ):
        result = await client.stateview_get_liquidity(
            token0,
            token1,
            fee,
            tick_spacing,
            hooks,
        )
        assert result

    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping read tests"
    )
    @pytest.mark.parametrize(
        "token0, token1, fee, tick_spacing, hooks",
        [
            pytest.param(
                ETH_ADDRESS,
                USDC_ADDRESS,
                ETH_USDC_FEE,
                ETH_USDC_TICK_SPACING,
                ZERO_HOOK,
                marks=pytest.mark.crosschain,
            ),
        ],
    )
    @pytest.mark.asyncio
    async def test_stateview_get_slot0(
        self,
        client: AsyncUniswap4,
        token0: str,
        token1: str,
        fee: int,
        tick_spacing: int,
        hooks: str,
    ):
        result = await client.stateview_get_slot0(
            token0,
            token1,
            fee,
            tick_spacing,
            hooks,
        )
        assert result
        TestAsyncUniswap4.test_tick = int(result["tick"])

    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping read tests"
    )
    @pytest.mark.parametrize(
        "token0, token1, fee, tick_spacing, hooks",
        [
            pytest.param(
                ETH_ADDRESS,
                USDC_ADDRESS,
                ETH_USDC_FEE,
                ETH_USDC_TICK_SPACING,
                ZERO_HOOK,
                marks=pytest.mark.crosschain,
            ),
            (
                USDC_ADDRESS,
                USDT_ADDRESS,
                USDC_USDT_FEE,
                USDC_USDT_TICK_SPACING,
                ZERO_HOOK,
            ),
        ],
    )
    @pytest.mark.asyncio
    async def test_stateview_get_fee_growth_globals(
        self,
        client: AsyncUniswap4,
        token0: str,
        token1: str,
        fee: int,
        tick_spacing: int,
        hooks: str,
    ):
        result = await client.stateview_get_fee_growth_globals(
            token0,
            token1,
            fee,
            tick_spacing,
            hooks,
        )
        assert result

    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping read tests"
    )
    @pytest.mark.parametrize(
        "token0, token1, fee, tick_spacing, hooks",
        [
            pytest.param(
                ETH_ADDRESS,
                USDC_ADDRESS,
                ETH_USDC_FEE,
                ETH_USDC_TICK_SPACING,
                ZERO_HOOK,
                marks=pytest.mark.crosschain,
            ),
            (
                USDC_ADDRESS,
                USDT_ADDRESS,
                USDC_USDT_FEE,
                USDC_USDT_TICK_SPACING,
                ZERO_HOOK,
            ),
        ],
    )
    @pytest.mark.asyncio
    async def test_stateview_get_fee_growth_inside(
        self,
        client: AsyncUniswap4,
        token0: str,
        token1: str,
        fee: int,
        tick_spacing: int,
        hooks: str,
    ):
        result = await client.stateview_get_fee_growth_inside(
            token0,
            token1,
            fee,
            tick_spacing,
            hooks,
            TestAsyncUniswap4.test_tick - tick_spacing * 50,
            TestAsyncUniswap4.test_tick + tick_spacing * 50,
        )
        assert result

    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping read tests"
    )
    @pytest.mark.parametrize(
        "token0, token1, fee, tick_spacing, hooks",
        [
            pytest.param(
                ETH_ADDRESS,
                USDC_ADDRESS,
                ETH_USDC_FEE,
                ETH_USDC_TICK_SPACING,
                ZERO_HOOK,
                marks=pytest.mark.crosschain,
            ),
        ],
    )
    @pytest.mark.asyncio
    async def test_stateview_get_position_info(
        self,
        client: AsyncUniswap4,
        token0: str,
        token1: str,
        fee: int,
        tick_spacing: int,
        hooks: str,
    ):
        result = await client.stateview_get_position_info(
            token0,
            token1,
            fee,
            tick_spacing,
            hooks,
            _addr_to_str(client.address),
            -600,
            600,
            TestAsyncUniswap4.test_token_id,
        )
        assert result

    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping read tests"
    )
    @pytest.mark.parametrize(
        "token0, token1, fee, tick_spacing, hooks",
        [
            pytest.param(
                ETH_ADDRESS,
                USDC_ADDRESS,
                ETH_USDC_FEE,
                ETH_USDC_TICK_SPACING,
                ZERO_HOOK,
                marks=pytest.mark.crosschain,
            ),
        ],
    )
    @pytest.mark.asyncio
    async def test_stateview_get_tick_bitmap(
        self,
        client: AsyncUniswap4,
        token0: str,
        token1: str,
        fee: int,
        tick_spacing: int,
        hooks: str,
    ):
        result = await client.stateview_get_tick_bitmap(
            token0,
            token1,
            fee,
            tick_spacing,
            hooks,
            -30000,
        )
        assert isinstance(result, int)

    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping read tests"
    )
    @pytest.mark.parametrize(
        "token0, token1, fee, tick_spacing, hooks",
        [
            pytest.param(
                ETH_ADDRESS,
                USDC_ADDRESS,
                ETH_USDC_FEE,
                ETH_USDC_TICK_SPACING,
                ZERO_HOOK,
                marks=pytest.mark.crosschain,
            ),
        ],
    )
    @pytest.mark.asyncio
    async def test_stateview_get_tick_fee_growth_outside(
        self,
        client: AsyncUniswap4,
        token0: str,
        token1: str,
        fee: int,
        tick_spacing: int,
        hooks: str,
    ):
        result = await client.stateview_get_tick_fee_growth_outside(
            token0,
            token1,
            fee,
            tick_spacing,
            hooks,
            TestAsyncUniswap4.test_tick,
        )
        assert result

    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping read tests"
    )
    @pytest.mark.parametrize(
        "token0, token1, fee, tick_spacing, hooks",
        [
            pytest.param(
                ETH_ADDRESS,
                USDC_ADDRESS,
                ETH_USDC_FEE,
                ETH_USDC_TICK_SPACING,
                ZERO_HOOK,
                marks=pytest.mark.crosschain,
            ),
        ],
    )
    @pytest.mark.asyncio
    async def test_stateview_get_tick_pool_info(
        self,
        client: AsyncUniswap4,
        token0: str,
        token1: str,
        fee: int,
        tick_spacing: int,
        hooks: str,
    ):
        result = await client.stateview_get_tick_pool_info(
            token0,
            token1,
            fee,
            tick_spacing,
            hooks,
            TestAsyncUniswap4.test_tick,
        )
        assert result

    # ------ PositionDescriptor tests -----------------------------------------------------
    # Read methods
    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping read tests"
    )
    @pytest.mark.parametrize(
        "token0",
        [
            (USDC_ADDRESS),
            (USDT_ADDRESS),
        ],
    )
    @pytest.mark.asyncio
    async def test_position_descriptor_get_currency_ratio_priority(
        self, client: AsyncUniswap4, token0: str
    ):
        result = await client.position_descriptor_get_currency_ratio_priority(token0)
        assert isinstance(result, int)

    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping read tests"
    )
    @pytest.mark.parametrize(
        "token0, token1",
        [
            pytest.param(USDC_ADDRESS, ETH_ADDRESS, marks=pytest.mark.crosschain),
            (USDT_ADDRESS, ETH_ADDRESS),
        ],
    )
    @pytest.mark.asyncio
    async def test_position_descriptor_get_flip_ratio(
        self, client: AsyncUniswap4, token0: str, token1: str
    ):
        result = await client.position_descriptor_get_flip_ratio(token0, token1)
        assert isinstance(result, bool)

    @pytest.mark.asyncio
    async def test_position_descriptor_get_native_currency_label(
        self, client: AsyncUniswap4
    ):
        result = await client.position_descriptor_get_native_currency_label()
        assert result

    @pytest.mark.asyncio
    @pytest.mark.crosschain
    async def test_position_descriptor_get_pool_manager(self, client: AsyncUniswap4):
        result = await client.position_descriptor_get_pool_manager()
        assert result

    @pytest.mark.asyncio
    async def test_position_descriptor_get_token_uri(self, client: AsyncUniswap4):
        result = await client.position_descriptor_get_token_uri(
            _addr_to_str(client.position_manager_address),
            TestAsyncUniswap4.test_token_id,
        )
        assert result

    @pytest.mark.asyncio
    async def test_position_descriptor_get_wrapped_native_address(
        self, client: AsyncUniswap4
    ):
        result = await client.position_descriptor_get_wrapped_native_address()
        assert result

    # Burn test position.
    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping write tests"
    )
    @pytest.mark.parametrize(
        "pool_key, hook_data, custom_nonce",
        [
            pytest.param(eth_usdc_poolkey, b"", None, marks=pytest.mark.crosschain),
        ],
    )
    @pytest.mark.asyncio
    async def test_burn_position(
        self,
        client: AsyncUniswap4,
        pool_key: PoolKey,
        hook_data: bytes,
        custom_nonce: Nonce | None,
    ):
        recipient = _addr_to_str(client.address)
        # Removing liquidity before burning position, otherwise burn will revert since position is not empty
        tx = await client.decrease_liquidity(
            pool_key,
            TestAsyncUniswap4.test_token_id,
            0,
            0,
            (
                await client.stateview_get_position_info(
                    pool_key.currency0,
                    pool_key.currency1,
                    pool_key.fee,
                    pool_key.tick_spacing,
                    pool_key.hooks,
                    recipient,
                    -600,
                    600,
                    TestAsyncUniswap4.test_token_id,
                )
            )["liquidity"],
            recipient,
            hook_data,
            custom_nonce,
        )
        assert tx
        tx_receipt = await client.w3.eth.wait_for_transaction_receipt(
            tx, timeout=RECEIPT_TIMEOUT
        )
        assert tx_receipt["status"], (
            f"Transaction failed with status {tx_receipt['status']}; tx_receipt: {tx_receipt}"
        )

        # Now burn the position
        tx = await client.burn_position(
            pool_key,
            TestAsyncUniswap4.test_token_id,
            0,
            0,
            recipient,
            hook_data,
            custom_nonce,
        )
        assert tx

        tx_receipt = await client.w3.eth.wait_for_transaction_receipt(
            tx, timeout=RECEIPT_TIMEOUT
        )
        assert tx_receipt["status"], (
            f"Transaction failed with status {tx_receipt['status']}; tx_receipt: {tx_receipt}"
        )

    # ------ UniversalRouter tests --------------------------------------------------------
    @pytest.mark.asyncio
    @pytest.mark.crosschain
    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping quote tests"
    )
    async def test_universal_router_execute_simple_command(
        self,
        client: AsyncUniswap4,
    ):
        commands: list = [
            universal_router_commands["WRAP_ETH"],
        ]
        actions: list = [
            [],
        ]
        params: list = [
            [
                [
                    _addr_to_str(client.address),
                    1 * ONE_ETH,
                ],
            ],
        ]
        tx = await client.universal_router_execute(
            commands, actions, params, ether_amount=1 * ONE_ETH
        )
        assert tx

        tx_receipt = await client.w3.eth.wait_for_transaction_receipt(
            tx, timeout=RECEIPT_TIMEOUT
        )
        assert tx_receipt["status"], (
            f"Transaction failed with status {tx_receipt['status']}; tx_receipt: {tx_receipt}"
        )

    @pytest.mark.asyncio
    @pytest.mark.crosschain
    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping swaps tests"
    )
    async def test_universal_router_execute_composite_command(
        self,
        client: AsyncUniswap4,
    ):
        if eth_usdc_poolkey.currency0.lower() < eth_usdc_poolkey.currency1.lower():
            zero_for_one: bool = True
        else:
            zero_for_one = False
        qty: int = 1 * ONE_ETH
        qtycap: int = await client.get_quote_exact_input_single(
            eth_usdc_poolkey.currency0,
            eth_usdc_poolkey.currency1,
            qty,
            eth_usdc_poolkey.fee,
            eth_usdc_poolkey.tick_spacing,
            eth_usdc_poolkey.hooks,
            b"",
        )
        qtycap = int((1 - client.max_slippage) * qtycap)

        commands: list = [
            universal_router_commands["V4_SWAP"],
        ]
        actions: list = [
            [
                v4_actions["SWAP_EXACT_IN_SINGLE"],
                v4_actions["SETTLE_ALL"],
                v4_actions["TAKE_ALL"],
            ],
        ]

        params: list = [
            [
                [
                    (
                        astuple(eth_usdc_poolkey),
                        zero_for_one,
                        qty,
                        qtycap,
                        0,  # min_hop_price_x_36
                        b"",
                    )
                ],
                [
                    eth_usdc_poolkey.currency0,
                    qty,
                ],
                [
                    eth_usdc_poolkey.currency1,
                    qtycap,
                ],
            ],
        ]
        tx = await client.universal_router_execute(
            commands, actions, params, ether_amount=qty
        )
        assert tx

        tx_receipt = await client.w3.eth.wait_for_transaction_receipt(
            tx, timeout=RECEIPT_TIMEOUT
        )
        assert tx_receipt["status"], (
            f"Transaction failed with status {tx_receipt['status']}; tx_receipt: {tx_receipt}"
        )

    @pytest.mark.asyncio
    @pytest.mark.crosschain
    @pytest.mark.skipif(
        current_network in skip_quotes_swaps_networks, reason="Skipping swaps tests"
    )
    async def test_universal_router_execute_multiaction(
        self,
        client: AsyncUniswap4,
    ):
        if eth_usdc_poolkey.currency0.lower() < eth_usdc_poolkey.currency1.lower():
            zero_for_one: bool = True
        else:
            zero_for_one = False
        qty: int = 1 * ONE_ETH
        qtycap: int = await client.get_quote_exact_input_single(
            eth_usdc_poolkey.currency0,
            eth_usdc_poolkey.currency1,
            qty,
            eth_usdc_poolkey.fee,
            eth_usdc_poolkey.tick_spacing,
            eth_usdc_poolkey.hooks,
            b"",
        )
        qtycap = int((1 - client.max_slippage) * qtycap)
        ether_value = ONE_ETH

        # Executes a WRAP_ETH followed by a V4_SWAP in the same transaction
        commands: list = [
            universal_router_commands["WRAP_ETH"],
            universal_router_commands["V4_SWAP"],
        ]

        # List of actions for each command, in this case we have 0 action for the WRAP_ETH command and 3 actions for the V4_SWAP command (swap, settle and take)
        # As WRAP_ETH command does not require any action, we pass an empty list for it
        actions: list = [
            [],
            [
                v4_actions["SWAP_EXACT_IN_SINGLE"],
                v4_actions["SETTLE_ALL"],
                v4_actions["TAKE_ALL"],
            ],
        ]

        # List of parameters for each action, the first element of the list corresponds to the parameters for the WRAP_ETH command (recipient and amount),
        # and the second element corresponds to the parameters for each of the 3 actions of the V4_SWAP command
        params: list = [
            [
                [
                    _addr_to_str(client.address),
                    ether_value,
                ],
            ],
            [
                [
                    (
                        astuple(eth_usdc_poolkey),
                        zero_for_one,
                        qty,
                        qtycap,
                        0,  # min_hop_price_x_36
                        b"",
                    )
                ],
                [
                    eth_usdc_poolkey.currency0,
                    qty,
                ],
                [
                    eth_usdc_poolkey.currency1,
                    qtycap,
                ],
            ],
        ]
        # Both commands use ether as input token, so we set the ether_amount to the sum of the ether required for each commands
        tx = await client.universal_router_execute(
            commands, actions, params, ether_amount=(ether_value + qty)
        )
        assert tx

        tx_receipt = await client.w3.eth.wait_for_transaction_receipt(
            tx, timeout=RECEIPT_TIMEOUT
        )
        assert tx_receipt["status"], (
            f"Transaction failed with status {tx_receipt['status']}; tx_receipt: {tx_receipt}"
        )

    # Smoke tests for the rest of contracts, to ensure that the contract is deployed and accessible, but without testing the actual functionality of the contract
    # ------ PositionManager test --------------------------------------------------------
    @pytest.mark.crosschain
    @pytest.mark.asyncio
    async def test_position_manager_get_weth9(self, client: AsyncUniswap4):
        result = await client.position_manager_get_weth9()
        assert is_same_address(result, WETH_ADDRESS)

    # ------ PoolManager test ------------------------------------------------------------
    @pytest.mark.crosschain
    @pytest.mark.asyncio
    async def test_pool_manager_get_owner(self, client: AsyncUniswap4):
        result = await client.pool_manager_get_owner()
        assert result != ""

    # ------ Quoter test ------------------------------------------------------------
    @pytest.mark.crosschain
    @pytest.mark.asyncio
    async def test_quoter_get_pool_manager(self, client: AsyncUniswap4):
        result = str(await client.quoter.functions.poolManager().call())
        assert result != ""

    # ------ Router test ------------------------------------------------------------
    @pytest.mark.crosschain
    @pytest.mark.asyncio
    async def test_router_get_pool_manager(self, client: AsyncUniswap4):
        result = str(await client.router.functions.poolManager().call())
        assert result != ""

    # ------ StateView test ------------------------------------------------------------
    @pytest.mark.crosschain
    @pytest.mark.asyncio
    async def test_stateview_get_pool_manager(self, client: AsyncUniswap4):
        result = str(await client.stateview.functions.poolManager().call())
        assert result != ""

    # ------ Permit2 test ------------------------------------------------------------
    @pytest.mark.crosschain
    @pytest.mark.asyncio
    async def test_permit2_get_domain_separator(self, client: AsyncUniswap4):
        result = str(await client.permit2.functions.DOMAIN_SEPARATOR().call())
        assert result != ""
