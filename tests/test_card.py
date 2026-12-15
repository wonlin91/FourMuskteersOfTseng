"""Impact card tests with a fake Claude client (no network, no cost)."""
import io
import json
from pathlib import Path
from types import SimpleNamespace

import anthropic
import pytest

from changesignal.card import build_card

PR = {"number": 1, "title": "Skip tiny regions", "body": "Tiny crops make scores noisy.",
      "author": "alice", "head_sha": "a" * 40, "diff": "+    if w < 32: continue"}
AFFECTED = [
    {"module": "preprocess", "owner": "bob", "kind": "owned_path", "files": ["pipeline/preprocess.py"]},
    {"module": "scoring", "owner": "bob", "kind": "possible_caller", "symbol": "crop_regions",
     "location": "pipeline/scoring.py:7", "files": ["pipeline/scoring.py"], "snippet": "crops = crop_regions(...)"},
]
DRAFT = {"what_changed": "crop_regions now skips boxes under 32px, so it can return fewer crops.",
         "reason_given": True,
         "impacts": [{"module": "scoring", "risk": "scores no longer line up with boxes",
                      "evidence": "pipeline/scoring.py:7"}],
         "questions_for_owner": ["Does select_best pair scores with boxes by position?"]}


class FakeClient:
    def __init__(self, reply=None, stop_reason="end_turn", error=None):
        self.calls = []
        self._reply, self._stop, self._error = reply, stop_reason, error
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        if self._error:
            raise self._error
        text = json.dumps(self._reply) if isinstance(self._reply, dict) else self._reply
        return SimpleNamespace(stop_reason=self._stop, model="claude-opus-5-5",
                               content=[SimpleNamespace(type="text", text=text)])


def test_ai_draft_is_shown_and_labelled():
    client = FakeClient(DRAFT)
    md = build_card(PR, AFFECTED, client)["markdown"]
    assert "skips boxes under 32px" in md
    assert "scores no longer line up" in md
    assert "- [ ] Does select_best" in md
    assert "AI draft" in md and "claude-opus-5-5" in md
    assert "possible caller" in md and "`crop_regions`" in md


def test_request_uses_schema_and_sends_pr_text_as_data():
    client = FakeClient(DRAFT)
    build_card(PR, AFFECTED, client)
    call = client.calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert call["output_config"]["format"]["type"] == "json_schema"
    content = call["messages"][0]["content"]
    assert "<data>" in content and "Tiny crops make scores noisy." in content and "<diff>" in content


def test_ai_saying_no_reason_flags_missing_reason():
    md = build_card(PR, AFFECTED, FakeClient(dict(DRAFT, reason_given=False)))
    assert md["reason_missing"] and "No reason given" in md["markdown"]


def test_api_error_still_posts_rule_based_card(monkeypatch, capsys):
    secret = "test-key-for-api-error"
    monkeypatch.setenv("ANTHROPIC_API_KEY", secret)
    err = anthropic.APIConnectionError(message=f"connection failed: {secret}", request=None)
    md = build_card(PR, AFFECTED, FakeClient(error=err))["markdown"]
    out = capsys.readouterr().out
    assert "AI summary unavailable (API error: APIConnectionError)" in md and "@bob" in md
    assert "::warning::Claude API call failed: APIConnectionError: connection failed: ***" in out
    assert secret not in out and "connection failed" not in md and secret not in md


def test_refusal_or_cutoff_still_posts_card():
    for stop in ("refusal", "max_tokens"):
        md = build_card(PR, AFFECTED, FakeClient(DRAFT, stop_reason=stop))["markdown"]
        assert "AI summary unavailable" in md and "scores no longer" not in md


def test_unreadable_json_still_posts_card():
    md = build_card(PR, AFFECTED, FakeClient("not json"))["markdown"]
    assert "unreadable AI response" in md


def test_no_api_key_skips_ai():
    md = build_card(PR, AFFECTED)["markdown"]  # conftest removes ANTHROPIC_API_KEY
    assert "no API key configured" in md and "@bob" in md


def test_huge_diff_is_cut_and_card_says_so():
    client = FakeClient(DRAFT)
    md = build_card(dict(PR, diff="x" * 200_000), AFFECTED, client)["markdown"]
    assert "first 150,000 characters" in md
    assert len(client.calls[0]["messages"][0]["content"]) < 160_000


def test_chinese_labels(monkeypatch):
    monkeypatch.setenv("CHANGESIGNAL_LANG", "zh-TW")
    client = FakeClient(DRAFT)
    md = build_card(PR, AFFECTED, client)["markdown"]
    assert "影響卡" in md
    assert "Traditional Chinese" in client.calls[0]["messages"][0]["content"]


def test_pipe_in_module_name_does_not_break_table():
    md = build_card(PR, [dict(AFFECTED[0], module="a|b")])["markdown"]
    assert "a\\|b" in md


def test_ai_text_is_rendered_as_one_plain_line():
    evil = dict(DRAFT, what_changed="```\n## fake heading\n<details>hide</details>",
                impacts=[{"module": "scoring", "risk": "a\n| b |", "evidence": "x"}])
    lines = build_card(PR, AFFECTED, FakeClient(evil))["markdown"].split("\n")
    assert not any(l.startswith("```") or l.startswith("## fake") for l in lines)
    assert not any("<details>" in l for l in lines)
    assert any(l.startswith("| preprocess | @bob") for l in lines)  # owner table still intact


def test_without_ai_template_only_reason_is_missing():
    result = build_card(
        dict(PR, body="## What this PR does\n[One sentence]"),
        AFFECTED,
    )
    assert result["reason_missing"] is True
    assert "No reason given" in result["markdown"]


def test_offline_card_for_unrelated_description():
    path = Path(__file__).resolve().parents[1] / "evals/prompt_cases/12-unrelated-description.json"
    case = json.loads(path.read_text(encoding="utf-8"))
    result = build_card(case["pr"], case["affected"])
    assert result["reason_missing"] is False
    assert "**Author's reason**\nThe description has text; please check that it explains this change." in result["markdown"]


def test_offline_card_with_short_chinese_description(monkeypatch):
    monkeypatch.setenv("CHANGESIGNAL_LANG", "zh-TW")
    result = build_card(dict(PR, body="修正錯字"), AFFECTED)
    assert result["reason_missing"] is False
    assert "PR 說明中有文字，請確認是否說明了這次修改的原因。" in result["markdown"]


def test_unexpected_json_shape_falls_back():
    for bad in ("null", "[]", '{"what_changed": 1}'):
        md = build_card(PR, AFFECTED, FakeClient(bad))["markdown"]
        assert "unreadable AI response" in md and "@bob" in md


def test_long_module_list_is_capped():
    many = [dict(AFFECTED[0], module=f"m{i}", owner=f"o{i}") for i in range(60)]
    md = build_card(PR, many)["markdown"]
    assert "and 35 more" in md and len(md) < 60_000


# Issue #41: any exception in the AI step must fall back to the rule-based card.

def test_unexpected_error_from_create_still_posts_rule_based_card(capsys):
    result = build_card(PR, AFFECTED, FakeClient(error=RuntimeError("boom")))
    md = result["markdown"]
    assert "AI summary unavailable" in md and "unexpected error: RuntimeError" in md
    assert "| preprocess | @bob" in md and "@bob" in md
    assert "::warning::" in capsys.readouterr().out


def test_sdk_rejecting_fallbacks_still_posts_card():
    err = TypeError("create() got an unexpected keyword argument 'fallbacks'")
    md = build_card(PR, AFFECTED, FakeClient(error=err))["markdown"]
    assert "AI summary unavailable" in md and "TypeError" in md and "@bob" in md


def test_error_building_message_still_posts_card(monkeypatch):
    import changesignal.card as card

    def broken(*args, **kwargs):
        raise KeyError("module")
    monkeypatch.setattr(card, "_user_message", broken)
    client = FakeClient(DRAFT)
    md = build_card(PR, AFFECTED, client)["markdown"]
    assert "AI summary unavailable" in md and "KeyError" in md and "@bob" in md
    assert client.calls == []


def test_error_building_client_still_posts_card_and_hides_key(monkeypatch, capsys):
    secret = "sk-ant-test-SECRET-123"
    monkeypatch.setenv("ANTHROPIC_API_KEY", secret)

    def broken_client(*args, **kwargs):
        raise ValueError(f"bad key {secret}")
    monkeypatch.setattr(anthropic, "Anthropic", broken_client)
    md = build_card(PR, AFFECTED)["markdown"]
    out = capsys.readouterr().out
    assert "AI summary unavailable" in md and "ValueError" in md and "@bob" in md
    assert "::warning::" in out and "ValueError: bad key ***" in out
    assert secret not in out and secret not in md


def test_log_shows_error_message_but_card_shows_only_type(capsys):
    md = build_card(PR, AFFECTED, FakeClient(error=RuntimeError("boom\n::error::fake")))["markdown"]
    out = capsys.readouterr().out
    assert "RuntimeError: boom ::error::fake" in out  # message kept for debugging, on one line
    assert "\n::error::" not in out
    assert "boom" not in md  # the public card shows only the type


def test_malformed_response_object_still_posts_card():
    class Broken(FakeClient):
        def _create(self, **kwargs):
            return SimpleNamespace(stop_reason="end_turn", content=None)  # not iterable
    md = build_card(PR, AFFECTED, Broken())["markdown"]
    assert "AI summary unavailable (unexpected error: TypeError)" in md and "@bob" in md


def test_unencodable_error_message_still_warns_and_posts_card(monkeypatch):
    stream = io.TextIOWrapper(io.BytesIO(), encoding="utf-8", errors="strict")
    monkeypatch.setattr("sys.stdout", stream)
    md = build_card(PR, AFFECTED, FakeClient(error=RuntimeError("bad \ud800")))["markdown"]
    stream.flush()
    warning = stream.buffer.getvalue().decode("utf-8")
    assert "::warning::" in warning and "RuntimeError" in warning
    assert "AI summary unavailable (unexpected error: RuntimeError)" in md and "@bob" in md


def test_broken_warning_stream_still_posts_owner_row(monkeypatch):
    def broken_print(*args, **kwargs):
        raise BrokenPipeError("log stream closed")

    monkeypatch.setattr("changesignal.card.print", broken_print, raising=False)
    md = build_card(PR, AFFECTED, FakeClient(error=ValueError("boom")))["markdown"]
    assert "AI summary unavailable (unexpected error: ValueError)" in md
    assert "| preprocess | @bob" in md


@pytest.mark.parametrize("error", [BrokenPipeError(), UnicodeEncodeError("ascii", "é", 0, 1, "strict")])
def test_refusal_survives_warning_failure(monkeypatch, error):
    def broken_print(*args, **kwargs):
        raise error

    monkeypatch.setattr("changesignal.card.print", broken_print, raising=False)
    md = build_card(PR, AFFECTED, FakeClient(stop_reason="refusal"))["markdown"]
    assert "AI summary unavailable (model stopped early (refusal))" in md
    assert "| preprocess | @bob" in md


@pytest.mark.parametrize("size", [500, 501, 2000])
def test_ascii_api_warning_is_bounded_and_redacted(monkeypatch, size):
    secret = "synthetic-key"
    monkeypatch.setenv("ANTHROPIC_API_KEY", secret)
    stream = io.TextIOWrapper(io.BytesIO(), encoding="ascii", errors="strict", newline="\n")
    monkeypatch.setattr("sys.stdout", stream)
    if size == 2000:
        message = f"bad {secret}\r\n::error::雪 {secret}\té".ljust(size, "x")
        expected = r"bad *** ::error::\u96ea *** \xe9" + "x" * size
    else:
        message = expected = "x" * size
    err = anthropic.APIConnectionError(message=message, request=None)
    md = build_card(PR, AFFECTED, FakeClient(error=err))["markdown"]
    stream.flush()
    warning = stream.buffer.getvalue().decode("ascii")
    detail = expected if size == 500 else expected[:497] + "..."
    assert warning == f"::warning::Claude API call failed: APIConnectionError: {detail}\n"
    assert secret not in warning and secret not in md
    assert "AI summary unavailable (API error: APIConnectionError)" in md
    assert "| preprocess | @bob" in md


@pytest.mark.parametrize("encoding, name, snow", [
    ("ascii", r"\u96eaError", r"\u96ea"),
    ("utf-8", "雪Error", "雪"),
])
@pytest.mark.parametrize("size", [500, 501])
def test_unicode_exception_warning(monkeypatch, encoding, name, snow, size):
    class 雪Error(Exception):
        pass

    secret = "synthetic-key"
    monkeypatch.setenv("ANTHROPIC_API_KEY", secret)
    stream = io.TextIOWrapper(io.BytesIO(), encoding=encoding, errors="strict", newline="\n")
    monkeypatch.setattr("sys.stdout", stream)
    expected = f"bad *** ::error::{snow}"
    padding = "x" * (size - len(expected))
    err = 雪Error(f"bad {secret}\r\n::error::雪{padding}")
    md = build_card(PR, AFFECTED, FakeClient(error=err))["markdown"]
    stream.flush()
    warning = stream.buffer.getvalue().decode(encoding)
    detail = expected + padding
    if size > 500:
        detail = detail[:497] + "..."
    assert warning == f"::warning::AI card draft failed unexpectedly: {name}: {detail}\n"
    assert secret not in warning and secret not in md
    assert "AI summary unavailable (unexpected error: 雪Error)" in md and "| preprocess | @bob" in md


def test_dynamic_exception_name_is_one_line_and_redacted(monkeypatch, capsys):
    secret = "synthetic-key"
    monkeypatch.setenv("ANTHROPIC_API_KEY", secret)
    error = type(f"Custom\r\n::error::{secret}", (Exception,), {})
    md = build_card(PR, AFFECTED, FakeClient(error=error("failed")))["markdown"]
    assert capsys.readouterr().out == "::warning::AI card draft failed unexpectedly: Custom ::error::***: failed\n"
    assert secret not in md and "| preprocess | @bob" in md
