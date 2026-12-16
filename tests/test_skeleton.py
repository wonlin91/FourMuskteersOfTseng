"""Walking-skeleton tests: the whole flow with a fake GitHub API.  Run: python -m pytest -q"""
from pathlib import Path

from changesignal.github_api import GitHubAPI
import pytest

from changesignal.main import approved_owners, load_modules_for, reconcile, run
from changesignal.modules import ModuleMapError, find_affected, load_modules, parse_modules

HEAD = "a" * 40
OLD = "b" * 40
MODULES = parse_modules("""
modules:
  - {name: pipeline, owner: Alice, paths: ["app/main.py", ".github/"]}
  - {name: card, owner: Bob, paths: ["app/card.py"]}
  - {name: practice, owner: Carol, paths: ["practice/"]}
""")


class FakeAPI:
    def __init__(self, reviews=(), card_head=None, asked=()):
        self.reviews = list(reviews)
        self.card = {"id": 1, "head": card_head} if card_head else None
        self.asked = list(asked)
        self.cards, self.requested, self.statuses = [], [], []

    def list_reviews(self, number):
        return self.reviews

    def requested_logins(self, number):
        return self.asked

    def find_card(self, number):
        return self.card

    def get_diff(self, number):
        return ""

    def upsert_card(self, number, head_sha, markdown, existing=None):
        self.cards.append(markdown)

    def request_reviewers(self, number, owners):
        self.requested.append(list(owners))
        return []

    def set_status(self, sha, state, description):
        self.statuses.append((sha, state, description))


def pr(author="Alice", body="Because the API changed.", changed_files=1):
    return {"number": 1, "title": "t", "body": body, "author": author, "head_sha": HEAD,
            "base_ref": "main", "base_sha": "c" * 40, "changed_files": changed_files}


def review(login, state, sha=HEAD):
    return {"user": {"login": login}, "state": state, "commit_id": sha}


# --- modules ------------------------------------------------------------------
def test_repository_module_map_parses():
    path = Path(__file__).resolve().parents[1] / ".changesignal" / "modules.yml"
    modules = load_modules(path)
    assert modules and all({"name", "owner", "paths"} <= m.keys() for m in modules)


def test_author_own_module_is_not_affected():
    assert find_affected(["app/main.py"], MODULES, "alice") == []


def test_other_module_is_affected_with_owner():
    assert find_affected(["app/card.py", "README.md"], MODULES, "Alice") == [
        {"module": "card", "owner": "Bob", "kind": "owned_path", "files": ["app/card.py"]}]


@pytest.mark.parametrize("text", [
    "",                                              # empty file
    "module:\n  - {name: a, owner: b, paths: [x]}",   # typo in the key
    "modules: []",                                   # no modules
    "modules:\n  - {name: a, paths: [x]}",            # no owner
    "modules:\n  - {name: a, owner: b, paths: []}",   # no paths
    "modules: [unclosed",                            # not valid YAML
])
def test_broken_module_map_is_rejected_not_treated_as_no_owners(text):
    with pytest.raises(ModuleMapError):
        parse_modules(text)


def test_module_map_comes_from_base_commit_with_head_fallback_only_if_missing():
    class Files:
        def __init__(self, by_ref):
            self.by_ref, self.asked = by_ref, []

        def get_file(self, path, ref):
            self.asked.append(ref)
            return self.by_ref.get(ref)

    good = "modules:\n  - {name: a, owner: b, paths: [x]}"
    api = Files({"c" * 40: good, HEAD: "modules: []"})
    assert load_modules_for(api, pr())[0]["owner"] == "b" and api.asked == ["c" * 40]
    api = Files({HEAD: good})
    assert load_modules_for(api, pr())[0]["owner"] == "b"
    with pytest.raises(ModuleMapError):
        load_modules_for(Files({}), pr())


def test_folder_prefix_matches():
    assert [a["owner"] for a in find_affected(["practice/score.py"], MODULES, "Bob")] == ["Carol"]


# --- reviews ------------------------------------------------------------------
def test_approval_on_old_commit_does_not_count():
    assert approved_owners([review("bob", "APPROVED", sha=OLD)], HEAD) == set()


def test_latest_decisive_review_wins():
    reviews = [review("a", "APPROVED"), review("a", "COMMENTED"),
               review("b", "APPROVED"), review("b", "CHANGES_REQUESTED"), review("c", "DISMISSED")]
    assert approved_owners(reviews, HEAD) == {"a"}


# --- reconcile ----------------------------------------------------------------
def configure_card(monkeypatch, lang, with_ai):
    from changesignal import card

    monkeypatch.setenv("CHANGESIGNAL_LANG", lang)
    if with_ai:
        draft = {"what_changed": "@outsider", "reason_given": True, "impacts": [],
                 "questions_for_owner": [], "_model": "fake"}
        monkeypatch.setattr(card, "ai_draft", lambda *args: (draft, None))


@pytest.mark.parametrize("lang", ["en", "zh-TW"])
@pytest.mark.parametrize("with_ai", [False, True])
def test_carriage_return_in_retained_path_keeps_table_and_notice(monkeypatch, lang, with_ai):
    from changesignal import card

    configure_card(monkeypatch, lang, with_ai)
    # A CR would start an HTML comment whose closing path is omitted.
    first = ["d00/a\r<!--", "d00/b\r-->\r" + ("p" * 99 + "/") * 12 + "q"]
    second = [f"d01/{i:02}/" + ("s" * 99 + "/") * 39 + "x" for i in range(15)]
    modules = parse_modules("""
modules:
  - {name: first, owner: demo-first, paths: [d00/]}
  - {name: second, owner: demo-next, paths: [d01/]}
""")
    api = FakeAPI()
    paths = first + second
    result = reconcile(api, pr(changed_files=len(paths)), paths, "pull_request_target", modules)
    assert [row["files"] for row in result["affected"]] == [first, second]
    assert result["state"] == "pending" and result["missing"] == ["demo-first", "demo-next"]
    assert api.requested == [result["missing"]]
    md = api.cards[0]
    how, cut = card.LABELS[lang]["owned_path"], card.LABELS[lang]["cut"]
    assert "\r" not in md and "@outsider" not in md and ("</sub>" in md) == with_ai
    assert (f"| first | @demo-first | {how} | `d00/a <!--`, … (+1) |\n"
            f"| second | @demo-next | {how} | … (+15) |") in md
    assert md.endswith("\n\n" + cut) and md.count(cut) == 1


@pytest.mark.parametrize("lang", ["en", "zh-TW"])
@pytest.mark.parametrize("with_ai", [False, True])
@pytest.mark.parametrize("split", [False, True], ids=["one-large-row", "combined-overflow"])
def test_large_file_list_keeps_later_owner_and_gate(monkeypatch, lang, with_ai, split):
    from changesignal import card
    from changesignal.github_api import MAX_PR_FILES, card_marker

    configure_card(monkeypatch, lang, with_ai)
    files = [f"catalog/en/products/snapshot_{i:04}.json" for i in range(750 if split else 1500)]
    archive = []
    owners = ["demo-first", "demo-next"]
    if split:
        # Each row fits on its own. The archive's first path exceeds the compact budget.
        archive = ["archive/" + "snapshots/" * 125 + "manifest.json"]
        archive += [f"archive/en/products/record_{i:04}.json" for i in range(750)]
        owners.insert(0, "demo-archive")
    paths = files + archive + ["index/list.json"]
    assert len(paths) == len(set(paths)) <= MAX_PR_FILES
    modules = parse_modules("""
modules:
  - {name: catalog, owner: demo-first, paths: [catalog/]}
  - {name: archive, owner: demo-archive, paths: [archive/]}
  - {name: index, owner: demo-next, paths: [index/]}
""")
    api = FakeAPI()
    result = reconcile(api, pr(changed_files=len(paths)), paths, "pull_request_target", modules)
    assert [f for row in result["affected"] for f in row["files"]] == paths
    assert result["state"] == "pending" and result["missing"] == owners
    assert api.requested == [owners]
    md = api.cards[0]
    assert "| catalog | @demo-first |" in md and "| index | @demo-next |" in md
    shown = md.count("snapshot_")
    assert 0 < shown < len(files)
    prefix = ", ".join(f"`{path}`" for path in files[:shown])
    assert f"| {prefix}, … (+{len(files) - shown}) |" in md and "`index/list.json` |" in md
    if split:
        assert "| archive | @demo-archive |" in md and f"| … (+{len(archive)}) |" in md
        assert "archive/" not in md
    cut = card.LABELS[lang]["cut"]
    assert md.endswith("\n\n" + cut) and md.count(cut) == 1 and len(md) <= card.MAX_CARD_CHARS
    assert len(f"{card_marker(HEAD)}\n{md}") < 65_536
    assert "@outsider" not in md and ("</sub>" in md) == with_ai


@pytest.mark.parametrize("lang", ["en", "zh-TW"])
@pytest.mark.parametrize("space, expected", [
    (17, "`lib.py`, … (+10)"), (7, "… (+11)"), (6, "+11"), (3, "+11"), (2, ""), (0, ""),
])
def test_long_caller_locations_leave_room_for_last_suggestion(monkeypatch, lang, space, expected):
    import ast
    from changesignal import callers, card

    monkeypatch.setenv("CHANGESIGNAL_LANG", lang)
    modules = parse_modules("""
modules:
  - {name: library, owner: demo-owner, paths: [assets/, lib.py]}
  - {name: consumers, owner: demo-mid, paths: [mid/]}
  - {name: tail, owner: demo-tail, paths: [z.py]}
""")
    # Simulate a checkout without relying on OS support for long filesystem paths.
    sources = {"lib.py": "def load(): pass", "z.py": "from lib import load\nload()"}

    def walk(root, **kwargs):
        for path in sources:
            file = root / path
            yield file.parent, [], [file.name]

    monkeypatch.setattr(callers.os, "walk", walk)
    monkeypatch.setattr(callers, "_parse", lambda root, path: (sources[path], ast.parse(sources[path])))
    for i in range(23):
        sources[f"mid/{i}.py"] = sources["z.py"]

    def render(paths):
        api = FakeAPI()
        result = reconcile(api, pr(changed_files=len(paths)), paths, "pull_request_target", modules)
        assert result["missing"] == ["demo-owner"] and result["state"] == "pending"
        assert api.requested == [["demo-owner", "demo-mid", "demo-tail"]]
        return api.cards[0]

    # Vary the space for file names without changing the real card limit.
    fixed = len(render(["lib.py"]).replace("`lib.py`", ""))
    padding, extra = divmod(card.MAX_CARD_CHARS - fixed - space, 23)
    for i in range(23):
        n = padding + (i < extra)
        folder = ("p" * 99 + "/") * (n // 100) + "x" * (n % 100)
        sources[f"mid/{folder}{i}.py"] = sources.pop(f"mid/{i}.py")
    md = render(["lib.py"] + [f"assets/item{i}.json" for i in range(10)])
    assert f"| library | @demo-owner | {card.LABELS[lang]['owned_path']} | {expected} |" in md
    assert len(md.removesuffix("\n\n" + card.LABELS[lang]["cut"])) <= card.MAX_CARD_CHARS
    assert md.endswith("z.py:2 |\n\n" + card.LABELS[lang]["cut"])
    assert md.count("| consumers | @demo-mid |") == 23 and "| tail | @demo-tail |" in md


@pytest.mark.parametrize("lang", ["en", "zh-TW"])
@pytest.mark.parametrize("short_first", [False, True])
@pytest.mark.parametrize("count, short", [(2, "a"), (11, "x"), (10, "a|")])
def test_short_path_and_other_rows_count_fit_together(monkeypatch, lang, short_first, count, short):
    from changesignal import card

    monkeypatch.setenv("CHANGESIGNAL_LANG", lang)
    modules = parse_modules(f"""
modules:
  - {{name: library, owner: demo-owner, paths: [lib.py, assets/]}}
  - {{name: small, owner: demo-short, paths: ["{short}"]}}
""")
    files = ["lib.py"] + [f"assets/item{i}.json" for i in range(count - 1)]
    affected = find_affected(files + [short], modules, "demo-author")
    if short_first:
        affected.reverse()
    full = card.build_card(pr(), affected)["markdown"]
    # Leave room for the normal form, both compact counts, or just the first.
    long_cell = ", ".join(f"`{f}`" for f in files)
    short_cell = card._cell(f"`{short}`")
    normal = full.replace(long_cell, f"… (+{count})")
    compact = full.replace(long_cell, f"+{count}").replace(short_cell, "+1")
    first_only = compact.replace(f"+{count} |" if short_first else "+1 |", " |")
    for expected in (normal, compact, first_only):
        monkeypatch.setattr(card, "MAX_CARD_CHARS", len(expected))
        assert card.build_card(pr(), affected)["markdown"] == expected + "\n\n" + card.LABELS[lang]["cut"]


def test_new_pr_posts_card_requests_owner_and_sets_pending():
    api = FakeAPI()
    assert reconcile(api, pr(), ["app/card.py"], "pull_request", MODULES)["state"] == "pending"
    assert api.requested == [["Bob"]]
    assert "@Bob" in api.cards[0]
    assert api.statuses[-1][1] == "pending"


def test_approval_turns_green_without_touching_a_current_card():
    api = FakeAPI([review("bob", "APPROVED")], card_head=HEAD)  # case-insensitive login
    assert reconcile(api, pr(), ["app/card.py"], "pull_request_review", MODULES)["state"] == "success"
    assert api.cards == [] and api.requested == []


def test_review_run_redoes_stale_card_and_requests():
    # The review run replaced a queued push run, so the card still describes an old commit.
    api = FakeAPI(card_head=OLD)
    reconcile(api, pr(), ["app/card.py"], "pull_request_review", MODULES)
    assert len(api.cards) == 1 and api.requested == [["Bob"]]


def test_editing_pr_text_refreshes_card_but_does_not_re_request():
    api = FakeAPI([review("bob", "CHANGES_REQUESTED")], card_head=HEAD)
    reconcile(api, pr(), ["app/card.py"], "pull_request", MODULES)
    assert len(api.cards) == 1 and api.requested == []


def test_owner_already_asked_is_not_asked_again():
    api = FakeAPI(asked=["bob"])
    reconcile(api, pr(), ["app/card.py"], "pull_request", MODULES)
    assert api.requested == []


def test_failed_request_is_retried_even_if_card_is_current():
    api = FakeAPI(card_head=HEAD)  # card done, but Bob was never successfully asked
    reconcile(api, pr(), ["app/card.py"], "pull_request_review", MODULES)
    assert api.requested == [["Bob"]]


def test_head_that_keeps_moving_ends_pending_not_green():
    class Moving(FakeAPI):
        n = 0

        def get_pr(self, number):
            Moving.n += 1
            return dict(pr(), head_sha=f"{Moving.n:040d}")

        def list_pr_changes(self, number):
            return ["app/card.py"], {}

    api = Moving()
    assert run(api, 1, "pull_request")["state"] == "pending"
    assert api.statuses[-1][1] == "pending"


def test_invalid_base_map_sets_failure():
    class BadMap(FakeAPI):
        def get_pr(self, number):
            return pr()

        def list_pr_changes(self, number):
            return ["app/card.py"], {}

        def get_file(self, path, ref):
            return "module: oops"

    api = BadMap()
    with pytest.raises(ModuleMapError):
        run(api, 1, "pull_request")
    assert api.statuses[-1][1] == "failure"


def test_no_affected_owner_is_success():
    assert reconcile(FakeAPI(), pr(), ["README.md"], "pull_request", MODULES)["state"] == "success"


def test_too_many_files_fails_closed():
    api = FakeAPI()
    assert reconcile(api, pr(changed_files=3001), ["app/card.py"], "pull_request", MODULES)["state"] == "failure"


def test_missing_reason_is_flagged_in_card():
    api = FakeAPI()
    reconcile(api, pr(body=""), ["app/card.py"], "pull_request", MODULES)
    assert "No reason given" in api.cards[0]


# --- GitHub adapter -------------------------------------------------------------
def test_rename_reports_old_and_new_path():
    api = GitHubAPI("o/r", "t")
    api._get_all = lambda path: [{"filename": "misc/card.py", "previous_filename": "app/card.py"}]
    assert find_affected(api.list_pr_files(1), MODULES, "Alice")[0]["owner"] == "Bob"


class _Resp:
    def __init__(self, status):
        self.status_code, self.text = status, ""


def test_one_bad_reviewer_does_not_block_the_others():
    api = GitHubAPI("o/r", "t")
    calls = []

    def post(url, json):
        calls.append(json["reviewers"])
        return _Resp(422 if "ghost" in json["reviewers"] else 201)

    api.session.post = post
    assert api.request_reviewers(1, ["Bob", "ghost"]) == ["ghost"]
    assert ["Bob"] in calls


def test_callers_in_authors_own_module_are_left_off(monkeypatch):
    import changesignal.main as main_mod
    monkeypatch.setattr(main_mod, "find_callers", lambda *a: [
        {"module": "pipeline", "owner": "alice", "kind": "possible_caller", "location": "app/main.py:3"},
        {"module": "card", "owner": "Bob", "kind": "possible_caller", "location": "app/card.py:9"}])
    result = reconcile(FakeAPI(), pr(), ["practice/x.py"], "pull_request", MODULES)
    assert [a["owner"] for a in result["affected"] if a["kind"] == "possible_caller"] == ["Bob"]


def test_checkout_not_at_pr_head_does_not_judge():
    class Moved(FakeAPI):
        def get_pr(self, number):
            return pr()

        def list_pr_changes(self, number):
            return ["app/card.py"], {}

    api = Moved()
    assert run(api, 1, "pull_request", checkout_sha="f" * 40)["state"] == "pending"
    assert api.statuses[-1][1] == "pending" and api.requested == []


def test_caller_owner_is_asked_but_does_not_block(monkeypatch):
    import changesignal.main as main_mod
    monkeypatch.setattr(main_mod, "find_callers", lambda *a: [
        {"module": "practice", "owner": "Carol", "kind": "possible_caller", "location": "practice/x.py:3"}])
    api = FakeAPI([review("bob", "APPROVED")])
    result = reconcile(api, pr(), ["app/card.py"], "pull_request", MODULES)
    assert result["state"] == "success"          # Bob (owned path) approved; Carol only suggested
    assert api.requested == [["Carol"]]          # but Carol is still asked to look


@pytest.mark.parametrize("approved", [False, True])
@pytest.mark.parametrize("body, earlier_changed, expected", [
    ("result = convert\nfrom config import *", False, []),
    ("result = convert", False, []),
    ("from config import *\nresult = convert", False, [("config.py", 3)]),
    ("first = convert\nfrom config import *\nresult = convert", False, [("config.py", 4)]),
    ("first = convert\nfrom config import *\nresult = convert", True, [("utils.py", 2), ("config.py", 4)]),
    ("first = convert\nfrom config import *", True, [("utils.py", 2)]),
    ("class C: result = convert\nfrom config import *", False, []),
    ("class C: result = convert\nfrom config import *\nresult = convert", True, [("utils.py", 2), ("config.py", 4)]),
    ("from config import *\nconvert = 0\nresult = convert", False, []),
    ("from config import *\nconvert: int = 0\nresult = convert", False, []),
    ("from config import *\nconvert: int\nresult = convert", False, [("config.py", 4)]),
    ("from config import *\nconvert = convert + 1\nresult = convert", False, [("config.py", 3)]),
    ("from config import *\nfirst = convert\nconvert = 0\nresult = convert", False, [("config.py", 3)]),
    ("from config import *\nconvert = 0\nfrom config import convert\nresult = convert", False, [("config.py", 5)]),
    ("from config import *\nconvert = 0\nfrom utils import convert\nresult = convert", True, [("utils.py", 5)]),
])
def test_star_import_reviewer_requests_follow_read_order(tmp_path, monkeypatch, approved,
                                                        body, earlier_changed, expected):
    monkeypatch.setattr("changesignal.main.REPO_ROOT", tmp_path)
    modules = [{"name": "direct", "owner": "Direct", "paths": ["config.py", "utils.py"]},
               {"name": "reader", "owner": "Reader", "paths": ["reader.py"]}]
    (tmp_path / "config.py").write_text("import math\n__all__ = ['convert']\nconvert = 2\ncount = len(__all__)\n")
    (tmp_path / "utils.py").write_text("convert = 9\nother = 2\n")
    (tmp_path / "reader.py").write_text(f"from utils import convert\n{body}\n")
    patches = {"config.py": "@@ -3 +3 @@\n-convert = 1\n+convert = 2\n",
               "utils.py": "@@ -2 +2 @@\n-other = 1\n+other = 2\n"}
    if earlier_changed:
        patches["utils.py"] = "@@ -1,2 +1,2 @@\n-convert = 8\n-other = 1\n+convert = 9\n+other = 2\n"

    api = FakeAPI([review("Direct", "APPROVED")] if approved else [])
    result = reconcile(api, pr(changed_files=2), list(patches), "pull_request", modules, patches, write_card=False)
    hits = [(c["changed_file"], c["location"], c["symbol"]) for c in result["affected"]
            if c["kind"] == "possible_caller"]
    assert hits == [(source, f"reader.py:{line}", "convert") for source, line in expected]
    missing = [] if approved else ["Direct"]
    requests = missing + (["Reader"] if expected else [])
    assert api.requested == ([requests] if requests else [])
    assert result["missing"] == missing
    assert result["state"] == api.statuses[-1][1] == ("success" if approved else "pending")


@pytest.mark.parametrize("approved", [False, True])
@pytest.mark.parametrize("source, symbol, reader, line", [
    pytest.param("config.py", "convert", "from config import convert\nconvert = (lambda: convert)()",
                 2, id="immediate_lambda"),
    pytest.param("config.py", "convert", "from config import convert\nconvert = (lambda x: convert)(convert := 0)",
                 None, id="immediate_lambda_argument_store"),
    pytest.param("config.py", "convert", "from config import convert\nconvert = (lambda x=(convert := 0): convert)()",
                 None, id="immediate_lambda_default_store"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "convert = (lambda x: convert)((convert := 0) if __debug__ else (convert := 1))",
                 None, id="immediate_lambda_both_branches"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "result = (lambda x: x)(True and (convert := 1) and convert)",
                 None, id="immediate_lambda_chain"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "convert = (lambda x: convert)(True and (convert := 0))", None, id="immediate_lambda_true_and"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "result = (lambda x: x)((__debug__ and (convert := 1)) and convert)",
                 None, id="immediate_lambda_nested_and"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "if False: (lambda x: x)(convert := 0)\nread = convert", 3, id="immediate_lambda_if"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "d = {0: convert, (lambda x: x)(convert := 1): 2}", 2, id="immediate_lambda_dict"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "def f(x=convert, *, y=(lambda z: z)(convert := 0)): pass", 2, id="immediate_lambda_defaults"),
    pytest.param("config.py", "convert", "from config import convert\nd = {}\n"
                 "d[(lambda z: z)(convert := 0)] = convert", 3, id="immediate_lambda_target"),
    pytest.param("config.py", "convert", "from config import convert\nclass C:\n    global convert\n"
                 "    x = (lambda z: convert)(convert := 0) if __debug__ else (lambda z: convert)(convert := 1)\n"
                 "convert = 2", None, id="immediate_lambda_global_branches"),
    pytest.param("config.py", "convert", "from config import convert\nclass C:\n    global convert\n"
                 "    x = ((lambda z: convert)(convert := 0) if flag else\n         (lambda z: convert)(1))\n"
                 "convert = 2", 5, id="immediate_lambda_global_else_read"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "convert = (lambda x: convert)((True or __debug__) and (convert := 0))",
                 None, id="immediate_lambda_decisive_literal"),
    pytest.param("config.py", "convert", "from config import convert\nd = {}\n"
                 "convert = d[(lambda: convert)()] = 0", None, id="immediate_lambda_chain_store"),
    pytest.param("config.py", "convert", "from config import convert\nd = {}\n"
                 "d[(lambda: convert)()] = convert = 0", 3, id="immediate_lambda_chain_read"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "convert = (lambda x, *, y: y)(*((convert := 0) for _ in (0,)), y=convert)",
                 2, id="immediate_lambda_unpack_keyword_read"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "result = (lambda x, *, y: x)(*(convert for _ in (0,)), y=(convert := 0))",
                 None, id="immediate_lambda_unpack_keyword_write"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "result = (lambda x, *, y: x)(*(0 for _ in (\n    convert,)), y=(convert := 0))",
                 3, id="immediate_lambda_unpack_iter_first"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "convert = (lambda a, x, *, y: y)(1, *((convert := 0) for _ in (0,)), y=convert)",
                 None, id="immediate_lambda_unpack_multi_read"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "result = (lambda a, x, *, y: x)(1, *(convert for _ in (0,)), y=(convert := 0))",
                 2, id="immediate_lambda_unpack_multi_write"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nbox = {}\nread = box[(lambda: 0)()] = lambda: 0\nresult = read()",
                 None, id="immediate_lambda_unpack_chain"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nclass Spare: read = 0; unused = read\n"
                 "result = read()\n(lambda x: x)(convert := 0)",
                 2, id="immediate_lambda_liveness_class_local"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\npadding = 0\nresult: int = read()\n(lambda x: x)(convert := 0)",
                 2, id="immediate_lambda_liveness_ann_result"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nclass Spare: read = 0; unused = read\n"
                 "(lambda x: x)(convert := 0)\nresult: int = read()",
                 None, id="immediate_lambda_liveness_reverse"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nclass Spare: read = 0; unused = read\n"
                 "read = lambda: 0\nresult = read()",
                 None, id="immediate_lambda_liveness_module_shadow"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nclass Spare:\n"
                 "    global read\n    read = lambda: 0\nresult: int = read()",
                 None, id="immediate_lambda_liveness_global_shadow"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nsaved = read\nread = lambda: 0\nresult = saved()",
                 2, id="immediate_lambda_liveness_escaped"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nbox = {}\nconvert = box[read()] = 0",
                 None, id="immediate_lambda_target_store"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nbox = {}\nbox[read()] = convert = 0",
                 2, id="immediate_lambda_target_first"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nbox = {}\nconvert = box[read()] = convert + 1",
                 4, id="immediate_lambda_target_rhs"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nbox = {}\nread = box[read()] = lambda: 0",
                 None, id="immediate_lambda_shadow_store"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nbox = {}\nbox[read()] = read = lambda: 0",
                 2, id="immediate_lambda_shadow_first"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nbox = {}\nif __debug__: read = box[read()] = lambda: 0\nconvert = 0",
                 None, id="immediate_lambda_shadow_guard_store"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nbox = {}\nif __debug__: box[read()] = read = lambda: 0\nconvert = 0",
                 2, id="immediate_lambda_shadow_guard_first"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\n"
                 "convert = (lambda *xs: xs)(*(read() for i in (0,) if i == 0 if (read := lambda: 0)))",
                 None, id="immediate_lambda_path_filter"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\n"
                 "convert = (lambda x: x)(__debug__ and (read := lambda: 0) and read())",
                 None, id="immediate_lambda_path_tail"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\n"
                 "convert = (lambda *xs: xs)(*(i for i in (0,) if i == 0 if read() if (read := lambda: 0)))",
                 2, id="immediate_lambda_path_filter_prior"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\n"
                 "convert = (lambda x: x)(__debug__ and read() and (read := lambda: 0))",
                 2, id="immediate_lambda_path_tail_prior"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\n"
                 "result = (lambda *xs: xs)(*(read() for i in (0,) if i == 0 if (read := lambda: 0)))\nread()\nconvert = 0",
                 2, id="immediate_lambda_path_filter_outer"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\n"
                 "result = (lambda x: x)(__debug__ and (read := lambda: 0) and read())\nread()\nconvert = 0",
                 2, id="immediate_lambda_path_tail_outer"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\n"
                 "(read := read)\nread()\nconvert = 0",
                 2, id="immediate_lambda_path_self"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nread()\n(lambda x: x)(convert := 0)",
                 2, id="immediate_lambda_callsite_bare"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\npadding = 0\nread()\n(lambda x: x)(convert := 0)",
                 2, id="immediate_lambda_callsite_padding"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nresult = (lambda x: x)(*(read() for _ in (0,)))\n"
                 "(lambda x: x)(convert := 0)",
                 2, id="immediate_lambda_callsite_consumed"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\n(lambda x: x)(convert := 0)\nread()",
                 None, id="immediate_lambda_callsite_before"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nread = lambda: 0\nread()\n(lambda x: x)(convert := 0)",
                 None, id="immediate_lambda_callsite_rebind"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nresult = (lambda *xs: xs)(*(read() for _ in ()))\n"
                 "(lambda x: x)(convert := 0)",
                 None, id="immediate_lambda_callsite_empty"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\n(lambda read: read())(lambda: 0)\n(lambda x: x)(convert := 0)",
                 None, id="immediate_lambda_callsite_parameter"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nresult = (lambda x: x)(*(read() for read in (lambda: 0,)))\n"
                 "(lambda x: x)(convert := 0)",
                 None, id="immediate_lambda_callsite_iteration"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nresult = (lambda: read())()\nread = lambda: 0",
                 2, id="immediate_lambda_rebind_body"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\npadding = read if False else 0\n"
                 "result = read()\n(lambda x: x)(convert := 0)",
                 2, id="immediate_lambda_rebind_skipped"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nfrom time import time as read\nresult = read()",
                 None, id="immediate_lambda_rebind_from_alias"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nresult = (lambda read: read())(lambda: 0)\nread = lambda: 0",
                 None, id="immediate_lambda_rebind_param"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nsaved = read if True else 0\n"
                 "from time import time as read\nresult = saved()",
                 2, id="immediate_lambda_rebind_escape"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nread = lambda: 0\nresult = (lambda: read())()",
                 None, id="immediate_lambda_rebind_reverse"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\npadding = False and read\n"
                 "result = read()\n(lambda x: x)(convert := 0)",
                 2, id="immediate_lambda_ordered_skip"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "convert = [(convert := 0), *(convert for _ in (0,))]",
                 None, id="immediate_lambda_ordered_store"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "convert = (lambda x: 0)([(lambda: convert)() for _ in (0,) if False])",
                 None, id="immediate_lambda_ordered_false"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "convert = [*(convert for _ in (0,)), (convert := 0)]",
                 2, id="immediate_lambda_ordered_reverse"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "convert = (lambda x: 0)([(lambda: convert)() for _ in (0,) if \n    convert and False])",
                 3, id="immediate_lambda_ordered_filter_read"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "convert = (lambda x: 0)([(lambda: convert)() for _ in (0,) if True])",
                 2, id="immediate_lambda_ordered_true"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\npadding = [*(read for _ in ())]\n"
                 "result = read()\n(lambda x: x)(convert := 0)",
                 2, id="immediate_lambda_escape_empty"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\npadding = [*(read for _ in (0,) if False)]\n"
                 "result = read()\n(lambda x: x)(convert := 0)",
                 2, id="immediate_lambda_escape_false"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\npadding = [*(read for _ in ())]\n"
                 "(lambda x: x)(convert := 0)\nresult = read()",
                 None, id="immediate_lambda_escape_reverse"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\npadding = [*(read for _ in (1,))]\n"
                 "read = lambda: 0\nresult = padding[0]()",
                 2, id="immediate_lambda_escape_escape"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\npadding = [*(read for _ in (1,) if convert and False)]\n"
                 "read = lambda: 0",
                 3, id="immediate_lambda_escape_filter_real"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nassert True\nresult = read()\n(lambda x: x)(convert := 0)",
                 2, id="immediate_lambda_binding_assert"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\npadding = ((read := 0) for _ in (0,))\n"
                 "result = read()\n(lambda x: x)(convert := 0)",
                 2, id="immediate_lambda_binding_deferred"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\npadding = [*((read := 0) for _ in ())]\n"
                 "result = read()\n(lambda x: x)(convert := 0)",
                 2, id="immediate_lambda_binding_empty"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\n(lambda x: x)(read := lambda: 0)\nresult = read()",
                 None, id="immediate_lambda_binding_replace"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\npadding = [*((read := lambda: 0) for _ in (0,))]\nresult = read()",
                 None, id="immediate_lambda_binding_consume"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nresult = read()\n(lambda v: v)(read := lambda: 0)\nresult = read()",
                 2, id="immediate_lambda_binding_prior"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nother = read\n"
                 "(lambda x: x)(read := lambda: 0)\nvalue = other()\nresult = read()",
                 2, id="immediate_lambda_binding_escaped"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nassert True\n(lambda x: x)(convert := 0)\nresult = read()",
                 None, id="immediate_lambda_binding_reverse"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\npadding = [read for read in (0,)]\nresult = read()\n(lambda x: x)(convert := 0)",
                 2, id="immediate_lambda_scope_comp"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nclass Spare: pass\nresult = read()\n(lambda x: x)(convert := 0)",
                 2, id="immediate_lambda_scope_class"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "result = [*(convert for _ in (0,))]\n(lambda x: x)(convert := 0)",
                 2, id="immediate_lambda_scope_star"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "convert = (lambda *xs: xs)(*(convert for _ in (0,) if False))",
                 None, id="immediate_lambda_scope_false"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "convert = (lambda *xs: xs)(*(convert for _ in (0,) if True))",
                 2, id="immediate_lambda_scope_true"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\npadding = lambda read: read\nresult = read()\n(lambda x: x)(convert := 0)",
                 2, id="immediate_lambda_intervening_lambda_param"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\ndef unrelated(): pass\nresult = read()\n(lambda x: x)(convert := 0)",
                 2, id="immediate_lambda_intervening_def"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "result = (lambda: [*(convert for _ in (0,))])()\n(lambda x: x)(convert := 0)",
                 2, id="immediate_lambda_intervening_star"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\npadding = 0\nresult = read()\n(lambda x: x)(convert := 0)",
                 2, id="immediate_lambda_getter"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "result = (lambda x: x)(*(convert for _ in (0,)))\n(lambda x: x)(convert := 0)",
                 2, id="immediate_lambda_consume"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "convert = (lambda x: 0)([(lambda: convert)() for _ in ()])",
                 None, id="immediate_lambda_empty_arg"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "convert = (lambda x: convert)(*((convert := 0) for _ in (0,)))",
                 None, id="immediate_lambda_generator_store"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "convert = (lambda x: convert)(*((convert :=\n    convert+1) for _ in (0,)))",
                 3, id="immediate_lambda_generator_rhs"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\npadding = 0\n(lambda x: x)(convert := 0)\nresult = read()",
                 None, id="immediate_lambda_getter_reverse"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\npadding = 0\nread = lambda: 0\nresult = read()\n(lambda x: x)(convert := 0)",
                 None, id="immediate_lambda_getter_rebound"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "(lambda x: x)(convert := 0)\nresult = (lambda x: x)(*(convert for _ in (0,)))",
                 None, id="immediate_lambda_consume_reverse"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nresult = read()\n(lambda x: x)(convert := 0)",
                 2, id="immediate_lambda_named_before"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\n(lambda x: x)(convert := 0)\nresult = read()",
                 None, id="immediate_lambda_named_after"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "read = lambda: convert\nresult = read()\nconvert = 0",
                 2, id="immediate_lambda_named_plain"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "convert = (lambda: [convert for _ in ()])()",
                 None, id="immediate_lambda_empty_order"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "convert = (lambda: [convert for _ in (0,)])()",
                 2, id="immediate_lambda_nonempty_order"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "@((convert := staticmethod), (lambda: convert)())[1]\ndef f(): pass\nconvert = 0",
                 None, id="immediate_lambda_decorator_order"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "@((lambda: convert)(), (convert := staticmethod))[1]\ndef f(): pass\nconvert = 0",
                 2, id="immediate_lambda_reverse_order"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "class C(((convert := object), (lambda: convert)())[1]): pass\nconvert = 0",
                 None, id="immediate_lambda_header"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "convert = (lambda x: convert)([(convert := 0) for _ in 'a'])",
                 None, id="immediate_lambda_str"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "convert = (lambda x: convert)([(convert := 0) for _ in ''])",
                 2, id="immediate_lambda_empty_str"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "convert = (lambda x: convert)([(convert := 0) for _ in b'a'])",
                 None, id="immediate_lambda_bytes"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "convert = (lambda x: convert)([(convert := 0) for _ in b''])",
                 2, id="immediate_lambda_empty_bytes"),
    pytest.param("config.py", "convert", "from config import convert\nd = {}\n"
                 "a = d[(lambda: convert)()] = (convert := 0)\nconvert = 0",
                 None, id="immediate_lambda_assignment_rhs_store"),
    pytest.param("config.py", "convert", "from config import convert\nd = {}\n"
                 "convert, d[(lambda: convert)()] = 0, 1\nconvert = 0",
                 None, id="immediate_lambda_assignment_unpack"),
    pytest.param("config.py", "convert", "from config import convert\nd = {}\n"
                 "d[(lambda: convert)()], convert = 0, 1\nconvert = 0",
                 3, id="immediate_lambda_assignment_reverse"),
    pytest.param("config.py", "convert", "from config import convert\nd = {}\n"
                 "a = d[(lambda: convert)()] = (\n    convert := convert+1)\nconvert = 0",
                 4, id="immediate_lambda_assignment_rhs_read"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "def f(a=(convert := 0), *, b=(lambda: convert)()): pass\nconvert = 0",
                 None, id="immediate_lambda_earlier_default"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "convert = (lambda x: convert)([(convert := 0) for _ in (0,)])",
                 None, id="immediate_lambda_nonempty_comprehension"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "convert = (lambda x: convert)([0 for _ in (0,) if (convert := 0)])",
                 None, id="immediate_lambda_filter_store"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "convert = (lambda x: convert)([0 for _ in (0,) if\n    (convert := convert+1)])",
                 3, id="immediate_lambda_filter_rhs"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "convert = (convert := 0) + (lambda: convert)()",
                 None, id="immediate_lambda_prior_store"),
    pytest.param("config.py", "convert", "from config import convert\n"
                 "convert = (\n    (convert := convert+1) + (lambda: convert)())",
                 3, id="immediate_lambda_prior_rhs"),
    pytest.param("config.py", "convert", "from config import convert\nconvert = (lambda x: convert)(\n"
                 "    (convert := convert+1))", 3, id="immediate_lambda_rhs"),
    ("config.py", "convert", "from config import convert\nclass C:\n    convert = 7\n    xs = [convert for _ in (0,)]", 4),
    ("pkg/a.py", "X", "class C:\n    import pkg.a\n    import pkg.b\n    result = pkg.a.X", 4),
    ("pkg/a.py", "X", "import pkg.a\nclass C:\n    import pkg.b as pkg\n    del pkg\n    result = pkg.a.X", 5),
    ("pkg/a.py", "X", "import pkg.a\nclass C:\n    import pkg.b as pkg\n    result = pkg.a.X", None),
    ("pkg/a.py", "X", "import pkg.a\ndel pkg\nclass C:\n    import pkg.b as pkg\n    del pkg\n    result = pkg.a.X", None),
    ("pkg/a.py", "X", "import pkg.a\npkg = 0\nclass C:\n    import pkg.b as pkg\n    del pkg\n    result = pkg.a.X", None),
    pytest.param("pkg/a.py", "X", "import pkg.a\nclass C:\n    pkg = None\n    import pkg.b\n    result = pkg.a.X",
                 5, id="reload_package"),
    pytest.param("pkg/a.py", "X", "import pkg.a\nclass C:\n    pkg = None\n    import pkg.b as b\n    result = pkg.a.X",
                 None, id="reload_alias"),
    pytest.param("pkg/a.py", "X", "import pkg.a\nclass C:\n    pkg = None\n    result = pkg.a.X",
                 None, id="reload_absent"),
    pytest.param("config.py", "convert", "class C:\n    global convert\n    from config import convert\nresult = convert",
                 4, id="class_global_import"),
    pytest.param("config.py", "convert", "class C:\n    from config import convert\nresult = convert",
                 None, id="class_global_local_import"),
    pytest.param("config.py", "convert", "from config import *\nclass C:\n    global convert\n    convert = 0\nresult = convert",
                 None, id="class_global_store"),
    pytest.param("config.py", "convert", "from config import *\nclass C:\n    convert = 0\nresult = convert",
                 4, id="class_global_local_store"),
    pytest.param("config.py", "convert", "from config import *\nclass C:\n    def f(self): global convert\n"
                 "    convert = 0\nresult = convert", 5, id="class_global_method"),
    pytest.param("config.py", "convert", "class C:\n    class D:\n        global convert\n"
                 "        from config import convert\n    result = convert", 5, id="live_global_import"),
    pytest.param("config.py", "convert", "class C:\n    convert = 7\n    class D:\n        global convert\n"
                 "        from config import convert\n    result = convert", None, id="live_global_shadow"),
    pytest.param("config.py", "convert", "from config import convert\nclass C:\n    class D:\n"
                 "        global convert\n        convert = 0\n    result = convert", None, id="live_global_store"),
    pytest.param("config.py", "convert", "from helpers import register\nfrom config import convert\n"
                 "@register(convert)\nclass C:\n    global convert\n    convert = 0", 3, id="header_decorator"),
    pytest.param("config.py", "convert", "from helpers import register\nconvert = 0\n@register(convert)\n"
                 "class C:\n    global convert\n    from config import convert", None, id="header_later_import"),
    pytest.param("pkg/a.py", "X", "import pkg.a\nclass C:\n    import pkg as pkg\n    result = pkg.a.X",
                 4, id="root_alias_loaded"),
    pytest.param("pkg/a.py", "X", "import pkg.b\nclass C:\n    import pkg as pkg\n    result = pkg.a.X",
                 None, id="root_alias_unloaded"),
    pytest.param("pkg/a.py", "X", "import pkg\nclass C:\n    import pkg.a\n    xs = [pkg.a.X for _ in (0,)]",
                 4, id="shared_package"),
    pytest.param("pkg/a.py", "X", "import pkg\npkg = None\nclass C:\n    import pkg.a\n    xs = [pkg.a.X for _ in (0,)]",
                 None, id="shared_package_hidden"),
    pytest.param("pkg/a.py", "X", "class C:\n    import pkg.a\n    xs = [pkg.a.X for _ in (0,)]",
                 None, id="shared_package_absent"),
    pytest.param("pkg/a.py", "X", "import pkg\nclass C:\n    import pkg.a as a\n    xs = [a.X for _ in (0,)]",
                 None, id="shared_package_local_alias"),
])
def test_class_reader_requests(tmp_path, monkeypatch, approved, source, symbol, reader, line):
    _check_reader_requests(tmp_path, monkeypatch, "Direct" if approved else None, source, symbol, reader, line)


@pytest.mark.parametrize("approver", [None, "Direct", "Reader"])
@pytest.mark.parametrize("body, line", [
    ("read = read\nresult = read()\n(lambda x: x)(convert := 0)", 2),
    ("saved = (lambda: read)()\nread = lambda: 0\nresult = saved()", 2),
    ("read = read\nread = lambda: 0\nresult = read()", None),
    ("read = read\n(lambda x: x)(convert := 0)\nresult = read()", None),
    ("saved = (lambda read: read)(lambda: 0)\nread = lambda: 0\nresult = saved()", None),
    ("saved = (lambda: ((read := lambda: 0), read)[1])()\nread = lambda: 0\nresult = saved()", None),
])
def test_immediate_lambda_getter_requests(tmp_path, monkeypatch, approver, body, line):
    reader = f"from config import convert\nread = lambda: convert\n{body}"
    _check_reader_requests(tmp_path, monkeypatch, approver, "config.py", "convert", reader, line)


def _check_reader_requests(tmp_path, monkeypatch, approver, source, symbol, reader, line):
    monkeypatch.setattr("changesignal.main.REPO_ROOT", tmp_path)
    modules = [{"name": "direct", "owner": "Direct", "paths": [source]},
               {"name": "reader", "owner": "Reader", "paths": ["reader.py"]}]
    if source == "pkg/a.py":
        (tmp_path / "pkg").mkdir()
        (tmp_path / "pkg/__init__.py").touch()
        (tmp_path / "pkg/b.py").touch()
    (tmp_path / source).write_text(f"{symbol} = 2\n")
    (tmp_path / "reader.py").write_text(reader + "\n")
    patches = {source: f"@@ -1 +1 @@\n-{symbol} = 1\n+{symbol} = 2\n"}

    api = FakeAPI([review(approver, "APPROVED")] if approver else [])
    result = reconcile(api, pr(), [source], "pull_request", modules, patches, write_card=False)
    hits = [(c["location"], c["changed_file"], c["symbol"]) for c in result["affected"]
            if c["kind"] == "possible_caller"]
    assert hits == ([(f"reader.py:{line}", source, symbol)] if line else [])
    missing = [] if approver == "Direct" else ["Direct"]
    requests = missing + (["Reader"] if line and approver != "Reader" else [])
    assert api.requested == ([requests] if requests else [])
    assert result["missing"] == missing
    assert result["state"] == api.statuses[-1][1] == ("success" if approver == "Direct" else "pending")


def test_callers_only_status_says_who_was_asked(monkeypatch):
    # #30: Alice changes her own module; only Carol's code calls it.
    import changesignal.main as main_mod
    monkeypatch.setattr(main_mod, "find_callers", lambda *a: [
        {"module": "practice", "owner": "Carol", "kind": "possible_caller", "location": "practice/x.py:3"}])
    api = FakeAPI()
    result = reconcile(api, pr(), ["app/main.py"], "pull_request", MODULES)
    assert result["state"] == "success"                  # a caller's owner never blocks
    assert api.requested == [["Carol"]]
    desc = api.statuses[-1][2]
    assert desc == "No sign-off required; asked 1 possible downstream owner to look: @Carol"
    assert "No other member's module is affected" not in desc


def test_no_owner_and_no_caller_keeps_old_text():
    api = FakeAPI()
    reconcile(api, pr(), ["README.md"], "pull_request", MODULES)
    assert api.statuses[-1][1:] == ("success", "No other member's module is affected.")


def test_pull_request_target_event_refreshes_card_and_review_run_does_not():
    api = FakeAPI(card_head=HEAD)
    reconcile(api, pr(), ["app/card.py"], "pull_request_target", MODULES)
    assert len(api.cards) == 1
    api = FakeAPI(card_head=OLD)
    reconcile(api, pr(), ["app/card.py"], "pull_request_review", MODULES, write_card=False)
    assert api.cards == [] and api.statuses[-1][1] == "pending"


def test_reviews_are_read_after_the_slow_card_step():
    order = []

    class Ordered(FakeAPI):
        def upsert_card(self, *a, **k):
            order.append("card")
            super().upsert_card(*a, **k)

        def list_reviews(self, number):
            order.append("reviews")
            return super().list_reviews(number)

    reconcile(Ordered(), pr(), ["app/card.py"], "pull_request_target", MODULES)
    assert order == ["card", "reviews"]


def test_github_calls_time_out(monkeypatch):
    """A stalled GitHub call must fail (and turn the gate to error) instead of hanging for hours."""
    import requests
    from changesignal import github_api

    seen = []
    monkeypatch.setattr(requests.Session, "send", lambda self, prep, **kw: seen.append(kw["timeout"]))
    api = GitHubAPI("o/r", "t")
    api.session.get("https://api.github.com/x")
    api.session.post("https://api.github.com/x", json={}, timeout=5)
    assert seen == [github_api.TIMEOUT, 5]


@pytest.mark.parametrize("approved", [False, True])
def test_ai_links_cannot_add_reviewers_or_change_owner_gate(monkeypatch, approved):
    from changesignal import card, main

    monkeypatch.setattr(main, "find_callers", lambda *args: [
        {"module": "practice", "owner": "Carol", "kind": "possible_caller",
         "location": "practice/x.py:3"}])
    draft = {"what_changed": "@outsider [go](https://example.org)", "reason_given": True,
             "impacts": [], "questions_for_owner": [], "_model": "fake"}
    monkeypatch.setattr(card, "ai_draft", lambda *args: (draft, None))
    api = FakeAPI([review("Bob", "APPROVED")] if approved else [])
    result = reconcile(api, pr(), ["app/card.py"], "pull_request", MODULES)
    assert api.requested == ([["Carol"]] if approved else [["Bob", "Carol"]])
    assert result["missing"] == ([] if approved else ["Bob"])
    assert result["state"] == api.statuses[-1][1] == ("success" if approved else "pending")
    md = api.cards[0]
    assert "| card | @Bob |" in md and "| practice | @Carol |" in md
    assert "@outsider" not in md and "https://" not in md
