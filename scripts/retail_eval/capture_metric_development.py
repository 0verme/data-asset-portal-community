"""Serve the synthetic model responses used by the Remote screenshot gallery."""

import argparse
import json
import sqlite3
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

QUERY = (
    "研发指标 MIV6279，比较两种公式 LNX4107 / BRW9502 与 LNX4107 / RAL8530。"
    "保留日口径及分母为零时不计算的条件。"
)
REGISTRATIONS = {
    "LNX4107": (
        "完成借阅量", "LNX4107 为总馆自然日完成的借阅册次。",
        "SUM(checkout_count)", "sum",
    ),
    "BRW9502": (
        "日借阅读者数", "BRW9502 为总馆当日去重借阅读者数。",
        "COUNT(DISTINCT daily_reader)", "count_distinct",
    ),
    "RAL8530": (
        "周去重读者数", "RAL8530 为总馆当周去重借阅读者数。",
        "COUNT(DISTINCT weekly_reader)", "count_distinct",
    ),
    "MIV6279": (
        "读者借阅强度",
        "MIV6279 使用总馆自然日完成借阅册次除以当日去重借阅读者数，分母为零时不计算。",
        "SUM(checkout_count) / NULLIF(COUNT(DISTINCT daily_reader),0)", "ratio",
    ),
}
OPERANDS = {"a": "LNX4107", "b": "BRW9502", "c": "RAL8530"}
PLAN = {
    "target": "MIV6279",
    "expressions": ["a/b", "a/c"],
    "conditions": ["保留日口径及分母为零时不计算的条件"],
    "operands": {key: {"label": code, "sourceQuote": code} for key, code in OPERANDS.items()},
}


def comparison_advice(code, kind):
    return {"advice": {code: {
        "kind": kind,
        "evidence": {"field": "caliber", "quote": REGISTRATIONS[code][1]},
    }}}


class CaptureProvider(BaseHTTPRequestHandler):
    def do_POST(self):
        try:
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            body = json.loads(request["messages"][-1]["content"])
            if self.path != "/v1/chat/completions" or body["query"] != QUERY:
                self.send_error(422, "Only the gallery's metric development scenario is available")
                return
        except (KeyError, IndexError, TypeError, ValueError):
            self.send_error(422, "Invalid fixture request")
            return
        result = PLAN
        if "registrations" in body:
            result = {
                "operands": {key: comparison_advice(code, "evaluate_reuse") for key, code in OPERANDS.items()},
                "targets": {
                    "a/b": comparison_advice("MIV6279", "confirm_conditions"),
                    "a/c": comparison_advice("MIV6279", "caliber_differs"),
                },
            }
        data = json.dumps({"choices": [{"message": {"content": json.dumps(result, ensure_ascii=False)}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path, help="Existing disposable Demo SQLite database")
    parser.add_argument("--port", default=47903, type=int, help="Loopback provider port")
    args = parser.parse_args()
    database = args.database.resolve(strict=True)
    with closing(sqlite3.connect(f"{database.as_uri()}?mode=rw", uri=True)) as connection, connection:
        for code, (name, caliber, formula, aggregation) in REGISTRATIONS.items():
            fields = (name, name, caliber, formula, aggregation, "certified", "test", "enabled", "demo", "2026-01-01")
            connection.execute(
                """INSERT INTO p_indicator_item (
                    indicator_id, indicator_name, meaning_desc, caliber_desc, caliber_formula,
                    aggregation_code, semantic_state, dimension_code, status_code, registrar_name, registered_date
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(indicator_id) DO NOTHING""",
                (code, *fields),
            )
            stored = connection.execute(
                """SELECT indicator_name, meaning_desc, caliber_desc, caliber_formula, aggregation_code,
                          semantic_state, dimension_code, status_code, registrar_name, registered_date
                   FROM p_indicator_item WHERE indicator_id = ?""",
                (code,),
            ).fetchone()
            if stored != fields:
                raise ValueError(f"Existing registration {code} differs from the capture fixture")
    print(f"Model endpoint: http://127.0.0.1:{args.port}/v1\nScenario: {QUERY}", flush=True)
    with ThreadingHTTPServer(("127.0.0.1", args.port), CaptureProvider) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
