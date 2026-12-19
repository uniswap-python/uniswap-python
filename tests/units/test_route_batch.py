"""Block pinning, transport errors and per-call pool reverts."""

from unittest.mock import Mock

import pytest
from eth_abi import encode
from web3 import Web3

from uniswap.route_quotes import _batch


def function():
    fn = Mock()
    fn.address = "0x" + "12" * 20
    fn.abi = {"outputs": [{"type": "uint256"}]}
    fn._encode_transaction_data.return_value = "0x1234"
    fn.w3 = Web3()
    return fn


def test_batch_uses_bounded_groups_and_handles_pool_reverts():
    provider = Mock()

    def respond(requests):
        assert all(
            method == "eth_call" and params[1] == "0x7b" for method, params in requests
        )
        return [
            {"id": i, "result": "0x" + encode(["uint256"], [i]).hex()}
            if i
            else {"id": i, "error": {"code": 3, "message": "execution reverted"}}
            for i in range(len(requests))
        ]

    provider.make_batch_request.side_effect = respond
    results = _batch(provider, [function()] * 12, 123)
    assert provider.make_batch_request.call_count == 2
    assert results[0] is results[10] is None
    assert results[1] == results[11] == (1,)


@pytest.mark.parametrize(
    "replies",
    [
        [{"id": 1, "result": "0x"}],
        [{"id": 1, "result": "0x"}, {"id": 1, "result": "0x"}],
        [
            {"id": 1, "result": "0x"},
            {"id": 2, "error": {"code": -32005, "message": "rate limited"}},
        ],
        [{"id": 1, "result": "0x"}, {"id": 2, "result": None}],
        {"error": {"code": -32005, "message": "rate limited"}},
    ],
)
def test_bad_rpc_responses_never_produce_a_partial_winner(replies):
    provider = Mock()
    provider.make_batch_request.return_value = replies
    with pytest.raises((ValueError, TypeError, RuntimeError)):
        _batch(provider, [function()] * 2, 123)


def test_explicitly_unsupported_batch_retries_serial_at_same_block():
    provider = Mock()
    provider.make_batch_request.return_value = {"error": {"code": -32600}}
    fn = function()
    fn.call.return_value = 456
    assert _batch(provider, [fn, fn], 123) == [(456,), (456,)]
    fn.call.assert_called_with(block_identifier=123)
