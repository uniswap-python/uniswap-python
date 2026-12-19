#!/usr/bin/env python3
"""Compatibility entry point. New integrations should run unipy directly."""

from uniswap.cli import main

if __name__ == "__main__":
    # The original script defaulted to v3 regardless of UNISWAP_VERSION.
    main(default_map={"version": "3"})
