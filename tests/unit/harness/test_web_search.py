"""web_search — real httpx request building, no network.

httpx.MockTransport intercepts at the transport layer, so the request is
genuinely built, serialised and inspected; only the socket is replaced. The
tests assert on what would have gone over the wire.
"""
from __future__ import annotations

import json

import httpx
import pytest

from harness.tools import web
from harness.tools.registry import ToolRegistry
from harness.tools.web import web_search, image_search


def hit(title="Example", url="https://example.com", content="A snippet."):
    return {"title": title, "url": url, "content": content, "score": 0.9}


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test")


def fake(status=200, body=None, capture=None):
    """Point _client() at a MockTransport and record the request."""
    def handler(request: httpx.Request) -> httpx.Response:
        if capture is not None:
            capture.append(request)
        return httpx.Response(status, json=body if body is not None
                              else {"results": [hit()]})
    return lambda: httpx.Client(transport=httpx.MockTransport(handler))


# ── the request we send ──────────────────────────────────────────────────

def test_the_query_and_defaults_are_sent(monkeypatch):
    sent: list[httpx.Request] = []
    monkeypatch.setattr(web, "_client", fake(capture=sent))

    web_search.run(query="who won the 2026 grand final")

    body = json.loads(sent[0].content)
    assert body["query"] == "who won the 2026 grand final"
    assert body["max_results"] == 5
    assert body["include_answer"] is False
    assert body["include_raw_content"] is False


def test_the_key_rides_in_the_authorization_header(monkeypatch):
    sent: list[httpx.Request] = []
    monkeypatch.setattr(web, "_client", fake(capture=sent))

    web_search.run(query="anything")

    assert sent[0].headers["authorization"] == "Bearer tvly-test"


def test_a_smaller_max_results_is_honoured(monkeypatch):
    sent: list[httpx.Request] = []
    monkeypatch.setattr(web, "_client", fake(capture=sent))

    web_search.run(query="x", max_results=2)

    assert json.loads(sent[0].content)["max_results"] == 2


def test_a_model_asking_for_more_than_five_is_clamped(monkeypatch):
    # The schema says le=5, but a model is free to ignore the schema. The
    # min() in the body is the part that actually holds.
    sent: list[httpx.Request] = []
    monkeypatch.setattr(web, "_client", fake(capture=sent))

    web_search.run(query="x", max_results=50)

    assert json.loads(sent[0].content)["max_results"] == 5


# ── the text we hand back ────────────────────────────────────────────────

def test_results_are_formatted_with_titles_and_urls(monkeypatch):
    monkeypatch.setattr(web, "_client", fake(body={"results": [
        hit(title="First", url="https://one.test", content="one snippet"),
        hit(title="Second", url="https://two.test", content="two snippet")]}))

    out = web_search.run(query="q")

    assert "[1] First" in out
    assert "https://one.test" in out
    assert "one snippet" in out
    assert "[2] Second" in out


def test_the_untrusted_content_is_fenced_and_labelled(monkeypatch):
    # The boundary the model needs in order to treat this as data.
    monkeypatch.setattr(web, "_client", fake())

    out = web_search.run(query="q")

    lines = out.splitlines()
    assert "untrusted content" in lines[0]
    # The fence opens on a line of its own, exactly once. Counting the
    # substring would also match the warning sentence, which names the tag.
    assert lines.count("<search_results>") == 1
    assert lines[-1] == "</search_results>"


def test_a_long_snippet_is_truncated(monkeypatch):
    monkeypatch.setattr(web, "_client", fake(
        body={"results": [hit(content="x" * 5000)]}))

    out = web_search.run(query="q")

    assert len(out) < web._MAX_TOTAL_CHARS + 100
    assert "…" in out


def test_five_pathological_results_stay_inside_the_total_cap(monkeypatch):
    monkeypatch.setattr(web, "_client", fake(
        body={"results": [hit(content="y" * 5000) for _ in range(5)]}))

    out = web_search.run(query="q")

    assert len(out) <= web._MAX_TOTAL_CHARS + 100
    # The fence still closes, so the model is not left inside it.
    assert out.rstrip().endswith("</search_results>")


def test_no_results_says_so_plainly(monkeypatch):
    monkeypatch.setattr(web, "_client", fake(body={"results": []}))
    assert web_search.run(query="kjhgfdsa") == 'No results for "kjhgfdsa".'


def test_a_missing_results_key_is_treated_as_none(monkeypatch):
    monkeypatch.setattr(web, "_client", fake(body={"query": "q"}))
    assert "No results" in web_search.run(query="q")


def test_a_result_with_missing_fields_does_not_crash(monkeypatch):
    monkeypatch.setattr(web, "_client", fake(body={"results": [{}]}))
    out = web_search.run(query="q")
    assert "untitled" in out


# ── failures ─────────────────────────────────────────────────────────────

def test_a_missing_key_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    monkeypatch.setattr(web, "_client", fake())
    with pytest.raises(RuntimeError, match="TAVILY_API_KEY is not set"):
        web_search.run(query="q")


def test_a_401_names_the_key(monkeypatch):
    monkeypatch.setattr(web, "_client", fake(status=401, body={}))
    with pytest.raises(RuntimeError, match="TAVILY_API_KEY"):
        web_search.run(query="q")


def test_a_429_says_to_retry(monkeypatch):
    monkeypatch.setattr(web, "_client", fake(status=429, body={}))
    with pytest.raises(RuntimeError, match="rate limit"):
        web_search.run(query="q")


def test_another_error_status_reports_its_code(monkeypatch):
    monkeypatch.setattr(web, "_client", fake(status=503, body={}))
    with pytest.raises(RuntimeError, match="503"):
        web_search.run(query="q")


def test_a_failure_reaches_the_model_as_a_result_not_an_exception(monkeypatch):
    # dispatch never raises, so a search outage is something the model reads
    # and can work around rather than something that ends the run.
    monkeypatch.setattr(web, "_client", fake(status=503, body={}))
    registry = ToolRegistry(tools=[web_search])

    result = registry.dispatch("web_search", {"query": "q"}, "c1")

    assert result.is_error
    assert "503" in result.content


# ── the tool's own shape ─────────────────────────────────────────────────

def test_the_schema_offers_query_and_a_bounded_max_results():
    schema = web_search.input_schema
    assert schema["required"] == ["query"]
    assert schema["properties"]["max_results"]["maximum"] == 5
    assert schema["properties"]["max_results"]["minimum"] == 1


def test_the_side_effects_say_read_and_network():
    assert web_search.side_effects == frozenset({"read", "network"})

# ── image_search ─────────────────────────────────────────────────────────

IMAGES = ["https://img.test/one.jpg", "https://img.test/two.jpg",
          "https://img.test/three.jpg", "https://img.test/four.jpg",
          "https://img.test/five.jpg"]


def test_image_search_asks_tavily_for_images(monkeypatch):
    sent: list[httpx.Request] = []
    monkeypatch.setattr(web, "_client",
                        fake(body={"images": IMAGES}, capture=sent))

    image_search.run(query="maine coon cat")

    body = json.loads(sent[0].content)
    assert body["include_images"] is True
    assert body["include_image_descriptions"] is False


def test_images_come_back_as_markdown(monkeypatch):
    monkeypatch.setattr(web, "_client", fake(body={"images": IMAGES}))

    out = image_search.run(query="maine coon cat")

    assert "![maine coon cat](https://img.test/one.jpg)" in out
    # Three by default, not all five.
    assert out.count("![") == 3


def test_the_model_is_told_to_copy_the_lines_verbatim(monkeypatch):
    monkeypatch.setattr(web, "_client", fake(body={"images": IMAGES}))
    assert "exactly as written" in image_search.run(query="q")


def test_a_smaller_count_is_honoured(monkeypatch):
    monkeypatch.setattr(web, "_client", fake(body={"images": IMAGES}))
    assert image_search.run(query="q", max_results=1).count("![") == 1


def test_a_model_asking_for_more_than_four_is_clamped(monkeypatch):
    monkeypatch.setattr(web, "_client", fake(body={"images": IMAGES}))
    assert image_search.run(query="q", max_results=99).count("![") == 4


def test_the_dict_shape_of_images_is_also_read(monkeypatch):
    # What Tavily returns when include_image_descriptions is on. Handled so
    # flipping that flag later is not a KeyError in production.
    monkeypatch.setattr(web, "_client", fake(body={"images": [
        {"url": "https://img.test/a.jpg", "description": "a cat"}]}))
    assert "https://img.test/a.jpg" in image_search.run(query="q")


def test_a_non_http_url_is_dropped(monkeypatch):
    # A data: or javascript: URL has no business being interpolated into a
    # page, and is not a fetchable image either way.
    monkeypatch.setattr(web, "_client", fake(body={"images": [
        "javascript:alert(1)", "data:image/png;base64,AAAA",
        "https://img.test/ok.jpg"]}))

    out = image_search.run(query="q")

    assert out.count("![") == 1
    assert "https://img.test/ok.jpg" in out


def test_brackets_in_the_query_cannot_break_the_markdown(monkeypatch):
    # Unbalanced brackets in alt text would corrupt the image syntax and
    # the picture would not render.
    monkeypatch.setattr(web, "_client", fake(
        body={"images": ["https://img.test/a.jpg"]}))

    out = image_search.run(query="cat [big] ]evil[")

    assert out.count("![") == 1
    assert "![cat big evil](https://img.test/a.jpg)" in out


def test_no_images_says_so_plainly(monkeypatch):
    monkeypatch.setattr(web, "_client", fake(body={"images": []}))
    assert image_search.run(query="zzz") == 'No images found for "zzz".'


def test_a_missing_images_key_is_not_a_crash(monkeypatch):
    monkeypatch.setattr(web, "_client", fake(body={"results": [hit()]}))
    assert "No images found" in image_search.run(query="q")


def test_image_search_failures_reach_the_model_as_a_result(monkeypatch):
    monkeypatch.setattr(web, "_client", fake(status=429, body={}))
    registry = ToolRegistry(tools=[image_search])

    result = registry.dispatch("image_search", {"query": "q"}, "c1")

    assert result.is_error
    assert "rate limit" in result.content


def test_the_two_search_tools_have_different_names():
    registry = ToolRegistry(tools=[web_search, image_search])
    assert sorted(registry.tools) == ["image_search", "web_search"]