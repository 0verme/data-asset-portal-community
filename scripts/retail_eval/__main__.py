"""Run from repository root with python -m scripts.retail_eval --help."""

import argparse
import asyncio
import ipaddress
import json
import os
import re
from contextlib import nullcontext
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from .catalog import DATASET, EvalError, digest, load_gold
from .remote import OBSERVATION_ERRORS, evaluate, failure_code, preflight
from .report import save


def isolated_origin(value):
    u = urlsplit(value)
    host = (u.hostname or "").rstrip(".").lower()
    if (u.scheme not in {"http", "https"} or not host or u.username is not None or u.password is not None
            or u.query or u.fragment or u.path not in {"", "/"} or host == "data.overme.cn"
            or "\\" in value or any(c.isspace() for c in value)):
        raise argparse.ArgumentTypeError("请指定隔离门户的 HTTP(S) origin")
    if u.scheme == "http" and host != "localhost":
        try:
            if ipaddress.ip_address(host).is_loopback:
                return value.rstrip("/")
        except ValueError:
            pass
        raise argparse.ArgumentTypeError("远端隔离实例需要 HTTPS，本机回环地址支持 HTTP")
    return value.rstrip("/")


def label(value):
    if not re.fullmatch(r"[\w.:-]+(?:/[\w.:-]+)*", value) or len(value) > 96:
        raise argparse.ArgumentTypeError("请提供简短的公开标识")
    return value


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="DAP Remote 零售问答评测（Python 3.11+）")
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("audit", "mock", "faults", "preflight", "live"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--out", type=Path, default=Path("tmp/retail-eval"))
        if name in {"preflight", "live"}:
            cmd.add_argument("--target", required=True, type=isolated_origin)
            cmd.add_argument("--mode", choices=("local", "external", "hybrid"), default="local")
            cmd.add_argument("--expect-sha", required=True, type=lambda s: s.lower())
            cmd.add_argument("--model", type=label, required=name == "live")
            cmd.add_argument("--index-generation", type=label)
        if name == "live":
            cmd.add_argument("--allow-real", action="store_true", required=True)
        if name in {"mock", "live"}:
            cmd.add_argument("--case", action="append", dest="cases", help="用例 ID，可多次指定")
            cmd.add_argument("--variant", choices=("all", "technical", "natural"), default="all")
            cmd.add_argument("--repeat", type=int, default=1)
            cmd.add_argument("--budget", type=int, required=name == "live", default=32)
            cmd.add_argument("--concurrency", type=int, default=1)
            cmd.add_argument("--top-k", type=int, default=10)
        if name in {"mock", "live", "preflight"}:
            cmd.add_argument("--timeout", type=int, default=60)
    args = p.parse_args(argv)
    if hasattr(args, "expect_sha") and not re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", args.expect_sha):
        p.error("--expect-sha 需要完整构建 SHA")
    for key, maximum in (("concurrency", 8), ("repeat", 100), ("budget", 10000), ("top_k", 10), ("timeout", 600)):
        if not 1 <= getattr(args, key, 1) <= maximum:
            p.error(f"--{key.replace('_', '-')} 需要 1..{maximum}")
    return args


async def execute(args, report):
    gold, catalog, facts = load_gold()
    if args.command == "audit":
        report["observedCounts"] = {kind: len(rows) for kind, rows in catalog.items()}
        report["verifiedSeedDigest"] = gold["seedDigest"]
        report["preflight"] = "local seed PASS"
        return
    if args.command == "faults":
        from .fixtures import fault_checks
        from backend.app.build_info import load_product_version
        report["product"] = load_product_version().model_dump()
        report["checks"] = await asyncio.to_thread(fault_checks)
        if set(report["checks"].values()) != {"PASS"}:
            raise EvalError("fault_suite_failed")
        return
    mock = args.command == "mock"
    work = []
    if args.command != "preflight":
        chosen = args.cases or (["table-count", "report-count"] if mock else [c["id"] for c in gold["cases"]])
        if set(chosen) - {c["id"] for c in gold["cases"]}:
            raise EvalError("unknown_case")
        work = [(case, q, i+1) for case in gold["cases"] if case["id"] in chosen
                for variant, q in zip(("technical", "natural"), case["questions"], strict=True)
                if args.variant in ("all", variant) for i in range(args.repeat)]
        if len(work) > args.budget:
            raise EvalError("question_budget_exceeded")
    if mock:
        from .fixtures import mock_transport
        report["model"] = "deterministic-first-candidate"
        transport = mock_transport()
    else:
        transport = nullcontext(None)
    target = getattr(args, "target", "http://retail.test")
    with transport as adapter:
        cookies = {}
        if not mock and (session := os.environ.get("DAP_EVAL_SESSION")):
            cookies["session"] = session
        async with httpx.AsyncClient(base_url=target, transport=adapter, cookies=cookies, trust_env=False,
                                     timeout=args.timeout, follow_redirects=False) as client:
            async with asyncio.timeout(args.timeout):
                await preflight(client, report, gold, catalog, facts, report["mode"], getattr(args, "expect_sha", None))
            report["preflight"] = "PASS"
            if not work:
                return
            limit = asyncio.Semaphore(args.concurrency)

            async def run(item):
                async with limit:
                    return await evaluate(client, *item, gold, catalog, facts, args.top_k, args.timeout,
                                          probe_routes=not mock, mode=report["mode"])

            report["samples"] = await asyncio.gather(*(run(item) for item in work))
            if not mock:
                report["realModel"] = ("generation completed" if any(r.get("generation") == "completed"
                                       for r in report["samples"]) else "no completed generation observed")
            if any(row["failures"] for row in report["samples"]):
                raise EvalError("sample_failed")


def main(argv=None):
    args = parse_args(argv)
    gold = json.loads(DATASET.read_text(encoding="utf-8"))
    report = dict(source=args.command, dataset=gold["version"], datasetDigest=digest(gold),
                  seedDigest=gold["seedDigest"], expectedCounts=gold["counts"], product={}, preflight="NOT RUN",
                  mode=getattr(args, "mode", "local"), model=getattr(args, "model", None),
                  indexGeneration=getattr(args, "index_generation", None), targetDigest=digest(args.target)
                  if hasattr(args, "target") else None, budget=getattr(args, "budget", 0),
                  topK=getattr(args, "top_k", 10), samples=[], realModel="NOT RUN")
    report["parameters"] = {key: getattr(args, key) for key in
                            ("expect_sha", "cases", "variant", "repeat", "concurrency", "timeout") if hasattr(args, key)}
    try:
        asyncio.run(execute(args, report))
        report["result"] = "PASS"
    except OBSERVATION_ERRORS as exc:
        error = failure_code(exc)
        report["result"] = f"FAIL ({error})"
        if report["preflight"] == "NOT RUN" and args.command != "faults":
            report["preflight"] = report["result"]
    save(report, args.out)
    print(f"{report['result']} · {args.out / args.command / 'report.md'}")
    return int(report["result"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
