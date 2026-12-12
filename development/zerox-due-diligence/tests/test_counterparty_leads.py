"""用随包的合成台账验证按证据迭代的反查入口。"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(os.environ.get("zerox_dd_root", Path(__file__).resolve().parents[3] / "zerox-due-diligence"))
sys.path.insert(0, str(ROOT / "scripts"))

from common import InputError, read_project
from counterparty_leads import follow_leads


class CounterpartyLeadTests(unittest.TestCase):
    def setUp(self):
        self.project = ROOT / "examples/branch-tea"
        self.cfg, self.data = read_project(self.project)
        self.lead = {"evidence_id": "E-0002", "role": "customer", "counterparty": "合成公司甲",
                     "lookup_key": "示例三期标段", "question": "该项目已履约，还是只签了框架协议？"}

    def task(self, **fields):
        return follow_leads(self.cfg, self.data, [{**self.lead, **fields}])["tasks"][0]

    def test_cli_uses_record_and_named_counterparty_without_writing_project(self):
        with tempfile.TemporaryDirectory() as folder:
            spec = Path(folder) / "leads.json"
            spec.write_text(json.dumps([{**self.lead, "record": "三期框架公告"}]), encoding="utf-8")
            run = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/search_plan.py"), "--project",
                                  str(self.project), "--follow-leads", str(spec)], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        result = json.loads(run.stdout)
        self.assertEqual(result["type"], "plan_only")
        [task] = result["tasks"]
        self.assertEqual(task["query"], '"合成公司甲" "示例三期标段" 三期框架公告')
        self.assertEqual(task["status"], "not_executed")
        self.assertEqual(read_project(self.project), (self.cfg, self.data))

    def test_result_changes_the_next_material_or_stops_the_lookup(self):
        log = self.data["search-log"][2]
        self.assertEqual(log["source_ids"], ["S-0003"])
        prior = {"search_id": log["search_id"]}
        metadata = self.task(**prior)
        self.assertIsNone(metadata["query"])
        self.assertEqual(metadata["source_ids"], ["S-0003"])
        evidence = {**prior, "result_evidence_id": "E-0005"}
        commitment = self.task(**evidence, finding="commitment")
        self.assertIn("验收", commitment["query"])
        self.assertEqual(commitment["result_source_id"], "S-0003")
        self.assertIsNone(self.task(**evidence, finding="execution")["query"])
        self.assertIn("更正", self.task(**evidence, finding="conflict")["query"])
        self.assertNotEqual(self.task(**evidence, finding="inconclusive")["source"], commitment["source"])

    def test_execution_for_a_different_event_leads_to_the_missing_record(self):
        evidence = {"search_id": "Q-0003", "result_evidence_id": "E-0005", "finding": "execution"}
        for wanted, observed, term, source in (("payment", "shipment", "到账核销", "收款方"),
                                                ("sell_through", "receipt", "净销售", "销售终端"),
                                                ("shipment", "payment", "发运单", "发货方")):
            with self.subTest(wanted=wanted, observed=observed):
                task = self.task(**evidence, role="distributor", wanted_event=wanted, observed_event=observed)
                self.assertIn(term, task["query"])
                self.assertIn(self.lead["lookup_key"], task["query"])
                self.assertIn(source, task["source"])
                matched = self.task(**evidence, wanted_event=wanted, observed_event=wanted)
                self.assertIsNone(matched["query"])
                self.assertEqual(matched["status"], "not_executed")
        no_event = self.task(**evidence, wanted_event="payment")
        self.assertIn("到账核销", no_event["query"])
        with self.assertRaises(InputError):
            self.task(wanted_event="payment", observed_event="shipment")

    def test_matched_event_still_requires_historical_and_verified_evidence(self):
        lead = {"search_id": "Q-0003", "result_evidence_id": "E-0005", "finding": "execution",
                "wanted_event": "payment", "observed_event": "payment"}
        row, source = self.data["evidence-ledger"][4], self.data["source-register"][2]
        for attr, auth, end in [("forecast", "checked", "2025-12-31"), ("estimate", "checked", "2025-12-31"),
                                ("opinion", "checked", "2025-12-31"), ("actual", "pending", "2025-12-31"),
                                ("actual", "uncertain", "2025-12-31"), ("actual", "checked", "2026-12-31")]:
            with self.subTest(attr=attr, auth=auth, end=end):
                row.update(attribute=attr, period_end=end)
                source["authenticity"] = auth
                task = self.task(**lead)
                self.assertIn("到账核销", task["query"])
                self.assertIn(self.lead["lookup_key"], task["query"])
                self.assertEqual(task["result_evidence_id"], row["evidence_id"])
        row.update(attribute="actual", period_end=self.cfg["as_of_date"])
        self.assertIsNone(self.task(**lead)["query"])
        source["revised_date"] = "2026-12-31"
        with self.assertRaises(InputError):
            self.task(**lead)

    def test_reprint_and_unsuccessful_search_do_not_establish_execution(self):
        log = self.data["search-log"][2]
        self.data["source-register"][2]["upstream_source_id"] = "S-0001"
        task = self.task(search_id=log["search_id"], result_evidence_id="E-0005", finding="execution")
        self.assertIsNotNone(task["query"])
        self.assertIn("共享原始来源", task["next"])
        for status in ("not_found", "access_blocked", "failed"):
            log.update(status=status, source_ids=[])
            self.assertNotEqual(self.task(search_id=log["search_id"])["source"], self.task()["source"])
            with self.assertRaises(InputError):
                self.task(search_id=log["search_id"], result_evidence_id="E-0005", finding="execution")

    def test_prior_result_requires_matching_registered_evidence_and_time(self):
        with self.assertRaises(InputError):
            self.task(search_id="Q-0001", result_evidence_id="E-0005", finding="execution")
        self.data["source-register"][2]["time_scope"] = "retrospective"
        with self.assertRaises(InputError):
            self.task(search_id="Q-0003", result_evidence_id="E-0005", finding="execution")


if __name__ == "__main__":
    unittest.main()
