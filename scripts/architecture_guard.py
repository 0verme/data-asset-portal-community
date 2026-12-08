#!/usr/bin/env python3
"""Check DAP's AI boundary and compare Git trees with the reviewed debt baseline."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import shlex
import subprocess
import sys
import tomllib
from collections import Counter
from pathlib import PurePosixPath

BASELINE = "scripts/architecture_baseline.json"
GUARD = "scripts/architecture_guard.py"
BOOTSTRAP_BASE = "541134816219308fbe70901a443d97334e9b6d74"
NON_RUNTIME = ("backend/tests/", "scripts/", "docs/", "tests/")
CONTROL_PATHS = (
    GUARD, "backend/tests/test_architecture_guard.py",
    "scripts/replay_architecture_history.py", "backend/tests/fixtures/architecture_history.json",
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


def read_tree(revision):
    """Read blobs without loading Python modules or following checkout symlinks."""
    paths = {}
    for entry in git("ls-tree", "-rz", "--full-tree", revision).split(b"\0"):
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

    blobs = git("cat-file", "--batch", data=b"".join(oid + b"\n" for oid in selected.values()))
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


IMPORT_LOADERS = {"importlib.import_module", "__import__"}


def literal_string(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = literal_string(node.left), literal_string(node.right)
        if left is not None and right is not None:
            return left + right
    return None


def import_module(node, resolve):
    if isinstance(node, ast.Call) and resolve(node.func) in IMPORT_LOADERS:
        argument = node.args[0] if node.args else next(
            (kw.value for kw in node.keywords if kw.arg == "name"), None,
        )
        return literal_string(argument)
    return None


def scan(files, clone_rules):
    """Return hard dependency violations and count each located AST observation."""
    violations = set()
    observed = Counter()

    for path in sorted(files):
        if manifest(path):
            for spec in dependencies(path, files, set()):
                if package_name(spec) in BANNED_PACKAGES:
                    violations.add(f"DAP-DEP-01 {path}: {package_name(spec)}")
        if not runtime_source(path):
            continue
        tree = ast.parse(files[path], filename=path)
        nodes = list(scopes(tree))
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
                loaded = import_module(node.value, lambda item: resolve(item, symbol))
                name = loaded or resolve(value, symbol)
                if (isinstance(node.value, ast.Call) and not name.endswith(".IndicatorSearch")
                        and not loaded):
                    continue
                if (edge_name(name) or name in IMPORT_LOADERS | {"difflib.SequenceMatcher", "re.findall"}
                        or name.lstrip(".").split(".")[-1] in {
                            "local_query_plan", "indicator_development_search",
                        }):
                    scope_bindings[symbol].update((target.id, name.lstrip(".")) for target in node.targets
                                                  if isinstance(target, ast.Name))

        for node, symbol in nodes:
            imported_names = [name for _, name in imported(node)]
            if isinstance(node, ast.Import):
                imported_names.extend(item.name for item in node.names)
            module = import_module(node, lambda item: resolve(item, symbol))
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
                name = resolve(node, symbol)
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


def fusion_cutoff(files):
    source = files.get(FUSION_CUTOFF_PATH, b"")
    return Counter(
        fingerprint(node) for node, symbol in scopes(ast.parse(source, filename=FUSION_CUTOFF_PATH))
        if symbol == "<module>" and isinstance(node, (ast.Assign, ast.AnnAssign))
        and any(dotted(target) == FUSION_CUTOFF
                for target in (node.targets if isinstance(node, ast.Assign) else [node.target]))
    )


def compare(base_files, candidate_files, base):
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
    base_problems, base_observed = scan(base_files, clone_rules)
    problems, observed = scan(candidate_files, clone_rules)
    problems |= base_problems
    # The shared shortlist cutoff feeds both fusion and verification. A bare
    # numeric edit is otherwise invisible to the existing fusion fingerprints.
    if fusion_cutoff(base_files) != fusion_cutoff(candidate_files):
        problems.add(f"{FUSION} {FUSION_CUTOFF_PATH}: changed shared cutoff {FUSION_CUTOFF}")
    for entry in (base_observed - allowed) + (allowed - base_observed):
        problems.add(describe("CTRL-01 audited base drift", entry))
    for entry in candidate - allowed:
        problems.add(describe("CTRL-01 expanded baseline", entry))
    for entry in observed - candidate:
        problems.add(describe("new or changed debt", entry))
    for entry in candidate - observed:
        problems.add(describe("stale baseline: remove this entry", entry))

    controls = sorted(path for path in base_files.keys() | candidate_files.keys()
                      if control_path(path) and base_files.get(path) != candidate_files.get(path))
    return problems, controls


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
        problems, controls = compare(base_files, files, base)
        for path in controls:
            print(f"CTRL-01 maintenance review required for control change: {path}")
        for path in sorted(base_files.keys() | files.keys()):
            if (PurePosixPath(path).name in REVIEW_MODULES and base_files.get(path) != files.get(path)):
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
