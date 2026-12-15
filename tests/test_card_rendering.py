"""Offline regressions for #40. Model text must not create links or mentions."""
import json
from types import SimpleNamespace

import pytest

from changesignal.card import _plain, build_card


PR = {"number": 7, "title": "Small change", "author": "alice",
      "body": "Keep scores aligned.", "head_sha": "a" * 40, "diff": "+return boxes"}
AFFECTED = [
    {"module": "preprocess", "owner": "bob", "kind": "owned_path",
     "files": ["pipeline/preprocess.py"]},
    {"module": "scoring", "owner": "carol", "kind": "possible_caller",
     "symbol": "crop_regions", "location": "pipeline/scoring.py:7"},
]


@pytest.fixture(params=["en", "zh-TW"])
def language(request, monkeypatch):
    monkeypatch.setenv("CHANGESIGNAL_LANG", request.param)
    return request.param


def fake_client(field=None, text=None, *, copies=1, model="fake", stop="end_turn"):
    impact = {"module": "shape", "risk": "scores drift", "evidence": "line 7"}
    draft = {"what_changed": "Changed crop", "reason_given": True,
             "impacts": [impact] * copies, "questions_for_owner": ["Aligned?"]}
    if field in impact:
        impact[field] = text
    elif field == "question":
        draft["questions_for_owner"][0] = text
    elif field == "what_changed":
        draft[field] = text
    else:
        assert field is None

    def create(**kwargs):
        block = SimpleNamespace(type="text", text=json.dumps(draft))
        return SimpleNamespace(stop_reason=stop, model=model, content=[block])

    return SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))


def check_owner_rows(markdown):
    assert markdown.count("| preprocess | @bob |") == 1
    assert markdown.count("| scoring | @carol |") == 1


@pytest.mark.parametrize("field", ["what_changed", "module", "risk", "evidence", "question"])
# Check both escaped brackets. Changing the scheme or escaping only "!" can
# still leave an active relative link, even when the original payload is gone.
@pytest.mark.parametrize("payload,expected", [
    pytest.param("@wonlin91", "＠wonlin91", id="mention"),
    pytest.param("[click](http://evil)", r"\[click\](http：//evil)", id="link"),
    pytest.param("![img](http://t)", r"\!\[img\](http：//t)", id="image"),
    pytest.param("[guide](docs/guide.md)", r"\[guide\](docs/guide.md)", id="relative-link"),
    pytest.param("![chart](images/chart.png)", r"\!\[chart\](images/chart.png)", id="relative-image"),
])
def test_ai_field_is_plain_text(language, field, payload, expected):
    # A missing AI section must not be mistaken for successful sanitization.
    client = fake_client(field, "start40 " + payload + " end40")
    md = build_card(PR, AFFECTED, client=client)["markdown"]
    check_owner_rows(md)
    assert md.count("start40") == md.count("end40") == 1
    value = md.split("start40", 1)[1].split("end40", 1)[0].strip()
    assert value == expected, f"{language} {field} rendered {payload!r} as {value!r}"


@pytest.mark.parametrize("with_ai", [True, False], ids=["safe-draft", "no-key"])
def test_rule_owner_mentions_survive(language, with_ai):
    client = fake_client() if with_ai else None
    md = build_card(PR, AFFECTED, client=client)["markdown"]
    check_owner_rows(md)
    assert ("Changed crop" in md) is with_ai
    assert ("scores drift" in md) is with_ai


@pytest.mark.parametrize("raw", [
    "https://example.org/a?q=1", "HTTP://demo.invalid", "ftp://files.invalid",
    "WwW.example.org", "<https://example.org>", "dev@example.org",
    "&#64;team", "&commat;team", "<img src=x>", "[doc][id]", "#123", "GH-45",
    r"\[go](https://example.org)", r"\\![alt](relative)", r"\@team", "@org/team",
])
def test_implicit_links_entities_and_escapes(raw):
    line = _plain("before " + raw + " after")
    assert line.startswith("before ") and line.endswith(" after")
    assert raw not in line
    assert "://" not in line and "www." not in line.lower() and "@" not in line


def test_markdown_cannot_escape_its_field():
    text = _plain("A\\|B | " + r"\\[open](relative)" + "\n" + "~~~\n<details>hide")
    assert "\n" not in text and "<details>" not in text
    assert r"A\\\|B \|" in text and r"\\\\\[open\]" in text
    assert _plain("1.  保留  crop_regions 與 scores") == r"1\. 保留 crop_regions 與 scores"
    assert _plain("修正  boxes\n和 scores。Use v1.2 (safe).") == "修正 boxes 和 scores。Use v1.2 (safe)."
    assert _plain("commit abc123de") == "commit `abc123de`"


def test_field_limit_applies_before_escaping():
    assert _plain("a" * 596 + "@bob and more") == "a" * 596 + "＠bo…"
    assert _plain("x" * 78 + "[go](relative)", 80).endswith(r"\[…")
    assert _plain("z" * 197 + "www.example.org", 200).endswith("ww…")


CUT_NOTICES = {
    "en": "_The card was too long and has been cut._",
    "zh-TW": "_影響卡太長，已截斷。_",
}
CARD_PAYLOAD = "https://example.org [guide](docs/guide.md) ![chart](images/chart.png) @team"


def check_card_content(md):
    check_owner_rows(md)
    assert md.count("@") == 2
    assert r"https：//example.org \[guide\](docs/guide.md) \!\[chart\](images/chart.png) ＠team" in md
    assert "://" not in md
    # A pair of backslashes leaves the next bracket free to open a link or image.
    assert "[" not in md.replace(r"\\", "").replace(r"\[", "")


def test_card_limit_keeps_owner_table_and_no_live_link(language):
    draft = fake_client("risk", (CARD_PAYLOAD + " ") * 7, copies=150)
    md = build_card(PR, AFFECTED, client=draft)["markdown"]

    suffix = "\n\n" + CUT_NOTICES[language]
    assert md.endswith(suffix)
    body = md.removesuffix(suffix)
    assert len(body) == 60_000
    assert len(md) < 65_536
    assert not any(notice in body for notice in CUT_NOTICES.values())
    check_card_content(md)


@pytest.mark.parametrize("size", [59_999, 60_000, 60_001])
def test_card_truncation_boundary(language, size, monkeypatch):
    def render(copies, padding=0):
        client = fake_client("what_changed", CARD_PAYLOAD + "." * padding, copies=copies)
        return build_card(PR, AFFECTED, client=client)["markdown"]

    # Measure localized Markdown, then fill whole impact rows and a short remainder.
    one_row = len(render(1))
    row_size = len(render(2)) - one_row
    extra_rows, padding = divmod(size - one_row, row_size)

    # Raise the cap only for the reference render. Exercise the real limit below.
    with monkeypatch.context() as reference:
        reference.setattr("changesignal.card.MAX_CARD_CHARS", 65_536)
        full = render(1 + extra_rows, padding)
    assert len(full) == size
    assert not any(notice in full for notice in CUT_NOTICES.values())

    md = render(1 + extra_rows, padding)
    if size == 60_001:
        assert md == full[:60_000] + "\n\n" + CUT_NOTICES[language]
    else:
        assert md == full
    # These near-limit cards still include the renderer's own task checkbox.
    check_card_content(md.replace("- [ ] Aligned?", "", 1))


def test_response_metadata_is_plain_even_on_fallback():
    unsafe = "@team [see](https://example.org)\n|a|b|"
    for client in (fake_client(model=unsafe), fake_client(stop=unsafe)):
        md = build_card(PR, AFFECTED, client=client)["markdown"]
        check_owner_rows(md)
        assert "@team" not in md and "://" not in md and "\n|a|b|" not in md


@pytest.mark.parametrize("field", [
    "what_changed", "module", "risk", "evidence", "question", "model", "stop",
])
@pytest.mark.parametrize("prefix", ["", "Update ", "更新 "])
def test_dunder_filename_stays_literal(language, field, prefix):
    # Check the whole filename: escaping only the first underscore leaves
    # the inner pair free to produce emphasis in Markdown.
    text = prefix + "__init__.py and crop_regions"
    client = fake_client(**{field: text}) if field in ("model", "stop") else fake_client(field, text)
    md = build_card(PR, AFFECTED, client=client)["markdown"]
    check_owner_rows(md)
    assert prefix + r"\_\_init\_\_.py and crop_regions" in md


def test_underscore_runs_respect_backslashes_word_boundaries_and_truncation():
    assert _plain(r"src\__init__.py") == r"src\\\_\_init\_\_.py"
    assert _plain(r"src\\__init__.py") == r"src\\\\\_\_init\_\_.py"
    assert _plain("crop_regions a__b test_file.py") == "crop_regions a__b test_file.py"
    assert _plain("_name_ and __all__") == r"\_name\_ and \_\_all\_\_"
    assert _plain("x" * 78 + "__init__.py", 80) == "x" * 78 + r"\_…"
