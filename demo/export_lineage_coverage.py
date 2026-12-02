"""Rebuild public coverage evidence with the matching Toolkit checkout on PYTHONPATH."""

from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from shared.lineage.materialization_sqlite import SQLiteMaterializationStore
from shared.lineage.scoped_coverage import observe_run
from tests.fixtures.lineage.phase5_materialization_programs import (
    MULTI_SOURCE_PROGRAM,
    TECHNICAL_TO_DWF_PROGRAM,
)
from tests.fixtures.lineage.phase8_coverage_profiles import COVERAGE_PROFILE_SOURCES
from tools.integrations.export_dap_coverage import export_report


def generate(directory):
    start = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)
    base, dynamic, unknown, readonly = COVERAGE_PROFILE_SOURCES
    sources = [
        replace(base, program_name="005:DWA.DEMO_RESULT:1:00"),
        dynamic,
        unknown,
        readonly,
        replace(base, program_name="005:DWA.DEMO_RESULT:3:XYZ", script_code=MULTI_SOURCE_PROGRAM),
        replace(
            base,
            program_name="DEMO_BOUNDARY",
            expected_target="DWF.DEMO_RESULT",
            script_code=TECHNICAL_TO_DWF_PROGRAM,
        ),
        replace(base, program_name="DEMO_EMPTY", script_code=""),
    ]
    sources = [
        replace(s, environment="DEMO", source_profile="coverage-fixture", source_hash=f"fixture-{i}")
        for i, s in enumerate(sources)
    ]
    reports = {}
    with TemporaryDirectory() as tmp:
        store = SQLiteMaterializationStore(Path(tmp) / "materialization.sqlite")
        for i, (name, inputs, complete) in enumerate(
            (
                ("all", sources, True),
                ("rebuilt", [sources[0], replace(sources[1], source_hash="changed"), *sources[2:]], True),
                ("empty", [], True),
                ("partial", sources[:2], False),
            )
        ):
            observed = start + timedelta(hours=i)
            reports[name] = observe_run(
                inputs,
                environment="DEMO",
                source_profile="coverage-fixture",
                store=store,
                batch_id=f"coverage-fixture-{name}",
                observed_at=observed,
                generated_at=observed,
                complete_snapshot=complete,
            )
    missing = deepcopy(reports["all"])
    del missing["profiles"][0]["parsed_programs"]
    reports["missing"] = missing
    directory.mkdir(parents=True, exist_ok=True)
    for name, report in reports.items():
        exported = export_report(
            report, environment="DEMO", source_profile="coverage-fixture", publication=f"fixture-{name}"
        )
        exported["catalog_visible"] = True  # Explicitly release this synthetic profile.
        for suffix, data in (("report", report), ("publication", exported)):
            (directory / f"{name}.{suffix}.json").write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    generate(Path(__file__).resolve().parents[1] / "examples/metadata_ingestion/coverage")
