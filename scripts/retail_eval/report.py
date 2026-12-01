"""Reports contain trusted questions, typed observations and hashes, never raw Remote text."""

import json
import math
from pathlib import Path

from .catalog import identity


def rate(correct, n):
    return dict(value=round(correct / n, 4) if n else None, numerator=correct, n=n)


def metrics(rows, k):
    latencies = sorted(row["latencyMs"] for row in rows)
    searches = [s for r in rows for s in r["searches"] if s["relevant"] and any(h["catalogVerified"] for h in s["hits"])]
    positives = [row for row in rows if row["expectedAssets"]]
    covered = 0
    for row in positives:
        hits = {identity(hit) for search in row["searches"] for hit in search["hits"]
                if hit["catalogVerified"] and hit["rank"] <= k}
        covered += all(identity(asset) in hits for asset in row["expectedAssets"])
    cites = [c for r in rows for c in r["citations"]]
    points = [p for r in rows for p in r["points"]]
    counts = [r["countCorrect"] for r in rows if "countCorrect" in r]
    result = {
        f"recall@{k}": dict(**rate(sum(s["recalled"] for s in searches),
                                   sum(s["relevant"] for s in searches)), searches=len(searches)),
        f"businessQuestionCoverage@{k}": rate(covered, len(positives)),
        "citationPrecision": rate(sum(c["correct"] for c in cites), len(cites)),
        "requiredPointCoverage": rate(sum(p["matched"] is not None for p in points), len(points)),
        "exactCountAccuracy": rate(sum(counts), len(counts)),
        "sseTerminalIntegrity": rate(sum(r["terminalComplete"] for r in rows), len(rows)),
        "timeoutRate": rate(sum(r["timeout"] for r in rows), len(rows)),
    }
    for p in (50, 95):
        result[f"p{p}LatencyMs"] = dict(value=latencies[math.ceil(len(rows)*p/100)-1] if rows else None, n=len(rows))
    return result


def render(report):
    def fmt(value):
        return "NOT RUN" if value is None else str(value)

    def refs(items):
        return ", ".join(f"{r['assetType']}/{r['assetId']}" + (f"/{r['fieldId']}" if r.get("fieldId") else "")
                         for r in items) or "—"

    lines = [f"# DAP 零售问答评测 · {report['source']}", "",
             f"结果 **{report['result']}** · 真实模型执行状态 **{report['realModel']}**", "",
             f"- 数据集 {report['dataset']} · SHA-256 `{report['datasetDigest']}`",
             f"- 基线 {report['expectedCounts']} · 目录实测 {fmt(report.get('observedCounts'))}",
             f"- 种子摘要 `{report['seedDigest']}` · 预检 {report['preflight']}",
             f"- DAP {fmt(report['product'].get('productVersion'))} · 构建 {fmt(report['product'].get('buildSha'))}",
             f"- 目标模式 {report['mode']} · 实测配置 {fmt(report.get('observedMode'))}",
             f"- 模型标识 {fmt(report.get('model'))} · 索引代次（操作者声明） {fmt(report.get('indexGeneration'))}",
             f"- 问答预算 {report['budget']} · 已发起 {len(report['samples'])} 次", "",
             "| 指标 | 值 | 分母 / 样本量 |", "|---|---:|---:|"]
    for key, item in report["metrics"].items():
        lines.append(f"| {key} | {fmt(item['value'])} | {item['n']} |")
    for row in report["samples"]:
        lines.extend(["", f"## {row['case']} · 第 {row['repeat']} 次", "", row["question"], "",
                      f"- 预期 {row['expectedStatus']} · 引用 {refs(row['expectedAssets'])}",
                      f"- 实际 {fmt(row['status'])} · 引用 {refs(row['citations'])}",
                      f"- SSE {fmt(row['done'])} · {row['latencyMs']} ms · "
                      + (", ".join(row["failures"]) or "PASS")])
        if row["reason"]:
            lines.append(f"- 服务端原因 {row['reason']}")
        for p in row["points"]:
            lines.append(f"- {'✓' if p['matched'] else '×'} {' / '.join(p['accepted'])}")
        if row["expectedCount"]:
            lines.append(f"- 统计预期 `{row['expectedCount']}` · 实际 `{row.get('actualCount')}`")
        for d in row["details"]:
            lines.append(f"- `{d['route']}` · 入口 HTTP {fmt(d['routeHttp'])} · 详情身份 {d['catalog']} · 浏览器 {d['browser']}")
    if report.get("checks"):
        lines.extend(["", "## 故障注入", ""])
    for name, status in report.get("checks", {}).items():
        lines.append(f"- {name} · {status}")
    return "\n".join(lines) + "\n"


def save(report, output):
    report["metrics"] = metrics(report["samples"], report["topK"])
    directory = Path(output) / report["source"]
    directory.mkdir(exist_ok=True, parents=True)
    (directory / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (directory / "report.md").write_text(render(report), encoding="utf-8")
