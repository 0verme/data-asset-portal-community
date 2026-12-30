"""Official stdio client, isolated Unix listener, and the real portal on one temporary catalog."""

import tempfile
import unittest
from pathlib import Path

from mcp_instance import reserved
from mcp_portal import signed_portal
from test_mcp_client import call, client
from test_mcp_health import EVIDENCE, ISSUES, SUMMARY

from backend.app.contracts.open_health import HEALTH
from backend.tests.test_machine_governance import BASE, RULES, SCOPES, command, prepare, submission

REPORT, TODOS, RESULTS = "submit_health_report", "submit_health_todos", "get_health_results"
TOOLS = SUMMARY, ISSUES, EVIDENCE, REPORT, TODOS, RESULTS


class GovernanceClientTask(unittest.IsolatedAsyncioTestCase):
    async def test_human_ownership_reinspection_and_revocation(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        svc, db, account = prepare(root)
        self.addCleanup(db.engine.dispose)
        sock = self.enterContext(reserved(svc.catalog))
        self.addCleanup(svc.stop)
        svc.start(listen_fd=sock.fileno(), governance=True)
        secret, writer = svc.issue(SCOPES)
        old, reader = svc.issue([HEALTH])
        different, other = svc.issue(SCOPES)
        account["tokens"] = [writer, reader]
        second = dict(account, subject="second", tokens=[other])
        svc.activate(1, [account, second])
        web = self.enterContext(signed_portal(svc, db))
        catalog = dict(catalogId=svc.catalog)
        async with client(svc, old, tools=TOOLS) as readonly:
            await call(readonly, REPORT, dict(**catalog, **submission()), "SCOPE_DENIED")
        async with client(svc, secret, tools=TOOLS) as agent:
            discovery = {t.name: t.annotations for t in (await agent.list_tools()).tools}
            self.assertEqual(set(TOOLS), discovery.keys())
            self.assertFalse(discovery[REPORT].read_only_hint)
            self.assertTrue(discovery[TODOS].idempotent_hint)
            self.assertTrue(discovery[RESULTS].read_only_hint)
            summary = await call(agent, SUMMARY, catalog)
            module = dict(**catalog, module="dwm")
            page = await call(agent, ISSUES, module)
            self.assertEqual(set(RULES), {i["ruleCode"] for i in page["items"]} & set(RULES))
            checks = []
            for code in RULES:
                item = next(i for i in page["items"] if i["ruleCode"] == code)
                evidence = await call(agent, EVIDENCE, dict(**module, ref=item["ref"], ruleCode=code))
                checks.append(dict(module="dwm", ref=item["ref"], ruleCode=code,
                                   recommendation="Review " + ", ".join(evidence["missingFields"])))
            args = dict(**catalog, **submission(policyRevision=summary["policyRevision"], checks=checks))
            preview = await call(agent, REPORT, dict(args, dryRun=True))
            self.assertIsNone(preview["reportId"])
            report = await call(agent, REPORT, args)
            self.assertEqual(report, await call(agent, REPORT, args))
            first = report["reportId"]
            batch = dict(**catalog, **command(reportId=first, positions=[1, 2]))
            preview = await call(agent, TODOS, dict(batch, dryRun=True))
            self.assertEqual(["would_create"] * 2, [i["outcome"] for i in preview["items"]])
            self.assertEqual(0, web.get(BASE).json()["total"])
            tasks = await call(agent, TODOS, batch)
            self.assertEqual(["created"] * 2, [i["outcome"] for i in tasks["items"]])
            key = tasks["items"][0]["todoId"]
            path = BASE + "/" + key
            edit = dict(title="Manual review", assetId="10")
            body = dict(title=edit["title"], description="human notes", note="independently verified",
                        assignee="reviewer", priority="urgent", version=1, dueDate="2030-01-01",
                        assets=[dict(assetType="table", assetId=edit["assetId"])], resolution="accepted")
            self.assertEqual(200, web.put(path, json=body).status_code)
            for version, action in enumerate(("start", "submit", "complete"), 2):
                response = web.post(path + "/actions", json=dict(action=action, version=version, resolution="accepted"))
                self.assertEqual(200, response.status_code, response.text)
            human = web.get(path).json()["data"]
            self.assertEqual("completed", human["status"])
            # Re-run the read tools and verify the server's new snapshot and live status.
            again = await call(agent, ISSUES, module)
            self.assertEqual(page["items"], again["items"])
            new = await call(agent, REPORT, dict(**catalog, **submission(checks=checks)))
            next_id = new["reportId"]
            self.assertNotEqual(first, next_id)
            retried = await call(agent, TODOS, dict(**catalog, **command(reportId=next_id, positions=[1, 2])))
            self.assertEqual(["reused"] * 2, [i["outcome"] for i in retried["items"]])
            query = dict(**catalog, reportId=next_id, policyRevision=1)
            state = await call(agent, RESULTS, query)
            self.assertEqual(("completed", "observed", key), tuple(
                state["items"][0][f] for f in ("status", "recheck", "todoId")))
            self.assertNotIn("independently verified", str(state))
            after = web.get(path).json()["data"]
            self.assertEqual(next_id, after["health"]["reportId"])
            self.assertEqual({k: v for k, v in human.items() if k != "health"},
                             {k: v for k, v in after.items() if k != "health"})
            self.assertEqual(5, web.get(path + "/history").json()["total"])
            history = web.get(BASE + "/reports", params={"todoId": key}).json()
            self.assertEqual({first, next_id}, {r["id"] for r in history["items"]})
            self.assertEqual(2, web.get(BASE).json()["total"])
            svc.activate(2, [dict(account, tokens=[reader]), second])
            await call(agent, RESULTS, dict(query, policyRevision=2), "UNAUTHENTICATED")
            await call(agent, REPORT, dict(args, policyRevision=2), "UNAUTHENTICATED")
        async with client(svc, different, tools=TOOLS) as other_client:
            await call(other_client, RESULTS, dict(query, policyRevision=2), "NOT_FOUND")
        self.assertNotIn("human notes", svc.audit.read_text())
