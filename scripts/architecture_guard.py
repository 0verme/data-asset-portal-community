#!/usr/bin/env python3
"""Check DAP's AI boundary and compare Git trees with the reviewed debt baseline."""

from __future__ import annotations

import argparse
import ast
import copy
import hashlib
import json
import re
import shlex
import subprocess
import sys
import tomllib
from collections import Counter
from importlib.util import resolve_name
from pathlib import PurePosixPath

BASELINE = "scripts/architecture_baseline.json"
GUARD = "scripts/architecture_guard.py"
BOOTSTRAP_BASE = "541134816219308fbe70901a443d97334e9b6d74"
NON_RUNTIME = ("backend/tests/", "scripts/", "docs/", "tests/")
CONTROL_PATHS = (
    GUARD, "backend/tests/test_architecture_guard.py",
    "scripts/replay_architecture_history.py", "backend/tests/fixtures/architecture_history.json",
    "backend/tests/test_replay_architecture_history.py",
)
FUSION_CUTOFF_PATH = "backend/app/services/ai_ask_service.py"
FUSION_CUTOFF = "_MAX_CANDIDATES"
REVIEW_MODULES = frozenset({
    "ai_ask_execution_service.py", "ai_ask_service.py", "ai_ask_worker.py",
    "answer_evidence.py", "field_question.py", "indicator_answer.py",
    "indicator_development.py", "indicator_development_execution.py",
    "indicator_development_search.py", "local_query_plan.py", "rag_search_service.py",
    "retrieval_provider.py", "search_provider.py", "search_synonyms.py",
})
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
BANNED_PACKAGES = frozenset({
    "dap-rag-lab", "lancedb", "sentence-transformers", "transformers", "torch",
    "faiss", "faiss-cpu", "faiss-gpu", "chromadb", "qdrant-client", "pinecone",
    "pgvector", "hnswlib", "rank-bm25", "bm25s", "rapidfuzz", "jieba", "tiktoken",
})
BANNED_IMPORTS = {name.replace("-", "_") for name in BANNED_PACKAGES}
REWRITE = "DAP-AST-01"
MATCHING = "DAP-AST-02"
FUSION = "DAP-AST-03"
DISCOVERY = "DAP-EDGE-01"
# Recognition survives the removal of the last allowed instance.
KNOWN_CLONES = {
    "0738df257e91b21451b3094d16d38b0f4c0aae1b9bce728a572f3952ca93d5a7": (MATCHING, "directory token frequency initialization"),
    "17f8126939573f4f7ff23acc129765924ded4722d41937a66a82cda88b9ad61f": (MATCHING, "directory tokenization"),
    "47919cd24b2fb6d1c830159d0fde45c542942a11ad85ba6e5e25a91d5f06ff93": (REWRITE, "local_keywords"),
    "49060a887da3184d062d45852837bc7edbf76ee89c14d5a57aa920ed3420c4f2": (REWRITE, "Local query plan branch"),
    "87adffd275db332d848b4af9077717fcff65feb3bcce77dadf0c7c410f44a5c4": (REWRITE, "preferred_scope"),
    "8e4818ca2d6c9f3d8ace551158289a016abb67d237b3dbae31ddaf50af42b05c": (MATCHING, "per-role candidate scoring loop"),
    "953ac827b74d8cebbc9cf8e712954550aced553c8080a9ec412a2105612eed92": (MATCHING, "directory token frequency initialization"),
}
LEGACY_BUDGETS = {
    "indicator_development_search.py": {"_DIRECTORY_LIMIT": MATCHING, "_ROLE_LIMIT": MATCHING},
    "ai_ask_execution_service.py": {
        "_MAX_INITIAL_QUERIES": REWRITE, "_MAX_TOTAL_SEARCHES": REWRITE, "_RRF_K": FUSION,
    },
}
DIRECT_DIRECTORY_READERS = {
    ("backend/app/services/indicator_development_search.py", "read_page"),
    ("backend/app/fastapi/routers/indicators.py", "_register_indicator_routes.get_indicators"),
    ("backend/app/services/indicator_service.py", "IndicatorService.get_indicators"),
}
DEBT_REFERENCES = {
    "local_query_plan.local_keywords": REWRITE,
    "local_query_plan.preferred_scope": REWRITE,
    "indicator_development_search.recall_tokens": MATCHING,
    "indicator_development_search.IndicatorSearch": DISCOVERY,
    "indicator_development_search.IndicatorSearch.role": DISCOVERY,
    "ai_ask_execution_service.AIAskExecutionService._merge_results": FUSION,
}


def git(*args, data=None):
    return subprocess.run(
        ["git", *args], input=data, stdout=subprocess.PIPE, check=True,
    ).stdout


def read_tree(revision, run_git=git):
    """Read blobs without loading Python modules or following checkout symlinks."""
    paths = {}
    for entry in run_git("ls-tree", "-rz", "--full-tree", revision).split(b"\0"):
        if entry:
            info, path = entry.split(b"\t", 1)
            mode, kind, oid = info.split()
            paths[path.decode()] = (mode, kind, oid)
    selected = {}
    for path, (mode, kind, oid) in paths.items():
        if not (manifest(path) or runtime_source(path) or control_path(path) or path == BASELINE):
            continue
        if mode not in {b"100644", b"100755"} or kind != b"blob":
            raise ValueError(f"CTRL-01 {path} must be a tracked regular file")
        selected[path] = oid

    blobs = run_git("cat-file", "--batch", data=b"".join(oid + b"\n" for oid in selected.values()))
    files = {}
    offset = 0
    for path, oid in selected.items():
        end = blobs.index(b"\n", offset)
        actual, kind, size = blobs[offset:end].split()
        if actual != oid or kind != b"blob":
            raise ValueError(f"CTRL-01 cannot read blob for {path}")
        offset = end + 1 + int(size)
        files[path] = blobs[end + 1:offset]
        offset += 1
    if offset != len(blobs):
        raise ValueError("CTRL-01 incomplete tree read")
    return files


def runtime_source(path):
    return path.endswith(".py") and not path.startswith(NON_RUNTIME)


def control_path(path):
    return path in CONTROL_PATHS or path.startswith((".github/workflows/", ".github/actions/"))


def manifest(path):
    name = PurePosixPath(path).name.lower()
    return (name.startswith(("requirements", "constraints")) and name.endswith((".txt", ".in"))
            or name in {"pyproject.toml", "setup.cfg", "uv.lock", "poetry.lock"}
            or "dockerfile" in name or name == "containerfile")


def package_name(value):
    match = re.match(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", value.strip())
    return re.sub(r"[-_.]+", "-", match[0]).lower() if match else ""


def dependencies(path, files, visited):
    if path in visited:
        return
    visited.add(path)
    text = files[path].decode()
    name = PurePosixPath(path).name
    if name in {"pyproject.toml", "uv.lock", "poetry.lock"}:
        document = tomllib.loads(text)
        project = document.get("project", {})
        yield from project.get("dependencies", [])
        for group in project.get("optional-dependencies", {}).values():
            yield from group
        yield from document.get("build-system", {}).get("requires", [])
        poetry = document.get("tool", {}).get("poetry", {})
        yield from poetry.get("dependencies", {})
        for group in poetry.get("group", {}).values():
            yield from group.get("dependencies", {})
        yield from (package["name"] for package in document.get("package", []))
        return

    for line in text.replace("\\\n", " ").splitlines():
        line = line.strip()
        if not line or line.startswith(("#", "[")):
            continue
        if "dockerfile" in name.lower() or name.lower() == "containerfile":
            match = re.search(r"\bpip[0-9.]*\s+install\s+(.+)", line)
            if match:
                yield from shlex.split(match[1], comments=True)
            continue
        include = re.match(r"^(?:-[rc](?=\s|[^-])|--(?:requirement|constraint)(?:=|\s))\s*(\S+)", line)
        if include:
            target = str(PurePosixPath(path).parent / include[1])
            # Includes in the supported manifests point to tracked requirement files.
            if target not in files:
                raise ValueError(f"DAP-DEP-01 cannot resolve {path} include {target}")
            yield from dependencies(target, files, visited)
        else:
            yield line


def dotted(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = dotted(node.value)
        return f"{parent}.{node.attr}" if parent else ""
    return ""


def imported(node):
    if isinstance(node, ast.Import):
        return [(item.asname or item.name.split(".")[0],
                 item.name if item.asname else item.name.split(".")[0])
                for item in node.names]
    if isinstance(node, ast.ImportFrom):
        return [(item.asname or item.name, f"{node.module or ''}.{item.name}".lstrip("."))
                for item in node.names]
    return []


def binding_name(name, bindings):
    root, sep, rest = name.partition(".")
    return bindings.get(root, root) + sep + rest


def edge_name(name):
    # Relative and absolute imports of the same DAP service share a stable identity.
    return next((target for target in DEBT_REFERENCES
                 if name == target or name.endswith("." + target)), None)


def scopes(node, symbol="<module>"):
    """Visit nodes with their lexical symbol, including nested consumers."""
    if isinstance(node, (*FUNCTIONS, ast.ClassDef)):
        symbol = node.name if symbol == "<module>" else f"{symbol}.{node.name}"
    yield node, symbol
    for child in ast.iter_child_nodes(node):
        yield from scopes(child, symbol)


def fingerprint(node, *, portable=False):
    """Hash AST fields consistently across supported Python versions."""
    def shape(item):
        if isinstance(item, ast.AST):
            fields = {}
            for key, value in ast.iter_fields(item):
                if value is None or value == []:
                    continue
                if portable and (
                    isinstance(item, ast.Name) and key == "id"
                    or isinstance(item, ast.arg) and key == "arg"
                    or isinstance(item, FUNCTIONS) and key == "name"
                ):
                    continue
                fields[key] = shape(value)
            return [type(item).__name__, fields]
        if isinstance(item, list):
            return [shape(value) for value in item]
        return item if isinstance(item, (str, int, float, bool, type(None))) else repr(item)

    return hashlib.sha256(json.dumps(shape(node), sort_keys=True).encode()).hexdigest()


def algorithm_fragment(node, symbol, filename, resolve):
    """Recognize audited subtrees plus the narrow generic mechanisms they use."""
    if symbol == "<module>" and isinstance(node, (ast.Assign, ast.AnnAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        budgets = LEGACY_BUDGETS.get(filename, {})
        for target in targets:
            name = dotted(target)
            if name in budgets:
                return budgets[name], f"legacy budget {name}"
    if isinstance(node, FUNCTIONS) and filename == "local_query_plan.py":
        if symbol in {"local_keywords", "preferred_scope"}:
            return REWRITE, symbol
    if isinstance(node, FUNCTIONS) and filename == "indicator_development_search.py":
        if symbol == "recall_tokens":
            return MATCHING, "directory tokenization"
    if isinstance(node, ast.Assign) and filename == "indicator_development_search.py":
        if any(dotted(target) in {"self.tokens", "self.frequencies"} for target in node.targets):
            return MATCHING, "directory token frequency initialization"
    if isinstance(node, ast.For) and filename == "indicator_development_search.py":
        if symbol == "IndicatorSearch.role" and isinstance(node.iter, ast.Call):
            if (isinstance(node.iter.func, ast.Attribute) and node.iter.func.attr == "items"
                    and isinstance(node.iter.func.value, ast.BinOp)):
                return MATCHING, "per-role candidate scoring loop"
    if isinstance(node, ast.Call) and resolve(node.func) == "difflib.SequenceMatcher":
        return MATCHING, "difflib.SequenceMatcher"
    if isinstance(node, ast.Call) and resolve(node.func) == "re.findall":
        # A combined Latin/CJK token stream is distinct from a literal projected-label probe.
        pattern = node.args[0] if node.args else None
        if (isinstance(pattern, ast.Constant) and isinstance(pattern.value, str)
                and "|" in pattern.value and ("a-z" in pattern.value or "A-Z" in pattern.value)
                and re.search(r"(?:\\u3400|\\u4e00|㐀|一).*(?:\\u9fff|鿿)", pattern.value, re.I)):
            return MATCHING, "CJK token extraction"
    if isinstance(node, ast.Call) and dotted(node.func) == "sum" and node.args:
        generator = node.args[0]
        if isinstance(generator, ast.GeneratorExp) and isinstance(generator.elt, ast.BinOp):
            weight = generator.elt
            if (isinstance(weight.op, ast.Div) and isinstance(weight.left, ast.Constant)
                    and weight.left.value == 1 and isinstance(weight.right, ast.Subscript)
                    and any(isinstance(item.target, ast.Name)
                            and item.target.id == dotted(weight.right.slice)
                            for item in generator.generators)):
                return MATCHING, "inverse token frequency weight"
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        if (isinstance(node.left, ast.Constant) and type(node.left.value) in {int, float}
                and node.left.value == 1 and isinstance(node.right, ast.BinOp)
                and isinstance(node.right.op, ast.Add)
                and all(isinstance(item, (ast.Constant, ast.Name))
                        for item in (node.right.left, node.right.right))):
            return FUSION, "reciprocal rank vote"
    if filename == "ai_ask_execution_service.py":
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
            if node.slice.value == "rrfScore":
                return FUSION, "RRF score consumer"
        if isinstance(node, ast.If) and symbol == "AIAskExecutionService._plan_queries":
            if dotted(node.test) == "local":
                return REWRITE, "Local query plan branch"
    return None


def import_edge(name):
    target = edge_name(name)
    if target:
        return DEBT_REFERENCES[target], target
    # A module import can re-export a helper without referencing it locally.
    module = name.removesuffix(".*").rsplit(".", 1)[-1]
    if module == "local_query_plan":
        return REWRITE, module
    if module == "indicator_development_search":
        return MATCHING, module
    return None


def verification_reference(path, symbol, target):
    return (target == "indicator_development_search.recall_tokens"
            and path == "backend/app/services/field_question.py"
            and symbol in {"<module>", "FieldQuestion.field_match"})


IMPORT_LOADERS = {"importlib.import_module", "builtins.__import__"}
# An unresolved binding is distinct from an ordinary (non-loader) name.
AMBIGUOUS = "<dynamic-loader>"
LOADED = "<loaded>:"


def literal_string(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = literal_string(node.left), literal_string(node.right)
        if left is not None and right is not None:
            return left + right
    return None


def loader_related(value):
    return (value in IMPORT_LOADERS | {"importlib", "builtins", AMBIGUOUS}
            or value.startswith(LOADED))


def bind_targets(node):
    if isinstance(node, ast.Name):
        yield node.id
    elif isinstance(node, (ast.Tuple, ast.List, ast.Starred)):
        for child in ast.iter_child_nodes(node):
            yield from bind_targets(child)


COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def empty_literal(node):
    return (isinstance(node, (ast.List, ast.Tuple)) and not node.elts
            or isinstance(node, ast.Dict) and not node.keys)


def false_literal(node):
    return isinstance(node, ast.Constant) and not node.value or empty_literal(node)


def scope_statements(nodes):
    """Walk one lexical block, stopping before nested scope bodies."""
    for node in nodes:
        yield node
        if not isinstance(node, (*FUNCTIONS, ast.ClassDef, ast.Lambda, *COMPREHENSIONS)):
            yield from scope_statements(ast.iter_child_nodes(node))


def loader_lookup(env, name):
    return env.get(name, 'builtins.__import__' if name == '__import__' else '')


class LoaderBindings:
    """Small, source-ordered resolver for importlib/__import__ only.

    Exports and simple names are tracked. Ambiguous flow, computed loaders,
    closures with mutable cells and other dynamic Python need human review.
    This never imports or runs a candidate module.
    """

    def __init__(self, trees):
        self.trees = trees
        self.modules = {name.removesuffix('.py').replace('/', '.').removesuffix('.__init__'): path
                        for path in trees for name in {path, path.removeprefix('backend/')}}
        self.packages = {'.'.join(name.split('.')[:i]) for name in self.modules
                         for i in range(1, name.count('.') + 1)}
        self.exports = {}
        self.loading = set()
        self.edges = {}
        self.expression_values = {}
        self.references = {}
        self.defaults = {}
        self.lazy = {}
        self.reviews = set()
        self.postponed = {path for path, tree in trees.items() if any(
            isinstance(node, ast.ImportFrom) and node.module == '__future__'
            and any(item.name == 'annotations' for item in node.names) for node in tree.body)}
        self.global_writes = {}
        for path, tree in trees.items():
            names = set()
            for node in ast.walk(tree):
                if isinstance(node, FUNCTIONS):
                    body = list(scope_statements(node.body))
                    globals_ = {name for item in body if isinstance(item, ast.Global) for name in item.names}
                    names.update(globals_ & self.writes(body, reachable=True))
                    for item in body:
                        if isinstance(item, ast.ClassDef):
                            names.update(self.class_global_names(item))
            self.global_writes[path] = names

    @staticmethod
    def writes(nodes, *, reachable=False):
        names = {item.id for item in nodes if isinstance(item, ast.Name) and isinstance(item.ctx, (ast.Store, ast.Del))}
        names.update(key for item in nodes for key, _ in imported(item))
        names.update(item.name for item in nodes if isinstance(item, (*FUNCTIONS, ast.ClassDef, ast.ExceptHandler,
                                                                     ast.MatchAs, ast.MatchStar)) and item.name)
        names.update(item.rest for item in nodes if isinstance(item, ast.MatchMapping) and item.rest)
        # Comprehension iteration variables stay inside; its walruses do not.
        def comp_targets(item):
            if isinstance(item, COMPREHENSIONS):
                for generator in item.generators:
                    yield from comp_targets(generator.iter)
                    if reachable and empty_literal(generator.iter):
                        return
                    for condition in generator.ifs:
                        yield from comp_targets(condition)
                        if reachable and false_literal(condition):
                            return
                for part in (item.key, item.value) if isinstance(item, ast.DictComp) else (item.elt,):
                    yield from comp_targets(part)
            elif not isinstance(item, (*FUNCTIONS, ast.ClassDef, ast.Lambda)):
                if isinstance(item, ast.NamedExpr):
                    yield item.target.id
                for child in ast.iter_child_nodes(item):
                    yield from comp_targets(child)

        names.update(name for item in nodes if isinstance(item, COMPREHENSIONS) for name in comp_targets(item))
        return names

    @classmethod
    def class_global_names(cls, node):
        """Summarize possible global names, without modeling deferred execution."""
        suite = list(scope_statements(node.body))
        declared = {name for item in suite if isinstance(item, ast.Global) for name in item.names}
        writes = declared & cls.writes(suite, reachable=True)
        for item in suite:
            if isinstance(item, ast.ClassDef):
                writes.update(cls.class_global_names(item))
        return writes

    def value(self, node, env, path, *, callable_before=None):
        if isinstance(node, ast.NamedExpr):
            return loader_lookup(env, node.target.id)
        if isinstance(node, ast.BoolOp):
            if node in self.expression_values:
                return self.expression_values[node]
            # The global-write prepass can see an unevaluated RHS. This is a
            # possibility test only; never infer a definite loader there.
            for item in node.values:
                if self.may_supply_loader(self.value(item, env, path)):
                    return AMBIGUOUS
                if isinstance(item, ast.Constant) and bool(item.value) != isinstance(node.op, ast.And):
                    break
            return ''
        if isinstance(node, ast.IfExp):
            if node in self.expression_values:
                return self.expression_values[node]
            left, right = (self.value(branch, env.copy(), path) for branch in (node.body, node.orelse))
            return self.join({'value': left}, {'value': right})['value']
        if isinstance(node, ast.Attribute) and not dotted(node):
            value = self.value(node.value, env, path)
            if value.startswith(LOADED):
                target = value[len(LOADED):] + '.' + node.attr
                self.references[node] = target
                return LOADED + target
            return AMBIGUOUS if loader_related(value) else ''
        name = dotted(node)
        if name:
            root, _, rest = name.partition('.')
            value = loader_lookup(env, root)
            if value.startswith(LOADED):
                target = value[len(LOADED):] + ('.' + rest if rest else '')
                self.references[node] = target
                return LOADED + target
            if not rest:
                return value
            if value == AMBIGUOUS:
                return value
            for attr in rest.split('.'):
                if value.startswith('@'):
                    value = self.export(value[1:] + '.' + attr)
                elif value and value != AMBIGUOUS:
                    value += '.' + attr
            if value.startswith(LOADED):
                self.references[node] = value[len(LOADED):]
            return value
        if isinstance(node, ast.Call):
            if callable_before is None and node in self.expression_values:
                return self.expression_values[node]
            func = self.value(node.func, env, path) if callable_before is None else callable_before
            if func.removeprefix(LOADED) in IMPORT_LOADERS:
                func = func.removeprefix(LOADED)
                argument = node.args[0] if node.args else next(
                    (kw.value for kw in node.keywords if kw.arg == 'name'), None,
                )
                module = literal_string(argument)
                if module:
                    if func == 'importlib.import_module' and module.startswith('.'):
                        package = node.args[1] if len(node.args) > 1 else next(
                            (kw.value for kw in node.keywords if kw.arg == 'package'), None,
                        )
                        package_name = literal_string(package)
                        if package_name is None and dotted(package) == '__package__':
                            package_name = path.rpartition('/')[0].replace('/', '.')
                        try:
                            module = resolve_name(module, package_name)
                        except ImportError:
                            self.reviews.add((path, node.lineno))
                            return AMBIGUOUS
                    if func == 'builtins.__import__':
                        level = node.args[4] if len(node.args) > 4 else next(
                            (kw.value for kw in node.keywords if kw.arg == 'level'), None,
                        )
                        if level is not None and not (isinstance(level, ast.Constant) and level.value == 0):
                            self.reviews.add((path, node.lineno))
                            return AMBIGUOUS
                    self.edges[node] = module
                    # __import__('a.b') returns a, unless its fromlist is nonempty.
                    if func == 'builtins.__import__' and '.' in module.strip('.'):
                        fromlist = node.args[3] if len(node.args) > 3 else next(
                            (kw.value for kw in node.keywords if kw.arg == 'fromlist'), None,
                        )
                        if fromlist is None or isinstance(fromlist, (ast.Tuple, ast.List)) and not fromlist.elts:
                            module = module.split('.')[0]
                        elif not isinstance(fromlist, (ast.Tuple, ast.List)):
                            self.reviews.add((path, node.lineno))
                            return AMBIGUOUS
                    return LOADED + module.lstrip('.')
            if func.startswith(LOADED) and func.endswith('.IndicatorSearch'):
                return func
            if (func in IMPORT_LOADERS or func == AMBIGUOUS
                    or (dotted(node.func) == 'getattr' and node.args
                        and loader_related(self.value(node.args[0], env, path)))):
                self.reviews.add((path, node.lineno))
                return AMBIGUOUS
        return ''

    def export(self, name):
        if name in self.modules:
            return '@' + name
        owner, _, attr = name.rpartition('.')
        if owner not in self.modules:
            return '@' + name if name in self.packages else ''
        path = self.modules[owner]
        if path in self.loading:
            return AMBIGUOUS
        return self.module(path).get(attr, '')

    def imports(self, node, path):
        for local, name in imported(node):
            if isinstance(node, ast.ImportFrom) and node.level:
                package = path.rsplit('/', 1)[0].replace('/', '.') if '/' in path else ''
                try:
                    name = resolve_name('.' * node.level + name, package)
                except ImportError:
                    continue
            yield local, name if name in IMPORT_LOADERS | {'importlib', 'builtins'} else self.export(name)

    @staticmethod
    def join(left, right):
        joined = {}
        for key in sorted(left.keys() | right.keys()):
            a, b = loader_lookup(left, key), loader_lookup(right, key)
            joined[key] = (a if a == b else AMBIGUOUS if any(
                loader_related(value) or value.startswith('@') for value in (a, b)) else '')
        return joined

    @staticmethod
    def may_supply_loader(value):
        if isinstance(value, tuple):
            return any(LoaderBindings.may_supply_loader(item) for item in value)
        return loader_related(value) or value.startswith('@')

    def unpack(self, target, value, env):
        if not isinstance(target, (ast.Tuple, ast.List)):
            yield target, '' if isinstance(value, tuple) else value
        elif (isinstance(value, tuple) and len(target.elts) == len(value)
              and not any(isinstance(item, ast.Starred) for item in target.elts)):
            for left, right in zip(target.elts, value):
                yield from self.unpack(left, right, env)
        else:
            possible = self.may_supply_loader(value) or not isinstance(value, tuple) and any(
                self.may_supply_loader(loader_lookup(env, name)) for name in bind_targets(target))
            yield target, AMBIGUOUS if possible else ''

    def block(self, statements, env, path, deferred, unstable, *, local=False, class_outer=None,
              continues=None, globals_=frozenset(), class_effects=None, module_view=None):
        def block(body, bindings):
            return self.block(body, bindings, path, deferred, unstable, local=local,
                              class_outer=class_outer, continues=continues, globals_=globals_,
                              class_effects=class_effects, module_view=module_view)

        def evaluate(node, bindings):
            self.expression(node, bindings, path, class_outer=class_outer, unstable=unstable)

        def forget(bindings, key):
            if key in globals_:
                # Direct calls see builtin fallback. Deferred calls may run
                # before or after the module binding is removed.
                if key in bindings and (self.may_supply_loader(bindings[key]) or key == '__import__'):
                    unstable.add(key)
                bindings.pop(key, None)
            elif local:
                # A deleted fast local is unbound; it does not fall through to builtins.
                bindings[key] = ''
            elif class_outer is not None and key in class_outer:
                bindings[key] = class_outer[key]
            else:
                if key != '__import__' and loader_related(bindings.get(key, '')):
                    unstable.add(key)
                bindings.pop(key, None)

        def replace_env(bindings):
            env.clear()
            env.update(bindings)

        def put(key, value):
            if not local and key in self.global_writes[path] and loader_related(value):
                value = AMBIGUOUS
            previous = loader_lookup(env, key)
            if previous != value and (key in env or key == '__import__' and deferred) and any(
                    loader_related(binding) or binding.startswith('@') for binding in (previous, value)):
                unstable.add(key)
            env[key] = value

        for stmt in statements:
            if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                for key, value in self.imports(stmt, path):
                    put(key, value)
            elif isinstance(stmt, FUNCTIONS):
                for expr in stmt.decorator_list:
                    evaluate(expr, env)
                defaults = set()
                for _, arg, expr in parameter_bindings(stmt.args):
                    if expr is not None:
                        evaluate(expr, env)
                        if loader_related(self.value(expr, env, path)):
                            defaults.add(arg.arg)
                self.defaults[stmt] = defaults
                if path not in self.postponed:
                    for arg in ast.iter_child_nodes(stmt.args):
                        if isinstance(arg, ast.arg) and arg.annotation is not None:
                            evaluate(arg.annotation, env)
                    if stmt.returns is not None:
                        evaluate(stmt.returns, env)
                body = list(scope_statements(stmt.body))
                global_targets = {name for item in body if isinstance(item, ast.Global) for name in item.names}
                if global_targets:
                    possible = env.copy()
                    for item in body:
                        if isinstance(item, (ast.Import, ast.ImportFrom)):
                            possible.update(self.imports(item, path))
                    for item in body:
                        if isinstance(item, (ast.Assign, ast.AnnAssign)) and not isinstance(item.value, ast.Call):
                            targets = item.targets if isinstance(item, ast.Assign) else [item.target]
                            for key in {key for target in targets for key in bind_targets(target)} & global_targets:
                                if loader_related(self.value(item.value, possible, path)):
                                    put(key, AMBIGUOUS)
                        if isinstance(item, (ast.Import, ast.ImportFrom)):
                            for key, value in self.imports(item, path):
                                if key in global_targets and loader_related(value):
                                    put(key, AMBIGUOUS)
                deferred.append(stmt)
                put(stmt.name, '')
            elif isinstance(stmt, ast.ClassDef):
                for expr in (*stmt.decorator_list, *stmt.bases, *(kw.value for kw in stmt.keywords)):
                    evaluate(expr, env)
                # Class bodies execute in place; methods do not close over class locals.
                lexical = env if class_outer is None else class_outer
                suite = list(scope_statements(stmt.body))
                declared = {name for item in suite if isinstance(item, ast.Global) for name in item.names}
                at_module = not local and class_outer is None
                module = env if at_module else (module_view or {}) | {
                    name: loader_lookup(env, name) for name in globals_
                }
                namespace = lexical.copy()
                for name in declared:
                    if name in module:
                        namespace[name] = module[name]
                    else:
                        namespace.pop(name, None)
                class_changes, nested_effects = set(), set()
                self.block(stmt.body, namespace, path, deferred, class_changes,
                           class_outer=lexical, globals_=declared, class_effects=nested_effects,
                           module_view=module)
                for name in sorted(declared):
                    before, after = loader_lookup(module, name), loader_lookup(namespace, name)
                    if at_module:
                        if name in class_changes:
                            unstable.add(name)
                        if name in namespace:
                            if before != after or name not in env:
                                put(name, after)
                        elif name in env:
                            forget(env, name)
                            if name in self.global_writes[path] and self.may_supply_loader(after):
                                put(name, AMBIGUOUS)
                            elif deferred and before != after and self.may_supply_loader(after):
                                unstable.add(name)
                    elif (before != after or name in class_changes) and any(
                            self.may_supply_loader(value) for value in (before, after)):
                        # A nested class or a deferred function may have a
                        # different module view. Do not guess when it executes.
                        self.reviews.add((path, stmt.lineno))
                        nested_effects.add(name)
                        if name in globals_:
                            put(name, AMBIGUOUS)
                if at_module:
                    for name in sorted(nested_effects):
                        put(name, AMBIGUOUS)
                elif class_effects is not None:
                    class_effects.update(nested_effects)
                put(stmt.name, '')
            elif isinstance(stmt, ast.If):
                evaluate(stmt.test, env)
                if isinstance(stmt.test, ast.Constant) and type(stmt.test.value) is bool:
                    block(stmt.body if stmt.test.value else stmt.orelse, env)
                else:
                    left = block(stmt.body, env.copy())
                    right = block(stmt.orelse, env.copy())
                    replace_env(self.join(left, right))
            elif isinstance(stmt, ast.Continue) and continues is not None:
                continues.append(env.copy())
            elif isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
                evaluate(stmt.test if isinstance(stmt, ast.While) else stmt.iter, env)
                loop = env.copy()
                writes = self.writes(list(scope_statements(stmt.body)))
                target_names = set()
                if not isinstance(stmt, ast.While):
                    evaluate(stmt.target, loop)
                    target_names.update(bind_targets(stmt.target))
                    loop.update(dict.fromkeys(target_names, ''))
                    writes.update(target_names)
                loop_changes, continuations = set(), []
                iteration = self.block(stmt.body, loop, path, deferred, loop_changes, local=local,
                                       class_outer=class_outer, continues=continuations, globals_=globals_,
                                       class_effects=class_effects, module_view=module_view)
                unstable.update(loop_changes)
                # A continue can carry a binding erased on normal completion.
                # Use these extra bindings for advisory reentry review only:
                # we do not model all exit paths or cleanup and must not let
                # the additional uncertainty weaken existing hard findings.
                possible = {key for bindings in continuations for key in writes - target_names
                            if (loader_related(value := loader_lookup(bindings, key)) or value.startswith('@'))
                            and value != loader_lookup(iteration, key)}
                # One conservative revisit covers loop-carried loader identities
                # without trying to infer iteration counts or running a fixed point.
                carried = {key for key in writes | iteration.keys() if loader_related(loader_lookup(iteration, key))
                           and loader_lookup(iteration, key) != loader_lookup(env, key)}
                if carried:
                    reentry = iteration | dict.fromkeys(carried, AMBIGUOUS)
                    if isinstance(stmt, ast.While):
                        evaluate(stmt.test, reentry)
                    else:
                        evaluate(stmt.target, reentry)
                        reentry.update(dict.fromkeys(target_names, ''))
                    self.block(stmt.body, reentry, path, deferred, unstable, local=local,
                               class_outer=class_outer, globals_=globals_, class_effects=class_effects,
                               module_view=module_view)
                    iteration = self.join(iteration, reentry)
                if possible:
                    sites = [stmt.test, *stmt.body] if isinstance(stmt, ast.While) else stmt.body
                    for call in scope_statements(sites):
                        if (isinstance(call, ast.Call) and call not in self.edges
                                and dotted(call.func).partition('.')[0] in possible):
                            self.reviews.add((path, call.lineno))
                merged = self.join(env, iteration)
                outgoing = self.join(merged, block(stmt.orelse, merged.copy()))
                if loop_changes and any(isinstance(item, ast.Break) for item in scope_statements(stmt.body)):
                    # A break may observe a loader bound before a later overwrite.
                    outgoing.update(dict.fromkeys(loop_changes, AMBIGUOUS))
                replace_env(outgoing)
            elif isinstance(stmt, ast.Match):
                evaluate(stmt.subject, env)
                combined = env.copy()
                for case in stmt.cases:
                    branch = env.copy()
                    evaluate(case.pattern, branch)
                    for key in self.writes(list(scope_statements([case.pattern]))):
                        branch[key] = ''
                    if case.guard is not None:
                        evaluate(case.guard, branch)
                    combined = self.join(combined, block(case.body, branch))
                replace_env(combined)
            elif isinstance(stmt, (ast.With, ast.AsyncWith)):
                for item in stmt.items:
                    evaluate(item.context_expr, env)
                    if item.optional_vars is not None:
                        evaluate(item.optional_vars, env)
                    for key in bind_targets(item.optional_vars):
                        put(key, '')
                block(stmt.body, env)
            elif isinstance(stmt, (ast.Try, ast.TryStar)):
                try_changes = set()
                normal = self.block(stmt.body, env.copy(), path, deferred, try_changes, local=local,
                                    class_outer=class_outer, continues=continues, globals_=globals_,
                                    class_effects=class_effects, module_view=module_view)
                unstable.update(try_changes)
                exceptional = self.join(env, normal)
                # A handler can run between a temporary loader binding and an
                # overwrite, even if neither endpoint retains that loader.
                exceptional.update(dict.fromkeys(try_changes, AMBIGUOUS))
                for key in self.writes(list(scope_statements(stmt.body))):
                    if loader_related(exceptional.get(key, '')):
                        exceptional[key] = AMBIGUOUS
                normal = block(stmt.orelse, normal)
                merged = normal
                for handler in stmt.handlers:
                    handler_env = exceptional.copy()
                    if handler.type is not None:
                        evaluate(handler.type, handler_env)
                    if handler.name:
                        handler_env[handler.name] = ''
                    handler_env = block(handler.body, handler_env)
                    if handler.name:
                        forget(handler_env, handler.name)
                    merged = self.join(merged, handler_env)
                replace_env(block(stmt.finalbody, self.join(merged, exceptional)) if stmt.finalbody else merged)
            elif isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.Delete)):
                targets = stmt.targets if isinstance(stmt, (ast.Assign, ast.Delete)) else [stmt.target]
                value = getattr(stmt, 'value', None)
                def evaluate_value(expr, unpacking):
                    if unpacking and isinstance(expr, (ast.Tuple, ast.List)):
                        values = tuple(evaluate_value(item.value if isinstance(item, ast.Starred) else item, True)
                                       for item in expr.elts)
                        if any(isinstance(item, ast.Starred) for item in expr.elts):
                            return AMBIGUOUS if self.may_supply_loader(values) else ''
                        return values
                    evaluate(expr, env)
                    return self.value(expr, env, path)

                if isinstance(stmt, ast.AugAssign):
                    evaluate(stmt.target, env)
                # Snapshot each RHS element in evaluation order, then do all stores.
                assigned = ('' if value is None else
                            evaluate_value(value, any(isinstance(target, (ast.Tuple, ast.List)) for target in targets)))
                stores = [store for target in targets for store in self.unpack(target, assigned, env)]
                for target, assigned in stores:
                    if not isinstance(stmt, ast.AugAssign):
                        evaluate(target, env)
                    if isinstance(stmt, ast.AnnAssign) and value is None:
                        continue  # An annotation is not a runtime binding.
                    for key in bind_targets(target):
                        if isinstance(stmt, ast.Delete):
                            forget(env, key)
                        elif isinstance(stmt, ast.AugAssign):
                            put(key, AMBIGUOUS if loader_related(env.get(key, '')) or loader_related(assigned) else '')
                        else:
                            put(key, assigned if isinstance(target, ast.Name) else
                                AMBIGUOUS if loader_related(assigned) else '')
                    if not isinstance(target, ast.Name):
                        root = dotted(target).partition('.')[0]
                        if root and loader_related(env.get(root, '')):
                            put(root, AMBIGUOUS)
                            self.reviews.add((path, stmt.lineno))
                        elif loader_related(assigned):
                            self.reviews.add((path, stmt.lineno))
                if isinstance(stmt, ast.AnnAssign) and not local and path not in self.postponed:
                    evaluate(stmt.annotation, env)
            elif isinstance(stmt, ast.Assert):
                evaluate(stmt.test, env)
                if stmt.msg is not None and not (isinstance(stmt.test, ast.Constant) and stmt.test.value):
                    # The message runs only on the raising path, not on fallthrough.
                    self.expression(stmt.msg, env.copy(), path, class_outer=class_outer)
            elif isinstance(stmt, (ast.Expr, ast.Return, ast.Raise)):
                evaluate(stmt, env)
            else:
                # Unmodelled writes/control flow: don't infer an executed edge.
                for node in scope_statements([stmt]):
                    if isinstance(node, (ast.Import, ast.ImportFrom)):
                        for key, value in self.imports(node, path):
                            if loader_related(value) or value.startswith('@'):
                                put(key, AMBIGUOUS)
                                self.reviews.add((path, node.lineno))
                    if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
                        value = env.get(node.id, '')
                        put(node.id, AMBIGUOUS if loader_related(value) or value.startswith('@') else '')
                    if isinstance(node, ast.Call) and self.possible(node.func, env, path):
                        self.reviews.add((path, node.lineno))
        return env

    def possible(self, node, env, path):
        # Resolve a simple callable, not a call used to compute it.
        return (dotted(node) and self.value(node, env, path) in IMPORT_LOADERS | {AMBIGUOUS}
                or isinstance(node, ast.Call))

    def remember_lazy(self, nodes, lexical, shadowed, path):
        # Do not model consumers or call timing. A later lexical binding which
        # can change a lazy call's target is enough to require human review.
        for node in scope_statements(nodes):
            if isinstance(node, ast.Call):
                root = dotted(node.func).partition('.')[0]
                if root and root not in shadowed:
                    self.lazy.setdefault(path, []).append((node.lineno, root, loader_lookup(lexical, root), lexical))

    def expression(self, node, env, path, *, class_outer=None, walrus=None, unstable=None):
        def evaluate(expr, bindings):
            self.expression(expr, bindings, path, class_outer=class_outer, walrus=walrus, unstable=unstable)

        def bind(name, value):
            previous = loader_lookup(env, name)
            if unstable is not None and previous != value and any(
                    self.may_supply_loader(binding) for binding in (previous, value)):
                unstable.add(name)
            env[name] = value

        if isinstance(node, ast.BoolOp):
            evaluate(node.values[0], env)
            # Keep exits from earlier operands even if a later literal can
            # unconditionally advance the path that is still running.
            branch, exits = env.copy(), None
            result = None
            current = self.value(node.values[0], env, path)
            for previous, operand in zip(node.values, node.values[1:]):
                if isinstance(previous, ast.Constant):
                    if bool(previous.value) != isinstance(node.op, ast.And):
                        break
                else:
                    exits = branch.copy() if exits is None else self.join(exits, branch)
                    result = current if result is None else self.join({'value': result}, {'value': current})['value']
                evaluate(operand, branch)
                current = self.value(operand, branch, path)
            env.update(branch if exits is None else self.join(exits, branch))
            self.expression_values[node] = (current if result is None else
                                            self.join({'value': result}, {'value': current})['value'])
            return
        if isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                if key is not None:
                    evaluate(key, env)
                evaluate(value, env)
            return
        if isinstance(node, ast.Compare):
            evaluate(node.left, env)
            evaluate(node.comparators[0], env)
            # Later operands only run if every preceding comparison succeeds.
            # Keep a separate continuing path; any earlier prefix can exit.
            branch = env.copy()
            for operand in node.comparators[1:]:
                evaluate(operand, branch)
                env.update(self.join(env, branch))
            return
        if isinstance(node, ast.IfExp):
            evaluate(node.test, env)
            if isinstance(node.test, ast.Constant):
                branch = node.body if node.test.value else node.orelse
                evaluate(branch, env)
                result = self.value(branch, env, path)
            else:
                left, right = env.copy(), env.copy()
                evaluate(node.body, left)
                evaluate(node.orelse, right)
                result = self.join({'value': self.value(node.body, left, path)},
                                   {'value': self.value(node.orelse, right, path)})['value']
                env.update(self.join(left, right))
            self.expression_values[node] = result
            return
        if isinstance(node, ast.NamedExpr):
            evaluate(node.value, env)
            assigned = self.value(node.value, env, path)
            prior = loader_lookup(env, node.target.id)
            if not assigned and self.may_supply_loader(prior) and isinstance(node.value, ast.Call):
                assigned = AMBIGUOUS
            bind(node.target.id, assigned)
            if walrus is not None:
                walrus.add(node.target.id)
            return
        if isinstance(node, COMPREHENSIONS):
            evaluate(node.generators[0].iter, env)
            lexical = env if class_outer is None else class_outer
            inner = lexical.copy()
            if isinstance(node, ast.GeneratorExp):
                delayed = [node.elt, *(gen.iter for gen in node.generators[1:]),
                           *(condition for gen in node.generators for condition in gen.ifs)]
                self.remember_lazy(delayed, lexical,
                                   {name for gen in node.generators for name in bind_targets(gen.target)}, path)
            possible, writes, scratch = True, set(), None

            def evaluate_inner(expr):
                # Still scan AST edges in an empty comprehension, but do not
                # let unreachable walruses affect enclosing lookup.
                nonlocal scratch
                if not possible and scratch is None:
                    scratch = inner.copy()
                self.expression(expr, inner if possible else scratch, path, walrus=writes if possible else None)

            for index, generator in enumerate(node.generators):
                if index:
                    evaluate_inner(generator.iter)
                possible &= not empty_literal(generator.iter)
                evaluate_inner(generator.target)
                (inner if possible else scratch).update(dict.fromkeys(bind_targets(generator.target), ''))
                for condition in generator.ifs:
                    evaluate_inner(condition)
                    possible &= not false_literal(condition)
            for item in (node.key, node.value) if isinstance(node, ast.DictComp) else (node.elt,):
                evaluate_inner(item)
            if isinstance(node, ast.GeneratorExp):
                # Construction is not consumption. Do not change the current
                # binding for a lazy body whose execution we cannot establish.
                if any(loader_lookup(env, name) != loader_lookup(inner, name) and any(
                        self.may_supply_loader(loader_lookup(bindings, name)) for bindings in (env, inner))
                        for name in writes):
                    self.reviews.add((path, node.lineno))
                return
            # Even a potential eager iteration may execute zero times.
            for name in writes:
                bind(name, self.join({name: loader_lookup(env, name)}, {name: loader_lookup(inner, name)})[name])
            if walrus is not None:
                walrus.update(writes)
            return
        if isinstance(node, ast.Lambda):
            lexical = env if class_outer is None else class_outer
            parameters = {}
            for _, arg, default in parameter_bindings(node.args):
                if default is not None:
                    evaluate(default, env)
                parameters[arg.arg] = AMBIGUOUS if loader_related(self.value(default, env, path)) else ''
            inner = lexical | parameters
            shadowed = set(parameters)
            for part in scope_statements([node.body]):
                if isinstance(part, ast.NamedExpr):
                    inner[part.target.id] = ''
                    shadowed.add(part.target.id)
            self.remember_lazy([node.body], lexical, shadowed, path)
            self.expression(node.body, inner, path)
            return
        if isinstance(node, ast.Call):
            evaluate(node.func, env)
            callable_before = self.value(node.func, env, path)
            for arg in (*node.args, *(kw.value for kw in node.keywords)):
                evaluate(arg, env)
            self.expression_values[node] = self.value(node, env, path, callable_before=callable_before)
        else:
            for child in ast.iter_child_nodes(node):
                evaluate(child, env)
            if isinstance(node, (ast.Attribute, ast.Name)):
                self.value(node, env, path)
        if isinstance(node, ast.Call) and any(
            dotted(arg) and loader_related(self.value(arg, env, path))
            for arg in (*node.args, *(kw.value for kw in node.keywords))
        ):
            self.reviews.add((path, node.lineno))

    def module(self, path):
        if path in self.exports:
            return self.exports[path]
        self.loading.add(path)
        deferred, unstable = [], set()
        env = self.block(self.trees[path].body, {}, path, deferred, unstable)
        self.exports[path] = env
        self.loading.remove(path)
        module_env = env | dict.fromkeys(unstable, AMBIGUOUS)
        self.children(deferred, module_env, set(), path, module_env)
        for line, root, previous, lexical in self.lazy.pop(path, ()):
            current = loader_lookup(lexical, root)
            if current != previous and (loader_related(current) or current.startswith('@')):
                self.reviews.add((path, line))
        return env

    def children(self, deferred, env, unstable, path, module_env):
        for node in deferred:
            outer = env | dict.fromkeys(unstable, AMBIGUOUS)
            body = list(scope_statements(node.body))
            args = node.args
            locals_ = {arg.arg for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs,
                                         *filter(None, (args.vararg, args.kwarg)))}
            globals_ = {name for item in body if isinstance(item, ast.Global) for name in item.names}
            nonlocals = {name for item in body if isinstance(item, ast.Nonlocal) for name in item.names}
            external = globals_ | nonlocals
            outer.update({name: loader_lookup(module_env, name) for name in globals_})
            locals_.update(self.writes(body))
            outer.update(dict.fromkeys(locals_ - external, ''))
            outer.update(dict.fromkeys(self.defaults.get(node, ()), AMBIGUOUS))
            for name in external:
                if name in locals_ and loader_related(outer.get(name, '')):
                    outer[name] = AMBIGUOUS
                    self.reviews.add((path, node.lineno))
            nested, changes = [], set()
            self.block(node.body, outer, path, nested, changes, local=True, globals_=globals_, module_view=module_env)
            nested_module = module_env | dict.fromkeys(changes & globals_, AMBIGUOUS)
            self.children(nested, outer, changes, path, nested_module)


def scan(files, clone_rules, *, loader_reviews=None):
    """Return hard dependency violations and count each located AST observation."""
    violations = set()
    observed = Counter()

    trees = {path: ast.parse(files[path], filename=path) for path in sorted(files) if runtime_source(path)}
    loaders = LoaderBindings(trees)
    for path in trees:
        loaders.module(path)
    if loader_reviews is not None:
        loader_reviews.update(loaders.reviews)

    for path in sorted(files):
        if manifest(path):
            for spec in dependencies(path, files, set()):
                if package_name(spec) in BANNED_PACKAGES:
                    violations.add(f"DAP-DEP-01 {path}: {package_name(spec)}")
        if not runtime_source(path):
            continue
        nodes = list(scopes(trees[path]))
        parents = {child: node for node, _ in nodes for child in ast.iter_child_nodes(node)}
        scope_bindings = {}
        for node, symbol in nodes:
            scope_bindings.setdefault(symbol, {}).update(imported(node))
        module = PurePosixPath(path).stem
        scope_bindings["<module>"].update({
            target.split(".")[-1]: target for target in DEBT_REFERENCES
            if target.startswith(module + ".") and target.count(".") == 1
        })

        def resolve(node, symbol):
            name = dotted(node)
            scope = symbol
            while scope and scope != "<module>":
                resolved = binding_name(name, scope_bindings[scope])
                if resolved != name:
                    return resolved
                scope = scope.rpartition(".")[0]
            return binding_name(name, scope_bindings["<module>"])

        for node, symbol in nodes:
            if isinstance(node, ast.Assign):
                # Follow aliases to audited helpers and the known IndicatorSearch
                # instance. A newly introduced reference is itself an edge.
                value = node.value.func if isinstance(node.value, ast.Call) else node.value
                name = resolve(value, symbol)
                if isinstance(node.value, ast.Call) and not name.endswith(".IndicatorSearch"):
                    continue
                if (edge_name(name) or name in {"difflib.SequenceMatcher", "re.findall"}
                        or name.lstrip(".").split(".")[-1] in {
                            "local_query_plan", "indicator_development_search",
                        }):
                    scope_bindings[symbol].update((target.id, name.lstrip(".")) for target in node.targets
                                                  if isinstance(target, ast.Name))

        for node, symbol in nodes:
            imported_names = [name for _, name in imported(node)]
            if isinstance(node, ast.Import):
                imported_names.extend(item.name for item in node.names)
            module = loaders.edges.get(node)
            if module:
                imported_names.append(module)
            for name in imported_names:
                name = name.lstrip(".")
                edge = import_edge(name)
                if edge and not verification_reference(path, symbol, edge[1]):
                    observed[edge[0], path, symbol, "edge", edge[1], fingerprint(node), ""] += 1
                if name.split(".")[0] in BANNED_IMPORTS:
                    violations.add(f"DAP-DEP-01 {path}:{node.lineno}: {name}")
                if not path.startswith(("demo/", "examples/")) and (
                    name.startswith(("backend.tests.", "tests.", "scripts."))
                    or name in {"backend.tests", "tests", "scripts"}
                ):
                    violations.add(f"DAP-EDGE-01 {path}:{node.lineno}: runtime imports a non-runtime module {name}")

            detected = algorithm_fragment(node, symbol, PurePosixPath(path).name,
                                          lambda item: resolve(item, symbol))
            if isinstance(node, (*FUNCTIONS, ast.For, ast.Assign, ast.If)):
                if detected and detected[1].startswith("legacy budget "):
                    portable = ""
                else:
                    portable = fingerprint(node, portable=True) if detected or clone_rules else ""
                    detected = detected or clone_rules.get(portable)
            else:
                portable = ""
            if detected:
                rule, target = detected
                observed[rule, path, symbol, "subtree", target, fingerprint(node), portable] += 1

            if (isinstance(node, ast.Attribute) and node.attr == "get_indicator_page"
                    and isinstance(node.ctx, ast.Load) and path.startswith("backend/app/")
                    and (path, symbol) not in DIRECT_DIRECTORY_READERS):
                violations.add(f"{DISCOVERY} {path}:{node.lineno}: new direct indicator page reader")
            if isinstance(node, (ast.Attribute, ast.Name)) and isinstance(node.ctx, ast.Load):
                name = loaders.references.get(node) or resolve(node, symbol)
                target = edge_name(name)
                if name in {"self._merge_results", "AIAskExecutionService._merge_results"}:
                    target = "ai_ask_execution_service.AIAskExecutionService._merge_results"
                parent = parents.get(node)
                # The field locator uses token overlap within an already
                # authorized parent to reject contradictory evidence (#784/#793).
                if verification_reference(path, symbol, target):
                    continue
                if target and not (isinstance(parent, ast.Attribute) and parent.value is node):
                    # Include arguments to catch expansion at an existing call site.
                    use = parent if isinstance(parent, ast.Call) and parent.func is node else node
                    observed[DEBT_REFERENCES[target], path, symbol, "edge", target,
                             fingerprint(use), ""] += 1
    return violations, observed


def load_baseline(files):
    baseline = json.loads(files[BASELINE])
    if (set(baseline) != {"version", "audited_base", "entries"} or baseline["version"] != 1
            or not re.fullmatch(r"[a-f0-9]{40}", baseline["audited_base"])):
        raise ValueError("CTRL-01 invalid architecture baseline header")
    counts = Counter()
    for entry in baseline["entries"]:
        if (not isinstance(entry, list) or len(entry) != 7
                or any(not isinstance(field, str) for field in entry)
                or entry[0] not in {REWRITE, MATCHING, FUSION, DISCOVERY}
                or entry[3] not in {"subtree", "edge"}
                or not re.fullmatch(r"[a-f0-9]{64}", entry[5])
                or (entry[6] and not re.fullmatch(r"[a-f0-9]{64}", entry[6]))):
            raise ValueError("CTRL-01 invalid architecture baseline entry")
        counts[tuple(entry)] += 1
    return baseline["audited_base"], counts


FUSION_EXECUTION_PATH = "backend/app/services/ai_ask_execution_service.py"
FUSION_SYMBOL = "AIAskExecutionService._merge_results"


def parameter_bindings(args):
    """Yield parameter kind, declaration and default without hashing unrelated arguments."""
    positional = [("positional-only", arg) for arg in args.posonlyargs]
    positional.extend(("positional", arg) for arg in args.args)
    defaults = [None] * (len(positional) - len(args.defaults)) + args.defaults
    for (kind, arg), default in zip(positional, defaults):
        yield kind, arg, default
    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        yield "keyword-only", arg, default
    if args.vararg:
        yield "rest-positional", args.vararg, None
    if args.kwarg:
        yield "rest-keyword", args.kwarg, None


def fusion_cutoff(files):
    """Inventory bindings without making the remaining cutoff an extra debt row."""
    bindings = Counter()
    uses = Counter()
    still_fusing = False
    owners = {FUSION_CUTOFF_PATH, FUSION_EXECUTION_PATH}
    source_paths = owners | {path for path, data in files.items()
                             if runtime_source(path) and FUSION_CUTOFF.encode() in data}
    for path in sorted(source_paths):
        tree = ast.parse(files.get(path, b""), filename=path)
        names = {FUSION_CUTOFF} if path in owners else set()
        consumer = None
        modules = set()
        nodes = list(scopes(tree))
        service_modules = {"ai_ask_service", "ai_ask_execution_service"}
        for node, _ in nodes:
            if isinstance(node, ast.Import):
                modules.update(item.asname or item.name for item in node.names
                               if item.name.rsplit('.', 1)[-1] in service_modules)
            for local, name in imported(node):
                if isinstance(node, ast.ImportFrom) and name.rsplit('.', 1)[-1] in service_modules:
                    modules.add(local)
                if path in owners and name.rsplit('.', 2)[-2:] in [
                    ["ai_ask_service", FUSION_CUTOFF], ["ai_ask_execution_service", FUSION_CUTOFF],
                ]:
                    names.add(local)
        tracked = {('<module>', name) for name in names | {f"{module}.{FUSION_CUTOFF}" for module in modules}}
        assignments = []

        def tracked_in(symbol, name):
            while symbol and symbol != '<module>':
                if (symbol, name) in tracked:
                    return True
                symbol = symbol.rpartition('.')[0]
            return ('<module>', name) in tracked
        for node, symbol in nodes:
            if isinstance(node, ast.Assign):
                targets = node.targets
            elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)):
                targets = [node.target]
            elif isinstance(node, ast.Delete):
                targets = node.targets
            else:
                targets = []
            writes = {name for target in targets for name in (*bind_targets(target), dotted(target)) if name}
            value = getattr(node, "value", None)
            if writes and (not isinstance(node, ast.AnnAssign) or value is not None):
                assignments.append((node, symbol, writes, dotted(value)))
            if path == FUSION_EXECUTION_PATH and symbol == FUSION_SYMBOL and isinstance(node, FUNCTIONS):
                consumer = node
        # Simple aliases of the constant are tracked even if later rebound.
        while True:
            aliases = {(symbol, name) for _, symbol, writes, read in assignments
                       if tracked_in(symbol, read) for name in writes}
            module_aliases = {name for _, _, writes, read in assignments if read in modules for name in writes}
            aliases |= {('<module>', f"{name}.{FUSION_CUTOFF}") for name in module_aliases}
            if aliases <= tracked and module_aliases <= modules:
                break
            tracked.update(aliases)
            modules.update(module_aliases)
        parents = {child: node for node, _ in nodes for child in ast.iter_child_nodes(node)}

        def binding_digest(node, binding=None):
            context = []
            item = node
            while item in parents:
                parent = parents[item]
                if isinstance(parent, ast.If):
                    context.append((fingerprint(parent.test), item in parent.body))
                elif isinstance(parent, (ast.For, ast.AsyncFor)):
                    context.append(fingerprint([type(parent).__name__, parent.target, parent.iter, item in parent.orelse]))
                elif isinstance(parent, (ast.With, ast.AsyncWith)):
                    context.append(fingerprint([type(parent).__name__, parent.items]))
                elif isinstance(parent, ast.While):
                    context.append(fingerprint([parent.test, item in parent.orelse]))
                elif isinstance(parent, (ast.Try, ast.TryStar, ast.Match)):
                    context.append(fingerprint(parent))
                item = parent
            return fingerprint([binding if binding is not None else node, context])

        for node, symbol, writes, read in assignments:
            if any(tracked_in(symbol, name) for name in writes) or path in owners and read in modules and writes & modules:
                bindings[path, symbol, binding_digest(node)] += 1
        for node, symbol in nodes:
            # The syntax that introduces a name matters even when it is not an assignment.
            other_bindings = []
            if isinstance(node, (ast.For, ast.AsyncFor)):
                other_bindings.append((set(bind_targets(node.target)) | {dotted(node.target)},
                                       [type(node).__name__, node.target, node.iter]))
            elif isinstance(node, (ast.With, ast.AsyncWith)):
                for item in node.items:
                    other_bindings.append((set(bind_targets(item.optional_vars)) | {dotted(item.optional_vars)},
                                           [type(node).__name__, item.optional_vars, item.context_expr]))
            elif isinstance(node, ast.ExceptHandler) and node.name:
                other_bindings.append(({node.name}, ['except', node.name, node.type]))
            elif isinstance(node, ast.Match):
                for case in node.cases:
                    names_ = LoaderBindings.writes(list(scope_statements([case.pattern])))
                    other_bindings.append((names_, ['match', node.subject, case.pattern, case.guard]))
            for names_, binding in other_bindings:
                if any(tracked_in(symbol, name) for name in names_):
                    bindings[path, symbol, binding_digest(node, binding)] += 1
            if isinstance(node, FUNCTIONS):
                for kind, arg, default in parameter_bindings(node.args):
                    if tracked_in(symbol, arg.arg):
                        binding = ["parameter", kind, arg, default]
                        bindings[path, symbol, binding_digest(node, binding)] += 1
            for local, name in imported(node):
                if tracked_in(symbol, local):
                    # Other imports in the same statement are not part of the cutoff.
                    binding = (type(node).__name__, getattr(node, 'level', 0), local, name)
                    bindings[path, symbol, binding_digest(node, binding)] += 1
        if consumer is not None:
            still_fusing = True
            def is_read(node):
                return (isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load)
                        and tracked_in(FUSION_SYMBOL, dotted(node)))

            # This is the audited type-preserving shortlist, not a generic
            # interprocedural data-flow analysis. The remaining fusion semantics
            # (including arbitrary helper mutations) still need architecture review.
            selection = {'first_by_type', 'selected'}
            for node in scope_statements(consumer.body):
                if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.Delete, ast.Expr)):
                    if isinstance(node, (ast.Assign, ast.Delete)):
                        targets = node.targets
                    else:
                        targets = [node.target] if hasattr(node, 'target') else []
                    if (any(dotted(part).split('.')[0] in selection for target in targets for part in ast.walk(target))
                            or isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)
                            and dotted(node.value.func).split('.')[0] in selection):
                        uses[binding_digest(node)] += 1
                if isinstance(node, ast.Return) and not any(is_read(part) for part in ast.walk(node)):
                    # A new early exit, or changing what the selected branch
                    # returns, can bypass the limit without touching the constant.
                    uses[binding_digest(node)] += 1
                if not is_read(node):
                    continue
                # Fingerprint the actual decision/return, not only the name or
                # slice: a guard or conditional expression can remove the cap.
                stmt = node
                while not isinstance(stmt, ast.stmt):
                    stmt = parents[stmt]
                subject = stmt.test if isinstance(stmt, (ast.If, ast.While)) else stmt
                if isinstance(subject, ast.Return) and isinstance(subject.value, ast.Subscript):
                    # Changes to candidate identity/order upstream of an unconditional
                    # final slice do not change its cap (e.g. adding asset types).
                    slice_ = subject.value.slice
                    if isinstance(slice_, ast.Slice) and node in ast.walk(slice_):
                        subject = copy.deepcopy(subject)
                        subject.value.value = ast.Name(id='_bounded_candidates', ctx=ast.Load())
                uses[binding_digest(stmt, subject)] += 1
    return bindings, uses, still_fusing


def cutoff_changes(base_files, candidate_files):
    before, old_uses, _ = fusion_cutoff(base_files)
    after, new_uses, still_fusing = fusion_cutoff(candidate_files)
    changes = set()
    for path, symbol, digest in after - before:
        changes.add(f"{FUSION} {path}:{symbol}: new or changed shared cutoff binding {FUSION_CUTOFF} ({digest[:12]})")
    if still_fusing and (before - after or old_uses != new_uses):
        changes.add(f"{FUSION} {FUSION_EXECUTION_PATH}:{FUSION_SYMBOL}: changed shared cutoff consumption")
    return changes


def compare(base_files, candidate_files, base, *, loader_reviews=None):
    origin, candidate = load_baseline(candidate_files)
    if BASELINE in base_files:
        reviewed_origin, allowed = load_baseline(base_files)
        if reviewed_origin != origin:
            return {"CTRL-01 baseline audited_base changed"}, []
    elif base == origin == BOOTSTRAP_BASE:
        allowed = candidate
    else:
        return {"CTRL-01 no reviewed baseline at the requested base"}, []

    clone_rules = KNOWN_CLONES | {
        entry[6]: (entry[0], entry[4]) for entry in sorted(allowed) if entry[6]
    }
    base_reviews = set() if loader_reviews is not None else None
    candidate_reviews = set() if loader_reviews is not None else None
    base_problems, base_observed = scan(base_files, clone_rules, loader_reviews=base_reviews)
    problems, observed = scan(candidate_files, clone_rules, loader_reviews=candidate_reviews)
    if loader_reviews is not None:
        loader_reviews.update((path, line) for path, line in candidate_reviews
                              if (path, line) not in base_reviews or base_files.get(path) != candidate_files.get(path))
    problems |= base_problems | cutoff_changes(base_files, candidate_files)
    for entry in (base_observed - allowed) + (allowed - base_observed):
        problems.add(describe("CTRL-01 audited base drift", entry))
    for entry in candidate - allowed:
        problems.add(describe("CTRL-01 expanded baseline", entry))
    for entry in allowed - candidate:
        if entry[6] and KNOWN_CLONES.get(entry[6]) != (entry[0], entry[4]):
            problems.add(describe("CTRL-01 archive the recognition signature before retirement", entry))
    for entry in observed - candidate:
        problems.add(describe("new or changed debt", entry))
    for entry in candidate - observed:
        problems.add(describe("stale baseline: remove this entry", entry))

    controls = sorted(path for path in base_files.keys() | candidate_files.keys()
                      if control_path(path) and base_files.get(path) != candidate_files.get(path))
    return problems, controls


def architecture_review_paths(base_files, candidate_files):
    return [path for path in sorted(base_files.keys() | candidate_files.keys())
            if PurePosixPath(path).name in REVIEW_MODULES and base_files.get(path) != candidate_files.get(path)]


def describe(message, entry):
    rule, path, symbol, kind, target, digest, _ = entry
    return f"{rule} {path}:{symbol}: {message} ({kind} {target}, {digest[:12]})"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="Reviewed base commit")
    parser.add_argument("--tree", default="HEAD", help="Candidate commit/tree, or --tree=index")
    args = parser.parse_args()
    try:
        base = git("rev-parse", "--verify", f"{args.base}^{{commit}}").decode().strip()
        revision = git("write-tree").decode().strip() if args.tree == "index" else args.tree
        tree = git("rev-parse", "--verify", f"{revision}^{{tree}}").decode().strip()
        base_files = read_tree(base)
        files = read_tree(tree)
        loader_reviews = set()
        problems, controls = compare(base_files, files, base, loader_reviews=loader_reviews)
        for path, line in sorted(loader_reviews):
            print(f"Architecture review required for unresolved loader: {path}:{line}")
        for path in controls:
            print(f"CTRL-01 maintenance review required for control change: {path}")
        for path in architecture_review_paths(base_files, files):
            print(f"Architecture review required for discovery or evidence semantics: {path}")
        for problem in sorted(problems):
            print(problem, file=sys.stderr)
        print(f"Architecture Guard: base={base} tree={tree} baseline={sum(load_baseline(files)[1].values())}"
              f" failures={len(problems)} control_changes={len(controls)}")
        return bool(problems)
    except (KeyError, ValueError, TypeError, SyntaxError, subprocess.CalledProcessError) as exc:
        print(f"CTRL-01 Architecture Guard could not verify the tree: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
