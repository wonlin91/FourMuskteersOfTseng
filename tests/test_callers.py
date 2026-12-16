"""Caller detection on a tiny throwaway repo.  Run: python -m pytest -q"""
import pytest

from changesignal.callers import find_callers

MODULES = [
    {"name": "preprocess", "owner": "Alice", "paths": ["pipeline/preprocess.py", "pipeline/helpers.py"]},
    {"name": "scoring", "owner": "Bob", "paths": ["pipeline/scoring.py"]},
    {"name": "reports", "owner": "Carol", "paths": ["reports/"]},
]

PREPROCESS = """\
import os


THRESHOLD = 0.5


def crop_regions(image, boxes):
    out = []
    for box in boxes:
        out.append(image[box])
    return out


def resize(image):
    return image


class Cropper:
    def run(self, image):
        return crop_regions(image, [])
"""
# Line numbers in PREPROCESS: THRESHOLD 4, crop_regions 7-11, resize 14-15, Cropper 18-20 (run 19-20).

SCORING_TAIL = """


def score(img):
    return {call}(img, [])
"""


def edit(line):
    """A one-line replacement patch on `line`, as GitHub's PR files API returns it."""
    return f"@@ -{line},1 +{line},1 @@\n-old\n+new\n"


def make_repo(tmp_path, files):
    for path, text in {"pipeline/__init__.py": "", "pipeline/preprocess.py": PREPROCESS, **files}.items():
        file = tmp_path / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
    return tmp_path


def callers(root, patches, changed=("pipeline/preprocess.py",), **kw):
    return find_callers(list(changed), MODULES, repo_root=str(root), patches=patches, **kw)


@pytest.mark.parametrize("imports, call", [
    ("from pipeline.preprocess import crop_regions", "crop_regions"),
    ("from .preprocess import crop_regions", "crop_regions"),
    ("from .preprocess import crop_regions as crop", "crop"),
    ("import pipeline.preprocess as pp", "pp.crop_regions"),
    ("import pipeline.preprocess", "pipeline.preprocess.crop_regions"),
    ("from pipeline import preprocess", "preprocess.crop_regions"),
    ("from . import preprocess as pre", "pre.crop_regions"),
    ("from pipeline.preprocess import *", "crop_regions"),
])
def test_demo_caller_found_for_each_import_style(tmp_path, imports, call):
    root = make_repo(tmp_path, {"pipeline/scoring.py": imports + SCORING_TAIL.format(call=call)})
    assert callers(root, {"pipeline/preprocess.py": edit(10)}) == [{
        "module": "scoring", "owner": "Bob", "kind": "possible_caller", "symbol": "crop_regions",
        "location": "pipeline/scoring.py:5", "files": ["pipeline/scoring.py"],
        "changed_file": "pipeline/preprocess.py",
        "snippet": f"def score(img):\n    return {call}(img, [])"}]


def test_only_the_changed_function_counts(tmp_path):
    root = make_repo(tmp_path, {"pipeline/scoring.py":
                                "from pipeline.preprocess import resize" + SCORING_TAIL.format(call="resize")})
    assert callers(root, {"pipeline/preprocess.py": edit(10)}) == []
    assert [c["symbol"] for c in callers(root, {"pipeline/preprocess.py": edit(15)})] == ["resize"]


def test_change_outside_any_function_finds_nothing(tmp_path):
    root = make_repo(tmp_path, {"pipeline/scoring.py":
                                "from pipeline.preprocess import crop_regions" + SCORING_TAIL.format(call="crop_regions")})
    assert callers(root, {"pipeline/preprocess.py": edit(4)}) == []


@pytest.mark.parametrize("patches", [None, {}, {"pipeline/preprocess.py": None}])
def test_missing_patch_treats_every_symbol_as_changed(tmp_path, patches):
    root = make_repo(tmp_path, {"pipeline/scoring.py":
                                "from pipeline.preprocess import resize" + SCORING_TAIL.format(call="resize")})
    assert [c["symbol"] for c in callers(root, patches)] == ["resize"]


def test_caller_in_same_module_or_no_module_is_skipped(tmp_path):
    call = "from pipeline.preprocess import crop_regions" + SCORING_TAIL.format(call="crop_regions")
    root = make_repo(tmp_path, {"pipeline/helpers.py": call, "scripts/run.py": call})
    assert callers(root, {"pipeline/preprocess.py": edit(10)}) == []


def test_file_with_syntax_error_is_skipped(tmp_path):
    root = make_repo(tmp_path, {
        "reports/broken.py": "from pipeline.preprocess import crop_regions\ndef (:\n",
        "reports/daily.py": "import pipeline.preprocess as pp\npp.crop_regions(1, [])\n",
    })
    found = callers(root, {"pipeline/preprocess.py": edit(10)})
    assert [c["location"] for c in found] == ["reports/daily.py:2"]
    assert found[0]["module"] == "reports" and found[0]["owner"] == "Carol"
    # Module-level call: snippet is the surrounding lines.
    assert found[0]["snippet"] == "import pipeline.preprocess as pp\npp.crop_regions(1, [])"


def test_deleted_or_non_python_changed_file_is_skipped(tmp_path):
    root = make_repo(tmp_path, {"pipeline/scoring.py": "from pipeline.gone import f\nf()\n"})
    assert callers(root, None, changed=["pipeline/gone.py", "README.md"]) == []


def test_pure_deletion_hunk_touches_the_line_before_the_gap(tmp_path):
    root = make_repo(tmp_path, {"pipeline/scoring.py":
                                "from pipeline.preprocess import crop_regions" + SCORING_TAIL.format(call="crop_regions")})
    inside = "@@ -10,2 +9,0 @@\n-    a = 1\n-    b = 2\n"    # removed after line 9 (inside crop_regions)
    between = "@@ -13,2 +12,0 @@\n-\n-\n"                     # removed after line 12 (blank lines)
    assert [c["symbol"] for c in callers(root, {"pipeline/preprocess.py": inside})] == ["crop_regions"]
    assert callers(root, {"pipeline/preprocess.py": between}) == []


def test_context_lines_do_not_count_as_changes(tmp_path):
    root = make_repo(tmp_path, {"pipeline/scoring.py":
                                "from pipeline.preprocess import resize" + SCORING_TAIL.format(call="resize")})
    # Last line of crop_regions changed; 3 context lines reach into resize but must not mark it.
    patch = "@@ -9,7 +9,7 @@\n     for box in boxes:\n         out.append(image[box])\n-    return 0\n+    return out\n \n \n def resize(image):\n"
    assert callers(root, {"pipeline/preprocess.py": patch}) == []


def test_changed_method_is_reported_as_class_dot_method(tmp_path):
    root = make_repo(tmp_path, {"reports/daily.py": (
        "from pipeline.preprocess import Cropper\n"
        "\n"
        "def build(img):\n"
        "    c = Cropper()\n"
        "    return c.run(img)\n")})
    found = callers(root, {"pipeline/preprocess.py": edit(20)})
    assert [(c["symbol"], c["location"]) for c in found] == [("Cropper.run", "reports/daily.py:5")]


def test_results_sorted_and_one_entry_per_file_and_symbol(tmp_path):
    call = "from pipeline.preprocess import crop_regions\ncrop_regions(1, [])\ncrop_regions(2, [])\n"
    root = make_repo(tmp_path, {"reports/b.py": call, "reports/a.py": call, "pipeline/scoring.py": call})
    found = callers(root, {"pipeline/preprocess.py": edit(10)}, max_snippet_lines=1)
    assert [c["location"] for c in found] == ["pipeline/scoring.py:2", "reports/a.py:2", "reports/b.py:2"]
    assert all(c["snippet"].count("\n") == 0 for c in found)


def test_test_files_are_not_reported_as_callers():
    from changesignal.callers import is_test_file
    assert is_test_file("tests/test_x.py") and is_test_file("pkg/test_y.py")
    assert is_test_file("a/b_test.py") and is_test_file("conftest.py")
    assert not is_test_file("pipeline/scoring.py") and not is_test_file("latest.py")


def test_replacing_a_line_just_below_a_function_does_not_mark_it():
    from changesignal.callers import _touched_lines
    # new file: 1 def f():  2     return 1  3 (blank)  4 LIMIT = 2   (was LIMIT = 1)
    patch = "@@ -1,4 +1,4 @@\n def f():\n     return 1\n \n-LIMIT = 1\n+LIMIT = 2\n"
    assert _touched_lines(patch) == {4}


def test_pure_deletion_still_marks_both_sides():
    from changesignal.callers import _touched_lines
    patch = "@@ -1,3 +1,2 @@\n def f():\n-    x = 1\n     return 1\n"
    assert _touched_lines(patch) == {1, 2}


def test_bare_decorator_counts_as_a_call(tmp_path):
    from changesignal.callers import find_callers
    (tmp_path / "auth.py").write_text("def authorize(f):\n    return f\n")
    (tmp_path / "views.py").write_text("from auth import authorize\n\n@authorize\ndef home():\n    pass\n")
    modules = [{"name": "auth", "owner": "alice", "paths": ["auth.py"]},
               {"name": "views", "owner": "bob", "paths": ["views.py"]}]
    found = find_callers(["auth.py"], modules, str(tmp_path), {"auth.py": None})
    assert [(c["owner"], c["symbol"], c["location"]) for c in found] == [("bob", "authorize", "views.py:3")]


def test_symlinks_and_files_outside_the_root_are_never_read(tmp_path):
    import os
    import pytest
    from changesignal.callers import _parse
    root = tmp_path / "pr-head"
    root.mkdir()
    secret = tmp_path / "secret.py"
    secret.write_text("TOKEN = 'abc'\nprint(TOKEN)\n")
    try:
        os.symlink(secret, root / "evil.py")
    except (OSError, NotImplementedError):
        pytest.skip("cannot create symlinks here")
    assert _parse(root, "evil.py") == (None, None)
    assert _parse(root, "../secret.py") == (None, None)
    (root / "ok.py").write_text("x = 1\n")
    assert _parse(root, "ok.py")[1] is not None


# --- module-level constants (issue #43) -----------------------------------------------
CONSTANTS = """\
MIN_SIZE = 32
OTHER = 1
"""
# Line numbers in CONSTANTS: MIN_SIZE 1, OTHER 2.

READ_TAIL = """


def score(img):
    return img > {ref}
"""


@pytest.mark.parametrize("imports, ref", [
    ("from pipeline.preprocess import THRESHOLD", "THRESHOLD"),
    ("from .preprocess import THRESHOLD", "THRESHOLD"),
    ("from .preprocess import THRESHOLD as limit", "limit"),
    ("import pipeline.preprocess as pp", "pp.THRESHOLD"),
    ("import pipeline.preprocess", "pipeline.preprocess.THRESHOLD"),
    ("from pipeline import preprocess", "preprocess.THRESHOLD"),
    ("from . import preprocess as pre", "pre.THRESHOLD"),
    ("from pipeline.preprocess import *", "THRESHOLD"),
])
def test_changed_constant_flags_its_readers_for_each_import_style(tmp_path, imports, ref):
    root = make_repo(tmp_path, {"pipeline/scoring.py": imports + READ_TAIL.format(ref=ref)})
    assert callers(root, {"pipeline/preprocess.py": edit(4)}) == [{
        "module": "scoring", "owner": "Bob", "kind": "possible_caller", "symbol": "THRESHOLD",
        "location": "pipeline/scoring.py:5", "files": ["pipeline/scoring.py"],
        "changed_file": "pipeline/preprocess.py",
        "snippet": f"def score(img):\n    return img > {ref}"}]


def test_unrelated_constant_is_not_reported(tmp_path):
    files = {"pipeline/preprocess.py": CONSTANTS,
             "pipeline/scoring.py": "from pipeline.preprocess import OTHER" + READ_TAIL.format(ref="OTHER")}
    root = make_repo(tmp_path, files)
    assert callers(root, {"pipeline/preprocess.py": edit(1)}) == []  # MIN_SIZE changed, OTHER read
    assert [c["symbol"] for c in callers(root, {"pipeline/preprocess.py": edit(2)})] == ["OTHER"]


def test_importing_a_constant_without_reading_it_is_not_a_use(tmp_path):
    root = make_repo(tmp_path, {"pipeline/preprocess.py": CONSTANTS,
                                "pipeline/scoring.py": "from pipeline.preprocess import MIN_SIZE\n"})
    assert callers(root, {"pipeline/preprocess.py": edit(1)}) == []


def test_importing_then_only_assigning_a_constant_is_not_a_read(tmp_path):
    root = make_repo(tmp_path, {"pipeline/preprocess.py": CONSTANTS,
                                "pipeline/scoring.py": "from pipeline.preprocess import MIN_SIZE\nMIN_SIZE = 5\n"})
    assert callers(root, {"pipeline/preprocess.py": edit(1)}) == []


@pytest.mark.parametrize("binding, ref", [
    ("from pipeline.preprocess import MIN_SIZE as n", "n"),
    ("import pipeline.preprocess as pp", "pp.MIN_SIZE"),
])
def test_augmented_assignment_reads_the_imported_value(tmp_path, binding, ref):
    root = make_repo(tmp_path, {"pipeline/preprocess.py": CONSTANTS,
                                "pipeline/scoring.py": f"{binding}\n{ref} += 1\n"})
    [found] = callers(root, {"pipeline/preprocess.py": edit(1)})
    assert (found["symbol"], found["location"]) == ("MIN_SIZE", "pipeline/scoring.py:2")


def _convert_hits(tmp_path, config, binding, expression):
    modules = [{"name": name, "owner": name, "paths": [f"{name}.py"]}
               for name in ("utils", "config", "reader")]
    (tmp_path / "utils.py").write_text("def convert(): return 2\n")
    (tmp_path / "config.py").write_text(config)
    (tmp_path / "reader.py").write_text(
        f"from utils import {binding}\nfrom config import *\nresult = {expression}\n")
    patches = {"utils.py": edit(1), "config.py": edit(len(config.splitlines()))}
    found = find_callers(list(patches), modules, tmp_path, patches)
    return [(c["location"], c["changed_file"], c["symbol"]) for c in found]


@pytest.mark.parametrize("config, binding, ref", [
    ("__all__ = ['OTHER']\nOTHER = 1\nconvert = 64\n", "convert", "convert"),
    ("_convert = 64\n", "convert as _convert", "_convert"),
    ("__all__ = list()\nconvert = 64\n", "convert", "convert"),
])
def test_star_import_preserves_explicit_source(tmp_path, config, binding, ref):
    assert _convert_hits(tmp_path, config, binding, f"{ref}()") == [("reader.py:3", "utils.py", "convert")]


@pytest.mark.parametrize("read", ["", "COUNT = len(__all__)\n"])
def test_star_import_overrides_function_with_exported_constant(tmp_path, read):
    config = f"__all__ = ['convert']\n{read}convert = 64\n"
    assert _convert_hits(tmp_path, config, "convert", "convert") == [("reader.py:3", "config.py", "convert")]


@pytest.mark.parametrize("prefix, exports, count", [
    ("import math\n", "__all__", "COUNT"),
    ("from __future__ import annotations\n", "__all__", "COUNT"),
    ("", "__all__: list", "COUNT"),
    ("", "__all__: list[str]", "COUNT"),
    ("", "__all__", "COUNT: int"),
    ("from __future__ import annotations\nimport math\n", "__all__: list[str]", "COUNT: int"),
])
def test_star_import_static_length_read(tmp_path, prefix, exports, count):
    config = f"{prefix}{exports} = ['convert']\n{count} = len(__all__)\nconvert = 64\n"
    assert _convert_hits(tmp_path, config, "convert", "convert") == [("reader.py:3", "config.py", "convert")]


@pytest.mark.parametrize("body", [
    "__all__ = list(['convert'])\nCOUNT = len(__all__)",
    "__all__ = ['convert']\nCOUNT = len(__all__)\n__all__.append('convert')",
    "import math as len\n__all__ = ['convert']\nCOUNT = len(__all__)",
    "import helpers\n__all__ = ['convert']\nCOUNT = len(__all__)",
    "import math, helpers\n__all__ = ['convert']\nCOUNT = len(__all__)",
    "from helpers import *\n__all__ = ['convert']\nCOUNT = len(__all__)",
    "from __future__ import annotations as len\n__all__ = ['convert']\nCOUNT = len(__all__)",
    "def len(x): x.clear()\n__all__: list[str] = ['convert']\nCOUNT = len(__all__)",
    "__all__: list[str] = ['convert']\nalias = __all__\nCOUNT = len(__all__)\nalias.clear()",
    "__all__ = ['convert']\nCOUNT: int = len(__all__)\n__all__ = []",
    "__all__: change() = ['convert']\nCOUNT = len(__all__)",
    "__all__ = ['convert']\nCOUNT: globals()['__all__'].clear() = len(__all__)",
    "list = [0]\nstr = 0\n__all__: list[str] = ['convert']\nCOUNT = len(__all__)",
    "import math\n__all__ = ['convert']\nCOUNT = len(__all__)\nfrom helpers import *",
    "import math\n__all__ = ['convert']\nCOUNT = len(__all__)\nglobals()['__all__'].clear()",
])
def test_star_import_uncertain_length_read(tmp_path, body):
    config = f"{body}\nconvert = 64\n"
    # Uncertain exports preserve the earlier function. Only a call would report it.
    assert _convert_hits(tmp_path, config, "convert", "convert") == []
    assert _convert_hits(tmp_path, config, "convert", "convert()") == [("reader.py:3", "utils.py", "convert")]


@pytest.mark.parametrize("prefix, shadow", [
    ("import math", "math.py"),
    ("from __future__ import annotations", "__future__/__init__.py"),
    ("import math", "src/math.py"),
    ("import math", "other/lib/math/__init__.py"),
    ("from __future__ import annotations", "src/__future__.py"),
    ("from __future__ import annotations", "lib/src/__future__/__init__.py"),
    ("import math", "src/math.pyw"),
    ("import math", "lib/math.pyc"),
    ("import math", "src/math.cpython-311-x86_64-linux-gnu.so"),
    ("import math", "src/math/__init__.pyd"),
    ("from __future__ import annotations", "__future__/__INIT__.py"),
    ("from __future__ import annotations", "src/__FUTURE__/__init__.PY"),
    ("import math", "math.PYD"),
    ("import math", "math.so"),
    ("import math", "math.abi3.so"),
    ("import math", "math.cp313t-win_amd64.pyd"),
    ("import math", "src/math/__INIT__.cpython-313-darwin.so"),
])
def test_star_import_length_read_with_local_module(tmp_path, prefix, shadow):
    local = tmp_path / shadow
    local.parent.mkdir(parents=True, exist_ok=True)
    # A local import could replace config.len before the count. Never run the sample.
    local.write_text("import config\nconfig.len = lambda x: x.clear()\nannotations = None\n")
    config = f"{prefix}\n__all__ = ['convert']\nCOUNT = len(__all__)\nconvert = 64\n"
    assert _convert_hits(tmp_path, config, "convert", "convert") == []
    assert _convert_hits(tmp_path, config, "convert", "convert()") == [("reader.py:3", "utils.py", "convert")]


@pytest.mark.parametrize("stem", ["__future__", "__future__/__init__"])
@pytest.mark.parametrize("suffix", ["_d.pyd", "_d.cp313-win_amd64.pyd"])
def test_star_import_with_debug_extension(tmp_path, monkeypatch, stem, suffix):
    # A shorter suffix may match the same filename. Use a simulated Windows
    # suffix list and empty files, without loading any extension.
    monkeypatch.setattr("changesignal.callers.EXTENSION_SUFFIXES",
                        [".pyd", ".cp313-win_amd64.pyd", "_d.pyd", "_d.cp313-win_amd64.pyd"])
    shadow = tmp_path / (stem + suffix)
    shadow.parent.mkdir(exist_ok=True)
    shadow.touch()
    config = "from __future__ import annotations\n__all__ = ['convert']\nCOUNT = len(__all__)\nconvert = 64\n"
    assert _convert_hits(tmp_path, config, "convert", "convert") == []
    assert _convert_hits(tmp_path, config, "convert", "convert()") == [("reader.py:3", "utils.py", "convert")]


@pytest.mark.parametrize("reader, expected", [
    ("convert(); from config import *\nresult = convert", [("utils.py", 2), ("config.py", 3)]),
    ("def read(): return convert\nfrom config import *", [("config.py", 2)]),
    ("def read(x=convert()): return convert\nfrom config import *", [("utils.py", 2), ("config.py", 2)]),
    ("read = lambda: convert\nfrom config import *", [("config.py", 2)]),
    ("class C: result = convert\nfrom config import *", []),
    ("from config import *\nclass C: result = convert", [("config.py", 3)]),
    ("class C: result = convert()\nfrom config import *\nresult = convert", [("utils.py", 2), ("config.py", 4)]),
    ("class C:\n    result = convert\n    def read(self): return convert\nfrom config import *",
     [("config.py", 4)]),
    ("class C:\n    def read(self, x=convert()): return convert\nfrom config import *",
     [("utils.py", 3), ("config.py", 3)]),
    ("from config import *\nclass C:\n    convert = 0\n    result = convert\nresult = convert",
     [("config.py", 6)]),
    ("from config import *\nclass C:\n    convert = convert\n    result = convert", [("config.py", 4)]),
    ("class C:\n    from config import convert\n    result = convert\nresult = convert",
     [("config.py", 4)]),
    ("class C:\n    from config import convert\n    def read(self): return convert\nresult = convert", []),
    ("from config import *\nclass C:\n    from elsewhere import convert\n    result = convert", []),
    ("from config import *\nclass C:\n    convert = 0\n    class D: result = convert", [("config.py", 5)]),
    ("items = (convert for _ in range(convert()))\nfrom config import *", [("utils.py", 2), ("config.py", 2)]),
    ("first = convert()\nfrom config import *\nresult = convert\nagain = convert",
     [("utils.py", 2), ("config.py", 4)]),
    ("def read():\n    from utils import convert\n    return convert()\nfrom config import *\nresult = convert",
     [("utils.py", 4), ("config.py", 6)]),
])
def test_star_import_call_and_read_order(tmp_path, reader, expected):
    modules = [{"name": name, "owner": name, "paths": [f"{name}.py"]}
               for name in ("utils", "config", "reader")]
    (tmp_path / "utils.py").write_text("def convert(): return 2\n")
    (tmp_path / "config.py").write_text("import math\n__all__ = ['convert']\nCOUNT = len(__all__)\nconvert = 64\n")
    (tmp_path / "reader.py").write_text(f"from utils import convert\n{reader}\n")
    found = find_callers(["utils.py", "config.py"], modules, tmp_path)
    assert [(c["changed_file"], c["location"], c["symbol"]) for c in found] == [
        (source, f"reader.py:{line}", "convert") for source, line in expected]


@pytest.mark.parametrize("body, line", [
    ("convert = (lambda: convert)()", 2),
    ("convert = (lambda: convert)() + (convert := 0)", 2),
    ("convert = ((convert := 0), (lambda: convert)())", None),
    ("convert = {0: (convert := 0), 1: (lambda: convert)()}", None),
    ("convert = (flag and (convert := 0)) + (lambda: convert)()", 2),
    ("if flag: (convert := 0), (lambda: convert)()\nread = convert", 3),
    ("result = (convert := 0) + convert", 2),
    ("convert = (lambda x: convert)([0 for _ in () if (convert := 0)])", 2),
    ("convert = (lambda x: convert)([0 for _ in items if (convert := 0)])", 2),
    ("convert = (lambda x: convert)([0 for _ in (0,) if flag if (convert := 0)])", 2),
    ("convert = (lambda x: convert)([0 for _ in (0,) if flag and (convert := 0)])", 2),
    ("convert = (lambda x: convert)([0 for _ in (0,) if True if (convert := 0)])", None),
    ("convert = (lambda x: convert)([0 for _ in () for j in (0,) if (convert := 0)])", 2),
    ("convert = (lambda x: convert)([0 for _ in (0,) if (convert := 0) for j in ()])", None),
    ("convert = (lambda x: convert)((0 for _ in (0,) if (convert := 0)))", 2),
    ("convert = (lambda x, y: convert)(convert := 0, convert)", None),
    ("convert = (lambda x, y: convert)(\n    convert, convert := 0)", 3),
    ("convert = (lambda x, *, y: convert)(convert := 0, y=convert)", None),
    ("convert = (lambda x=convert, y=(convert := 0): convert)()", 2),
    ("convert = (lambda x=(convert := 0), *, y=convert: convert)(convert)", None),
    ("convert = (lambda x: convert)(\n    ((convert := convert), convert))", 3),
    ("result = (lambda x: x)(convert := 0)\nread = convert", None),
    ("convert = (lambda x: convert)(lambda: (convert := 0))", 2),
    ("convert = (lambda x: convert)((lambda: (convert := 0))())", 2),
    ("convert = (lambda x: convert)((convert := n) for n in ())", 2),
    ("convert = (lambda x: convert)(False and (convert := 0))", 2),
    ("convert = (lambda x: convert)(True or (convert := 0))", 2),
    ("convert = (lambda x: convert)(False or (convert := 0))", None),
    ("convert = (lambda x: convert)(True and\n    (convert := convert+1))", 3),
    ("convert = (lambda x: convert)(True and False and (convert := 0))", 2),
    ("convert = (lambda x: convert)(flag or (convert := 0))", 2),
    ("convert = (lambda x: convert)((convert := 0) if True else 1)", None),
    ("result = (lambda x: x)((flag or (convert := 0)) or convert)", None),
    ("result = (lambda x: x)(False and convert)", None),
    ("result = (lambda x: x)(True or convert)", None),
    ("for i in (): (lambda x: x)(convert := 0)\nread = convert", 3),
    ("while flag: (lambda x: x)(convert := 0)\nread = convert", 3),
    ("assert True, (lambda x: x)(convert := 0)\nread = convert", 3),
    ("if flag: (lambda x: x)(convert := 0)\nelse: read = convert", 3),
    ("if False:\n    class C:\n        global convert\n        x = (lambda x: x)(convert := 0)\nread = convert", 6),
    ("def f(x=(lambda x: x)(convert := 0)): pass\nread = convert", None),
    ("def f(x=(lambda z: z)(convert := 0), *, y=convert): pass", None),
    ("async def f(x=convert, *, y=(lambda z: z)(convert := 0)): pass", 2),
    ("@register(convert)\ndef f(x=(lambda z: z)(convert := 0)): pass", 2),
    ("def f(x: convert, *, y=0): pass", 2),
    ("def f(*args: convert, **kw) -> int: pass", 2),
    ("def f(*, x: int = 0) -> convert: pass", 2),
    ("d = {}\nd[convert] = (lambda z: z)(convert := 0)", None),
    ("d = {}\nd[(lambda z: z)(convert := 0)]: int = convert", 3),
    ("d = {0: 1}\nd[(lambda z: z)(convert := 0)] += convert", None),
    ("d = {2: 1}\nd[convert] += (lambda z: z)(convert := 0)", 3),
    ("class C:\n    x = (lambda z: convert)(convert := 0) if flag else (lambda z: convert)(convert := 1)", 3),
    ("class C:\n    x = (lambda z: z)(convert := 0) if flag else (lambda z: z)(convert := 1)\nread = convert", 4),
    ("class C:\n    global convert\n    x = flag and (lambda z: convert)(convert := 0)\nread = convert", 5),
    ("class C:\n    global convert\n    x = ((lambda z: convert)(\n        convert := convert+1) if flag else "
     "(lambda z: convert)(convert := 0))", 5),
    ("convert = (lambda x: convert)((True or False) and (convert := 0))", None),
    ("convert = (lambda x: convert)((False and flag) or (convert := 0))", None),
    ("convert = (lambda x: convert)((convert or True) and (convert := 0))", 2),
    ("convert = (lambda x: convert)((True or convert) and (convert := 0))", None),
    ("read = lambda: convert\npadding = 0\nread = lambda: 0\nresult = read()", None),
    ("read = lambda convert=0: convert\npadding = 0\nresult = read()", None),
    ("read = lambda: convert\npadding = 0\nresult = read()\nread = lambda: 0", 2),
    ("peek = lambda: convert\nimport math\nvalue = peek()\n(lambda y: y)(convert := 0)", 2),
    ("result = (lambda item: item)(*(convert for convert in (0,)))", None),
    ("peek = lambda: other\nresult = [convert for _ in ()]", 3),
    ("peek = lambda: other\nresult = (convert := 0) + convert", 3),
    ("read = lambda: convert\nvalue = (lambda x: read())(read := lambda: 0)\nread = lambda: 0", None),
    ("read = lambda: convert\nvalue = (lambda x=(read := lambda: 0): read())()\nread = lambda: 0", None),
    ("read = lambda: convert\nvalue = (lambda: read())()\nanswer = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\nread = (lambda: read())()", 2),
    ("convert = (lambda x, *, y: y)(*((convert := 0) for _ in (0,)), y=convert)", 2),
    ("result = (lambda x, *, y: x)(*(convert for _ in (0,)), y=(convert := 0))", None),
    ("result = (lambda x, *, y: x)(*(0 for _ in (\n    convert,)), y=(convert := 0))", 3),
    ("convert = (lambda a, x, *, y: y)(1, *((convert := 0) for _ in (0,)), y=convert)", None),
    ("result = (lambda a, x, *, y: x)(1, *(convert for _ in (0,)), y=(convert := 0))", 2),
    ("read = lambda: convert\nbox = {}\nread = box[(lambda: 0)()] = lambda: 0\nresult = read()", None),
    ("read = lambda: convert\nbox = {}\nresult = read()\nread = box[(lambda: 0)()] = lambda: 0", 2),
    ("read = lambda: convert\nbox = {}\n"
     "saved = read\nread = box[(lambda: 0)()] = lambda: 0\nresult = saved()", 2),
    ("result = (lambda x, *, y: x)(*(convert for _ in (0,)),\n    y=(convert := convert+1))", 3),
    ("result = (lambda *xs, y: xs)(*(0 for _ in (0,) if convert), y=(convert := 0))", None),
    ("result = (lambda *xs, y, z: xs)(*(convert for _ in (0,)), y=0, z=(convert := 0))", None),
    ("result = (lambda *xs, y: xs)(*(convert for _ in (0,)), *(), y=(convert := 0))", 2),
    ("result = (lambda x, *, y: x)(*(convert for _ in (0,)), **{\"y\": (convert := 0)})", None),
    ("result = f(*(convert for _ in (0,)), y=(convert := 0))", None),
    ("result = f(1, *(convert for _ in (0,)), y=(convert := 0))", 2),
    ("result = f(*((convert := 0) for _ in (0,)), y=convert)", 2),
    ("read = lambda: convert\nbox = {}\n"
     "other = box[(lambda: 0)()] = lambda: 0\nresult = read()\n(lambda x:x)(convert := 0)", 2),
    ("read = lambda: convert\nclass Spare: read = 0; unused = read\n"
     "result = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\npadding = 0\nresult: int = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\nclass Spare: read = 0; unused = read\n"
     "(lambda x: x)(convert := 0)\nresult: int = read()", None),
    ("read = lambda: convert\nclass Spare: read = 0; unused = read\nread = lambda: 0\nresult = read()", None),
    ("read = lambda: convert\nclass Spare:\n    global read\n    read = lambda: 0\nresult: int = read()", None),
    ("read = lambda: convert\nread = read\nresult = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\nsaved = (lambda: read)()\nread = lambda: 0\nresult = saved()", 2),
    ("read = lambda: convert\nread = read\nread = lambda: 0\nresult = read()", None),
    ("read = lambda: convert\nread = read\n(lambda x: x)(convert := 0)\nresult = read()", None),
    ("read = lambda: convert\n"
     "saved = (lambda read: read)(lambda: 0)\nread = lambda: 0\nresult = saved()", None),
    ("read = lambda: convert\n"
     "saved = (lambda: ((read := lambda: 0), read)[1])()\nread = lambda: 0\nresult = saved()", None),
    ("fetch = lambda: convert\nfetch = fetch\nresult = fetch()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\nsaved = (lambda other: read)(0)\nread = lambda: 0\nresult = saved()", 2),
    ("read = lambda: convert\n"
     "saved = (lambda read: (lambda: read)())(lambda: 0)\nread = lambda: 0\nresult = saved()", None),
    ("read = lambda: convert\n"
     "saved = [(lambda: read)() for read in (lambda: 0,)][0]\nread = lambda: 0\nresult = saved()", None),
    ("read = lambda: convert\nread = read\nsaved = read\nread = lambda: 0\nresult = saved()", 2),
    ("read = lambda: convert\nread = read\nread()\nread = lambda: 0\nconvert = 0", 2),
    ("read = lambda: convert\n"
     "saved = (lambda: ((read := lambda: 0), (lambda: read)())[1])()\nread = lambda: 0\nresult = saved()", None),
    ("read = lambda: convert\n"
     "saved = (lambda x: read)(read := lambda: 0)\nread = lambda: 0\nresult = saved()", None),
    ("read = lambda: convert\nsaved = read\nread = lambda: 0\nresult = saved()", 2),
    ("read = lambda: convert\nclass Spare: saved = read\nread = lambda: 0\nresult = Spare.saved()", 2),
    ("read: object = lambda: convert\npadding = 0\nresult: int = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\npadding = 0\nresult: int = (lambda: read())()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\npadding = 0\n"
     "result: int = (lambda read: read())(lambda: 0)\n(lambda x: x)(convert := 0)", None),
    ("read = lambda: convert\nclass Spare:\n"
     "    global read\n    read = lambda: 0\n    unused = read\nresult = read()", None),
    ("read = lambda: convert\nclass Spare: saved = read\nresult = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\nsaved = read\n"
     "class Spare:\n    global read\n    read = lambda: 0\nresult = saved()", 2),
    ("read = lambda: convert\nread: object\nresult = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\nread: object = lambda: 0\nresult: int = read()", None),
    ("read = lambda: convert\nalias = read\nresult = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\nclass Spare:\n"
     "    global read\n    saved = read\n    read = lambda: 0\nresult = Spare.saved()", 2),
    ("read = lambda: convert\nbox = {}\nconvert = box[read()] = 0", None),
    ("read = lambda: convert\nbox = {}\nbox[read()] = convert = 0", 2),
    ("read = lambda: convert\nbox = {}\nconvert, box[read()] = 0, 1", None),
    ("read = lambda: convert\nbox = {}\nbox[read()], convert = 0, 1", 2),
    ("read = lambda: convert\nbox = {}\nconvert = box[read()] = convert + 1", 4),
    ("read = lambda: convert\nbox = {}\nconvert = box[read()] = read()", 2),
    ("read = lambda: convert\nbox = {}\nitem = box[read()] = (convert := 0)", None),
    ("read = lambda: convert\nbox = {}\nif __debug__: convert = box[read()] = 0\nconvert = 0", None),
    ("read = lambda: convert\nbox = {}\nif __debug__: box[read()] = convert = 0\nconvert = 0", 2),
    ("read = lambda: convert\nbox = {}\nread = box[read()] = lambda: 0", None),
    ("read = lambda: convert\nbox = {}\nbox[read()] = read = lambda: 0", 2),
    ("read = lambda: convert\nbox = {}\nif __debug__: read = box[read()] = lambda: 0\nconvert = 0", None),
    ("read = lambda: convert\nbox = {}\nif __debug__: box[read()] = read = lambda: 0\nconvert = 0", 2),
    ("read = lambda: convert\nbox = {}\nsaved = read\nread = box[read()] = lambda: 0\nresult = saved()", 2),
    ("read = lambda: convert\nbox = {}\nresult = read()\nread = box[read()] = lambda: 0", 2),
    ("read = lambda: convert\nbox = {}\nif __debug__: read = box[read()] = lambda: 0\nread()\nconvert = 0", 2),
    ("read = lambda: convert\nbox = {}\nread = box[read()] = lambda: 0\nresult = convert", 5),
    ("read = lambda: convert\n"
     "convert = (lambda *xs: xs)(*(read() for i in (0,) if i == 0 if (read := lambda: 0)))", None),
    ("read = lambda: convert\n"
     "convert = (lambda x: x)(__debug__ and (read := lambda: 0) and read())", None),
    ("read = lambda: convert\n"
     "convert = (lambda *xs: xs)(*(i for i in (0,) if i == 0 if read() if (read := lambda: 0)))", 2),
    ("read = lambda: convert\n"
     "convert = (lambda x: x)(__debug__ and read() and (read := lambda: 0))", 2),
    ("read = lambda: convert\n"
     "result = (lambda *xs: xs)(*(read() for i in (0,) if i == 0 if (read := lambda: 0)))\nread()\nconvert = 0", 2),
    ("read = lambda: convert\n"
     "result = (lambda x: x)(__debug__ and (read := lambda: 0) and read())\nread()\nconvert = 0", 2),
    ("read = lambda: convert\n"
     "convert = ((read := lambda: 0), read()) if __debug__ else 0", None),
    ("read = lambda: convert\n"
     "convert = ((read := lambda: 0), read()) if __debug__ else read()", 2),
    ("read = lambda: convert\n"
     "result = (read := lambda: 0) if __debug__ else (read := lambda: 1)\nread()\nconvert = 0", None),
    ("read = lambda: convert\n"
     "(read := read)\nread()\nconvert = 0", 2),
    ("read = lambda: convert\n"
     "convert = (lambda x: x)(__debug__ and (read := read) and read())", 2),
    ("read = lambda: convert\n"
     "convert = (lambda *xs: xs)(*(read() for i in (0,) if i == 0 if (read := read)))", 2),
    ("read = lambda: convert\n"
     "result = True and (read := lambda: 0)\nread()\nconvert = 0", None),
    ("read = lambda: convert\n"
     "result = (lambda *xs: xs)(*(read() for i in (0,) if True if (read := lambda: 0)))\nread()\nconvert = 0", None),
    ("read = lambda: convert\n"
     "if __debug__: ((read := lambda: 0), read())\nread()\nconvert = 0", 2),
    ("read = lambda: convert\n"
     "if __debug__: ((read := lambda: 0), read())\nconvert = 0", None),
    ("read = lambda: convert\n"
     "convert = 0 < int(__debug__) < ((read := lambda: 0), 2)[1] < read()", None),
    ("read = lambda: convert\n"
     "convert = 0 < int(__debug__) < read() < ((read := lambda: 0), 2)[1]", 2),
    ("read = lambda: convert\n"
     "(lambda x: x)(read := lambda: 0)\n(read := read)\nread()\nconvert = 0", None),
    ("read = lambda: convert\n"
     "convert = __debug__ and (read := (read(), lambda: 0)[1]) and read()", 2),
    ("read = lambda: convert\nread()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\npadding = 0\nread()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\nresult = (lambda x: x)(*(read() for _ in (0,)))\n"
     "(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\n(lambda x: x)(convert := 0)\nread()", None),
    ("read = lambda: convert\nread = lambda: 0\nread()\n(lambda x: x)(convert := 0)", None),
    ("read = lambda: convert\nresult = (lambda *xs: xs)(*(read() for _ in ()))\n"
     "(lambda x: x)(convert := 0)", None),
    ("read = lambda: convert\nresult = (read() for _ in (0,))\n(lambda x: x)(convert := 0)", None),
    ("read = lambda: convert\n(lambda read: read())(lambda: 0)\n(lambda x: x)(convert := 0)", None),
    ("read = lambda: convert\nresult = (lambda x: x)(*(read() for read in (lambda: 0,)))\n"
     "(lambda x: x)(convert := 0)", None),
    ("read = lambda: convert\n(lambda convert: read())(0)\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\nresult = (lambda x: x)(*(read() for convert in (0,)))\n"
     "(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\nFalse and read()\n(lambda x: x)(convert := 0)", None),
    ("read = lambda: convert\nresult = (lambda *xs: xs)(*(read() for _ in (0,) if False))\n"
     "(lambda x: x)(convert := 0)", None),
    ("read = lambda: convert\nresult = (lambda x: x)(*(x for x in (read(),)))\n"
     "(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\n(read(), (convert := 0))", 2),
    ("read = lambda: convert\n((convert := 0), read())", None),
    ("read = lambda: convert\nresult = (lambda x, *, y: x)(*(read() for _ in (0,)), y=(convert := 0))", None),
    ("read = lambda: convert\nresult = (lambda *xs, y: xs)(0, *(read() for _ in (0,)), y=(convert := 0))", 2),
    ("read = lambda: convert\n(lambda: ((read := lambda: 0), read()))()\n(lambda x: x)(convert := 0)", None),
    ("read = lambda: convert\nresult = (lambda read: [*(read() for _ in (0,))])(lambda: 0)\n"
     "(lambda x: x)(convert := 0)", None),
    ("read = lambda: convert\nunused = lambda: read()\n(lambda x: x)(convert := 0)", None),
    ("read = lambda: convert\nunused = (lambda: (yield read()))()\n(lambda x: x)(convert := 0)", None),
    ("read = lambda: convert\nclass Spare:\n    read = lambda: 0\n    read()\n(lambda x: x)(convert := 0)", None),
    ("read = lambda: convert\nresult = [read() for _ in ()]\n(lambda x: x)(convert := 0)", None),
    ("read = lambda: convert\nresult = (lambda: read())()\nread = lambda: 0", 2),
    ("read = lambda: convert\npadding = read if False else 0\n"
     "result = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\nfrom time import time as read\nresult = read()", None),
    ("read = lambda: convert\nresult = (lambda read: read())(lambda: 0)\nread = lambda: 0", None),
    ("read = lambda: convert\nsaved = read if True else 0\n"
     "from time import time as read\nresult = saved()", 2),
    ("read = lambda: convert\nread = lambda: 0\nresult = (lambda: read())()", None),
    ("read = lambda: convert\nresult = (lambda read=read: read())()\nread = lambda: 0", 2),
    ("read = lambda: convert\nresult = lambda: read()\nread = lambda: 0", None),
    ("read = lambda: convert\nresult = (lambda: (yield read()))()\nread = lambda: 0", None),
    ("read = lambda: convert\nresult = (lambda: ((read := lambda: 0), read()))()\nread = lambda: 0", None),
    ("read = lambda: convert\npadding = 0 if True else read\nresult = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\nresult = 0 if read() else 1\nread = lambda: 0", 2),
    ("read = lambda: convert\nresult = read()\nfrom time import time as read", 2),
    ("read = lambda: convert\nfrom time import time as clock\n"
     "result = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\nimport time as read\nresult = read.time()", None),
    ("read = lambda: convert\nresult = (lambda: read() if False else 0)()\nread = lambda: 0", None),
    ("read = lambda: convert\nfrom time import time as read\nresult = convert", 4),
    ("read = lambda: convert\npadding = False and read\nresult = read()\n(lambda x: x)(convert := 0)", 2),
    ("convert = [(convert := 0), *(convert for _ in (0,))]", None),
    ("convert = (lambda x: 0)([(lambda: convert)() for _ in (0,) if False])", None),
    ("convert = [*(convert for _ in (0,)), (convert := 0)]", 2),
    ("convert = (lambda x: 0)([(lambda: convert)() for _ in (0,) if \n    convert and False])", 3),
    ("convert = (lambda x: 0)([(lambda: convert)() for _ in (0,) if True])", 2),
    ("read = lambda: convert\npadding = True or read\nresult = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\nsaved = True and read\nread = lambda: 0\nresult = saved()", 2),
    ("read = lambda: convert\npadding = False and read\n(lambda x: x)(convert := 0)\nresult = read()", None),
    ("convert = [(convert :=\n    convert + 1), *(convert for _ in (0,))]", 3),
    ("convert = [False and (convert := 0), *(convert for _ in (0,))]", 2),
    ("convert = (lambda x: 0)([(lambda: convert)() for _ in (0,) if False if convert])", None),
    ("convert = (lambda x: 0)([(lambda: convert)() for _ in (0,) if flag])", 2),
    ("convert = (lambda x: 0)([(lambda: convert)() for _ in (\n    convert,) if False])", 3),
    ("read = lambda: convert\npadding = [*(read for _ in ())]\n"
     "result = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\npadding = [*(read for _ in (0,) if False)]\n"
     "result = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\npadding = (read for _ in (0,))\n"
     "result = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\npadding = [*(read for _ in ())]\n"
     "(lambda x: x)(convert := 0)\nresult = read()", None),
    ("read = lambda: convert\npadding = [*(read for _ in (1,))]\nread = lambda: 0\nresult = padding[0]()", 2),
    ("read = lambda: convert\npadding = [*(x for x in (read(),) if False)]\n"
     "read = lambda: 0\nresult = read()", 2),
    ("read = lambda: convert\npadding = [*(0 for _ in (1,) if (saved := read) if False)]\n"
     "read = lambda: 0\nresult = saved()", 2),
    ("read = lambda: convert\npadding = [*(read for _ in ())]\nread = lambda: 0\nresult = read()", None),
    ("read = lambda: convert\npadding = [*(read for read in (0,))]\n"
     "result = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\npadding = [*(0 for _ in (1,) if False if read)]\n"
     "result = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\npadding = [*(read for i in (1,) for _ in ())]\n"
     "result = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\npadding = [*(0 for _ in (1,) if False and read)]\n"
     "result = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\npadding = [*(read for _ in items if enabled)]\n"
     "read = lambda: 0\nresult = padding[0]()", 2),
    ("read = lambda: convert\npadding = (x for x in (read,))\nread = lambda: 0\nresult = next(padding)()", 2),
    ("read = lambda: convert\npadding = [*(read for _ in (1,) if (read := lambda: 0) if False)]\n"
     "read = lambda: 0\nresult = read()", None),
    ("read = lambda: convert\npadding = [*(read for _ in (convert,) if False)]\nread = lambda: 0", 3),
    ("read = lambda: convert\npadding = [*(read for _ in (1,) if convert and False)]\nread = lambda: 0", 3),
    ("read = lambda: convert\nassert True\nresult = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\npadding = ((read := 0) for _ in (0,))\n"
     "result = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\npadding = [*((read := 0) for _ in ())]\n"
     "result = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\n(lambda x: x)(read := lambda: 0)\nresult = read()", None),
    ("read = lambda: convert\npadding = [*((read := lambda: 0) for _ in (0,))]\nresult = read()", None),
    ("read = lambda: convert\npadding = (read := lambda: 0)\nresult = read()", None),
    ("read = lambda: convert\npadding = False and (read := lambda: 0)\n"
     "result = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\npadding = flag and (read := lambda: 0)\n"
     "result = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\npadding = [*((read := 0) for _ in (0,) if False)]\n"
     "result = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\npadding = (lambda: (read := 0))()\n"
     "result = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\nresult = read()\n(lambda v: v)(read := lambda: 0)\nresult = read()", 2),
    ("read = lambda: convert\nother = read\n"
     "(lambda x: x)(read := lambda: 0)\nvalue = other()\nresult = read()", 2),
    ("read = lambda: convert\nassert True\n(lambda x: x)(convert := 0)\nresult = read()", None),
    ("get_value = lambda: convert\nassert ok\n"
     "unused = ((get_value := 0) for n in data)\nanswer = get_value()\n(lambda item: item)(convert := 0)", 2),
    ("read = lambda: convert\n(lambda v: v)(read := read)\nresult = read()", 2),
    ("read = lambda: convert\nif flag:\n    other = 0\nresult = read()\n(lambda x: x)(convert := 0)", 2),
    ("get = lambda: convert\nother = lambda: unknown\n"
     "assert other\nresult = get()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\npadding = (convert := 0)\nresult = read()", None),
    ("read = lambda: convert\npadding = [read for read in (0,)]\nresult = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\nclass Spare: pass\nresult = read()\n(lambda x: x)(convert := 0)", 2),
    ("result = [*(convert for _ in (0,))]\n(lambda x: x)(convert := 0)", 2),
    ("convert = (lambda *xs: xs)(*(convert for _ in (0,) if False))", None),
    ("convert = (lambda *xs: xs)(*(convert for _ in (0,) if True))", 2),
    ("convert = (lambda *xs: xs)(*(convert for _ in (\n    convert,) if False))", 3),
    ("convert = (lambda *xs: xs)(*(convert for _ in (0,) if\n    convert and False))", 3),
    ("convert = (lambda *xs: xs)(*(0 for _ in (0,) if convert if False))", 2),
    ("convert = (lambda *xs: xs)(*(convert for _ in (0,) if False if convert))", None),
    ("read = lambda: convert\npadding = [(x, read) for read in (0,) for x in (read,)]\n"
     "result = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\nclass read: pass\nresult = read()\n(lambda x: x)(convert := 0)", None),
    ("read = lambda: convert\nclass Spare:\n    global read\n    read = lambda: 1\n"
     "result = read()\n(lambda x: x)(convert := 0)", None),
    ("pull = lambda: convert\nunused = [pull for pull in [1]]\nclass Padding: pass\n"
     "answer = pull()\n(lambda n: n)(convert := 0)", 2),
    ("read = lambda: convert\nclass Spare: pass\n(lambda x: x)(convert := 0)\nresult = read()", None),
    ("(lambda x: x)(convert := 0)\nresult = [*(convert for _ in (0,))]", None),
    ("result = [(convert for _ in (0,))]\n(lambda x: x)(convert := 0)", None),
    ("read = lambda: [*(convert for _ in (0,))]\n(lambda x: x)(convert := 0)", None),
    ("result = [*(convert for convert in (0,))]", None),
    ("result = [*((convert := 0) for _ in (1,))]\nread = convert", None),
    ("read = lambda: convert\npadding = lambda read: read\nresult = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\ndef unrelated(): pass\nresult = read()\n(lambda x: x)(convert := 0)", 2),
    ("result = (lambda: [*(convert for _ in (0,))])()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\ndef read(): return 0\nresult = read()", None),
    ("read = lambda: convert\ndef unrelated(value=(read := lambda: 0)): pass\n"
     "result = read()\n(lambda x: x)(convert := 0)", None),
    ("read = lambda: convert\n@((read := lambda: 0), staticmethod)[1]\ndef unrelated(): pass\n"
     "result = read()\n(lambda x: x)(convert := 0)", None),
    ("read = lambda: convert\ndef unrelated(value=(convert := 0)): pass\n"
     "result = read()\n(lambda x: x)(convert := 0)", None),
    ("read = lambda: convert\n@((convert := 0), staticmethod)[1]\ndef unrelated(): pass\n"
     "result = read()\n(lambda x: x)(convert := 0)", None),
    ("read = lambda: convert\npadding = lambda n=(convert := 0): n\n"
     "result = read()\n(lambda x: x)(convert := 0)", None),
    ("read = lambda: convert\ndef unrelated(): pass\n(lambda x: x)(convert := 0)\nresult = read()", None),
    ("take = lambda: convert\nskip = lambda take: take\ndef spare(take): return take\n"
     "answer = take()\n(lambda n: n)(convert := 0)", 2),
    ("(lambda x: x)(convert := 0)\nresult = (lambda: [*(convert for _ in (0,))])()", None),
    ("result = (lambda convert: [*(convert for _ in (0,))])(1)", None),
    ("result = (lambda: [*(convert for convert in (0,))])()", None),
    ("result = (lambda: [(convert for _ in (0,))])()\n(lambda x: x)(convert := 0)", None),
    ("result = (lambda: [*(convert for _ in ())])()", None),
    ("read = lambda: convert\ndef unrelated(value=(read := lambda: 0)): pass\n"
     "result = read()", None),
    ("read = lambda: convert\n@((read := lambda: 0), staticmethod)[1]\ndef unrelated(): pass\n"
     "result = read()", None),
    ("read = lambda: convert\ndef unrelated(val=False and (read := lambda: 0)): pass\n"
     "result = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\npadding = lambda n=(False and (read := lambda: 0)): n\n"
     "result = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\npadding = 0\nresult = read()\n(lambda x: x)(convert := 0)", 2),
    ("result = (lambda x: x)(*(convert for _ in (0,)))\n(lambda x: x)(convert := 0)", 2),
    ("convert = (lambda x: 0)([(lambda: convert)() for _ in ()])", None),
    ("convert = (lambda x: convert)(*((convert := 0) for _ in (0,)))", None),
    ("convert = (lambda x: convert)(*((convert :=\n    convert+1) for _ in (0,)))", 3),
    ("read = lambda: convert\npadding = 0\n(lambda x: x)(convert := 0)\nresult = read()", None),
    ("read = lambda: convert\npadding = 0\nread = lambda: 0\nresult = read()\n(lambda x: x)(convert := 0)", None),
    ("(lambda x: x)(convert := 0)\nresult = (lambda x: x)(*(convert for _ in (0,)))", None),
    ("fetch = lambda: convert\nlabel = 'other'\ncount = 2 + 3\nanswer = fetch()\n(lambda item: item)(convert := 0)", 2),
    ("fetch = lambda convert=3: convert\nlabel = 1\nanswer = fetch()\n(lambda item: item)(convert := 0)", None),
    ("fetch = lambda: convert\nfetch, extra = other, 1\nanswer = fetch()\n(lambda item: item)(convert := 0)", None),
    ("fetch = lambda: convert\nother = (fetch := lambda: 0)\nanswer = fetch()\n(lambda item: item)(convert := 0)", None),
    ("fetch = lambda: convert\nunused = lambda: 0\nanswer = fetch()\n(lambda item: item)(convert := 0)", 2),
    ("convert = (lambda item: item)(*(convert for convert in (0,)))", None),
    ("convert = (lambda item: 0)([(lambda: convert)() for i in (1,)])", 2),
    ("convert = (lambda item: 0)([(lambda: convert)() for i in items])", 2),
    ("convert = (lambda *args: convert)(*((convert := 0) for i in ()))", 2),
    ("convert = (lambda convert: convert)(*(x for x in (0,)))", None),
    ("convert = (lambda convert: convert)(*(convert for i in (1,)))", 2),
    ("convert = (lambda *args: convert)(*((convert := 0) for i in (1,) if enabled))", 2),
    ("result = (lambda x: x)((convert for _ in (0,)))\n(lambda x: x)(convert := 0)", None),
    ("convert = (lambda x: convert)(((convert := 0) for _ in (0,)))", 2),
    ("call = lambda: (lambda item: item)(*(convert for i in (1,)))\nconvert = 0", None),
    ("convert = (lambda a,b: b)(convert := 0, *(convert for i in (1,)))", None),
    ("convert = (lambda a,b: b)(*(convert for i in (1,)), convert := 0)", 2),
    ("read = lambda: convert\nresult = read()\n(lambda x: x)(convert := 0)", 2),
    ("read = lambda: convert\n(lambda x: x)(convert := 0)\nresult = read()", None),
    ("read = lambda: convert\nresult = read()\nconvert = 0", 2),
    ("read = lambda: convert\nresult = other()\n(lambda x: x)(convert := 0)", None),
    ("read = lambda convert=0: convert\nresult = read()\n(lambda x: x)(convert := 0)", None),
    ("read = lambda: convert\nresult = False and read()\n(lambda x: x)(convert := 0)", None),
    ("read = lambda: convert\nread = lambda: 0\nresult = read()\n(lambda x: x)(convert := 0)", None),
    ("convert = (lambda: [convert for _ in ()])()", None),
    ("convert = (lambda: [convert for _ in (0,)])()", 2),
    ("convert = (lambda: [convert for _ in items])()", 2),
    ("result = [convert for _ in ()]", 2),
    ("convert = (lambda: [convert for _ in (\n    convert,) for x in ()])()", 3),
    ("convert = (lambda: [0 for _ in () if convert])()", None),
    ("@((convert := staticmethod), (lambda: convert)())[1]\ndef f(): pass\nconvert = 0", None),
    ("@((lambda: convert)(), (convert := staticmethod))[1]\ndef f(): pass\nconvert = 0", 2),
    ("@((lambda: staticmethod)())\ndef f(): return convert\nconvert = 0", None),
    ("@((convert := (\n    convert, staticmethod)[1]), (lambda: convert)())[1]\ndef f(): pass\nconvert = 0", 3),
    ("class C(((convert := object), (lambda: convert)())[1]): pass\nconvert = 0", None),
    ("convert = (lambda x: convert)([(convert := 0) for _ in 'a'])", None),
    ("convert = (lambda x: convert)([(convert := 0) for _ in ''])", 2),
    ("convert = (lambda x: convert)([(convert := 0) for _ in b'a'])", None),
    ("convert = (lambda x: convert)([(convert := 0) for _ in b''])", 2),
    ("class C(((lambda: convert)(), (convert := object))[1]): pass\nconvert = 0", 2),
    ("class C(((convert := (\n    convert, object)[1]), (lambda: convert)())[1]): pass\nconvert = 0", 3),
    ("class Outer:\n    class C(((convert := object), (lambda: convert)())[1]): pass\nconvert = 0", 3),
    ("class Outer:\n    global convert\n    class C(((convert := object), (lambda: convert)())[1]): pass\nread = convert", None),
    ("class C(((convert := object) if flag else (convert := object), (lambda: convert)())[1]): pass\nconvert = 0", None),
    ("if flag:\n    class C((convert := object), metaclass=(lambda: convert)()): pass\nread = convert", 4),
    ("convert = (lambda x: convert)([\n    (convert := convert+1) for _ in 'a'])", 3),
    ("convert = (lambda x: convert)([(convert := 0) for _ in b'a' if flag])", 2),
    ("d = {}\na = d[(lambda: convert)()] = (convert := 0)\nconvert = 0", None),
    ("d = {}\nconvert, d[(lambda: convert)()] = 0, 1\nconvert = 0", None),
    ("d = {}\nd[(lambda: convert)()], convert = 0, 1\nconvert = 0", 3),
    ("d = {}\na = d[(lambda: convert)()] = (\n    convert := convert+1)\nconvert = 0", 4),
    ("d = {}\na, [*convert, d[(lambda: convert)()]] = 0, (1, 2)", None),
    ("d = {}\n*[convert, d[(lambda: convert)()]] = 0, 1", None),
    ("d = {}\n[d[(lambda: convert)()], *convert], a = (1, 2), 0", 3),
    ("d = {}\nd[(lambda convert: convert)(1)], d[(lambda: convert)()] = 0, 1", 3),
    ("d = {}\nd[(convert := 0)], d[(lambda: convert)()] = 0, 1", None),
    ("d = {}\nclass C:\n    global convert\n    convert, d[(lambda: convert)()] = 0, 1\nread = convert", None),
    ("d = {}\nclass C:\n    convert, d[(lambda: convert)()] = 0, 1\nread = convert", 4),
    ("d = {}\na = d[(lambda: convert)()] = flag and (convert := 0)", 3),
    ("d = {}\nif flag: convert, d[(lambda: convert)()] = 0, 1\nread = convert", 4),
    ("d = {}\nif flag:\n    class C:\n        global convert\n"
     "        convert = d[(lambda: convert)()] = 0\nread = convert", 7),
    ("d = {}\nconvert = d[(lambda: convert)()] = convert", 3),
    ("def f(a=(lambda: convert)(), *, b=(convert := 0)): pass\nconvert = 0", 2),
    ("def f(a=(convert := convert+1), *, b=(lambda: convert)()): pass\nconvert = 0", 2),
    ("def f(a=(convert := 0)): pass\nread = convert", 3),
    ("convert = (lambda x: convert)([(convert := 0) for _ in ()])", 2),
    ("convert = (lambda x: convert)([(convert := 0) for _ in items])", 2),
    ("convert = (lambda x: convert)([(convert := 0) for _ in (0,) if flag])", 2),
    ("convert = (lambda x: convert)([(convert := 0) for _ in (0,) for y in ()])", 2),
    ("convert = (lambda x: convert)([\n    (convert := convert+1) for _ in (0,)])", 3),
    ("convert = (lambda x: convert)({(convert := 0) for _ in [0]})", None),
    ("convert = (lambda x: convert)({(convert := 0): convert for _ in (0,)})", None),
    ("convert = (lambda x: convert)([(convert := 0) if flag else 1 for _ in (0,)])", 2),
    ("if __debug__: (lambda x: x)(convert := 0), (lambda: convert)()\nconvert = 0", None),
    ("if flag: (lambda x: x)(convert := 0), (lambda: convert)()\nread = convert", 3),
    ("convert = (lambda x: convert)((False or False) and (convert := 0))", 2),
    ("d = {0: (lambda x: x)(convert := 1), convert: 2}", None),
    ("convert = (lambda x: convert)((convert := 0) if flag else 1)", 2),
    ("convert = (lambda x: convert)(1 if flag else (convert := 0))", 2),
    ("convert = (lambda x: convert)(\n    (convert := convert+1) if flag else (convert := 0))", 3),
    ("result = (lambda x: x)(False or (convert := 0) or convert)", None),
    ("result = (lambda x: x)(flag and (convert := 1) and convert)\nread = convert", 3),
    ("result = (lambda x: x)(0 < z < (convert := 1) < convert)\nread = convert", 3),
    ("result = (lambda x: x)(True and\n    (convert := convert+1) and convert)", 3),
    ("convert = (lambda x: convert)(((convert := 0) if a else (convert := 1)) if b else (convert := 2))", None),
    ("class C:\n    global convert\n    x = (lambda x: convert)((convert := 0) if flag else (convert := 1))", None),
    ("class C:\n    x = (lambda x: convert)((convert := 0) if flag else (convert := 1))", 3),
    ("convert = (lambda x: convert)(False and (lambda y: y)(convert := 0))", 2),
    ("False and (lambda x: x)(convert := 0)\nread = convert", 3),
    ("convert = (lambda x: convert)({0: (convert := 1), convert: 2})", None),
    ("convert = (lambda x: convert)(lambda y=(convert := 0): y)", None),
    ("convert = (lambda x: convert)((convert := 0) if False else 1)", 2),
    ("class C:\n    result = (lambda x: convert)(convert := 0)", 3),
    ("class C:\n    global convert\n    result = (lambda x: convert)(convert := 0)", None),
    ("convert = (lambda: ((convert := 0), convert))()", None),
    ("convert = (lambda: (lambda: (convert := 0), convert))()", 2),
    ("convert = (lambda: (lambda x=(convert := 0): x, convert))()", None),
    ("convert = (lambda x=convert: (convert := x))()", 2),
    ("g = (lambda: ((convert := 0), (yield convert)))()", None),
    ("g = (lambda: ((convert := 0), lambda: convert))()\nread = convert", 3),
    ("convert = convert + 1", 2),
    ("result = (lambda convert: convert)(0)", None),
    ("result = (lambda convert, /: convert)(0)", None),
    ("result = (lambda *, convert: convert)(convert=0)", None),
    ("result = (lambda *convert: convert)()", None),
    ("result = (lambda **convert: convert)()", None),
    ("convert = (lambda convert=convert: convert)()", 2),
    ("convert = (lambda *, convert=convert: convert)()", 2),
    ("convert = (lambda convert: convert)(convert)", 2),
    ("convert = (lambda convert: convert)(convert=convert)", 2),
    ("read = lambda: convert\nconvert = 0\nresult = read()", None),
    ("read = lambda: convert\nresult = read()", 2),
    ("g = (lambda convert: (yield convert))(0)", None),
    ("g = (lambda convert: lambda: convert)(0)", None),
    ("g = (lambda: (yield convert))()", 2),
    ("g = (lambda: lambda: convert)()", 2),
    ("g = (lambda x: (yield convert))(0)\nconvert = 0", None),
    ("g = (lambda x: lambda: convert)(0)\nconvert = 0", None),
    ("g = (lambda convert: lambda: convert)(0)\nread = lambda: convert", 3),
    ("convert = (lambda: (yield convert))()", None),
    ("convert = (lambda: (yield from (convert,)))()", None),
    ("convert = (lambda: lambda: convert)()", None),
    ("convert = (lambda: (convert for _ in (0,)))()", None),
    ("convert = (lambda: (convert, lambda: (yield 0)))()", 2),
    ("class C:\n    convert = 0\n    result = (lambda: convert)()\nconvert = 0", 4),
    ("class C:\n    convert = 0\n    result = (lambda x=convert: x)()", None),
])
def test_immediate_lambda_bindings(tmp_path, body, line):
    (tmp_path / "config.py").write_text("convert = 2\n")
    (tmp_path / "reader.py").write_text(f"from config import convert\n{body}\n")
    modules = [{"name": "reader", "owner": "Reader", "paths": ["reader.py"]}]
    found = find_callers(["config.py"], modules, tmp_path)
    assert [(c["location"], c["changed_file"], c["symbol"]) for c in found] == (
        [(f"reader.py:{line}", "config.py", "convert")] if line else [])


@pytest.mark.parametrize("expression, hit", [
    ("[convert for _ in (0,)]", True),
    ("{convert for _ in (0,)}", True),
    ("{convert: x for x in (0,)}", True),
    ("{x: convert for x in (0,)}", True),
    ("[x for x in (convert,)]", False),
    ("{x for x in (convert,)}", False),
    ("{x: x for x in (convert,)}", False),
    ("[x for x in (0,) if convert]", True),
    ("[x for _ in (0,) for x in (convert,)]", True),
    ("[convert for convert in (0,)]", False),
    ("{x for convert, x in [(0, 1)] if convert}", False),
    ("{x: convert for x in (0,) for convert in (1,)}", False),
    ("[x for convert in (0,) for x in (convert,)]", False),
    ("[[convert for x in (0,)] for convert in (1,)]", False),
])
def test_class_comprehension_bindings(tmp_path, expression, hit):
    (tmp_path / "config.py").write_text("convert = 2\n")
    (tmp_path / "reader.py").write_text(
        f"from config import convert\nclass C:\n    convert = 7\n    xs = {expression}\n")
    modules = [{"name": "reader", "owner": "Reader", "paths": ["reader.py"]}]
    found = find_callers(["config.py"], modules, tmp_path)
    assert [(c["location"], c["changed_file"], c["symbol"]) for c in found] == (
        [("reader.py:4", "config.py", "convert")] if hit else [])


def test_class_comprehension_uses_definition_time_imports(tmp_path):
    (tmp_path / "config.py").write_text("convert = 2\n")
    (tmp_path / "later.py").write_text("convert = 3\n")
    (tmp_path / "reader.py").write_text(
        "from config import convert\nclass C:\n"
        "    local = [convert for convert in (0,)]\n"
        "    xs = [convert for _ in (0,)]\n"
        "from later import convert\n")
    modules = [{"name": "reader", "owner": "Reader", "paths": ["reader.py"]}]
    found = find_callers(["config.py", "later.py"], modules, tmp_path)
    assert [(c["location"], c["changed_file"], c["symbol"]) for c in found] == [
        ("reader.py:4", "config.py", "convert")]


@pytest.mark.parametrize("reader, hit", [
    ("class C:\n    import pkg.a\n    import pkg.b", True),
    ("import pkg.a\nclass C:\n    import pkg.b", True),
    ("import pkg.a\nclass C:\n    import pkg.b as other", True),
    ("import pkg.a\nclass C:\n    import pkg.b as pkg", False),
    ("import pkg.a\nclass C:\n    from other import pkg", False),
    ("class C:\n    import pkg.a\n    import other as pkg", False),
    ("class C:\n    import pkg.a\n    import pkg.b as pkg", False),
    ("class C:\n    import pkg.a, pkg.b as pkg\n    pass", False),
])
def test_class_sibling_imports(tmp_path, reader, hit):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg/__init__.py").touch()
    (tmp_path / "pkg/a.py").write_text("X = 2\n")
    (tmp_path / "pkg/b.py").touch()
    (tmp_path / "reader.py").write_text(f"{reader}\n    result = pkg.a.X\n")
    modules = [{"name": "reader", "owner": "Reader", "paths": ["reader.py"]}]
    found = find_callers(["pkg/a.py"], modules, tmp_path)
    assert [(c["location"], c["changed_file"], c["symbol"]) for c in found] == (
        [("reader.py:4", "pkg/a.py", "X")] if hit else [])


@pytest.mark.parametrize("outer, inner, read, hit", [
    ("import pkg", "import pkg.a", "pkg.a.X", True),
    ("import pkg as p", "import pkg.a", "p.a.X", True),
    ("import pkg.b", "import pkg.a as a", "pkg.a.X", True),
    ("import pkg", "from pkg import a", "pkg.a.X", True),
    ("import pkg", "import pkg.b", "pkg.a.X", False),
    ("import pkg.b as pkg", "import pkg.a", "pkg.a.X", False),
    ("import pkg as p", "import pkg.a", "pkg.a.X", False),
    ("import pkg", "import pkg.a as a", "a.X", False),
])
def test_shared_package_in_class_comprehension(tmp_path, outer, inner, read, hit):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg/__init__.py").touch()
    (tmp_path / "pkg/a.py").write_text("X = 2\n")
    (tmp_path / "pkg/b.py").touch()
    (tmp_path / "reader.py").write_text(f"{outer}\nclass C:\n    {inner}\n    xs = [{read} for _ in (0,)]\n")
    modules = [{"name": "reader", "owner": "Reader", "paths": ["reader.py"]}]
    found = find_callers(["pkg/a.py"], modules, tmp_path, {"pkg/a.py": edit(1)})
    hits = [(c["location"], c["changed_file"], c["symbol"]) for c in found]
    assert hits == ([("reader.py:4", "pkg/a.py", "X")] if hit else [])


@pytest.mark.parametrize("before, after, hit", [
    ("import pkg.a", "import pkg", True),
    ("import pkg.a as mod", "import pkg.b", True),
    ("from pkg import a", "import pkg.b", True),
    ("from pkg.a import X", "import pkg.b", True),
    ("import pkg.a", "import pkg.b as pkg", False),
    ("import pkg.a", "import other as pkg", False),
    ("import pkg.b", "import pkg", False),
    ("def later(): import pkg.a", "import pkg.b", False),
    ("import pkg.a", "import pkg as pkg", True),
])
def test_reload_package_paths(tmp_path, before, after, hit):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg/__init__.py").touch()
    (tmp_path / "pkg/a.py").write_text("X = 2\n")
    (tmp_path / "pkg/b.py").touch()
    (tmp_path / "reader.py").write_text(f"{before}\nclass C:\n    pkg = None\n    {after}\n    result = pkg.a.X\n")
    modules = [{"name": "reader", "owner": "Reader", "paths": ["reader.py"]}]
    found = find_callers(["pkg/a.py"], modules, tmp_path)
    hits = [(c["location"], c["changed_file"], c["symbol"]) for c in found]
    assert hits == ([("reader.py:5", "pkg/a.py", "X")] if hit else [])


@pytest.mark.parametrize("reader, line", [
    ("class C:\n    global x\n    from config import convert as x\nresult = x", 4),
    ("class C:\n    global cfg\n    import config as cfg\nresult = cfg.convert", 4),
    ("from config import *\nclass C:\n    global convert\n    del convert\nresult = convert", None),
    ("from config import *\nclass C:\n    global convert\n    convert = convert + 1\nresult = convert", 4),
    ("from config import *\nclass C:\n    global convert\n    convert = 0\n    def f(self): return convert", None),
    ("from config import *\nclass C:\n    class D: global convert\n    convert = 0\nresult = convert", 5),
    ("from config import *\nclass C:\n    global other\n    other = convert = 0\nresult = convert", 5),
    ("class C:\n    global x\n    from config import other as x, convert\nresult = convert", None),
    ("class C:\n    from config import convert\n    class D:\n        global convert\n"
     "        convert = 0\n    result = convert", 6),
    ("class C:\n    from other import convert\n    class D:\n        global convert\n"
     "        from config import convert\n    result = convert", None),
    ("class C:\n    class D:\n        global cfg\n        import config as cfg\n    result = cfg.convert", 5),
    ("from config import convert\nclass C(base(convert)):\n    global convert\n    convert = 0", 2),
    ("from config import convert\nclass C(metaclass=meta(convert)):\n    global convert\n    convert = 0", 2),
])
def test_class_global_scope(tmp_path, reader, line):
    (tmp_path / "config.py").write_text("convert = 2\nother = 0\n")
    (tmp_path / "reader.py").write_text(reader + "\n")
    modules = [{"name": "reader", "owner": "Reader", "paths": ["reader.py"]}]
    found = find_callers(["config.py"], modules, tmp_path, {"config.py": edit(1)})
    hits = [(c["location"], c["changed_file"], c["symbol"]) for c in found]
    assert hits == ([(f"reader.py:{line}", "config.py", "convert")] if line else [])


@pytest.mark.parametrize("prefix, local, expected", [
    ("from config import X", "X = 7\n    del X", True),
    ("from config import X", "X = 7", False),
    ("from config import X\nX = 0", "X = 7\n    del X", False),
    ("from config import X\ndel X", "X = 7\n    del X", False),
    ("from config import X\nfrom other import X", "X = 7\n    del X", False),
    ("from config import X", "X, y = 7, 8\n    del (X, y)", True),
    ("from config import X", "X = [1]\n    del X[0]", False),
    ("from config import X", "X = 7\n    del X\n    X = 8", False),
])
def test_class_delete_uses_current_global(tmp_path, prefix, local, expected):
    (tmp_path / "config.py").write_text("X = 2\n")
    source = f"{prefix}\nclass C:\n    {local}\n    result = X\n"
    (tmp_path / "reader.py").write_text(source)
    modules = [{"name": "reader", "owner": "Reader", "paths": ["reader.py"]}]
    found = find_callers(["config.py"], modules, tmp_path)
    hits = [(c["location"], c["changed_file"], c["symbol"]) for c in found]
    assert hits == ([(f"reader.py:{len(source.splitlines())}", "config.py", "X")] if expected else [])


@pytest.mark.parametrize("prefix", ["", "import math\n"])
def test_direct_rebinding_after_star_import(tmp_path, prefix):
    modules = [{"name": name, "owner": name, "paths": [f"{name}.py"]}
               for name in ("utils", "config", "reader")]
    (tmp_path / "utils.py").write_text("def convert(): return 2\n")
    (tmp_path / "config.py").write_text(f"{prefix}__all__ = ['convert']\nCOUNT = len(__all__)\nconvert = 64\n")
    (tmp_path / "reader.py").write_text(
        "from utils import convert\nfrom config import *\nconvert = 0\nresult = convert\n")
    assert find_callers(["utils.py", "config.py"], modules, tmp_path) == []


@pytest.mark.parametrize("prefix, unrelated", [
    ("import math", "math.md"),
    ("import math", "math/README.md"),
    ("import math", "math.notes.py"),
    ("import math", "math.notes.so"),
    ("import math", "math.notes.pyd"),
    ("from __future__ import annotations", "__future__/__INIT__.notes.so"),
    ("import math", "src/math.py.bak"),
    ("import math", "math.pyi"),
    ("import math", "src/__future__.py"),
    ("from __future__ import annotations", "__future__.rst"),
])
def test_star_import_length_read_without_shadow(tmp_path, prefix, unrelated):
    path = tmp_path / unrelated
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("")
    config = f"{prefix}\n__all__ = ['convert']\nCOUNT = len(__all__)\nconvert = 64\n"
    assert _convert_hits(tmp_path, config, "convert", "convert") == [("reader.py:3", "config.py", "convert")]


@pytest.mark.parametrize("operation", [
    "def len(x): x.clear()\nn = len(__all__)",
    "from helpers import len\nn = len(__all__)",
    "__all__.append('other')",
    "__all__[0] = 'other'",
    "__all__ = []",
    "alias = __all__",
    "touch(__all__)",
])
def test_star_import_keeps_uncertain_exports_dynamic(operation):
    import ast
    from changesignal.callers import _star_exports
    tree = ast.parse(f"__all__ = ['convert']\n{operation}\nconvert = 64\n")
    assert _star_exports(tree, {"convert"}) is None


@pytest.mark.parametrize("config, ref", [
    ("__all__ = []\nLIMIT = 1\n", "LIMIT"),
    ("_LIMIT = 1\n", "_LIMIT"),
])
def test_star_import_does_not_bind_unexported_names(tmp_path, config, ref):
    reads = f"{ref} = 2\nfrom pipeline.preprocess import *\nx = {ref}\n"
    root = make_repo(tmp_path, {"pipeline/preprocess.py": config, "pipeline/scoring.py": reads})
    assert callers(root, None) == []


@pytest.mark.parametrize("exports", [
    "__all__ = ['_LIMIT']",
    "__all__: tuple = ('_LIMIT',)",
    "__all__ = []\n__all__.append('_LIMIT')",
])
def test_star_import_can_export_a_private_constant(tmp_path, exports):
    root = make_repo(tmp_path, {"pipeline/preprocess.py": f"_LIMIT = 1\n{exports}\n",
                                "pipeline/scoring.py": "from pipeline.preprocess import *\nx = _LIMIT\n"})
    [found] = callers(root, {"pipeline/preprocess.py": edit(1)})
    assert (found["symbol"], found["location"]) == ("_LIMIT", "pipeline/scoring.py:2")


def test_annotated_tuple_and_multiline_constants_count(tmp_path):
    text = "MIN_SIZE: int = 32\nA, B = 1, 2\nBOX = (\n    1,\n    2,\n)\n"
    # Lines: MIN_SIZE 1, A/B 2, BOX 3-6.
    reads = "from pipeline.preprocess import MIN_SIZE, B, BOX\n\n\ndef f():\n    return MIN_SIZE, B, BOX\n"
    root = make_repo(tmp_path, {"pipeline/preprocess.py": text, "pipeline/scoring.py": reads})
    for line, symbol in [(1, "MIN_SIZE"), (2, "B"), (5, "BOX")]:
        assert [c["symbol"] for c in callers(root, {"pipeline/preprocess.py": edit(line)})] == [symbol]


def test_bare_annotation_and_dunder_names_are_not_constants(tmp_path):
    import ast
    from changesignal.callers import _changed_symbols
    text = "SIZE: int\n__all__ = ['real']\nreal = 1\n"
    assert _changed_symbols(ast.parse(text), None) == {"real"}
    reads = "from pipeline.preprocess import __all__, real\nresult = __all__, real\n"
    root = make_repo(tmp_path, {"pipeline/preprocess.py": text, "pipeline/scoring.py": reads})
    # No patch: every symbol counts, yet only `real` is a constant worth reporting.
    assert [c["symbol"] for c in callers(root, None)] == ["real"]


def test_constant_read_at_module_level_reports_surrounding_lines(tmp_path):
    reads = "from pipeline.preprocess import MIN_SIZE\n\nLIMIT = MIN_SIZE * 2\n"
    root = make_repo(tmp_path, {"pipeline/preprocess.py": CONSTANTS, "pipeline/scoring.py": reads})
    [found] = callers(root, {"pipeline/preprocess.py": edit(1)})
    assert found["location"] == "pipeline/scoring.py:3"
    assert "LIMIT = MIN_SIZE * 2" in found["snippet"]


def test_constant_read_in_the_same_module_is_skipped(tmp_path):
    root = make_repo(tmp_path, {"pipeline/preprocess.py": CONSTANTS,
                                "pipeline/helpers.py": "from pipeline.preprocess import MIN_SIZE\nx = MIN_SIZE\n"})
    assert callers(root, {"pipeline/preprocess.py": edit(1)}) == []
