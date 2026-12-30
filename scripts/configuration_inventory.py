"""Generate the deployment inventory and check configuration reads. Standard library only."""
import argparse
import ast
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
REGISTRY = Path("config/configuration-inventory.json")
DOCUMENT = Path("docs/configuration-inventory.md")
KINDS = {"环境", "YAML", "平台绑定", "后台字段", "运维文件"}
SCOPES = {"后端门户", "Python 静态代理", "Release", "专项运维", "前端", "历史接口",
          "后台参数", "外部 RAG 服务", "数据库 YAML", "测试与CI", "运行平台", "Docker Compose"}
LIFECYCLES = set("REQUIRED CONDITIONAL DEFAULTED ADMIN_FALLBACK BUILD_ONLY DEV_ONLY "
                 "OPS_ONLY PLATFORM TEST_CI_ONLY DEPRECATED_ACTIVE REMOVED UNKNOWN".split())
REQUIREMENTS = {"required", "conditional", "optional", "unknown", "retired"}
TEXT_FIELDS = ("name", "phase", "default", "required_when", "allowed_values", "blank_behavior",
               "invalid_behavior", "precedence", "effective_source", "restart_required",
               "admin_entry", "consumer_boundary", "limitations")
PATH_FIELDS = ("consumers", "documentation", "tests", "references")
CORE = {"APP_SECRET_KEY", "ASSET_DB_PROFILE"}
ENV_KEY = r"[A-Z][A-Z0-9_]*"
ASSIGNMENT = re.compile(r"^([A-Za-z_]\w*)=", re.M)
READERS = {"os.getenv", "os.environ.get", "getenv", "environ.get", "get_int_env",
           "get_float_env", "get_string_env", "_lineage_limit", "resolve_db_profile_name"}
JS_READ = re.compile(r"\benv(?:\??\.(" + ENV_KEY + r")\b|\s*(?:\?\.)?\[['\"](" + ENV_KEY + r")['\"]\])")
APP_PREFIXES = r"(?:APP_|ASSET_|AI_|AUTH_|DAP_|VITE_|METADATA_|PUBLIC_CATALOG_|RAG_|FLASK_)"
SHELL_READ = re.compile(r"\$(?:\{|env:)?(" + APP_PREFIXES + r"[A-Z0-9_]+)", re.I)
LEGACY_AI_MIGRATION_INPUTS = {
    "AI_ASK_ENABLED", "AI_INDICATOR_DEVELOPMENT_ENABLED", "AI_LLM_BASE_URL", "AI_LLM_MODEL",
    "AI_LLM_TIMEOUT_MS", "AI_LLM_MAX_TOKENS", "AI_LLM_DISABLE_THINKING",
}
# Allow a single existing read, scoped to both module and function.
RESTRICTED_READS = {
    ("RELEASE_TAG", "frontend/scripts/sync-release-version.mjs", ""),
    ("ASSET_AUTH_DB_PROFILE", "backend/app/db/facade.py", "resolve_db_profile_name"),
    ("APP_LOG_MAX_BYTES", "backend/app/logging_config.py", "_build_file_handler"),
    ("APP_LOG_BACKUP_COUNT", "backend/app/logging_config.py", "_build_file_handler"),
    *((name, "backend/scripts/migrate_ai_llm_env.py", "historical_environment")
      for name in LEGACY_AI_MIGRATION_INPUTS),
}
SCAN_NOTES = [
    "Python 检查 os.getenv、os.environ 及 settings 包装函数的字面量和模块常量。"
    "facade.resolve_db_profile_name 的默认选择器为 ASSET_DB_PROFILE；自定义 CLI 参数需人工复核。",
    "七项历史 AI 参数只允许一次性迁移命令读取。两项已退役的服务凭据环境变量禁止读取。"
    "动态字符串拼接、第三方库、外部启动器、CI 注入值和环境字典遍历需代码审查。",
    "前端检查命名 env 属性及字面量下标；Shell/PowerShell 检查应用前缀变量展开。"
    "测试、Demo 环境清理、文档迁移引用和平台自动变量不作为正式消费者。",
    "ASSET_AUTH_DB_PROFILE 只允许 facade 的旧名一致性检查；两项 UNKNOWN 只在既有日志 handler 内读取。",
]


def validate(data):
    if data.get("schema_version") != 1:
        raise ValueError("unknown registry schema")
    assets = {}
    for row in data["assets"]:
        name = row["name"]
        if name in assets:
            raise ValueError(f"duplicate asset: {name}")
        for key, choices in (("kind", KINDS), ("scope", SCOPES), ("lifecycle", LIFECYCLES),
                             ("requirement", REQUIREMENTS)):
            if row.get(key) not in choices:
                raise ValueError(f"{name}: invalid {key}")
        for key in TEXT_FIELDS:
            if not isinstance(row.get(key), str) or not row[key].strip():
                raise ValueError(f"{name}: missing {key}")
        if row["kind"] == "后台字段":
            for key in ("value_type", "storage", "reset_policy", "artifact_dependency"):
                if not isinstance(row.get(key), str) or not row[key].strip():
                    raise ValueError(f"{name}: missing {key}")
        for key in PATH_FIELDS:
            if not isinstance(row.get(key), list):
                raise ValueError(f"{name}: invalid {key}")
            for entry in row[key]:
                path = Path(entry)
                if path == DOCUMENT and key == "documentation":
                    continue  # The generated document can be recreated from scratch.
                if path.is_absolute() or ".." in path.parts or not (ROOT / path).is_file():
                    raise ValueError(f"{name}: invalid source reference {entry}")
        if type(row.get("secret")) is not bool or (row["lifecycle"] != "REMOVED" and name.startswith("VITE_") and
                (row["secret"] or re.search(r"(?:PASSWORD|TOKEN|SECRET|API_KEY|PRIVATE_KEY)(?:_|$)", name))):
            raise ValueError(f"{name}: invalid secret boundary")
        for life, requirement in (("REQUIRED", "required"), ("REMOVED", "retired"), ("UNKNOWN", "unknown")):
            if (row["lifecycle"] == life) != (row["requirement"] == requirement):
                raise ValueError(f"{name}: inconsistent {requirement} classification")
        if row["lifecycle"] == "REMOVED" and (row["consumers"] or not row.get("migration")):
            raise ValueError(f"{name}: retired name requires migration and no live consumer")
        assets[name] = row
    if {r["name"] for r in assets.values() if r["requirement"] == "required" and r["kind"] == "环境"} != CORE:
        raise ValueError("ordinary deployment core disagrees with registry")
    if {s["id"] for s in data["scenarios"]} != set(range(1, 13)) or len(data["scenarios"]) != 12:
        raise ValueError("expected the twelve distinct deployment scenarios")
    for s in data["scenarios"]:
        if not s["verification_scope"].strip() or not (ROOT / s["test"]).is_file():
            raise ValueError(f"missing scenario evidence: {s['title']}")
        keys = s["build"] + s["runtime"]
        if len(set(keys)) != len(keys) or any(k not in assets or assets[k]["kind"] != "环境" or
                assets[k]["lifecycle"] in {"REMOVED", "UNKNOWN"} for k in keys):
            raise ValueError(f"invalid scenario inputs: {s['title']}")
    return assets


def check_templates(root, assets):
    for file, expected in (("backend/.env.example", CORE), ("frontend/.env.example", set())):
        source = (root / file).read_text(encoding="utf-8")
        for name in re.findall(r"^(?:#\s*)?([A-Z][A-Z0-9_]+)=", source, re.M):
            if name not in assets or assets[name]["lifecycle"] in {"REMOVED", "UNKNOWN", "DEPRECATED_ACTIVE"}:
                raise ValueError(f"{file}: unregistered or deprecated template name {name}")
        if file.startswith("backend/") and not re.search(r"^ASSET_DB_PROFILE=primary$", source, re.M):
            raise ValueError(f"{file}: ordinary deployment must select primary")
        if set(ASSIGNMENT.findall(source)) != expected:
            raise ValueError(f"{file}: unexpected first-deployment assignments")
    for file in ("docs/configuration.md", "DEPLOYMENT.md"):
        blocks = re.findall(r"^\x60\x60\x60(?:dotenv|env|bash|sh|text)?\n(.*?)^\x60\x60\x60", (root / file).read_text(encoding="utf-8"), re.M | re.S)
        if not any(set(ASSIGNMENT.findall(b)) == CORE and "ASSET_DB_PROFILE=primary" in b for b in blocks):
            raise ValueError(f"{file}: missing two-input primary deployment")


def python_reads(source):
    tree = ast.parse(source.lstrip("\ufeff"))
    constants = {target.id: node.value.value for node in tree.body if isinstance(node, ast.Assign)
                 and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
                 for target in node.targets if isinstance(target, ast.Name)}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and (node.module or "").endswith("db.facade"):
            for alias in node.names:
                profiles = {"DEFAULT_PROFILE_ENV": "ASSET_DB_PROFILE", "AUTH_PROFILE_ENV": "ASSET_AUTH_DB_PROFILE"}
                if alias.name in profiles:
                    constants[alias.asname or alias.name] = profiles[alias.name]
    scopes = {}
    for func in ast.walk(tree):
        if isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            scopes.update((child, func.name) for child in ast.walk(func))

    def literal(expr):
        if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
            return expr.value
        if isinstance(expr, ast.Name):
            return constants.get(expr.id)
        return None

    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and node.args and ast.unparse(node.func) in READERS:
            name = literal(node.args[0])
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load) and ast.unparse(node.value) in {"os.environ", "environ"}:
            name = literal(node.slice)
        else:
            continue
        if name:
            yield name, scopes.get(node, "")



def check_reads(path, source, assets):
    ext = Path(path).suffix
    if ext == ".py":
        reads = python_reads(source)
    elif ext in {".sh", ".ps1"}:
        reads = ((name, "") for name in SHELL_READ.findall(source))
    else:
        reads = ((a or b, "") for a, b in JS_READ.findall(source))
    for name, scope in reads:
        row = assets.get(name)
        if not row or row["kind"] not in {"环境", "平台绑定"}:
            raise ValueError(f"{path}: unregistered environment read {name}")
        if row["lifecycle"] in {"REMOVED", "UNKNOWN", "DEPRECATED_ACTIVE", "TEST_CI_ONLY"} and (name, path, scope) not in RESTRICTED_READS:
            raise ValueError(f"{path}: restricted environment read {name}")


def check_sources(root, assets):
    # Tracked source only. Generated outputs, dependencies, local Secrets and fixtures are excluded.
    paths = subprocess.check_output(["git", "ls-files", "-z", "--", "backend", "frontend", "scripts",
                                     "examples", "website", "deploy", "demo"], cwd=root).decode().split("\0")
    for path in paths:
        file = Path(path)
        if (file.suffix not in {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".sh", ".ps1"} or
                any(part in {"tests", "e2e", "__tests__", "retail_eval", "node_modules", "dist"} for part in file.parts)
                or re.search(r"(?:^test_|\.test\.|\.spec\.)", file.name) or
                file.name in {"configuration_inventory.py", "ci_docs_only.py", "release_check.py", "verify-audit-remote.mjs",
                                 "verify-coverage-remote.mjs", "verify-reconciliation-remote.mjs", "playwright.config.ts"}):
            continue
        check_reads(path, (root / file).read_text(encoding="utf-8"), assets)


def cell(value):
    return str(value).replace("|", r"\|").replace("\n", " ")


def render(data):
    rows = data["assets"]
    env = [r for r in rows if r["kind"] == "环境"]
    active = [r for r in env if r["lifecycle"] not in {"REMOVED", "UNKNOWN"}]
    lines = ["# 配置资产与部署矩阵", "", "由 \x60config/configuration-inventory.json\x60 生成。修改登记后执行 "
             "\x60python3 scripts/configuration_inventory.py --write\x60，提交 JSON 与本文。",
             "", f"共 {len(rows)} 项资产，{len(env)} 个环境变量名称。已知有效环境名称 {len(active)} 个"
             "（含工具、测试、平台和仓外契约）。各场景手填数仅计算所选部署路径。",
             "", "| 类型 | 数量 |", "| --- | ---: |"]
    for value, count in sorted(Counter(r["kind"] for r in rows).items()):
        lines.append(f"| {value} | {count} |")
    lines.extend(["", "| 生命周期 | 全部资产 | 环境名称 |", "| --- | ---: | ---: |"])
    for life in sorted({r["lifecycle"] for r in rows}):
        lines.append(f"| {life} | {sum(r['lifecycle']==life for r in rows)} | {sum(r['lifecycle']==life for r in env)} |")
    requirements = Counter(r["requirement"] for r in env)
    lines.extend(["", f"普通后端必填 {requirements['required']} 项。门户部署与构建按场景条件必填 "
                  f"{requirements['conditional']} 项，含独立数据库密码及显式静态 Mock。"
                  "生命周期 CONDITIONAL 是 P0 分类，另有构建项在特定场景才需手填。"
                  "专项工具、测试和平台遵循各自的使用条件。"])
    lines.extend(["", "## 12 个部署场景", "", "计数包括源码构建和所列服务的手填 ENV；YAML、账号初始化、管理员设置和 TLS 另列。"
                  "独立密码 Secret 每个数据库场景按需加一。", "",
                  "| 场景 | P0 | 当前 | 构建 | 后端 | 其他前提 |", "| --- | ---: | ---: | --- | --- | --- |"])
    for s in data["scenarios"]:
        b, r = s["build"], s["runtime"]
        lines.append(f"| {s['title']} | {s['p0']} | {len(b)+len(r)} | {', '.join(b) or '—'} | {', '.join(r) or '—'} | {s['prerequisites']} |")
    lines.extend(["", "| 场景 | 回归入口 | 验收边界 |", "| --- | --- | --- |"])
    for s in data["scenarios"]:
        path = s["test"]
        lines.append(f"| {s['title']} | [{Path(path).name}](../{path}) | {s['verification_scope']} |")
    lines.extend(["", "## 后台运营配置归属与重置策略", "",
                  "运行时以 DB 为准，缺省按本表。本地基线只恢复非敏感设置。服务凭据由管理员在页面单独配置，后端加密保存。"
                  "后台入口、请求消费者、存储与热更新条件见逐项登记。用户、权限、菜单、日志和业务字典的边界"
                  "详见[配置手册](configuration.md#配置归属与演示站重置)。", "",
                  "| 字段 | 类型 | 管理入口 | 数据库存储 | 缺省 | 运行时优先级 | 需重启 | 重置策略 | 依赖 |",
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"])
    for row in (r for r in rows if r["kind"] == "后台字段"):
        keys = ("name", "value_type", "admin_entry", "storage", "default", "precedence",
                "restart_required", "reset_policy", "artifact_dependency")
        lines.append("| " + " | ".join(cell(row[key]) for key in keys) + " |")
    lines.extend(["", "## 检查范围与例外", ""] + ["- " + note for note in SCAN_NOTES])
    for scope in sorted({r["scope"] for r in rows}):
        group = [r for r in rows if r["scope"] == scope]
        lines.extend(["", f"## {scope}（{len(group)}）", "", "| 名称 | 生命周期 | 默认值 | 适用条件 / 迁移 |", "| --- | --- | --- | --- |"])
        for row in group:
            lines.append(f"| \x60{row['name']}\x60 | {row['lifecycle']} | {cell(row['default'])} | {cell(row.get('migration',row['required_when']))} |")
    lines.extend(["", "逐项的消费文件、覆盖顺序、空值及非法值处理、重启要求、Secret 边界、测试与验证限制均见[机器注册表](../config/configuration-inventory.json)。"])
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="regenerate the Markdown reference")
    args = parser.parse_args()
    data = json.loads((ROOT / REGISTRY).read_text(encoding="utf-8"))
    assets = validate(data)
    check_templates(ROOT, assets)
    check_sources(ROOT, assets)
    expected = render(data)
    if args.write:
        (ROOT / DOCUMENT).write_text(expected, encoding="utf-8")
    elif expected != (ROOT / DOCUMENT).read_text(encoding="utf-8"):
        raise ValueError("generated inventory differs; run with --write")
    print(f"Configuration inventory verified ({len(assets)} assets).")


if __name__ == "__main__":
    try:
        main()
    except ValueError as error:
        sys.exit(str(error))
