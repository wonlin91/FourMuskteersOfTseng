"""Cross-module caller detection.  Owner: wonlin91 (detect).

Answers "I know which function I changed, but who else calls it?" for Python code.

Approach (static, stdlib only):
1. For each changed .py file that still exists, read the PR patch and collect the new-side
   line numbers it touches (added lines, plus the lines around a deletion).
2. Parse the file with `ast`. A top-level function, class or method (reported as
   `Class.method`) is "changed" when its line span (decorators included) contains a touched
   line. A class counts as changed when lines outside its methods change, or its __init__.
   A top-level constant (`NAME = ...`, `NAME: int = ...`, `A, B = ...`; dunder names such as
   `__all__` are ignored) counts when its assignment contains a touched line.
   No patch for a file (binary / too large / not given) -> every symbol in it counts.
3. Turn the file path into its import name (`pipeline/preprocess.py` -> `pipeline.preprocess`,
   `pkg/__init__.py` -> `pkg`).
4. Parse every other .py file that belongs to a module in modules.yml. Read its imports
   (absolute, `as` aliases, `from pkg import module`, relative `from .x import y`) to learn
   which local names point at a changed module or at a symbol inside it, then look at every
   call: `name(...)`, `alias.name(...)`, `a.b.name(...)`, `Class.method(...)`. If the class
   was imported by name, any `something.method(...)` is also reported (we cannot know the
   type of `something`, so this is a guess). A changed constant is not called, so any read of
   it counts: `NAME`, `alias.NAME`, `a.b.NAME`.
5. Report one entry per (caller file, symbol) for callers in a *different* module than the
   changed file, with the first call line and the source of the enclosing function.

Known limits (results are "possible" callers, not proof, and some callers are missed):
- Dynamic calls are invisible: getattr(), importlib, calls through variables or callbacks
  (`f = crop_regions; f(x)`), dependency injection, re-exports through another
  package's __init__, and anything after the name is shadowed or reassigned.
- Method calls are matched by name only, so `obj.run()` may be a different class's `run`.
- Import names come from the path relative to the repo root (no `src/` layouts, no
  sys.path tricks). As a precaution, the star-import length check treats matching
  modules anywhere in the scanned tree as potential shadows of standard library imports.
  It cannot see external search paths or import hooks. Deleted functions are not seen.
- Only Python is analysed: callers in other languages, configs, notebooks or templates
  are not found, and files that fail to parse are skipped.
- Test files (tests/, test_*.py, *_test.py, conftest.py) are not reported as callers.
- Symbolic links, and files that resolve outside the scanned folder, are never read.
- Only the PR head is scanned, so a call added on the base branch after the PR branched off
  is not seen until the PR is updated from the base branch.
- Deleting the last statement of a function when blank lines surround the gap may not mark
  the function as changed.
- Constants: only plain top-level assignments define changed symbols. Assignments inside
  `if`, `try` or a function, `NAME += 1`, `CONFIG["key"] = ...` and `SETTINGS.size = 64` do
  not define one. On the reader side, `NAME += 1` reads the old value. Every read counts,
  even where the caller has shadowed the name with a local variable.
- Star imports use a literal list/tuple of strings in `__all__`, or public names when absent.
  Extra reads can make exports uncertain, except simple module-level length checks before
  code that could shadow `len`. For uncertain exports we keep earlier imports and consider
  other changed names possible exports. This may miss an override or suggest an unexported name.
- A caller file is attributed to the first module whose path matches it; with overlapping
  paths (`pkg/` and `pkg/report.py`) the more specific owner may not be suggested.
- Module and class bodies follow import order without tracking which branches run.
  Shadowing covers direct imports, simple assignments, definitions and name deletions.
  Deferred bodies share an import map: functions importing different `load`s can hide each other.
Because of these limits, owners of possible callers are asked to review but are NOT required
to sign off; only owners of touched paths are (see main.reconcile and CP1's human-AI boundary).
"""
import ast
import os
import re
from collections import defaultdict
from importlib.machinery import EXTENSION_SUFFIXES
from itertools import groupby
from pathlib import Path

from .modules import _matches

SKIP_DIRS = {".git", "venv", ".venv", "node_modules", "__pycache__", "evals"}
TEST_DIRS = {"tests", "test"}


def is_test_file(path):
    """Tests calling a changed function are not a downstream module; skip them as callers."""
    parts = path.split("/")
    name = parts[-1]
    return (bool(TEST_DIRS.intersection(parts[:-1])) or name.startswith("test_")
            or name.endswith("_test.py") or name == "conftest.py")


FUNCTION_NODES = (ast.FunctionDef, ast.AsyncFunctionDef)
_HUNK_HEADER = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def find_callers(changed_files, modules, repo_root=".", patches=None, max_snippet_lines=30):
    """patches: {path: unified-diff patch text from GitHub's PR files API (hunk headers '@@ -a,b +c,d @@')}.
    -> [{"module", "owner", "kind": "possible_caller", "symbol", "location": "path:line",
         "files": [path], "snippet": "<source of the calling function or surrounding lines>",
         "changed_file": "<the changed file that defines symbol>"}]
    """
    root = Path(repo_root)
    targets, paths = _changed_targets(changed_files, modules, root, patches or {})
    if not targets:
        return []

    found = []  # (caller path, line, symbol, module, target, source lines, tree)
    for path in paths:
        if is_test_file(path):
            continue
        module = _module_of(path, modules)
        if module is None:
            continue
        source, tree = _parse(root, path)
        if tree is None:
            continue
        first_call = {}  # (target, symbol) -> first line it is called on
        for target, symbol, line in _calls_to_targets(tree, path, targets):
            if targets[target]["module"] == module["name"]:
                continue  # same module: its owner is already involved
            key = (target, symbol)
            first_call[key] = min(line, first_call.get(key, line))
        for (target, symbol), line in first_call.items():
            found.append((path, line, symbol, module, target, source.splitlines(), tree))

    found.sort(key=lambda f: f[:3])
    return [{"module": module["name"], "owner": module["owner"], "kind": "possible_caller",
             "symbol": symbol, "location": f"{path}:{line}", "files": [path],
             "changed_file": targets[target]["path"],
             "snippet": _snippet(lines, tree, line, max_snippet_lines)}
            for path, line, symbol, module, target, lines, tree in found]


# --- what changed -----------------------------------------------------------------
def _changed_targets(changed_files, modules, root, patches):
    """Index changed symbols by import name and return the paths to scan for readers."""
    targets = {}
    paths = []
    for path in changed_files:
        if not path.endswith(".py"):
            continue
        _, tree = _parse(root, path)
        if tree is None:  # deleted in this PR, unreadable, or not valid Python
            continue
        patch = patches.get(path)
        touched = None if patch is None else _touched_lines(patch)
        symbols = _changed_symbols(tree, touched)
        if symbols:
            if not targets:  # Walk once, and only when there is a changed symbol.
                paths, local_modules = _python_files(root)
            module = _module_of(path, modules)
            targets[_import_name(path)] = {"path": path, "symbols": symbols,
                                           "constants": symbols & _constant_names(tree),
                                           "star_exports": _star_exports(tree, symbols, local_modules),
                                           "module": module["name"] if module else None}
    return targets, paths


def _touched_lines(patch):
    """New-file line numbers an edit touches.

    Added lines count. A pure deletion (removed lines not followed by added lines) counts
    the lines on both sides of the gap. A replacement (removed lines followed by added
    lines) counts only the added lines, so replacing a line just below a function does
    not mark that function as changed.
    """
    touched = set()
    line = None  # number of the next line on the new side
    deleting = False  # inside a run of removed lines not yet followed by "+"

    def end_deletion():
        nonlocal deleting
        if deleting:
            touched.update((line - 1, line))
            deleting = False

    for text in patch.splitlines():
        header = _HUNK_HEADER.match(text)
        if header:
            if line is not None:
                end_deletion()
            start, count = int(header.group(1)), header.group(2)
            # In a pure-deletion hunk (+c,0) git names the line *before* the gap.
            line = start + 1 if count == "0" else start
        elif line is None or text.startswith("\\"):  # before first hunk / "\ No newline"
            continue
        elif text.startswith("+"):
            deleting = False  # a replacement: the added lines mark the spot
            touched.add(line)
            line += 1
        elif text.startswith("-"):
            deleting = True
        else:  # context line
            end_deletion()
            line += 1
    if line is not None:
        end_deletion()
    return touched


def _changed_symbols(tree, touched):
    """Names of top-level functions/classes, `Class.method`s and constants whose lines were
    touched. touched=None means "unknown": everything counts as changed."""
    def hit(lines):
        return touched is None or not touched.isdisjoint(lines)

    symbols = set()
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            if hit(_span(node)):
                symbols.update(_assigned_names(node))
        elif isinstance(node, FUNCTION_NODES) and hit(_span(node)):
            symbols.add(node.name)
        elif isinstance(node, ast.ClassDef):
            methods = [n for n in node.body if isinstance(n, FUNCTION_NODES)]
            changed = [m.name for m in methods if hit(_span(m))]
            symbols.update(f"{node.name}.{name}" for name in changed)
            outside_methods = set(_span(node)).difference(*(_span(m) for m in methods))
            if hit(outside_methods) or "__init__" in changed:
                symbols.add(node.name)
    return symbols


def _assigned_names(node):
    """Plain names an assignment binds or a `del` removes: `X = 1`, `X: int = 1`, `A, B = 1, 2`,
    `A = B = 1`. A bare annotation (`X: int`) binds nothing. Dunder names (`__all__`) are
    skipped. Attribute and item targets (`CONFIG["k"] = 1`) are not names."""
    if isinstance(node, ast.AnnAssign):
        targets = [node.target] if node.value is not None else []
    else:
        targets = node.targets
    return {t.id for t in _assignment_targets(targets) if isinstance(t, ast.Name)}


def _assignment_targets(targets):
    """Unpack left to right, keeping attribute and subscript targets intact."""
    stack = list(reversed(targets))
    while stack:
        target = stack.pop()
        if isinstance(target, (ast.Tuple, ast.List)):
            stack.extend(reversed(target.elts))
        elif isinstance(target, ast.Starred):
            stack.append(target.value)
        elif not (isinstance(target, ast.Name) and target.id.startswith("__") and target.id.endswith("__")):
            yield target


def _constant_names(tree):
    """Every constant a file's top level binds (see `_assigned_names`)."""
    names = set()
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            names |= _assigned_names(node)
    return names


def _static_export_annotation(annotation, bound):
    """Limit evaluated annotations to known builtins, including list[str]."""
    match annotation:
        case ast.Name(id=name):
            return name in {"list", "tuple", "int"} and name not in bound
        case ast.Subscript(value=ast.Name(id="list"), slice=ast.Name(id="str")):
            return "list" not in bound and "str" not in bound
        case _:
            return False


def _export_length_reads(tree, local_modules=()):
    """Ignore direct builtin len(__all__) reads in a simple module prefix.

    For the additional import and annotation forms, require the *whole* module to
    stay simple. A later star import, for example, could replace __all__ silently.
    """
    bound = set()
    require_static_tail = False
    pending = []
    for stmt in tree.body:
        match stmt:
            case ast.Expr(value=ast.Constant()):
                continue  # module docstring
            case ast.Import(names=[ast.alias(name="math", asname=None)]):
                if bound or "math" in local_modules:
                    return
                require_static_tail = True
                continue
            case ast.ImportFrom(module="__future__", level=0,
                                names=[ast.alias(name="annotations", asname=None)]):
                if bound or "__future__" in local_modules:
                    return
                require_static_tail = True
                continue
            case ast.Assign(targets=[ast.Name(id=name)]) | ast.AnnAssign(target=ast.Name(id=name), simple=1):
                if name == "len":
                    return
            case _:
                return
        bound.add(name)
        if isinstance(stmt, ast.AnnAssign):
            if not _static_export_annotation(stmt.annotation, bound):
                return
            require_static_tail = True
        value = stmt.value
        if isinstance(value, ast.Constant):
            continue
        if isinstance(value, (ast.List, ast.Tuple)) and all(isinstance(e, ast.Constant) for e in value.elts):
            continue
        if not ("__all__" in bound and name != "__all__"
                and isinstance(value, ast.Call) and isinstance(value.func, ast.Name)
                and value.func.id == "len" and not value.keywords and len(value.args) == 1
                and isinstance(value.args[0], ast.Name) and value.args[0].id == "__all__"):
            return
        if require_static_tail:
            pending.append(value.args[0])
        else:
            yield value.args[0]
    yield from pending


def _star_exports(tree, symbols, local_modules=()):
    """Changed top-level names visible to `import *`, or None for uncertain exports.

    Never evaluate the PR's code. Extra references may mutate the list (e.g. append).
    """
    names = {symbol.partition(".")[0] for symbol in symbols}
    uses = []
    length_reads = set(_export_length_reads(tree, local_modules))
    for node in ast.walk(tree):
        if isinstance(node, ast.alias) and (node.asname or node.name) == "__all__":
            return None  # imported from another module
        if isinstance(node, ast.Name) and node.id == "__all__" and node not in length_reads:
            uses.append(node)
    if not uses:
        return {name for name in names if not name.startswith("_")}
    if len(uses) != 1:
        return None
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and uses[0] in stmt.targets:
            value = stmt.value
        elif isinstance(stmt, ast.AnnAssign) and stmt.target is uses[0]:
            if stmt.value is None:  # a bare annotation binds nothing
                return {name for name in names if not name.startswith("_")}
            value = stmt.value
        else:
            continue
        if isinstance(value, (ast.List, ast.Tuple)) and all(
                isinstance(e, ast.Constant) and isinstance(e.value, str) for e in value.elts):
            return names.intersection(e.value for e in value.elts)
        return None
    return None


def _span(node):
    first = min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])])
    return range(first, node.end_lineno + 1)


# --- who calls it -------------------------------------------------------------------
_EAGER_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp)


def _lambda_scope(func):
    """Collect local bindings and yields. Nested defaults belong here, nested bodies do not."""
    bound = {arg.arg for arg in ast.iter_child_nodes(func.args) if isinstance(arg, ast.arg)}
    is_generator = False
    stack = [func.body]
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.Yield, ast.YieldFrom)):
            is_generator = True
        elif isinstance(node, ast.NamedExpr):
            bound.add(node.target.id)
        stack.extend(ast.iter_child_nodes(node.args if isinstance(node, ast.Lambda) else node))
    return bound, is_generator


def _literal_bool(expr):
    """Stop at the first decisive literal or unknown operand, in evaluation order."""
    if isinstance(expr, ast.Constant) and type(expr.value) is bool:
        return expr.value
    if isinstance(expr, ast.BoolOp):
        stop_on = isinstance(expr.op, ast.Or)
        for part in expr.values:
            value = _literal_bool(part)
            if value is None or value is stop_on:
                return value
        return not stop_on
    return None


def _bool_operands(expr):
    """Split a short-circuit chain into a guaranteed prefix and a possible tail."""
    always, optional = [], []
    stop_on = isinstance(expr.op, ast.Or)  # True ends an OR, False ends an AND.
    dest = always
    stack = list(reversed(expr.values))
    while stack:
        part = stack.pop()
        if isinstance(part, ast.BoolOp) and type(part.op) is type(expr.op):
            stack.extend(reversed(part.values))
            continue
        literal = _literal_bool(part)
        if literal is not None:
            if literal is stop_on:
                break
            continue
        dest.append(part)
        dest = optional
    return always, optional


def _getter_body(node, getters):
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.args and not node.keywords:
        return getters.get(node.func.id)


def _needs_input_order(expressions, getters):
    """Earlier stores can affect a direct call, tracked getter or unpacked generator."""
    stack = list(expressions)
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Call) and (isinstance(node.func, ast.Lambda)
                                          or (getters and _getter_body(node, getters))):
            return True
        if isinstance(node, ast.Starred) and isinstance(node.value, ast.GeneratorExp):
            return True
        if isinstance(node, ast.GeneratorExp):
            stack.append(node.generators[0].iter)
        else:
            stack.extend(ast.iter_child_nodes(node.args if isinstance(node, ast.Lambda) else node))
    return False


def _unpack_after_keywords(call):
    """A sole starred generator is consumed at the call, after keyword evaluation."""
    if call.keywords and len(call.args) == 1:
        arg = call.args[0]
        if isinstance(arg, ast.Starred) and isinstance(arg.value, ast.GeneratorExp):
            return arg.value
    return None


def _empty_literal(node):
    # Unpacking can yield any number of items, including none.
    if isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)):
        return not node.value
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return not node.elts
    return isinstance(node, ast.Dict) and not node.keys


def _nonempty_literal(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)):
        return bool(node.value)
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return any(not isinstance(item, ast.Starred) for item in node.elts)
    return isinstance(node, ast.Dict) and any(key is not None for key in node.keys)


def _module_nodes(statements, nested, getters, *, inputs=False, guarded=False):
    """Classify once so traversal and ordered scanning use the same live bindings."""
    stack = list(reversed(statements))
    while stack:
        node = stack.pop()
        if guarded and isinstance(node, ast.expr):
            yield "guarded", node
            continue
        if isinstance(node, ast.NamedExpr):
            # Read the old value before replacing it in an immediate input.
            if inputs:
                yield from _module_nodes([node.value], nested, getters, inputs=True)
                yield "input_store", node
            else:
                stack.append(node.value)
            continue
        if isinstance(node, ast.Starred) and isinstance(node.value, ast.GeneratorExp):
            # Direct unpacking consumes the generator here, even outside a call.
            yield "comprehension", node.value
            continue
        if isinstance(node, ast.GeneratorExp):
            # The outermost iterable is evaluated when the generator is created.
            first, *rest = node.generators
            stack.append(first.iter)
            nested.extend([node.elt, first.target, *first.ifs, *rest])
            continue
        kind = _node_kind(node, getters)
        yield kind, node
        if kind != "use":
            continue
        children = list(ast.iter_child_nodes(node))
        if isinstance(node, ast.arguments):
            # Defaults precede annotations, with positional defaults evaluated first.
            defaults = [*node.defaults, *(x for x in node.kw_defaults if x is not None)]
            if not inputs and _needs_input_order(defaults, getters):
                # A later immediate call sees assignments made in earlier defaults.
                yield from _module_nodes(defaults, nested, getters, inputs=True, guarded=guarded)
                defaults = []
            children = [*defaults, *(arg for arg in children if isinstance(arg, ast.arg))]
        elif isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            # Ordinary assignments evaluate the RHS before targets. AugAssign reads its target first.
            children = [node.value, *(child for child in children if child is not node.value)]
        elif isinstance(node, ast.Dict):
            # Even outside a call, a later key can rebind a name read by an earlier value.
            children = [item for pair in zip(node.keys, node.values) for item in pair if item is not None]
        if isinstance(node, (*FUNCTION_NODES, ast.Lambda)):
            # Defaults and decorators are evaluated at the definition.
            body = [node.body] if isinstance(node, ast.Lambda) else node.body
            nested.extend(body)
            decorators = getattr(node, "decorator_list", ())
            skipped = set(body).union(decorators)
            # Track earlier writes within the decorator containing the call.
            for decorator in decorators:
                yield from _module_nodes([decorator], nested, getters, guarded=guarded,
                                         inputs=inputs or _needs_input_order([decorator], getters))
            children = [child for child in children if child not in skipped]
        stack.extend(reversed(children))


def _filter_rejects(condition):
    """A false conjunct also rejects the item after an unknown prefix."""
    return _literal_bool(condition) is False or (
        isinstance(condition, ast.BoolOp) and isinstance(condition.op, ast.And)
        and any(_literal_bool(part) is False for part in condition.values))


def _getter_comprehension_nodes(comp, local):
    """Yield possible escaping references with the locals visible at each step."""
    for clause in comp.generators:
        yield clause.iter, local
        if not clause.is_async and _empty_literal(clause.iter):
            return
        local = local.union(t.id for t in _assignment_targets([clause.target]) if isinstance(t, ast.Name))
        for test in clause.ifs:
            yield test, local
            if _filter_rejects(test):
                return
    if isinstance(comp, ast.DictComp):
        yield comp.key, local
        yield comp.value, local
    else:
        yield comp.elt, local


def _single_assignment(stmt):
    match stmt:
        case ast.Assign(targets=[ast.Name(id=name)]) | ast.AnnAssign(target=ast.Name(id=name)):
            return name, stmt.value
    return None, None


def _class_header(cls):
    return [*cls.decorator_list, *getattr(cls, "type_params", ()), *cls.bases, *cls.keywords]


def _same_getter(name, value, getters):
    return name in getters and isinstance(value, ast.Name) and value.id == name


def _remember_getter(node, getters, referenced, hidden):
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id not in hidden:
        if node.id in getters:
            referenced.add(getters[node.id])


def _track_getter_references(stmt, getters, referenced, replace, class_locals=None):
    """Keep possible escapes separate from changes to the module binding."""
    track_stores = False

    if getters:
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            if class_locals is not None:
                return False  # Class globals are handled by update_class_binding.
            for item in stmt.names:
                if item.name == "*":
                    getters.clear()
                else:
                    replace(item.asname or item.name.partition(".")[0])
        else:
            # Check for escaping references even in an otherwise unrelated
            # statement. Only the ordered scan knows which := stores ran.
            watched = getters.keys() | {body.id for body in getters.values()}
            stack = [(stmt, class_locals if class_locals is not None else frozenset())]
            while stack:
                node, local = stack.pop()
                # A direct call consumes the getter without passing it on.
                # Only the ordered scan knows which binding the call sees.
                if _getter_body(node, getters) is not None:
                    continue
                if isinstance(node, ast.Lambda):
                    children = [node.args]
                elif isinstance(node, ast.ClassDef):
                    # The ordered class scan visits each statement with its current locals.
                    children = _class_header(node)
                elif isinstance(node, FUNCTION_NODES):
                    children = [node.args, *node.decorator_list]
                    if node.returns:
                        children.append(node.returns)
                elif isinstance(node, ast.IfExp):
                    truth = _literal_bool(node.test)
                    children = [node.test]
                    if truth is not False:
                        children.append(node.body)
                    if truth is not True:
                        children.append(node.orelse)
                elif isinstance(node, ast.BoolOp):
                    # Only a reachable reference can let the getter escape.
                    always, optional = _bool_operands(node)
                    children = always + optional
                elif isinstance(node, ast.GeneratorExp):
                    # Creation only evaluates the first iterable. Direct unpacking consumes it.
                    children = [node.generators[0].iter]
                elif isinstance(node, ast.Starred) and isinstance(node.value, ast.GeneratorExp):
                    stack.extend(_getter_comprehension_nodes(node.value, local))
                    continue
                elif isinstance(node, _EAGER_COMPREHENSIONS):
                    stack.extend(_getter_comprehension_nodes(node, local))
                    continue
                else:
                    _remember_getter(node, getters, referenced, local)
                    if isinstance(node, ast.NamedExpr) and node.target.id in watched:
                        track_stores = True
                    children = ast.iter_child_nodes(node)
                stack.extend((child, local) for child in children)
            if class_locals is not None:
                return False
            if isinstance(stmt, ast.AugAssign) and isinstance(stmt.target, ast.Name):
                getters.pop(stmt.target.id, None)
    return track_stores


def _record_getter(name, value, getters, shadowed):
    match value:
        case ast.Lambda(args=args, body=ast.Name() as body):
            if not any(ast.iter_child_nodes(args)):
                getters[name] = body
            elif any(isinstance(arg, ast.arg) and arg.arg == body.id for arg in ast.iter_child_nodes(args)):
                shadowed.add(body)


def _calls_to_targets(tree, path, targets):
    """Resolve module and class bodies immediately, keeping method bodies separate."""
    package = _package_of(path)
    module_aliases, module_names = {}, {}
    loaded = set()  # Imported target paths survive rebinding of the local package name.
    nested = defaultdict(list)  # Deferred bodies grouped by captured lambda locals.
    module_getters = {}
    referenced_getters = set()
    shadowed_getters = set()
    lambda_scopes = [frozenset()]
    iteration_scopes = [set()]
    scopes = []  # Module and active class views, with local shadows and global declarations.

    def copy_bindings(bindings, *, skip_class=False):
        """Fork imports and tracked getters together on a private evaluation path."""
        aliases, names, getters = bindings
        if not skip_class:
            return aliases.copy(), names.copy(), getters.copy()
        # Nested expressions skip class locals. A declared global may already
        # have changed on this path before the branches rejoin.
        outer_aliases, outer_names = module_aliases.copy(), module_names.copy()
        _, _, _, declared = scopes[-1]
        for name in declared:
            _copy_binding(name, aliases, names, outer_aliases, outer_names)
        return outer_aliases, outer_names, getters.copy()

    def scan(statements, bindings, *, in_class=False, inputs=False, on_store=None, guarded=False):
        aliases, names, getters = bindings

        def store(name):
            _hide(name, aliases, names)
            # A later read on this path sees the write even if the whole path
            # can be skipped. Only on_store propagates definite writes outward.
            if getters is not module_getters:
                getters.pop(name, None)
            if on_store:
                on_store(name)

        # Earlier siblings can bind names before a call or unpacking. Do not look
        # through a deferred function body or combine separate guarded paths.
        if not inputs and not guarded:
            expressions = (node for node in statements
                           if isinstance(node, (ast.expr, ast.Expr, ast.Assign, ast.AnnAssign, ast.AugAssign)))
            inputs = _needs_input_order(expressions, getters)
        captured = lambda_scopes[-1]
        immediate = _module_nodes(statements, nested[captured], getters, inputs=inputs, guarded=guarded)
        for kind, group in groupby(immediate, key=lambda item: item[0]):
            nodes = (node for _, node in group)
            if kind == "guarded":
                # Calls within a single expression share writes. The statement may be skipped.
                for expr in nodes:
                    yield from scan([expr], copy_bindings(bindings), in_class=in_class)
            elif kind == "getter":
                # Resolve the call after earlier stores, even if groupby looked ahead.
                # Caller locals can hide the getter, but never its module-level source.
                hidden = captured | iteration_scopes[-1]
                if in_class:
                    hidden = hidden | scopes[-1][2]
                for call in nodes:
                    body = getters.get(call.func.id)
                    if body is not None and call.func.id not in hidden:
                        source = (module_aliases, module_names) if body.id in hidden else (aliases, names)
                        yield from _uses([body], targets, *source, loaded)
            elif kind == "import":
                _bind_imports(nodes, package, targets, aliases, names, rebind=in_class)
            elif kind == "assignment":
                for stmt in nodes:
                    if guarded:
                        # Earlier targets can hide a getter on this path only.
                        # Keep its deferred body available if the assignment is skipped.
                        yield from scan([stmt], copy_bindings(bindings), in_class=in_class)
                        continue
                    # Evaluate the RHS once, then bind each unpacked target before the next.
                    yield from scan([stmt.value], bindings, in_class=in_class,
                                    inputs=True, on_store=on_store)
                    for target in _assignment_targets(stmt.targets):
                        if isinstance(target, ast.Name):
                            store(target.id)
                        else:
                            yield from scan([target], bindings, in_class=in_class,
                                            inputs=True, on_store=on_store)
            elif kind == "input_store":
                for expr in nodes:
                    name = expr.target.id
                    # Reassigning a tracked getter to itself preserves its identity.
                    if _same_getter(name, expr.value, getters):
                        continue
                    store(name)
            elif kind == "conditional":
                for expr in nodes:
                    if isinstance(expr, ast.IfExp):
                        yield from scan([expr.test], bindings, in_class=in_class,
                                        inputs=inputs, on_store=on_store)
                        literal = _literal_bool(expr.test)
                        if literal is not None:
                            arm = expr.body if literal else expr.orelse
                            yield from scan([arm], bindings, in_class=in_class,
                                            inputs=inputs, on_store=on_store)
                            continue
                        # Only writes common to both alternatives survive the expression.
                        yes, no = set(), set()
                        for part, writes in ((expr.body, yes), (expr.orelse, no)):
                            yield from scan([part], copy_bindings(bindings), in_class=in_class,
                                            inputs=inputs, on_store=writes.add)
                        for name in yes & no:
                            store(name)
                        continue
                    if isinstance(expr, ast.BoolOp):
                        always, optional = _bool_operands(expr)
                    else:
                        always, optional = [expr.left, expr.comparators[0]], expr.comparators[1:]
                    yield from scan(always, bindings, in_class=in_class, inputs=inputs, on_store=on_store)
                    # Reaching a later operand implies that every earlier one ran.
                    # The whole tail can be skipped, so keep its stores on one private copy.
                    yield from scan(optional, copy_bindings(bindings), in_class=in_class, inputs=inputs)
            elif kind == "call_inputs":
                for call in nodes:
                    func = call.func
                    is_lambda = isinstance(func, ast.Lambda)
                    if not is_lambda:
                        yield from _uses([call], targets, aliases, names, loaded)
                    # With other positional arguments, unpacking happens while
                    # building the argument list. A lone *gen first creates its
                    # iterator, then keywords run before the rest of the generator.
                    gen = _unpack_after_keywords(call)
                    positional = [gen.generators[0].iter] if gen else call.args
                    callee = func.args if is_lambda else func
                    yield from scan([callee, *positional, *call.keywords], bindings,
                                    in_class=in_class, inputs=True, on_store=on_store)
                    if gen:
                        yield from scan_comprehension(gen, copy_bindings(bindings, skip_class=in_class),
                                                      on_store=store)
                    if not is_lambda:
                        continue
                    bound, is_generator = _lambda_scope(func)
                    if is_generator:
                        nested[captured | bound].append(func.body)
                        continue
                    local = copy_bindings(bindings, skip_class=in_class)
                    for name in bound:
                        _hide(name, *local[:2])
                    lambda_scopes.append(captured | bound)
                    # Returning a getter can let it escape just like saving the name directly.
                    _remember_getter(func.body, getters, referenced_getters, lambda_scopes[-1] | iteration_scopes[-1])
                    yield from scan([func.body], local, inputs=True)
                    lambda_scopes.pop()
            elif kind == "comprehension":
                for comp in nodes:
                    # Only the first iterable sees the surrounding class namespace.
                    yield from scan([comp.generators[0].iter], bindings, in_class=in_class,
                                    inputs=inputs, on_store=on_store)
                    yield from scan_comprehension(comp, copy_bindings(bindings, skip_class=in_class),
                                                  on_store=store if inputs or isinstance(comp, ast.GeneratorExp) else None)
            elif kind == "class":
                for cls in nodes:
                    # Header expressions share the enclosing scope, but a skipped
                    # class must not overwrite bindings outside that path.
                    header = _class_header(cls)
                    outer = copy_bindings(bindings) if guarded else bindings
                    yield from scan(header, outer, in_class=in_class,
                                    inputs=inputs or _needs_input_order(header, getters),
                                    on_store=None if guarded else on_store)
                    yield from _uses([cls], targets, *outer[:2], loaded)  # decorators
                    yield from scan_body(cls.body, in_class=True, guarded=guarded)
            else:
                yield from _uses(nodes, targets, aliases, names, loaded)

    def scan_comprehension(comp, bindings, *, on_store):
        iteration_scopes.append(iteration_scopes[-1].copy())
        yield from scan_clauses(comp, bindings, on_store=on_store)
        iteration_scopes.pop()

    def scan_clauses(comp, bindings, *, on_store):
        aliases, names, _ = bindings
        inputs = on_store is not None
        for index, clause in enumerate(comp.generators):
            if index:
                yield from scan([clause.iter], bindings)
            # In a direct call's inputs or body, only the iterable runs for an empty clause.
            if (inputs or len(lambda_scopes) > 1) and not clause.is_async and _empty_literal(clause.iter):
                return
            # Each target shadows imports for its filters, subsequent clauses and result.
            for target in ast.walk(clause.target):
                if isinstance(target, ast.Name) and isinstance(target.ctx, ast.Store):
                    iteration_scopes[-1].add(target.id)
                    _hide(target.id, aliases, names)
            yield from scan([clause.target], bindings)
            # A nonempty iterable guarantees its first filter, even when that
            # filter rejects every item. Later stores may only affect this path.
            if clause.is_async or not _nonempty_literal(clause.iter):
                on_store = None
            for condition in clause.ifs:
                yield from scan([condition], bindings, inputs=inputs, on_store=on_store)
                if inputs and _filter_rejects(condition):
                    return
                if _literal_bool(condition) is not True:
                    on_store = None
        result = [comp.key, comp.value] if isinstance(comp, ast.DictComp) else [comp.elt]
        yield from scan(result, bindings, inputs=inputs, on_store=on_store)

    def scan_body(statements, *, in_class=False, guarded=False):
        getters = module_getters
        # Nested classes look up globals, not enclosing class attributes.
        aliases, names = module_aliases, module_names
        if in_class:
            aliases, names = aliases.copy(), names.copy()
        # Only declarations in this class apply here, never those in its methods.
        declared = set()
        local = set()
        scopes.append((aliases, names, local, declared))

        def update_class_binding(name, *, deleted=False):
            if name in declared:
                if not guarded:
                    replace_getter(name)
                # Global writes change the fallback of every enclosing class.
                for outer_aliases, outer_names, shadows, _ in scopes[:-1]:
                    if name not in shadows:
                        _copy_binding(name, aliases, names, outer_aliases, outer_names)
            elif deleted:
                local.discard(name)
                _copy_binding(name, module_aliases, module_names, aliases, names)
            else:
                local.add(name)

        def replace_getter(name):
            body = getters.pop(name, None)
            if body is not None and body not in referenced_getters:
                shadowed_getters.add(body)

        for stmt in statements:
            # Only definite writes reach the enclosing scope. Reuse the same
            # evaluation order for getter replacements and source bindings.
            direct = isinstance(stmt, (ast.Expr, ast.Assign, ast.AugAssign, ast.AnnAssign, ast.ClassDef, *FUNCTION_NODES))
            assigned, value = _single_assignment(stmt) if not in_class else (None, None)
            if isinstance(stmt, ast.Assign) and _same_getter(assigned, value, getters):
                # A plain self-assignment neither replaces the getter nor saves another reference.
                continue
            track_stores = _track_getter_references(
                stmt, getters, referenced_getters, replace_getter, local if in_class else None)
            if in_class and isinstance(stmt, ast.Global):
                declared.update(stmt.names)
                continue
            if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                _bind_imports([stmt], package, targets, aliases, names, rebind=True, loaded=loaded)
                if in_class:
                    for item in stmt.names:
                        update_class_binding(item.asname or item.name.partition(".")[0])
                continue
            ordered_assignment = _ordered_assignment(stmt, getters)
            notify = replace_getter if track_stores or ordered_assignment else None
            if in_class:
                notify = update_class_binding
            yield from scan([stmt], (aliases, names, getters), in_class=in_class, guarded=guarded or not direct,
                            inputs=track_stores, on_store=notify)
            if ordered_assignment:
                # Already bound in order, on a private copy if this statement could be skipped.
                continue
            # Evaluate the RHS and definition defaults before hiding the old name.
            if isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.Delete)):
                bound = _assigned_names(stmt)
            elif isinstance(stmt, (*FUNCTION_NODES, ast.ClassDef)):
                bound = [stmt.name]
            elif isinstance(stmt, ast.AugAssign) and isinstance(stmt.target, ast.Name):
                bound = [stmt.target.id]
            else:
                continue
            for name in bound:
                _hide(name, aliases, names)
                if in_class:
                    update_class_binding(name, deleted=isinstance(stmt, ast.Delete))
                else:
                    replace_getter(name)
            if assigned is not None:
                _record_getter(assigned, value, getters, shadowed_getters)
        scopes.pop()

    yield from scan_body(tree.body)
    if ordinary := nested.pop(frozenset(), []):
        # Use final module bindings plus the existing approximation for local
        # imports in deferred bodies. Class imports are not globals for methods.
        bodies = ast.Module(body=[node for node in ordinary if node not in shadowed_getters], type_ignores=[])
        _bind_imports(ast.walk(bodies), package, targets, module_aliases, module_names)
        yield from _uses(ast.walk(bodies), targets, module_aliases, module_names, loaded)

    # A deferred expression still sees final globals, except for captured lambda locals.
    for captured, expressions in nested.items():
        if not expressions:
            continue
        aliases, names = module_aliases.copy(), module_names.copy()
        for name in captured:
            _hide(name, aliases, names)
        for expr in expressions:
            yield from _uses(ast.walk(expr), targets, aliases, names, loaded)


def _ordered_assignment(node, getters):
    return isinstance(node, ast.Assign) and _needs_input_order(node.targets, getters)


def _node_kind(node, getters):
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return "import"
    if isinstance(node, ast.ClassDef):
        return "class"
    if _ordered_assignment(node, getters):
        return "assignment"
    if getters and _getter_body(node, getters) is not None:
        return "getter"
    if isinstance(node, (ast.BoolOp, ast.IfExp)) or (isinstance(node, ast.Compare) and len(node.ops) > 1):
        return "conditional"
    if isinstance(node, ast.Call) and (isinstance(node.func, ast.Lambda) or _unpack_after_keywords(node)):
        return "call_inputs"
    if isinstance(node, (*_EAGER_COMPREHENSIONS, ast.GeneratorExp)):
        return "comprehension"
    return "use"


def _hide(name, aliases, names, *, keep_package=False):
    """Drop a shadowed symbol or module prefix from local bindings."""
    names.pop(name, None)
    for alias in list(aliases):
        if alias.partition(".")[0] == name:
            # Plain import pkg.b reuses pkg, including previously imported pkg.a.
            if keep_package and alias == aliases[alias]:
                continue
            del aliases[alias]


def _copy_binding(name, source_aliases, source_names, aliases, names):
    """Replace one symbol or package prefix without leaking unrelated class locals."""
    _hide(name, aliases, names)
    if name in source_names:
        names[name] = source_names[name]
    aliases.update((key, target) for key, target in source_aliases.items()
                   if key.partition(".")[0] == name)


def _uses(nodes, targets, module_aliases, names, loaded):
    if not module_aliases and not names:
        return
    methods = None
    for node in nodes:
        # AugAssign reads its target before writing it, although the AST marks it Store.
        if isinstance(node, ast.AugAssign) or (
                isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load)):
            read = node.target if isinstance(node, ast.AugAssign) else node
            hit = _resolve(_dotted(read), module_aliases, names, targets, loaded)
            if hit and hit[1] in targets[hit[0]]["constants"]:
                yield hit[0], hit[1], read.lineno
            continue

        if isinstance(node, ast.Call):
            callees = [node.func]
        elif isinstance(node, (*FUNCTION_NODES, ast.ClassDef)):
            # Bare decorators call the imported function without an ast.Call.
            callees = [d for d in node.decorator_list if not isinstance(d, ast.Call)]
        else:
            continue

        for callee in callees:
            hit = _resolve(_dotted(callee), module_aliases, names, targets, loaded)
            if hit:
                yield hit[0], hit[1], callee.lineno
            elif isinstance(node, ast.Call) and isinstance(callee, ast.Attribute):
                if methods is None:
                    methods = _imported_methods(names, targets)
                for target, symbol in methods.get(callee.attr, []):
                    yield target, symbol, node.lineno


def _imported_methods(names, targets):
    # Methods of classes imported by name: `x.method(...)` may be one of them.
    methods = {}
    for target, name in names.values():
        for symbol in targets[target]["symbols"]:
            if symbol.startswith(name + "."):
                methods.setdefault(symbol.split(".", 1)[1], []).append((target, symbol))
    return methods


def _bind_imports(nodes, package, targets, module_aliases, names, *, rebind=False, loaded=None):
    """Update local module and symbol bindings for a sequence of imports."""
    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.partition(".")[0]
                # Both "import pkg" and "import pkg as pkg" bind the root package.
                binds_root = alias.asname is None or alias.asname == alias.name
                local = alias.asname or root
                bound = root if binds_root else alias.name
                if rebind:
                    _hide(local, module_aliases, names, keep_package=binds_root)
                for target in targets:
                    direct = alias.name == target or alias.name.startswith(target + ".")
                    if loaded is not None:
                        if direct:
                            loaded.add(target)
                        # Keep a visible package even before another scope imports its child.
                        if target == bound or target.startswith(bound + "."):
                            module_aliases[local] = bound
                    elif binds_root and direct:  # approximate imports in compound or deferred bodies
                        module_aliases[target] = target
                    elif alias.name == target:
                        module_aliases[local] = target
        elif isinstance(node, ast.ImportFrom):
            source = _absolute_module(node.module, node.level, package)
            if source is None:
                continue
            if loaded is not None and source in targets:
                loaded.add(source)
            for alias in node.names:
                local = alias.asname or alias.name
                if rebind:
                    _hide(local, module_aliases, names)
                if f"{source}.{alias.name}" in targets:  # from a import b (b is the module)
                    module_aliases[local] = f"{source}.{alias.name}"
                    if loaded is not None:
                        loaded.add(module_aliases[local])
                elif source in targets and alias.name == "*":
                    exports = targets[source]["star_exports"]
                    if exports is None:
                        for symbol in targets[source]["symbols"]:
                            top = symbol.partition(".")[0]
                            if top not in module_aliases:
                                names.setdefault(top, (source, top))
                    else:
                        for top in exports:
                            names[top] = (source, top)
                elif source in targets:  # from a.b import f [as g]
                    names[local] = (source, alias.name)


def _resolve(dotted, module_aliases, names, targets, loaded):
    """Map a callee like `crop`, `pp.crop_regions` or `Cropper.run` to (target, symbol)."""
    if not dotted:
        return None
    first, _, rest = dotted.partition(".")
    if first in names:
        target, name = names[first]
        symbol = f"{name}.{rest}" if rest else name
    else:
        prefix = next((p for p in sorted(module_aliases, key=len, reverse=True)
                       if dotted.startswith(p + ".")), None)
        if prefix is None:
            return None
        target, symbol = module_aliases[prefix], dotted[len(prefix) + 1:]
        # Submodules belong to the shared package, but the name must be visible here.
        path = f"{target}.{symbol}"
        parent = path.rpartition(".")[0]
        while len(parent) > len(target):
            if parent in loaded:
                target, symbol = parent, path[len(parent) + 1:]
                break
            parent = parent.rpartition(".")[0]
    return (target, symbol) if target in targets and symbol in targets[target]["symbols"] else None


def _dotted(node):
    """`a.b.c` for a Name/Attribute chain, else None (e.g. `f()()` or `x[0].g`)."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value)
        return f"{base}.{node.attr}" if base else None
    return None


# --- paths, files, snippets -----------------------------------------------------------
def _import_name(path):
    parts = path[:-len(".py")].split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _package_of(path):
    """The package a relative import in `path` starts from."""
    name = _import_name(path)
    return name if path.endswith("__init__.py") else name.rpartition(".")[0]


def _absolute_module(module, level, package):
    """Resolve `from ..x import y` (level=2, module='x') against the importing package."""
    if level == 0:
        return module
    parts = package.split(".") if package else []
    if level - 1 > len(parts):
        return None  # goes above the repo root
    base = parts[:len(parts) - (level - 1)]
    return ".".join(base + ([module] if module else [])) or None


def _module_of(path, modules):
    return next((m for m in modules if any(_matches(path, p) for p in m.get("paths", []))), None)


def _python_files(root):
    """Collect reader paths and possible shadows of imports allowed by _export_length_reads."""
    paths = []
    imports = {"math", "__future__"}
    # Debug builds can include a leading "_d" in the suffix. Match the
    # complete filename before splitting on dots, regardless of suffix order.
    native = {stem + suffix.casefold(): stem for stem in (*imports, "__init__")
              for suffix in EXTENSION_SUFFIXES}
    shadows = set()

    def scan_failed(error):
        shadows.update(imports)  # cannot rule out a local module

    for folder, dirs, files in os.walk(root, onerror=scan_failed):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in dirs:
            if name.casefold() in imports and (Path(folder) / name).is_symlink():
                shadows.add(name.casefold())  # do not follow a link to inspect the package
        for name in sorted(files):
            if name.endswith(".py"):
                paths.append((Path(folder) / name).relative_to(root).as_posix())

            # A reader may run on a case-insensitive filesystem. Fold names only
            # for this shadow check, never for the paths used to resolve callers.
            folded = name.casefold()
            stem = native.get(folded)
            if stem is None:
                stem, _, suffix = folded.rpartition(".")
                if suffix in {"so", "pyd"}:
                    stem, _, tag = stem.partition(".")
                    if tag.isalpha():  # keep possible foreign ABI tags, not words like "notes"
                        continue
                elif suffix not in {"py", "pyw", "pyc"}:
                    continue
            if stem == "__init__":
                stem = Path(folder).name.casefold()
            if stem in imports:
                shadows.add(stem)
    return paths, shadows


def _parse(root, path):
    """(source, ast) or (None, None) when the file is missing, unreadable, not valid Python,
    a symbolic link, or resolves outside `root`. The PR head is untrusted: a link inside it
    must not make us read files elsewhere on the runner."""
    file = root / path
    try:
        if file.is_symlink() or not file.resolve().is_relative_to(root.resolve()):
            return None, None
        source = file.read_text(encoding="utf-8-sig")
        return source, ast.parse(source, filename=str(file))
    except (OSError, ValueError, SyntaxError, RecursionError):  # ValueError: bad encoding
        return None, None


def _snippet(lines, tree, line, max_lines):
    """Source of the innermost function around `line`, or +-5 lines at module level."""
    around = [n for n in ast.walk(tree)
              if isinstance(n, FUNCTION_NODES) and n.lineno <= line <= n.end_lineno]
    if around:
        inner = max(around, key=lambda n: n.lineno)
        start, end = inner.lineno, inner.end_lineno
    else:
        start, end = max(1, line - 5), min(len(lines), line + 5)
    if end - start + 1 > max_lines:  # too long: keep a window that contains the call
        start = max(start, min(line - max_lines // 2, end - max_lines + 1))
        end = start + max_lines - 1
    return "\n".join(lines[start - 1:end])
