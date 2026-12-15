"""Impact card generation.  Owner: yixiang0706 (card).

The module list on the card is rule-based (always shown). The "what changed / what might
break / questions" parts are drafted by Claude from the diff, the affected modules and the
possible callers. If the AI call fails or no API key is set, the card is still posted
without the AI parts: the AI only explains, it never decides whether a PR can merge.
"""
import json
import os
import re
from pathlib import Path

from .reason import description_content

MODEL = "claude-opus-5-5"
PROMPT = (Path(__file__).parent / "prompts" / "impact_card.md").read_text(encoding="utf-8")
MAX_DIFF_CHARS = 150_000  # beyond this we send the start of the diff and say so on the card
MAX_ROWS = 25             # module table rows shown on the card; the rest are counted
MAX_FIELD_CHARS = 600     # per AI-written text field
MAX_CARD_CHARS = 60_000   # GitHub rejects comments over 65,536 characters

CARD_SCHEMA = {
    "type": "object",
    "properties": {
        "what_changed": {"type": "string"},
        "reason_given": {"type": "boolean"},
        "impacts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "module": {"type": "string"},
                    "risk": {"type": "string"},
                    "evidence": {"type": "string"},
                },
                "required": ["module", "risk", "evidence"],
                "additionalProperties": False,
            },
        },
        "questions_for_owner": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["what_changed", "reason_given", "impacts", "questions_for_owner"],
    "additionalProperties": False,
}

LABELS = {
    "en": {
        "language": "English",
        "title": "ChangeSignal impact card",
        "what": "What changed",
        "ai": "AI draft, may be wrong",
        "reason": "Author's reason",
        "reason_ok": "Given in the PR description.",
        "reason_missing": ":warning: No reason given. Please explain in the PR description why this change is needed.",
        "reason_unverified": "The description has text; please check that it explains this change.",
        "more_rows": "…and {n} more (see the workflow run log).",
        "cut": "_The card was too long and has been cut._",
        "modules": "Modules that may be affected",
        "cols": "| Module | Owner | How we know | Where |",
        "owned_path": "owned path (rule)",
        "possible_caller": "possible caller (static analysis)",
        "none": "No other member's module is touched by this PR.",
        "risks": "What might break",
        "questions": "Check before approving",
        "no_ai": "AI summary unavailable ({why}). The module list below is rule-based and still complete.",
        "truncated": "The diff was too long; the AI only saw its first {n:,} characters.",
        "footer": "Drafted by Claude ({model}) from the diff and `.changesignal/modules.yml`. "
                  "The AI only explains; the module owner decides by approving or requesting changes.",
    },
    "zh-TW": {
        "language": "Traditional Chinese (Taiwan)",
        "title": "ChangeSignal 影響卡",
        "what": "改了什麼",
        "ai": "AI 草稿，可能有誤",
        "reason": "作者的理由",
        "reason_ok": "已寫在 PR 說明中。",
        "reason_missing": ":warning: 作者沒有說明為什麼需要這個修改，請在 PR 說明中補上。",
        "reason_unverified": "PR 說明中有文字，請確認是否說明了這次修改的原因。",
        "more_rows": "…另有 {n} 筆（請看 workflow 執行紀錄）。",
        "cut": "_影響卡太長，已截斷。_",
        "modules": "可能受影響的模組",
        "cols": "| 模組 | 負責人 | 判斷方式 | 位置 |",
        "owned_path": "負責的路徑（規則）",
        "possible_caller": "可能的呼叫者（靜態分析）",
        "none": "這個 PR 沒有改到其他組員的模組。",
        "risks": "可能壞在哪裡",
        "questions": "核准前請確認",
        "no_ai": "AI 摘要無法產生（{why}）。下方的模組清單由規則產生，仍然完整。",
        "truncated": "diff 太長，AI 只看到前 {n:,} 個字元。",
        "footer": "由 Claude（{model}）根據 diff 與 `.changesignal/modules.yml` 草擬。"
                  "AI 只負責說明，是否接受由模組負責人 approve 或 request changes 決定。",
    },
}


def _labels():
    return LABELS.get(os.environ.get("CHANGESIGNAL_LANG", "en"), LABELS["en"])


def _user_message(pr, affected, language):
    diff = pr.get("diff") or ""
    truncated = len(diff) > MAX_DIFF_CHARS
    data = {
        "write_in_language": language,
        "pr": {"title": pr.get("title", ""), "author": pr.get("author", ""),
               "description": pr.get("body") or ""},
        "affected_modules": [
            {"module": a["module"], "owner": a["owner"], "files": a.get("files", [])}
            for a in affected if a["kind"] == "owned_path"],
        "possible_callers": [
            {"module": a["module"], "owner": a["owner"], "symbol": a.get("symbol"),
             "location": a.get("location"), "snippet": a.get("snippet", "")}
            for a in affected if a["kind"] == "possible_caller"],
        "diff_truncated": truncated,
    }
    text = ("Write the impact card for this pull request.\n\n"
            f"<data>\n{json.dumps(data, ensure_ascii=False, indent=2)}\n</data>\n\n"
            f"<diff>\n{diff[:MAX_DIFF_CHARS]}\n</diff>")
    return text, truncated


def ai_draft(pr, affected, client=None):
    """Ask Claude for the card text. Returns (draft dict or None, why-not message or None).

    Fail-soft (CLAUDE.md invariant 2): any exception while building the client, building
    the message, calling the API or reading the reply returns (None, reason), so the
    rule-based card is still posted. The card shows only the exception type; the log also
    shows the message, with the API key replaced by ***.
    """
    if client is None and not (os.environ.get("ANTHROPIC_API_KEY") or "").strip():
        return None, "no API key configured"
    try:
        return _ai_draft(pr, affected, client)
    except Exception as e:  # noqa: BLE001 - the card must never crash the run
        try:
            import anthropic
            api_error = isinstance(e, anthropic.APIError)
        except Exception:  # noqa: BLE001 - SDK missing or broken
            api_error = False
        reason = "API error" if api_error else "unexpected error"
        warning = "Claude API call failed" if api_error else "AI card draft failed unexpectedly"
        name = _redact(type(e).__name__)
        _warn(f"{warning}: {name}: ", e)
        return None, f"{reason}: {name}"


def _warn(prefix, detail, limit=500):
    """A diagnostic failure must never replace the original fallback reason."""
    import sys

    try:
        encoding = getattr(sys.stdout, "encoding", None) or "ascii"

        def escape(text):
            return text.encode(encoding, "backslashreplace").decode(encoding)

        # The exception name can also be Unicode. Only the escaped detail is capped.
        text = escape(_redact(detail))
        if len(text) > limit:
            text = text[:limit - 3] + "..."
        print(f"::warning::{escape(prefix)}{text}")
    except Exception:  # noqa: BLE001 - the log stream may be unusable
        pass


def _redact(e):
    """Keep diagnostic text on one line and replace the API key with ***."""
    try:
        text = str(e)
    except Exception:  # noqa: BLE001 - a broken __str__ must not crash the fallback
        return "<message unavailable>"
    key = (os.environ.get("ANTHROPIC_API_KEY") or "").strip()
    if key:
        text = text.replace(key, "***")
    return " ".join(text.split())


def _ai_draft(pr, affected, client):
    if client is None:
        import anthropic
        client = anthropic.Anthropic()

    text, truncated = _user_message(pr, affected, _labels()["language"])
    resp = client.beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",  # if the model declines, the API retries on a fallback model
        system=PROMPT,
        output_config={"effort": "medium",
                       "format": {"type": "json_schema", "schema": CARD_SCHEMA}},
        messages=[{"role": "user", "content": text}],
    )
    if resp.stop_reason != "end_turn":
        _warn("Claude stopped with stop_reason=", resp.stop_reason)
        return None, f"model stopped early ({resp.stop_reason})"
    try:
        draft = json.loads(next(b.text for b in resp.content if b.type == "text"))
    except (StopIteration, json.JSONDecodeError):
        return None, "unreadable AI response"
    if not _valid_draft(draft):
        return None, "unreadable AI response"
    draft["_truncated"] = truncated
    draft["_model"] = getattr(resp, "model", MODEL)
    return draft, None


def _valid_draft(d):
    """The structured-output schema should guarantee this shape; check anyway, so a surprise
    (e.g. `null`) leads to the card without AI parts instead of a crash."""
    def strs(xs):
        return isinstance(xs, list) and all(isinstance(x, str) for x in xs)
    return (isinstance(d, dict) and isinstance(d.get("what_changed"), str)
            and isinstance(d.get("reason_given"), bool)
            and isinstance(d.get("impacts"), list)
            and all(isinstance(i, dict) and all(isinstance(i.get(k), str) for k in ("module", "risk", "evidence"))
                    for i in d["impacts"])
            and strs(d.get("questions_for_owner")))


# One pass: an input backslash must never cancel an escape we insert.
_AI_ESCAPES = str.maketrans({
    **{c: "\\" + c for c in "\\[]!|*~`"},
    "&": "&amp;", "<": "&lt;", ">": "&gt;", "@": "＠",
})


def _plain(text, limit=MAX_FIELD_CHARS):
    """Render an untrusted AI field as a single line, separate from rule-owned Markdown."""
    text = " ".join(str(text).split())
    if len(text) > limit:
        text = text[:limit - 1] + "…"
    text = text.translate(_AI_ESCAPES)
    # Markdown can interpret a whole run at either edge as emphasis (__init__.py).
    # Escape every delimiter after doubling input backslashes. Leave intraword
    # runs such as crop_regions and a__b untouched.
    text = re.sub(r"(?<!\w)_+|(?<!_)_+(?!\w)", lambda m: r"\_" * len(m[0]), text)

    # Escaping link brackets alone leaves GFM bare URLs and GitHub references active.
    # Use visible full-width separators for those, as for mentions and email above.
    text = text.replace("://", "：//")
    text = re.sub(r"(?i)(www)\.", r"\1．", text)
    text = re.sub(r"#(?=[0-9])", "＃", text)
    text = re.sub(r"(?i)(GH)-(?=[0-9])", r"\1－", text)
    text = re.sub(r"(?i)\b[0-9a-f]{7,40}\b", r"`\g<0>`", text)

    # Block markers on the summary line, including both ordered-list delimiters.
    if text.startswith(("#", "-", "+", "=")):
        text = "\\" + text
    return re.sub(r"^([0-9]{1,9})([.)])(?= |$)", r"\1\\\2", text)


def _cell(text):
    return str(text).replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _file_cell(files, limit, *, compact=False):
    """Stop at the first path that won't fit, without joining the entire list."""
    shown = []
    for path in files:
        if len(path) + 2 > limit:  # backticks alone would put it over
            break
        item = _cell(f"`{path}`")
        if len(item) > limit:  # escaped pipes also take space
            break
        shown.append(item)
        limit -= len(item) + len(", ")
    # Back up by whole paths until the separator and exact count also fit.
    while len(shown) < len(files):
        omitted = len(files) - len(shown)
        marker = f"+{omitted}" if compact else f"… (+{omitted})"
        if len(marker) <= limit:
            return ", ".join([*shown, marker]), omitted
        if not shown:
            return "", omitted
        limit += len(shown.pop()) + len(", ")
    return ", ".join(shown), 0


def _fill_file_rows(lines, rows):
    """The empty cells already leave room for every owner, caller and newline."""
    available = MAX_CARD_CHARS - sum(map(len, lines)) - (len(lines) - 1)
    remaining = available
    for index, prefix, files in rows:
        cell, omitted = _file_cell(files, remaining)
        if omitted:
            break
        lines[index] = f"{prefix}{cell} |"
        remaining -= len(cell)
    else:
        return False

    # A complete escaped cell can be shorter than its omission count. Probe
    # only up to the marker length, even for very large file lists.
    reserves = []
    for _, _, files in rows:
        cell, _ = _file_cell(files, len(f"… (+{len(files)})"))
        reserves.append(len(cell))
    compact = sum(reserves) > available
    if compact:
        # Even a single nonempty path with backticks is longer than "+1".
        reserves = [len(f"+{len(files)}") for _, _, files in rows]
    spare = available - sum(reserves)
    path_cap = MAX_CARD_CHARS // (2 * MAX_ROWS)
    for (index, prefix, files), reserve in zip(rows, reserves):
        if spare < 0:
            # Not all counts fit. Keep whole counts in row order, never cut an owner.
            limit = min(available, reserve)
        else:
            limit = reserve + min(spare, path_cap + len(", "))
        cell, _ = _file_cell(files, limit, compact=compact)
        lines[index] = f"{prefix}{cell} |"
        available -= len(cell)
        spare += reserve - len(cell)
    return True


def build_card(pr, affected, client=None):
    """pr = {"number", "title", "body", "author", "head_sha", "diff"}
    -> {"markdown": str, "reason_missing": bool}
    """
    L = _labels()
    draft, why_not = ai_draft(pr, affected, client)

    body = pr.get("body") or ""
    if draft is not None:
        reason = "given" if draft["reason_given"] else "missing"
    else:
        reason = "unverified" if description_content(body) else "missing"
    reason_missing = reason == "missing"

    lines = [f"### {L['title']}", "", f"**{L['what']}** _({L['ai']})_"]
    if draft:
        lines.append(_plain(draft["what_changed"]))
        if draft.get("_truncated"):
            lines.append(f"> {L['truncated'].format(n=MAX_DIFF_CHARS)}")
    else:
        lines.append(f"_{L['no_ai'].format(why=_plain(why_not))}_")

    reason_label = {"given": "reason_ok", "missing": "reason_missing", "unverified": "reason_unverified"}[reason]
    lines += ["", f"**{L['reason']}**", L[reason_label], "", f"**{L['modules']}**", ""]
    paths_cut = False
    if affected:
        lines += [L["cols"], "|---|---|---|---|"]
        file_rows = []
        for a in affected[:MAX_ROWS]:
            how = L.get(a["kind"], a["kind"])
            if a["kind"] == "possible_caller" and a.get("symbol"):
                how += f": `{a['symbol']}`"
            prefix = f"| {_cell(a['module'])} | @{a['owner']} | {how} | "
            location = a.get("location") or ""
            if not location and a.get("files"):
                file_rows.append((len(lines), prefix, a["files"]))
            lines.append(f"{prefix}{_cell(location)} |")
        if len(affected) > MAX_ROWS:
            lines += ["", L["more_rows"].format(n=len(affected) - MAX_ROWS)]
        paths_cut = _fill_file_rows(lines, file_rows)
    else:
        lines.append(L["none"])

    if draft and draft.get("impacts"):
        lines += ["", f"**{L['risks']}** _({L['ai']})_"]
        for i in draft["impacts"]:
            lines.append(f"- **{_plain(i['module'], 80)}**: {_plain(i['risk'])} ({_plain(i['evidence'], 200)})")
    if draft and draft.get("questions_for_owner"):
        lines += ["", f"**{L['questions']}** _({L['ai']})_"]
        lines += [f"- [ ] {_plain(q, 300)}" for q in draft["questions_for_owner"][:3]]
    if draft:
        lines += ["", f"<sub>{L['footer'].format(model=_plain(draft['_model']))}</sub>"]

    markdown = "\n".join(lines)
    if paths_cut or len(markdown) > MAX_CARD_CHARS:
        markdown = markdown[:MAX_CARD_CHARS] + "\n\n" + L["cut"]
    return {"markdown": markdown, "reason_missing": reason_missing}
