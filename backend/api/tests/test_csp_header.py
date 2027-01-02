import pytest

pytestmark = [pytest.mark.django_db, pytest.mark.fast]


def test_django_responses_send_content_security_policy(api_client):
    response = api_client.get("/api/auth/me/")

    assert response.status_code == 401
    policy = response["Content-Security-Policy"]
    assert "default-src 'self'" in policy
    assert "object-src 'none'" in policy
    assert "base-uri 'self'" in policy
    assert "frame-ancestors 'self'" in policy
