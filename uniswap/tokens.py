from eth_typing.evm import ChecksumAddress
from web3 import Web3

tokens_mainnet: dict[str, ChecksumAddress] = {
    k: Web3.to_checksum_address(v)
    for k, v in {
        "ETH": "0x0000000000000000000000000000000000000000",
        "WETH": "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2",
        "DAI": "0x6B175474E89094C44Da98b954EedeAC495271d0F",
        "BAT": "0x0D8775F648430679A709E98d2b0Cb6250d2887EF",
        "WBTC": "0x2260FAC5E5542a773Aa44fBCfeDf7C193bc2C599",
        "UNI": "0x1f9840a85d5aF5bf1D1762F925BDADdC4201F984",
        "USDC": "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48",
        "USDT": "0xdAC17F958D2ee523a2206206994597C13D831ec7",
    }.items()
}

tokens_rinkeby: dict[str, ChecksumAddress] = {
    k: Web3.to_checksum_address(v)
    for k, v in {
        "ETH": "0x0000000000000000000000000000000000000000",
        "DAI": "0x2448eE2641d78CC42D7AD76498917359D961A783",
        "BAT": "0xDA5B056Cfb861282B4b59d29c9B395bcC238D29B",
    }.items()
}

tokens_sepolia: dict[str, ChecksumAddress] = {
    k: Web3.to_checksum_address(v)
    for k, v in {
        "ETH": "0x0000000000000000000000000000000000000000",
        "WETH": "0xfFf9976782d46CC05630D1f6eBAb18b2324d6B14",
        "DAI": "0xFF34B3d4Aee8ddCd6F9AFFFB6Fe49bD371b8a357",
        "USDC": "0x1c7D4B196Cb0C7B01d743Fbc6116a902379C7238",
        "USDT": "0xaA8E23Fb1079EA71e0a56F48a2aA51851D8433D0",
        "UNI": "0x1f9840a85d5af5bf1d1762f925bdaddc4201f984",
    }.items()
}

tokens_arbitrum: dict[str, ChecksumAddress] = {
    k: Web3.to_checksum_address(v)
    for k, v in {
        "ETH": "0x0000000000000000000000000000000000000000",
        "WETH": "0x82aF49447D8a07e3bd95BD0d56f35241523fBab1",
        "DAI": "0xda10009cbd5d07dd0cecc66161fc93d7c9000da1",
        "USDC": "0xaf88d065e77c8cC2239327C5EDb3A432268e5831",
        "USDT": "0xFd086bC7CD5C481DCC9C85ebE478A1C0b69FCbb9",
        "UNI": "0xfa7f8980b0f1e64a2062791cc3b0871572f1f7f0",
    }.items()
}

tokens_unichain: dict[str, ChecksumAddress] = {
    k: Web3.to_checksum_address(v)
    for k, v in {
        "ETH": "0x0000000000000000000000000000000000000000",
        "WETH": "0x4200000000000000000000000000000000000006",
        "USDC": "0x078D782b760474a361dDA0AF3839290b0EF57AD6",
        "USDT": "0x9151434b16b9763660705744891fA906F660EcC5",
        "DAI": "0x20CAb320A855b39F724131C69424240519573f81",
        "UNI": "0x8f187aA05619a017077f5308904739877ce9eA21",
    }.items()
}

tokens_optimism: dict[str, ChecksumAddress] = {
    k: Web3.to_checksum_address(v)
    for k, v in {
        "ETH": "0x0000000000000000000000000000000000000000",
        "WETH": "0x4200000000000000000000000000000000000006",
        "USDC": "0x0b2C639c533813f4Aa9D7837CAf62653d097Ff85",
        "USDT": "0x94b008aA00579c1307B0EF2c499aD98a8ce58e58",
        "DAI": "0xDA10009cBd5D07dd0CeCc66161FC93D7c9000da1",
        "UNI": "0x6fd9d7AD17242c41f7131d257212c54A0e816691",
    }.items()
}

tokens_base: dict[str, ChecksumAddress] = {
    k: Web3.to_checksum_address(v)
    for k, v in {
        "ETH": "0x0000000000000000000000000000000000000000",
        "WETH": "0x4200000000000000000000000000000000000006",
        "USDC": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",
        "USDT": "0xfde4C96c8593536E31F229EA8f37b2ADa2699bb2",
        "DAI": "0x50c5725949A6F0c72E6C4a641F24049A917DB0Cb",
        "UNI": "0xc3De830EA07524a0761646a6a4e4be0e114a3C83",
    }.items()
}

tokens_polygon: dict[str, ChecksumAddress] = {
    k: Web3.to_checksum_address(v)
    for k, v in {
        "ETH": "0x0000000000000000000000000000000000000000",
        "WETH": "0x0d500B1d8E8eF31E21C99d1Db9A6444d3ADf1270",
        "USDC": "0x3c499c542cEF5E3811e1192ce70d8cC03d5c3359",
        "USDT": "0xc2132D05D31c914a87C6611C10748AEb04B58e8F",
        "DAI": "0xc2132D05D31c914a87C6611C10748AEb04B58e8F",  # used USDT instead
        "UNI": "0x7ceB23fD6bC0adD59E62ac25578270cFf1b9f619",  # used WETH instead
    }.items()
}

tokens_ink: dict[str, ChecksumAddress] = {
    k: Web3.to_checksum_address(v)
    for k, v in {
        "ETH": "0x0000000000000000000000000000000000000000",
        "WETH": "0x4200000000000000000000000000000000000006",
        "USDC": "0x2D270e6886d130D724215A266106e6832161EAEd",
        "USDT": "0xAd09Cd20e513E4d8cB78036F77Ab9AfdE8555929",  # used kHYPE instead, no proper stables pool
        "DAI": "0xF1815bd50389c46847f0Bda824eC8da914045D14",  # used USDC instead
        "UNI": "0xe343167631d89B6Ffc58B88d6b7fB0228795491D",  # used USDg
    }.items()
}

tokens_soneium: dict[str, ChecksumAddress] = {
    k: Web3.to_checksum_address(v)
    for k, v in {
        "ETH": "0x0000000000000000000000000000000000000000",
        "WETH": "0x4200000000000000000000000000000000000006",
        "USDC": "0xbA9986D2381edf1DA03B0B9c1f8b00dc4AacC369",
        "USDT": "0x3A337a6adA9d885b6Ad95ec48F9b75f197b5AE35",
        "DAI": "0xbA9986D2381edf1DA03B0B9c1f8b00dc4AacC369",  # used USDC instead
        "UNI": "0x3f99231dD03a9F0E7e3421c92B7b90fbe012985a",  # used USDCC instead
    }.items()
}

tokens_avalanche: dict[str, ChecksumAddress] = {
    k: Web3.to_checksum_address(v)
    for k, v in {
        "ETH": "0x0000000000000000000000000000000000000000",
        "WETH": "0xB31f66AA3C1e785363F0875A1B74E27b85FD66c7",
        "USDC": "0xB97EF9Ef8734C71904D8002F8b6Bc66Dd9c48a6E",
        "USDT": "0x9702230A8Ea53601f5cD2dc00fDBc13d4dF4A8c7",
        "DAI": "0xB97EF9Ef8734C71904D8002F8b6Bc66Dd9c48a6E",
        "UNI": "0xD24C2Ad096400B6FBcd2ad8B24E7acBc21A1da64",  # used FRAX instead
    }.items()
}

tokens_bnb: dict[str, ChecksumAddress] = {
    k: Web3.to_checksum_address(v)
    for k, v in {
        "ETH": "0x0000000000000000000000000000000000000000",
        "WETH": "0xbb4CdB9CBd36B01bD1cBaEBF2De08d9173bc095c",
        "USDC": "0x55d398326f99059fF775485246999027B3197955",  # using BUSDT as no proper pool
        "USDT": "0x8AC76a51cc950d9822D68b83fE1Ad97B32Cd580d",  # using USDC
        "DAI": "0x55d398326f99059fF775485246999027B3197955",  # using BUSDT as no proper pool
        "UNI": "0xBf5140A22578168FD562DCcF235E5D43A02ce9B1",
    }.items()
}

tokens_celo: dict[str, ChecksumAddress] = {
    k: Web3.to_checksum_address(v)
    for k, v in {
        "ETH": "0x471EcE3750Da237f93B8E339c536989b8978a438",
        "WETH": "0x471EcE3750Da237f93B8E339c536989b8978a438",
        "USDC": "0x48065fbBE25f71C9282ddf5e1cD6D6A887483D5e",  # USDT
        "USDT": "0x48065fbBE25f71C9282ddf5e1cD6D6A887483D5e",
        "DAI": "0x48065fbBE25f71C9282ddf5e1cD6D6A887483D5e",
        "UNI": "0x48065fbBE25f71C9282ddf5e1cD6D6A887483D5e",
    }.items()
}

tokens_monad: dict[str, ChecksumAddress] = {
    k: Web3.to_checksum_address(v)
    for k, v in {
        "ETH": "0x0000000000000000000000000000000000000000",
        "WETH": "0x3bd359C1119dA7Da1D913D1C4D2B7c461115433A",
        "USDC": "0x754704Bc059F8C67012fEd69BC8A327a5aafb603",
        "USDT": "0xaB6e5a0C3799d020c790D34F7B2C02639e238AF7",  # using syrupUSDC
        "DAI": "0x754704Bc059F8C67012fEd69BC8A327a5aafb603",
        "UNI": "0x0555E30da8f98308EdB960aa94C0Db47230d2B9c",  # using WBTC
    }.items()
}

tokens_megaeth: dict[str, ChecksumAddress] = {
    k: Web3.to_checksum_address(v)
    for k, v in {
        "ETH": "0x0000000000000000000000000000000000000000",
        "WETH": "0x4200000000000000000000000000000000000006",
        "USDC": "0xFAfDdbb3FC7688494971a79cc65DCa3EF82079E7",  # USDM
        "USDT": "0xFAfDdbb3FC7688494971a79cc65DCa3EF82079E7",
        "DAI": "0xFAfDdbb3FC7688494971a79cc65DCa3EF82079E7",
        "UNI": "0xFAfDdbb3FC7688494971a79cc65DCa3EF82079E7",
    }.items()
}

tokens_robinhood: dict[str, ChecksumAddress] = {
    k: Web3.to_checksum_address(v)
    for k, v in {
        "ETH": "0x0000000000000000000000000000000000000000",
        "WETH": "0x0Bd7D308f8E1639FAb988df18A8011f41EAcAD73",
        "USDC": "0x5fc5360D0400a0Fd4f2af552ADD042D716F1d168",  # using USDG
        "USDT": "0x5d3a1Ff2b6BAb83b63cd9AD0787074081a52ef34",  # using USDe
        "DAI": "0x5fc5360D0400a0Fd4f2af552ADD042D716F1d168",  # using GLD
        "UNI": "0xd0601CE157Db5bdC3162BbaC2a2C8aF5320D9EEC",  # using NVDA
    }.items()
}

tokens_zora: dict[str, ChecksumAddress] = {
    k: Web3.to_checksum_address(v)
    for k, v in {
        "ETH": "0x0000000000000000000000000000000000000000",
        "WETH": "0x4200000000000000000000000000000000000006",
        "USDC": "0xCccCCccc7021b32EBb4e8C08314bD62F7c653EC4",
        "USDT": "0xCccCCccc7021b32EBb4e8C08314bD62F7c653EC4",
        "DAI": "0xCccCCccc7021b32EBb4e8C08314bD62F7c653EC4",
        "UNI": "0xCccCCccc7021b32EBb4e8C08314bD62F7c653EC4",
    }.items()
}

tokens_worldchain: dict[str, ChecksumAddress] = {
    k: Web3.to_checksum_address(v)
    for k, v in {
        "ETH": "0x0000000000000000000000000000000000000000",
        "WETH": "0x4200000000000000000000000000000000000006",
        "USDC": "0x2cFc85d8E48F8EAB294be644d9E25C3030863003",  # using WLD
        "USDT": "0x79A02482A880bCE3F13e09Da970dC34db4CD24d1",  # using USDC
        "DAI": "0x2cFc85d8E48F8EAB294be644d9E25C3030863003",
        "UNI": "0x79A02482A880bCE3F13e09Da970dC34db4CD24d1",
    }.items()
}

tokens_xlayer: dict[str, ChecksumAddress] = {
    k: Web3.to_checksum_address(v)
    for k, v in {
        "ETH": "0x0000000000000000000000000000000000000000",
        "WETH": "0xe538905cf8410324e03A5A23C1c177a474D59b2b",
        "USDC": "0xB6CEceAB302E2E4948951eE7843FC24E92933061",  # using WLD
        "USDT": "0x79A02482A880bCE3F13e09Da970dC34db4CD24d1",  # using USDC
        "DAI": "0xB6CEceAB302E2E4948951eE7843FC24E92933061",
        "UNI": "0xB6CEceAB302E2E4948951eE7843FC24E92933061",
    }.items()
}

tokens_tempo: dict[str, ChecksumAddress] = {
    k: Web3.to_checksum_address(v)
    for k, v in {
        "ETH": "0x0000000000000000000000000000000000000000",
    }.items()
}

tokens_arc: dict[str, ChecksumAddress] = {
    k: Web3.to_checksum_address(v)
    for k, v in {
        "ETH": "0x0000000000000000000000000000000000000000",
    }.items()
}

tokens_hyperevm: dict[str, ChecksumAddress] = {
    k: Web3.to_checksum_address(v)
    for k, v in {
        "ETH": "0x0000000000000000000000000000000000000000",
    }.items()
}

tokens_elysium: dict[str, ChecksumAddress] = {
    k: Web3.to_checksum_address(v)
    for k, v in {
        "ETH": "0x0000000000000000000000000000000000000000",
    }.items()
}

# tokens decimals
decimals_mainnet: dict[str, int] = {
    k: v
    for k, v in {
        "ETH": 18,
        "WETH": 18,
        "USDC": 6,
        "USDT": 6,
    }.items()
}

decimals_arbitrum: dict[str, int] = {
    k: v
    for k, v in {
        "ETH": 18,
        "WETH": 18,
        "USDC": 6,
        "USDT": 6,
    }.items()
}

decimals_unichain: dict[str, int] = {
    k: v
    for k, v in {
        "ETH": 18,
        "WETH": 18,
        "USDC": 6,
        "USDT": 6,
    }.items()
}

decimals_optimism: dict[str, int] = {
    k: v
    for k, v in {
        "ETH": 18,
        "WETH": 18,
        "USDC": 6,
        "USDT": 6,
    }.items()
}

decimals_base: dict[str, int] = {
    k: v
    for k, v in {
        "ETH": 18,
        "WETH": 18,
        "USDC": 6,
        "USDT": 6,
    }.items()
}

decimals_polygon: dict[str, int] = {
    k: v
    for k, v in {
        "ETH": 18,
        "WETH": 18,
        "USDC": 6,
        "USDT": 6,
    }.items()
}

decimals_ink: dict[str, int] = {
    k: v
    for k, v in {
        "ETH": 18,
        "WETH": 18,
        "USDC": 6,
        "USDT": 18,  # kHYPE decimals
    }.items()
}

decimals_soneium: dict[str, int] = {
    k: v
    for k, v in {
        "ETH": 18,
        "WETH": 18,
        "USDC": 6,
        "USDT": 6,
    }.items()
}

decimals_avalanche: dict[str, int] = {
    k: v
    for k, v in {
        "ETH": 18,
        "WETH": 18,
        "USDC": 6,
        "USDT": 6,
    }.items()
}

decimals_bnb: dict[str, int] = {
    k: v
    for k, v in {
        "ETH": 18,
        "WETH": 18,
        "USDC": 18,
        "USDT": 18,
    }.items()
}

decimals_monad: dict[str, int] = {
    k: v
    for k, v in {
        "ETH": 18,
        "WETH": 18,
        "USDC": 6,
        "USDT": 6,
    }.items()
}

decimals_robinhood: dict[str, int] = {
    k: v
    for k, v in {
        "ETH": 18,
        "WETH": 18,
        "USDC": 6,
        "USDT": 18,
    }.items()
}

decimals_worldchain: dict[str, int] = {
    k: v
    for k, v in {
        "ETH": 18,
        "WETH": 18,
        "USDC": 18,
        "USDT": 6,
    }.items()
}

decimals_zora: dict[str, int] = {
    k: v
    for k, v in {
        "ETH": 18,
        "WETH": 18,
        "USDC": 6,
        "USDT": 6,
    }.items()
}

decimals_xlayer: dict[str, int] = {
    k: v
    for k, v in {
        "ETH": 18,
        "WETH": 18,
        "USDC": 6,
        "USDT": 6,
    }.items()
}

decimals_megaeth: dict[str, int] = {
    k: v
    for k, v in {
        "ETH": 18,
        "WETH": 18,
        "USDC": 18,
        "USDT": 18,
    }.items()
}

decimals_celo: dict[str, int] = {
    k: v
    for k, v in {
        "ETH": 18,
        "WETH": 18,
        "USDC": 6,
        "USDT": 6,
    }.items()
}


# pools data
pool_data_mainnet: dict[str, tuple[int, int]] = {
    k: (v, z)
    for k, (v, z) in {
        "ETH_USDC": (500, 10),
        "USDC_USDT": (10, 1),
    }.items()
}

pool_data_arbitrum: dict[str, tuple[int, int]] = {
    k: (v, z)
    for k, (v, z) in {
        "ETH_USDC": (500, 10),
        "USDC_USDT": (8, 1),
    }.items()
}

pool_data_unichain: dict[str, tuple[int, int]] = {
    k: (v, z)
    for k, (v, z) in {
        "ETH_USDC": (500, 10),
        "USDC_USDT": (100, 1),
    }.items()
}

pool_data_optimism: dict[str, tuple[int, int]] = {
    k: (v, z)
    for k, (v, z) in {
        "ETH_USDC": (20000, 400),
        "USDC_USDT": (25, 1),
    }.items()
}

pool_data_base: dict[str, tuple[int, int]] = {
    k: (v, z)
    for k, (v, z) in {
        "ETH_USDC": (3000, 60),
        "USDC_USDT": (7, 1),
    }.items()
}

pool_data_polygon: dict[str, tuple[int, int]] = {
    k: (v, z)
    for k, (v, z) in {
        "ETH_USDC": (3000, 60),
        "USDC_USDT": (8, 1),
    }.items()
}

pool_data_ink: dict[str, tuple[int, int]] = {
    k: (v, z)
    for k, (v, z) in {
        "ETH_USDC": (3000, 60),
        "USDC_USDT": (2500, 25),
    }.items()
}

pool_data_soneium: dict[str, tuple[int, int]] = {
    k: (v, z)
    for k, (v, z) in {
        "ETH_USDC": (3000, 60),
        "USDC_USDT": (50, 1),
    }.items()
}

pool_data_avalanche: dict[str, tuple[int, int]] = {
    k: (v, z)
    for k, (v, z) in {
        "ETH_USDC": (500, 10),
        "USDC_USDT": (32, 1),
    }.items()
}

pool_data_bnb: dict[str, tuple[int, int]] = {
    k: (v, z)
    for k, (v, z) in {
        "ETH_USDC": (500, 10),
        "USDC_USDT": (2, 1),
    }.items()
}

pool_data_monad: dict[str, tuple[int, int]] = {
    k: (v, z)
    for k, (v, z) in {
        "ETH_USDC": (500, 10),
        "USDC_USDT": (500, 10),
    }.items()
}

pool_data_robinhood: dict[str, tuple[int, int]] = {
    k: (v, z)
    for k, (v, z) in {
        "ETH_USDC": (500, 10),
        "USDC_USDT": (500, 10),
    }.items()
}

pool_data_worldchain: dict[str, tuple[int, int]] = {
    k: (v, z)
    for k, (v, z) in {
        "ETH_USDC": (3000, 60),
        "USDC_USDT": (1400, 28),
    }.items()
}

pool_data_zora: dict[str, tuple[int, int]] = {
    k: (v, z)
    for k, (v, z) in {
        "ETH_USDC": (3000, 60),  # generic values, there are no actual v4 pools
        "USDC_USDT": (1400, 28),
    }.items()
}

pool_data_xlayer: dict[str, tuple[int, int]] = {
    k: (v, z)
    for k, (v, z) in {
        "ETH_USDC": (3000, 60),  # generic values, there are no actual v4 pools
        "USDC_USDT": (1400, 28),
    }.items()
}

pool_data_megaeth: dict[str, tuple[int, int]] = {
    k: (v, z)
    for k, (v, z) in {
        "ETH_USDC": (3000, 60),  # generic values, there are no actual v4 pools
        "USDC_USDT": (1400, 28),
    }.items()
}

pool_data_celo: dict[str, tuple[int, int]] = {
    k: (v, z)
    for k, (v, z) in {
        "ETH_USDC": (100, 1),
        "USDC_USDT": (100, 1),
    }.items()
}


def get_v3_fee(netname: str) -> int:
    """
    Returns the default fee tier for Uniswap V3 for the current network.
    Used in testing.
    """
    if netname == "bnb" or netname == "robinhood" or netname == "celo":
        return 100
    elif netname == "avalanche" or netname == "xlayer":
        return 500
    else:
        return 3000


def get_tokens(netname: str) -> dict[str, ChecksumAddress]:
    """
    Returns a dict with addresses for tokens for the current net.
    Used in testing.
    """
    if netname == "mainnet":
        return tokens_mainnet
    elif netname == "rinkeby":
        return tokens_rinkeby
    elif netname == "arbitrum":
        return tokens_arbitrum
    elif netname == "unichain":
        return tokens_unichain
    elif netname == "optimism":
        return tokens_optimism
    elif netname == "base":
        return tokens_base
    elif netname == "polygon":
        return tokens_polygon
    elif netname == "ink":
        return tokens_ink
    elif netname == "soneium":
        return tokens_soneium
    elif netname == "avalanche":
        return tokens_avalanche
    elif netname == "bnb":
        return tokens_bnb
    elif netname == "celo":
        return tokens_celo
    elif netname == "monad":
        return tokens_monad
    elif netname == "robinhood":
        return tokens_robinhood
    elif netname == "zora":
        return tokens_zora
    elif netname == "worldchain":
        return tokens_worldchain
    elif netname == "xlayer":
        return tokens_xlayer
    elif netname == "megaeth":
        return tokens_megaeth
    elif netname == "tempo":
        return tokens_tempo
    elif netname == "arc":
        return tokens_arc
    elif netname == "hyperevm":
        return tokens_hyperevm
    elif netname == "elysium":
        return tokens_elysium
    elif netname == "sepolia":
        return tokens_sepolia
    else:
        raise ValueError(f"Unknown net '{netname}'")


def get_decimals(netname: str) -> dict[str, int]:
    """
    Returns a dict with decimals for tokens for the current net.
    Used in testing.
    """
    if netname == "mainnet":
        return decimals_mainnet
    elif netname == "arbitrum":
        return decimals_arbitrum
    elif netname == "unichain":
        return decimals_unichain
    elif netname == "optimism":
        return decimals_optimism
    elif netname == "base":
        return decimals_base
    elif netname == "polygon":
        return decimals_polygon
    elif netname == "ink":
        return decimals_ink
    elif netname == "soneium":
        return decimals_soneium
    elif netname == "avalanche":
        return decimals_avalanche
    elif netname == "bnb":
        return decimals_bnb
    elif netname == "celo":
        return decimals_celo
    elif netname == "monad":
        return decimals_monad
    elif netname == "robinhood":
        return decimals_robinhood
    elif netname == "zora":
        return decimals_zora
    elif netname == "worldchain":
        return decimals_worldchain
    elif netname == "xlayer":
        return decimals_xlayer
    elif netname == "megaeth":
        return decimals_megaeth
    else:
        raise ValueError(f"Unknown net '{netname}'")


def get_pool_data(netname: str) -> dict[str, tuple[int, int]]:
    """
    Returns a dict with pool data for tokens for the current net.
    Used in testing.
    """
    if netname == "mainnet":
        return pool_data_mainnet
    elif netname == "arbitrum":
        return pool_data_arbitrum
    elif netname == "unichain":
        return pool_data_unichain
    elif netname == "optimism":
        return pool_data_optimism
    elif netname == "base":
        return pool_data_base
    elif netname == "polygon":
        return pool_data_polygon
    elif netname == "ink":
        return pool_data_ink
    elif netname == "soneium":
        return pool_data_soneium
    elif netname == "avalanche":
        return pool_data_avalanche
    elif netname == "bnb":
        return pool_data_bnb
    elif netname == "celo":
        return pool_data_celo
    elif netname == "monad":
        return pool_data_monad
    elif netname == "robinhood":
        return pool_data_robinhood
    elif netname == "zora":
        return pool_data_zora
    elif netname == "worldchain":
        return pool_data_worldchain
    elif netname == "xlayer":
        return pool_data_xlayer
    elif netname == "megaeth":
        return pool_data_megaeth
    else:
        raise ValueError(f"Unknown net '{netname}'")
