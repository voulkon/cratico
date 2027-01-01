import pytest

from api.views.search.entity_search_utils import highlight_query_in_text

pytestmark = [pytest.mark.fast]


def test_highlight_escapes_source_html():
    result = highlight_query_in_text("<script>alert(1)</script> foo bar", "foo")

    assert "<script>" not in result
    assert "&lt;script&gt;" in result
    assert "<mark>foo</mark>" in result


def test_highlight_escapes_query_html():
    result = highlight_query_in_text("value <img onerror=alert(1)>", "<img")

    assert "<img" not in result
    assert "&lt;mark&gt;" not in result
    assert "<mark>&lt;img</mark>" in result


def test_highlight_escapes_without_query():
    result = highlight_query_in_text("<b>text</b>", "")

    assert result == "&lt;b&gt;text&lt;/b&gt;"
