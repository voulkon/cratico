from diavgeia_project.settings.external_services import build_opensearch_url


def test_build_opensearch_url_without_password_is_unchanged():
    url = "http://opensearch:9200"
    assert build_opensearch_url(url, "admin", "") == url


def test_build_opensearch_url_embeds_encoded_credentials():
    url = build_opensearch_url(
        "http://opensearch:9200/path?x=1",
        "user/name",
        "p@ss/w:rd",
    )
    assert url == "http://user%2Fname:p%40ss%2Fw%3Ard@opensearch:9200/path?x=1"


def test_build_opensearch_url_defaults_username_to_admin():
    assert (
        build_opensearch_url("https://opensearch:9200", "", "secret")
        == "https://admin:secret@opensearch:9200"
    )


def test_build_opensearch_url_keeps_existing_credentials():
    url = "http://embedded:creds@opensearch:9200"
    assert build_opensearch_url(url, "admin", "secret") == url
