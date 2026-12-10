"""从名称、申报索引和历史分片发现披露的离线回归。名称和文件数据均为合成。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(os.environ.get("zerox_dd_root", Path(__file__).resolve().parents[3] / "zerox-due-diligence"))
SCRIPT = ROOT / "scripts/discover_filings.py"
CIK = "0000000420"
HIST = f"CIK{CIK}-submissions-001.json"


def page(*rows):
    fields = ("accessionNumber", "form", "filingDate", "primaryDocument")
    return {key: [row[i] for row in rows] for i, key in enumerate(fields)}


class FilingDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.companies = {
            "0": {"cik_str": 420, "ticker": "DEMO", "title": "Lab Signal Inc."},
            "1": {"cik_str": 420, "ticker": "DEMO.A", "title": "Lab Signal Inc."},
            "2": {"cik_str": 421, "ticker": "DEM", "title": "Lab Signal Holdings"},
        }
        self.save("company_tickers.json", self.companies)
        self.original = ("0000001000-22-000007", "10-K", "2022-03-01", "a.htm")
        self.amendment = ("0000001000-22-000019", "10-K/A", "2022-04-03", "a-amend.htm")
        self.manifest = {"name": HIST, "filingFrom": "2020-01-02", "filingTo": "2022-04-03"}
        self.root = {"cik": CIK, "name": "LAB SIGNAL INC", "filings": {
            "files": [self.manifest], "recent": page(
                ("0000001000-23-000333", "10-K", "2023-03-01", "new.htm"), self.amendment)}}
        self.save(f"CIK{CIK}.json", self.root)
        self.save(HIST, page(self.original, self.amendment))

    def save(self, name, data):
        (self.folder / name).write_text(json.dumps(data), encoding="utf-8")

    def run_cli(self, *args, snapshot=True, code=0):
        mode = ["--snapshot", str(self.folder)] if snapshot else []
        result = subprocess.run([sys.executable, "-B", str(SCRIPT), *mode, *args], capture_output=True, text=True)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return json.loads(result.stdout or result.stderr)

    def test_name_traverses_history_filters_deduplicates_and_identifies_unread_original(self):
        result = self.run_cli("--name", "Lab Signal Inc", "--as-of", "2022-04-30", "--forms", "10-K,10-K/A")
        self.assertEqual(result["status"], "index_searched")
        self.assertEqual(result["cik"], CIK)
        self.assertEqual(result["matched_count"], 2)
        self.assertEqual(len(result["pages_attempted"]), 2)
        self.assertEqual([r["amendment"] for r in result["filings"]], [True, False])
        row = result["filings"][1]
        self.assertTrue(row["source_index"].endswith(HIST))
        self.assertEqual(row["reading_status"], "metadata_only")
        self.assertEqual(row["document_url"], "https://www.sec.gov/Archives/edgar/data/420/000000100022000007/a.htm")
        self.assertTrue(row["index_url"].endswith("/0000001000-22-000007-index.htm"))

    def test_exact_symbols_and_name_collisions_remain_distinguishable(self):
        self.assertEqual(self.run_cli("--name", "demo.a", "--as-of", "2023-01-01")["cik"], CIK)
        self.companies["3"] = {"cik_str": 422, "ticker": "ZZZ", "title": "DEMO"}
        self.save("company_tickers.json", self.companies)
        for name, count in (("DEMO", 2), ("Lab Signal", 2), ("holdings", 1), ("Other", 0)):
            with self.subTest(name=name):
                result = self.run_cli("--name", name, "--as-of", "2023-01-01")
                self.assertEqual(result["status"], "identity_unresolved")
                self.assertEqual(result["candidate_count"], count)
                self.assertFalse(result["filings"])

    def test_cutoff_and_limit_keep_amendment_separate(self):
        args = ("--cik", "420", "--since", "2022-03-01")
        early = self.run_cli(*args, "--as-of", "2022-03-01")
        self.assertEqual([f["form"] for f in early["filings"]], ["10-K"])
        amended = self.run_cli(*args, "--as-of", "2022-04-03", "--limit", "1")
        self.assertEqual(amended["matched_count"], 2)
        self.assertTrue(amended["truncated"])
        self.assertTrue(amended["filings"][0]["amendment"])
        original = self.run_cli(*args, "--as-of", "2022-04-03", "--forms", "10-K")
        self.assertEqual(original["matched_count"], 1)

    def test_missing_history_reports_partial_only_when_window_overlaps(self):
        (self.folder / HIST).unlink()
        partial = self.run_cli("--cik", "420", "--as-of", "2023-05-01", code=2)
        self.assertEqual(partial["status"], "partial")
        self.assertTrue(partial["issues"][0]["url"].endswith(HIST))
        complete = self.run_cli("--cik", "420", "--since", "2023-01-01", "--as-of", "2023-05-01")
        self.assertEqual(complete["status"], "index_searched")
        self.assertEqual(len(complete["pages_attempted"]), 1)

    def test_mismatched_identity_and_damaged_manifests_do_not_claim_coverage(self):
        self.root["cik"] = "421"
        self.save(f"CIK{CIK}.json", self.root)
        self.assertEqual(self.run_cli("--cik", "420", "--as-of", "2023-05-01", code=2)["status"], "index_unavailable")
        self.root["cik"] = CIK
        self.manifest["name"] = "../elsewhere.json"
        self.save(f"CIK{CIK}.json", self.root)
        self.assertEqual(self.run_cli("--cik", "420", "--as-of", "2023-05-01", code=2)["status"], "partial")

    def test_plan_is_offline_and_invalid_inputs_are_actionable(self):
        plan = self.run_cli("--name", "示例", "--as-of", "2024-01-31", snapshot=False)
        self.assertEqual(plan["status"], "plan_only")
        self.assertTrue(all("示例" in route["query"] for route in plan["routes"]))
        for args in (("--cik", "0", "--as-of", "2024-01-01"),
                     ("--name", "demo", "--as-of", "2024-02-30"),
                     ("--name", "demo", "--since", "2024-02-05", "--as-of", "2024-02-01")):
            self.assertEqual(self.run_cli(*args, code=2)["status"], "error")


if __name__ == "__main__":
    unittest.main()
