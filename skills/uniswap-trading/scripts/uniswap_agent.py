#!/usr/bin/env python3
"""Compatibility entry point. New integrations should run unipy directly."""

from uniswap.cli import main

if __name__ == "__main__":
    # Preserve both the original v3 default and integer base-unit inputs.
    main(
        default_map={
            "version": "3",
            "quote": {"base_units": True, "fee": "0.3%"},
            "swap": {"base_units": True, "fee": "0.3%"},
        }
    )
