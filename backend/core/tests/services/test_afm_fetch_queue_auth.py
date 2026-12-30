from unittest.mock import MagicMock, patch

from core.services.afm_fetch_queue_service import AFMFetchQueueService
from gemi.exceptions import GemiAuthenticationError

import pytest

pytestmark = pytest.mark.fast


def _make_queue(redis_mock):
    with patch(
        "core.services.afm_fetch_queue_service.get_redis_connection",
        return_value=redis_mock,
    ):
        return AFMFetchQueueService()


def test_authentication_failure_requeues_batch_and_stops():
    redis_mock = MagicMock()
    redis_mock.set.return_value = True
    redis_mock.zpopmax.side_effect = [
        [("111111111", 9.0)],
        [("222222222", 8.0)],
        [],
    ]

    queue = _make_queue(redis_mock)

    with patch.object(
        AFMFetchQueueService, "get_pending_count", return_value=0
    ), patch(
        "core.services.afm_fetch_queue_service.GemiService.is_configured",
        return_value=True,
    ), patch(
        "core.services.afm_fetch_queue_service.GemiService.fetch_companies_by_afm",
        side_effect=GemiAuthenticationError("Authentication failed: Unauthorized"),
    ):
        stats = queue.process_batch(batch_size=2)

    assert stats["status"] == "authentication_failed"
    assert stats["failed"] == 0
    assert stats["processed"] == 0
    requeued = [call.args for call in redis_mock.zadd.call_args_list]
    assert requeued == [
        (AFMFetchQueueService.PENDING_KEY, {"111111111": 9.0}),
        (AFMFetchQueueService.PENDING_KEY, {"222222222": 8.0}),
    ]
    sadd_keys = {call.args[0] for call in redis_mock.sadd.call_args_list}
    assert AFMFetchQueueService.FETCHED_KEY not in sadd_keys
    assert AFMFetchQueueService.FAILED_KEY not in sadd_keys
    srem_calls = {call.args for call in redis_mock.srem.call_args_list}
    assert (AFMFetchQueueService.ACTIVE_KEY, "111111111") in srem_calls
    assert (AFMFetchQueueService.ACTIVE_KEY, "222222222") in srem_calls


def test_missing_api_key_skips_batch_without_popping():
    redis_mock = MagicMock()
    queue = _make_queue(redis_mock)

    with patch(
        "core.services.afm_fetch_queue_service.GemiService.is_configured",
        return_value=False,
    ):
        stats = queue.process_batch(batch_size=2)

    assert stats["status"] == "not_configured"
    assert stats["processed"] == 0
    redis_mock.zpopmax.assert_not_called()
