"""Tests for notification limits, bulk processing bounds, and task ownership (task 20)."""

from datetime import timedelta
from unittest.mock import Mock, patch

import pytest
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from api.utils.task_ownership import register_task_owner, task_belongs_to_user
from notifications.constants import (
    MAX_CHECK_LOOKBACK_DAYS,
    MAX_KEYWORD_LENGTH,
    MAX_KEYWORDS_PER_SUBSCRIPTION,
)

pytestmark = [pytest.mark.django_db, pytest.mark.fast]


@pytest.fixture(autouse=True)
def clear_task_owner_keys():
    try:
        from django_redis import get_redis_connection

        redis = get_redis_connection("default")
        for key in redis.scan_iter("task:owner:*"):
            redis.delete(key)
    except Exception:
        pass
    yield


class TestCheckNowLimits:
    def _post(self, client, subscription, **params):
        from urllib.parse import urlencode

        query = f"?{urlencode(params)}" if params else ""
        with patch(
            "notifications.tasks.check_single_subscription.delay",
            return_value=Mock(id="check-task-1"),
        ) as mock_delay:
            response = client.post(
                f"/api/notifications/subscriptions/{subscription.id}/check-now/{query}"
            )
        return response, mock_delay

    def test_lookback_days_clamped_to_bounds(
        self, authenticated_client, notification_subscription
    ):
        response, mock_delay = self._post(
            authenticated_client, notification_subscription, lookback_days=999999
        )
        assert response.status_code == 200
        assert response.data["lookback_days"] == MAX_CHECK_LOOKBACK_DAYS
        assert mock_delay.call_args.kwargs["lookback_days"] == MAX_CHECK_LOOKBACK_DAYS

        response, mock_delay = self._post(
            authenticated_client, notification_subscription, lookback_days=-50
        )
        assert response.status_code == 200
        assert response.data["lookback_days"] == 1
        assert mock_delay.call_args.kwargs["lookback_days"] == 1

    def test_default_lookback_days_is_one(
        self, authenticated_client, notification_subscription
    ):
        response, mock_delay = self._post(
            authenticated_client, notification_subscription
        )
        assert response.status_code == 200
        assert response.data["lookback_days"] == 1
        assert mock_delay.call_args.kwargs["lookback_days"] == 1

    def test_invalid_lookback_days_returns_400(
        self, authenticated_client, notification_subscription
    ):
        response, mock_delay = self._post(
            authenticated_client, notification_subscription, lookback_days="abc"
        )
        assert response.status_code == 400
        mock_delay.assert_not_called()

    def test_check_now_registers_task_owner(
        self, authenticated_client, user, notification_subscription
    ):
        response, _mock_delay = self._post(
            authenticated_client, notification_subscription
        )
        assert response.status_code == 200
        assert task_belongs_to_user("check-task-1", user) is True

    @override_settings(NOTIFICATION_CHECK_THROTTLE_RATE="1/m")
    def test_check_now_is_throttled(
        self, authenticated_client, notification_subscription
    ):
        first, _ = self._post(authenticated_client, notification_subscription)
        second, mock_delay = self._post(authenticated_client, notification_subscription)
        assert first.status_code == 200
        assert second.status_code == 429
        assert second["Retry-After"]

    def test_task_level_lookback_guard(self, notification_subscription):
        from notifications.tasks import check_single_subscription

        with patch(
            "notifications.tasks.notification_tasks.find_matching_decisions",
            return_value=[],
        ):
            result = check_single_subscription(
                notification_subscription.id, lookback_days=10**9
            )
        assert result["lookback_days"] == 3650


class TestSubscriptionLimits:
    def test_rejects_too_many_keywords(self, authenticated_client, organization):
        response = authenticated_client.post(
            "/api/notifications/subscriptions/",
            {
                "organization_uid": organization.uid,
                "keywords": [
                    f"keyword-{i}" for i in range(MAX_KEYWORDS_PER_SUBSCRIPTION + 1)
                ],
            },
            format="json",
        )
        assert response.status_code == 400
        assert "keywords" in response.data

    def test_rejects_oversized_keyword(self, authenticated_client, organization):
        response = authenticated_client.post(
            "/api/notifications/subscriptions/",
            {
                "organization_uid": organization.uid,
                "keywords": ["x" * (MAX_KEYWORD_LENGTH + 1)],
            },
            format="json",
        )
        assert response.status_code == 400
        assert "keywords" in response.data

    def test_update_rejects_oversized_keyword(
        self, authenticated_client, notification_subscription
    ):
        response = authenticated_client.patch(
            f"/api/notifications/subscriptions/{notification_subscription.id}/",
            {"keywords": ["x" * (MAX_KEYWORD_LENGTH + 1)]},
            format="json",
        )
        assert response.status_code == 400
        assert "keywords" in response.data

    def test_subscription_count_cap(
        self, authenticated_client, user, organization, monkeypatch
    ):
        from conftest import NotificationSubscriptionFactory, OrganizationFactory
        from notifications import views as notification_views

        monkeypatch.setattr(notification_views, "MAX_SUBSCRIPTIONS_PER_USER", 2)
        NotificationSubscriptionFactory(user=user, organization=organization)
        NotificationSubscriptionFactory(
            user=user, organization=OrganizationFactory()
        )
        new_org = OrganizationFactory()

        response = authenticated_client.post(
            "/api/notifications/subscriptions/",
            {"organization_uid": new_org.uid},
            format="json",
        )
        assert response.status_code == 400
        assert response.data["error"] == "subscription_limit_reached"


def _enable_bulk_processing(user):
    user.subscription.can_queue_bulk_tasks = True
    user.subscription.save(update_fields=["can_queue_bulk_tasks"])
    user.subscription_expires = timezone.now() + timedelta(days=1)
    user.save(update_fields=["subscription_expires"])


class TestProcessDocumentsLimits:
    URL = "/api/tasks/process/"

    def test_expired_subscription_returns_403(self, authenticated_client, user):
        user.subscription.can_queue_bulk_tasks = True
        user.subscription.save(update_fields=["can_queue_bulk_tasks"])
        user.subscription_expires = timezone.now() - timedelta(days=1)
        user.save(update_fields=["subscription_expires"])

        with patch(
            "api.custom_views.document_processing.process_documents_task.delay"
        ) as mock_delay:
            response = authenticated_client.post(
                self.URL, {"ada_list": ["ADA1"]}, format="json"
            )
        assert response.status_code == 403
        mock_delay.assert_not_called()

    def test_inactive_plan_returns_403(self, authenticated_client, user):
        user.subscription.can_queue_bulk_tasks = False
        user.subscription.save(update_fields=["can_queue_bulk_tasks"])

        with patch(
            "api.custom_views.document_processing.process_documents_task.delay"
        ) as mock_delay:
            response = authenticated_client.post(
                self.URL, {"ada_list": ["ADA1"]}, format="json"
            )
        assert response.status_code == 403
        mock_delay.assert_not_called()

    def test_inputs_are_clamped(self, authenticated_client, user):
        _enable_bulk_processing(user)
        with patch(
            "api.custom_views.document_processing.process_documents_task.delay",
            return_value=Mock(id="bulk-task-1"),
        ) as mock_delay:
            response = authenticated_client.post(
                self.URL,
                {
                    "ada_list": [" ADA1 ", "ADA2"],
                    "from_date": "2024-01-02",
                    "limit": "999999",
                },
                format="json",
            )
        assert response.status_code == 200
        kwargs = mock_delay.call_args.kwargs
        assert kwargs["ada_list"] == ["ADA1", "ADA2"]
        assert kwargs["from_date"] == "2024-01-02"
        assert kwargs["limit"] == 200

    def test_rejects_oversized_ada_list(self, authenticated_client, user):
        _enable_bulk_processing(user)
        with patch(
            "api.custom_views.document_processing.process_documents_task.delay"
        ) as mock_delay:
            response = authenticated_client.post(
                self.URL,
                {"ada_list": [f"ADA{i}" for i in range(101)]},
                format="json",
            )
        assert response.status_code == 400
        mock_delay.assert_not_called()

    def test_rejects_invalid_limit_and_date(self, authenticated_client, user):
        _enable_bulk_processing(user)
        with patch(
            "api.custom_views.document_processing.process_documents_task.delay"
        ) as mock_delay:
            bad_limit = authenticated_client.post(
                self.URL, {"limit": "abc"}, format="json"
            )
            bad_date = authenticated_client.post(
                self.URL, {"from_date": "not-a-date"}, format="json"
            )
        assert bad_limit.status_code == 400
        assert bad_date.status_code == 400
        mock_delay.assert_not_called()


class TestSayHiHardening:
    URL = "/api/tasks/say-hi-to-worker/"

    def test_requires_authentication(self, api_client):
        response = api_client.post(self.URL, {"message": "hi"}, format="json")
        assert response.status_code in (401, 403)

    def test_rejects_invalid_payload(self, authenticated_client):
        non_string = authenticated_client.post(
            self.URL, {"message": 123}, format="json"
        )
        too_long = authenticated_client.post(
            self.URL, {"message": "x" * 201}, format="json"
        )
        assert non_string.status_code == 400
        assert too_long.status_code == 400

    def test_valid_message_queues_task(self, authenticated_client):
        with patch(
            "api.custom_views.say_hi.say_hi_task.delay",
            return_value=Mock(id="say-hi-task-1"),
        ) as mock_delay:
            response = authenticated_client.post(
                self.URL, {"message": "hello"}, format="json"
            )
        assert response.status_code == 200
        mock_delay.assert_called_once_with(message="hello")

    @override_settings(SAY_HI_THROTTLE_RATE="1/m")
    def test_throttled(self, authenticated_client):
        with patch(
            "api.custom_views.say_hi.say_hi_task.delay",
            return_value=Mock(id="say-hi-task-2"),
        ) as mock_delay:
            first = authenticated_client.post(
                self.URL, {"message": "one"}, format="json"
            )
            second = authenticated_client.post(
                self.URL, {"message": "two"}, format="json"
            )
        assert first.status_code == 200
        assert second.status_code == 429
        assert mock_delay.call_count == 1


class TestTaskStatusOwnership:
    def _url(self, task_id):
        return f"/api/tasks/status/{task_id}/"

    def test_foreign_task_id_returns_404(self, user):
        from conftest import UserFactory

        register_task_owner("owned-task-1", user)
        other = UserFactory()
        other_client = APIClient()
        other_client.force_authenticate(other)

        with patch("api.custom_views.task_status.AsyncResult") as mock_async:
            response = other_client.get(self._url("owned-task-1"))
        assert response.status_code == 404
        mock_async.assert_not_called()

    def test_unregistered_task_id_returns_404(self, authenticated_client):
        response = authenticated_client.get(self._url("never-registered-task"))
        assert response.status_code == 404

    def test_owner_gets_status_without_result_payload(
        self, authenticated_client, user
    ):
        register_task_owner("owned-task-2", user)
        fake_result = Mock(status="SUCCESS", ready=Mock(return_value=True))
        fake_result.result = {"secret": "do-not-leak"}
        with patch(
            "api.custom_views.task_status.AsyncResult", return_value=fake_result
        ):
            response = authenticated_client.get(self._url("owned-task-2"))

        assert response.status_code == 200
        assert response.data == {
            "task_id": "owned-task-2",
            "status": "SUCCESS",
            "ready": True,
        }
        assert "result" not in response.data
