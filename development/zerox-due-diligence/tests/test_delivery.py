"""以合成台账复核完整交付、旧稿保护、补证优先级与评分边界。"""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(os.environ.get("zerox_dd_root", Path(__file__).resolve().parents[3] / "zerox-due-diligence"))
sys.path.insert(0, str(ROOT / "scripts"))
import test_reader_report as fixtures
from common import CONTRACT, CORE_MODULES, InputError, dumps, read_project, record, save_project
from check_report import check
from reader_report import build
from scoring import project_score


class DeliveryTests(unittest.TestCase):
    def test_verified_project_preflight_and_failed_rebuild_preserves_outputs(self):
        fixture = fixtures.ReaderReportTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        project, cfg, data = fixture.project, fixture.cfg, fixture.data
        ts = "2026-10-20T12:00:00+00:00"
        data["entity-map"][0].update(registration_id="TEST-01", identity_status="resolved", listing_status="unlisted",
                                     evidence_ids=["E-0001"])
        data["claim-register"].append(record("claim-register", {
            "claim_id": "C-0001", "statement": "合成企业收入为十万元", "label": "【数据】",
            "entity_id": cfg["target_id"], "module": "12", "materiality": "critical",
            "verification": "verified", "confidence": "high", "attribute": "actual",
            "numeric": True, "scope": "standalone"}))
        data["claim-evidence"].append(record("claim-evidence", {
            "link_id": "CE-0001", "claim_id": "C-0001", "evidence_id": "E-0001",
            "relation": "supports", "applicable_scope": "合成单体收入"}))
        cfg.update(purpose="company_research", purpose_status="confirmed", report_status="complete",
                   last_refresh_at=ts, identity_status="resolved", listing_trigger="not_triggered",
                   control_chain_checked=True, control_evidence_ids=["E-0001"], research_gate="not_applicable",
                   key_questions=[dict(kq_id="KQ-01", question="合成单体年收入是多少？", why_it_matters="判断规模",
                                       sub_questions=[], claim_ids=["C-0001"], status="answered", answer="十万元")],
                   completion_review=dict(scope="核对收入", key_claim_ids=["C-0001"], gap_assessments=[], reviewed_at=ts))
        for code, scope in cfg["module_scope"].items():
            if code in CORE_MODULES:
                scope.update(status="applicable")
                (project / "modules" / f"{code}-demo.md").write_text("合成范围核对 [E-0001]")
            else:
                scope.update(status="deferred", reason="合成回归未展开")
        for name in ("request-list.md", "interview-outline.md"):
            (project / name).write_text("未要求额外访谈或材料")
        save_project(project, cfg, data)
        output = project / "reports/complete.html"
        build(project, output, content=fixture.content)
        self.assertEqual(check(project, output, mode="completed")["errors"], [])
        previous = {path: path.read_bytes() for path in output.parent.iterdir()}
        cfg["key_questions"][0]["status"] = "unanswerable"
        (project / "project-config.json").write_text(dumps(cfg))
        with self.assertRaisesRegex(InputError, "KQ-01"):
            build(project, output, content=fixture.content, overwrite=True)
        self.assertEqual(previous, {path: path.read_bytes() for path in output.parent.iterdir()})

    def test_quick_workpaper_keeps_estimation_and_evidence_trail(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder) / "project"
            shutil.copytree(ROOT / "examples/branch-tea", project)
            cfg, data = read_project(project)
            cfg["depth"] = "Quick"
            (project / "project-config.json").write_text(dumps(cfg))
            output = project / "reports/quick.html"
            build(project, output, content=json.loads((project / "report-content.json").read_text()))
            result = check(project, output)
            self.assertEqual(result["errors"], [])
            self.assertEqual(result["key_questions"][1]["supports"], ["E-0005", "E-0006"])
            self.assertEqual(result["key_questions"][3]["open_gaps"], ["G-0001"])
            audit = output.with_name("quick-audit.md").read_text()
            self.assertIn(data["claim-register"][1]["assumptions"], audit)
            self.assertIn(data["claim-register"][1]["counterevidence"], audit)
            self.assertIn("480", audit)

    def test_explicit_blocking_gap_suppresses_otherwise_publishable_score(self):
        cfg, data = read_project(ROOT / "examples/branch-tea")
        rules = CONTRACT["scoring"]["purposes"]["supplier"]
        cfg.update(purpose="supplier", scoring_enabled=True, scoring_override={
            "weights": rules["weights"], "critical_dimensions": rules["critical_dimensions"], "reason": "模拟采购"})
        for i, (dim, weight) in enumerate(rules["weights"].items(), 1):
            data["scorecard"].append(record("scorecard", {
                "score_id": f"SC-{i:04d}", "purpose": "supplier", "dimension": dim, "weight": weight,
                "score": 3, "applicability": "applicable", "reason": "测试", "anchor": "模拟满足本项要求",
                "coverage_status": "sufficient", "confidence": "high", "evidence_ids": ["E-0001"]}))
        data["gap-register"][0]["materiality"] = "major"
        self.assertIsNone(project_score(cfg, data)["overall_score"])
        cfg["completion_review"]["gap_assessments"][0]["disposition"] = "non_blocking"
        self.assertEqual(project_score(cfg, data)["overall_score"], 3)

    def test_current_report_without_snapshot_is_draft_only(self):
        fixture = fixtures.ReaderReportTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        project = fixture.project
        path = project / "reports/legacy.html"
        build(project, path, content=fixture.content)
        original = path.read_text()
        start = original.index('id="report-data">') + len('id="report-data">')
        end = original.index("</script>", start)
        payload = json.loads(original[start:end])
        for missing, message in (("inputs_sha256", "研究输入校验值"), ("audit_snapshot", "底稿校验值")):
            with self.subTest(missing=missing):
                if missing == "inputs_sha256":
                    del payload["audit_snapshot"][missing]
                else:
                    del payload[missing]
                path.write_text(original[:start] + json.dumps(payload) + original[end:])
                draft = check(project, path)
                self.assertFalse(draft["errors"])
                self.assertTrue(any(message in line for line in draft["warnings"]))
                completed = check(project, path, mode="completed")
                self.assertTrue(any(message in line for line in completed["errors"]))

    def test_unverified_financial_input_warns_in_draft_blocks_completion(self):
        fixture = fixtures.ReaderReportTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        project = fixture.project
        path = project / "financial-input.json"
        item = json.loads(path.read_text())
        item.update(entity_id=fixture.cfg["target_id"], period_start="2025-01-01",
                    period_end="2025-12-31", days=365, currency="CNY", unit="万元", accounting_basis="测试口径",
                    source_ids=["S-0001"], values={"revenue": 10}, input_evidence={"revenue": ["E-0001"]})
        path.write_text(dumps(item))
        cfg, data = read_project(project)
        data["source-register"][0]["authenticity"] = "pending"
        save_project(project, cfg, data)
        draft = check(project)
        self.assertFalse(draft["errors"])
        self.assertTrue(any("财务输入 revenue" in line and "验真" in line for line in draft["warnings"]))
        completed = check(project, mode="completed")
        self.assertTrue(any("财务输入 revenue" in line and "验真" in line for line in completed["errors"]))
