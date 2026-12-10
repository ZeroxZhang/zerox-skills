"""年度收入披露块、内容版本 1.3 迁移与估算模型标签的回归检查；仅使用临时目录中的合成资料。"""
import copy
import re
import sys
import os
import tempfile
import unittest
from pathlib import Path

ROOT = Path(os.environ.get("zerox_dd_root", Path(__file__).resolve().parents[3] / "zerox-due-diligence"))
sys.path.insert(0, str(ROOT / "scripts"))

from common import InputError, csv_text, dumps, load_json, read_project, record  # noqa: E402
from check_html_report import inspect_html  # noqa: E402
from check_report import check  # noqa: E402
from init_project import initialize  # noqa: E402
from reader_report import build  # noqa: E402
from report_html import render  # noqa: E402
from report_model import validate_content  # noqa: E402
from triangulate import load_estimates, triangulate  # noqa: E402


class RevenueDisclosureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="zerox-revenue-test-")
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name) / "synthetic-revenue"
        initialize(self.project, target="合成测试企业", as_of="2026-10-20", timezone="UTC")
        cfg, data = read_project(self.project)
        sources, evidence = [], []
        for index in (1, 2):
            sources.append(record("source-register", {
                "source_id": f"S-{index:04d}", "title": f"合成资料{index}", "source_type": "other",
                "publisher": "独立测试", "published_date": "2026-01-15", "accessed_date": "2026-10-20",
                "locator": f"https://example.invalid/synthetic-{index}", "grade": "D",
                "origin_group": f"synthetic-fixture-{index}", "access_status": "full_text",
                "authenticity": "checked", "authorization": "仅测试，无真实商业资料", "time_scope": "as_of"}))
            evidence.append(record("evidence-ledger", {
                "evidence_id": f"E-{index:04d}", "source_id": f"S-{index:04d}", "entity_id": cfg["target_id"],
                "module": "12", "locator": f"合成资料第 {index} 行", "excerpt": "仅用于验证报告处理逻辑。",
                "period_start": "2025-01-01", "period_end": "2025-12-31", "geography": "测试地区",
                "currency": "CNY", "unit": "家" if index == 1 else "万元", "accounting_basis": "测试口径", "scope": "standalone",
                "attribute": "actual", "numeric": True, "value": 10 * index, "limitations": "完全合成的测试数据"}))
        evidence.append(record("evidence-ledger", {
            "evidence_id": "E-0003", "source_id": "S-0001", "entity_id": cfg["target_id"], "module": "12",
            "locator": "合成资料第 3 行", "excerpt": "仅用于验证预测属性的处理。", "period_start": "2027-01-01",
            "period_end": "2027-12-31", "geography": "测试地区", "currency": "CNY", "unit": "万元",
            "accounting_basis": "测试口径", "scope": "standalone", "attribute": "forecast", "numeric": True,
            "value": 30, "limitations": "完全合成的测试数据"}))
        claims = [record("claim-register", {
            "claim_id": "C-0001", "statement": "合成测试营业收入估算", "label": "【推断】", "entity_id": cfg["target_id"],
            "module": "12", "materiality": "major", "verification": "pending", "confidence": "low",
            "attribute": "estimate", "numeric": True, "scope": "standalone", "assumptions": "测试经营假设"})]
        links = [record("claim-evidence", {
            "link_id": f"CE-{index:04d}", "claim_id": "C-0001", "evidence_id": f"E-{index:04d}",
            "relation": "supports", "applicable_scope": "合成单体", "bridge": "按模型公式及测试情景折算"})
                 for index in (1, 2)]
        for table, rows in (("source-register", sources), ("evidence-ledger", evidence),
                            ("claim-register", claims), ("claim-evidence", links)):
            (self.project / f"{table}.csv").write_text(csv_text(table, rows), encoding="utf-8")
        self.cfg, self.data = read_project(self.project)
        self.target = self.cfg["target_id"]
        self.content = {
            "version": "1.3", "title": "合成企业研究报告", "subtitle": "用于检验年度收入披露",
            "language": "zh-CN", "summary": "有条件的综合判断。[E-0001]", "scope_note": "本报告仅为合成测试。",
            "sections": [{
                "id": "company-business", "title": "公司与业务怎样运转", "blocks": [
                    self.explanation("identity", "这是一家仅供测试的服务企业。"),
                    self.explanation("history_team", "测试企业由合成团队创办。"),
                    self.explanation("offering", "它向客户提供合成的数据整理服务。"),
                    self.explanation("customers_markets", "使用和付款均由测试客户负责。"),
                    self.explanation("transaction_flow", "客户委托整理，企业交付结果后收款。"),
                    self.explanation("operating_model", "合成团队自行执行整理与交付。"),
                    self.explanation("revenue_costs", "收入来自整理服务费，主要成本为团队人工。"),
                    self.explanation("financial_performance", "仅有合成收入测试值，利润率没有资料。"),
                    self.explanation("differentiation", "服务按测试客户需求调整。"),
                    self.explanation("marketing", "合成企业通过演示接触客户。"),
                    self.explanation("competition", "测试企业与另一合成服务商面向相同需求。"),
                    self.revenue(),
                    {"type": "timeline", "title": "合成企业发展", "purpose": "company_history", "items": [
                        {"date": "2024 年", "title": "创立", "text": "合成企业开始提供测试服务。",
                         "status": "completed", "evidence_ids": ["E-0001"]},
                        {"date": "2025 年", "title": "扩展", "text": "合成企业增加资料整理服务。",
                         "status": "completed", "evidence_ids": ["E-0001"]}]},
                    {"type": "process", "purpose": "business_model", "title": "合成业务", "items": [
                        {"title": "客户提出需求", "text": "客户委托整理合成资料。", "basis": "evidence", "evidence_ids": ["E-0001"]},
                        {"title": "交付并收款", "text": "企业交付结果，客户付款。", "basis": "evidence", "evidence_ids": ["E-0001"]}]},
                ]}],
        }

    def explanation(self, topic, text):
        return {"type": "explanation", "topic": topic, "title": topic, "text": text, "status": "supported",
                "evidence_ids": ["E-0001"], "limitations": ""}

    def revenue(self, rows=None, **changes):
        block = {"type": "revenue", "title": "合成企业年度收入披露", "entity_id": self.target, "scope": "standalone",
                 "unit": "万元", "currency": "CNY", "basis_note": "合成测试口径：单体、自然年、不含税。",
                 "rows": [self.actual_row()] if rows is None else rows, "gap_id": None, "note": "仅用于验证披露块。"}
        block.update(changes)
        return block

    @staticmethod
    def actual_row(**changes):
        row = {"period": "2025", "kind": "actual", "value": 20, "evidence_ids": ["E-0002"], "note": "合成披露数值。"}
        row.update(changes)
        return row

    def estimate_row(self, **changes):
        row = {"period": "2024", "kind": "estimate", "low": 90, "high": 110, "central": 100, "confidence": "low",
               "estimate_id": "EST-01", "evidence_ids": ["E-0001"], "note": "两种合成方法的重叠区间。"}
        row.update(changes)
        return row

    def estimate_spec(self):
        def item(low, base, high, unit, basis, ids, rationale):
            return {"low": low, "base": base, "high": high, "unit": unit, "basis": basis, "evidence_ids": ids,
                    "rationale": rationale}
        return {"estimate_id": "EST-01", "metric": "2024年营业收入", "entity_id": self.target, "scope": "standalone",
                "period": "2024-01-01/2024-12-31", "unit": "万元", "purpose": "合成测试", "claim_id": "C-0001",
                "metric_type": "annual_revenue", "currency": "CNY",
                "methods": [
                    {"method_id": "M1", "name": "门店法", "model": "bottom_up", "formula": "stores * output", "inputs": {
                        "stores": item(10, 10, 10, "家", "evidence", ["E-0001"], "合成证据"),
                        "output": item(9, 10, 11, "万元/家", "assumption", [], "合成假设")},
                     "limitations": "合成方法局限"},
                    {"method_id": "M2", "name": "人效法", "model": "headcount", "formula": "staff * productivity", "inputs": {
                        "staff": item(50, 50, 50, "人", "evidence", ["E-0002"], "合成证据"),
                        "productivity": item(1.8, 2, 2.2, "万元/人", "assumption", [], "合成假设")},
                     "limitations": "合成方法局限"}]}

    def write_estimate(self, spec=None):
        path = self.project / "estimates" / "EST-01.json"
        path.write_text(dumps(spec or self.estimate_spec()), encoding="utf-8")
        return load_estimates(self.project, self.cfg, self.data)

    def content_with_revenue(self, block):
        content = copy.deepcopy(self.content)
        content["sections"][0]["blocks"] = [b for b in content["sections"][0]["blocks"] if b["type"] != "revenue"]
        content["sections"][0]["blocks"].insert(11, block)
        return content

    def content_without_revenue(self):
        content = copy.deepcopy(self.content)
        content["sections"][0]["blocks"] = [b for b in content["sections"][0]["blocks"] if b["type"] != "revenue"]
        return content

    def validate(self, content, estimates=None):
        return validate_content(content, self.cfg, self.data, estimates)

    def financial(self, content, status):
        block = next(b for b in content["sections"][0]["blocks"] if b.get("topic") == "financial_performance")
        block["status"] = status
        if status != "supported":
            block["limitations"] = "合成测试：利润率未知。"

    def write_html(self, content, estimates=None):
        output = self.project / "reports/report.html"
        output.parent.mkdir(exist_ok=True)
        output.write_text(self.render(content, estimates), encoding="utf-8")
        output.with_name("report-audit.md").write_text("合成测试底稿", encoding="utf-8")
        return output

    def render(self, content, estimates=None):
        return render(content, self.cfg, self.data, "report-audit.md", estimates=estimates)[0]

    # 结构与口径
    def test_report_requires_exactly_one_revenue_block_beside_financial_explanation(self):
        result = self.validate(self.content)
        self.assertEqual(result["reader_coverage"]["revenue_disclosure"]["status"], "disclosed")
        with self.assertRaisesRegex(InputError, "缺少年度收入披露块"):
            self.validate(self.content_without_revenue())
        doubled = copy.deepcopy(self.content)
        doubled["sections"][0]["blocks"].append(self.revenue())
        with self.assertRaisesRegex(InputError, "只能有一个"):
            self.validate(doubled)
        elsewhere = copy.deepcopy(self.content)
        elsewhere["sections"].append({"id": "appendix-finance", "title": "补充财务", "blocks": [elsewhere["sections"][0]["blocks"].pop(11)]})
        with self.assertRaisesRegex(InputError, "同一章节"):
            self.validate(elsewhere)

    def test_revenue_entity_scope_and_period_rules(self):
        for changes, message in (
                ({"entity_id": "industry"}, "收入主体"), ({"scope": "brand"}, "scope"), ({"unit": ""}, "unit")):
            with self.subTest(changes=changes), self.assertRaisesRegex(InputError, message):
                self.validate(self.content_with_revenue(self.revenue(**changes)))
        self.data["entity-map"][0]["entity_type"] = "brand"
        with self.assertRaisesRegex(InputError, "品牌和自然人不是收入主体"):
            self.validate(self.content)
        self.data["entity-map"][0]["entity_type"] = "legal_entity"
        for row, message in ((self.actual_row(period="2026"), "尚未结束"),
                             (self.actual_row(period="上半年"), "会计年度"),
                             (self.actual_row(value=-1), "不能为负"),
                             (self.actual_row(evidence_ids=["E-0003"]), "预测")):
            with self.subTest(row=row), self.assertRaisesRegex(InputError, message):
                self.validate(self.content_with_revenue(self.revenue(rows=[row])))
        with self.assertRaisesRegex(InputError, "期间重复"):
            self.validate(self.content_with_revenue(self.revenue(rows=[self.actual_row(), self.actual_row()])))

    def test_actual_revenue_requires_same_entity_and_scope_evidence(self):
        self.data["evidence-ledger"][1]["scope"] = "consolidated"
        with self.assertRaisesRegex(InputError, "其他主体或范围"):
            self.validate(self.content)
        self.data["evidence-ledger"][1]["scope"] = "standalone"
        self.assertEqual(self.validate(self.content)["reader_coverage"]["revenue_disclosure"]["rows"], 1)

    def test_direct_rows_require_matching_amount_currency_unit_and_annual_period(self):
        for kind in ("actual", "company_claim"):
            for changes in ({"value": 9999999}, {"evidence_ids": ["E-0001"], "value": 10}, {"period": "2024"}):
                with self.subTest(kind=kind, changes=changes), self.assertRaisesRegex(InputError, "数值证据"):
                    self.validate(self.content_with_revenue(self.revenue(rows=[self.actual_row(kind=kind, **changes)])))
        with self.assertRaisesRegex(InputError, "数值证据"):
            self.validate(self.content_with_revenue(self.revenue(currency="USD")))
        report = self.content_with_revenue(self.revenue(rows=[self.actual_row(value=200000)], unit="元"))
        self.assertEqual(self.validate(report)["reader_coverage"]["revenue_disclosure"]["status"], "disclosed")
        for incomplete in ("2025 Q1", "2025上半年", "2025-01-01/2025-03-31"):
            with self.subTest(incomplete=incomplete), self.assertRaisesRegex(InputError, "完整会计年度"):
                self.validate(self.content_with_revenue(self.revenue(rows=[self.actual_row(period=incomplete)])))

    def test_off_calendar_year_and_duplicate_period_labels(self):
        source = self.data["evidence-ledger"][1]
        source.update(period_start="2025-04-01", period_end="2026-03-31")
        row = self.actual_row(period="2025-04-01/2026-03-31")
        self.assertEqual(self.validate(self.content_with_revenue(self.revenue(rows=[row])))["reader_coverage"]
                         ["revenue_disclosure"]["status"], "disclosed")
        with self.assertRaisesRegex(InputError, "期间重复"):
            self.validate(self.content_with_revenue(self.revenue(rows=[row, self.actual_row(period="FY2026")])))
        self.cfg["as_of_date"] = "2026-03-30"
        with self.assertRaisesRegex(InputError, "尚未结束"):
            self.validate(self.content_with_revenue(self.revenue(rows=[row])))

    def test_estimates_identify_the_metric_currency_claim_and_full_year(self):
        report = self.content_with_revenue(self.revenue(rows=[self.estimate_row()]))
        estimates, _, _ = self.write_estimate()
        self.data["claim-register"][0]["confidence"] = "high"
        with self.assertRaisesRegex(InputError, "置信度高于估算底稿"):
            self.validate(report, estimates)
        self.data["claim-register"][0]["confidence"] = "low"
        for changes, message in (({"currency": "USD"}, "currency"), ({"claim_id": None}, "claim_id"),
                                 ({"period": "2024-01-01/2024-03-31"}, "完整会计年度")):
            spec = self.estimate_spec()
            spec.update(changes)
            estimates, errors, _ = self.write_estimate(spec)
            self.assertFalse(errors, errors)
            with self.subTest(changes=changes), self.assertRaisesRegex(InputError, message):
                self.validate(report, estimates)
        spec = self.estimate_spec()
        spec.pop("metric_type")
        spec["metric"] = "年度 GMV"
        estimates, errors, _ = self.write_estimate(spec)
        self.assertFalse(errors, errors)
        with self.assertRaisesRegex(InputError, "metric_type"):
            self.validate(report, estimates)

    def test_brand_revenue_belongs_to_verified_operator(self):
        example = ROOT / "examples/branch-tea"
        cfg, data = read_project(example)
        content = load_json(example / "report-content.json")
        estimates, errors, _ = load_estimates(example, cfg, data)
        self.assertFalse(errors, errors)
        block = next(b for section in content["sections"] for b in section["blocks"] if b["type"] == "revenue")
        block["entity_id"] = "ENT-0003"  # 已登记的商标权利人
        with self.assertRaisesRegex(InputError, "已核实的经营主体"):
            validate_content(content, cfg, data, estimates)
        data["entity-relations"] = []
        block.update(entity_id=cfg["target_id"], rows=[], gap_id="G-0001")
        data["gap-register"][0]["entity_id"] = cfg["target_id"]
        result = validate_content(content, cfg, data, estimates)
        self.assertEqual(result["reader_coverage"]["revenue_disclosure"]["status"], "unavailable")

    def test_financial_explanation_must_follow_revenue_status(self):
        content = copy.deepcopy(self.content)
        self.financial(content, "unknown")
        with self.assertRaisesRegex(InputError, "不能标为 unknown"):
            self.validate(content)
        gap = record("gap-register", {"gap_id": "G-0001", "needed": "最近三年营业收入", "module": "12",
                                       "entity_id": self.target, "reason": "not_disclosed", "materiality": "critical",
                                       "acquisition_path": "向企业索取", "priority": "P0", "owner_role": "研究负责人",
                                       "status": "open"})
        (self.project / "gap-register.csv").write_text(csv_text("gap-register", [gap]), encoding="utf-8")
        self.cfg, self.data = read_project(self.project)
        unavailable = self.content_with_revenue(self.revenue(rows=[], gap_id="G-0001"))
        self.financial(unavailable, "supported")
        with self.assertRaisesRegex(InputError, "不能标为 supported"):
            self.validate(unavailable)
        self.financial(unavailable, "partial")
        result = self.validate(unavailable)
        self.assertEqual(result["reader_coverage"]["revenue_disclosure"]["status"], "unavailable")
        self.assertTrue(any("年度收入未能披露" in warning for warning in result["warnings"]))

    def test_unavailable_revenue_needs_open_gap_and_blocks_completion(self):
        for changes, message in (({"rows": []}, "开放缺口"), ({"rows": [], "gap_id": "G-9999"}, "缺口不存在")):
            with self.subTest(changes=changes), self.assertRaisesRegex(InputError, message):
                self.validate(self.content_with_revenue(self.revenue(**changes)))
        self.data["evidence-ledger"][1].update(period_start="2020-01-01", period_end="2020-12-31")
        stale = self.content_with_revenue(self.revenue(rows=[self.actual_row(period="2020")]))
        with self.assertRaisesRegex(InputError, "最近 3 个完整会计年度没有可披露的年度收入"):
            self.validate(stale)
        gap = record("gap-register", {"gap_id": "G-0001", "needed": "最近三年营业收入", "module": "12",
                                       "entity_id": self.target, "reason": "not_disclosed", "materiality": "critical",
                                       "acquisition_path": "向企业索取", "priority": "P0", "owner_role": "研究负责人",
                                       "status": "open"})
        (self.project / "gap-register.csv").write_text(csv_text("gap-register", [gap]), encoding="utf-8")
        self.cfg, self.data = read_project(self.project)
        unavailable = self.content_with_revenue(self.revenue(rows=[], gap_id="G-0001"))
        self.financial(unavailable, "partial")
        result = self.validate(unavailable)
        self.assertEqual(result["reader_coverage"]["revenue_disclosure"]["status"], "unavailable")
        self.data["gap-register"][0]["status"] = "closed"
        with self.assertRaisesRegex(InputError, "已关闭"):
            self.validate(self.content_with_revenue(self.revenue(rows=[], gap_id="G-0001")))

    def test_unavailable_revenue_cannot_pass_completed_check(self):
        gap = record("gap-register", {"gap_id": "G-0001", "needed": "最近三年营业收入", "module": "12",
                                       "entity_id": self.target, "reason": "not_disclosed", "materiality": "critical",
                                       "acquisition_path": "向企业索取", "priority": "P0", "owner_role": "研究负责人",
                                       "status": "open"})
        (self.project / "gap-register.csv").write_text(csv_text("gap-register", [gap]), encoding="utf-8")
        self.cfg, self.data = read_project(self.project)
        content = self.content_with_revenue(self.revenue(rows=[], gap_id="G-0001"))
        self.financial(content, "partial")
        output = self.write_html(content)
        _, draft_errors, _ = inspect_html(output, self.cfg, self.data)
        self.assertEqual(draft_errors, [])
        _, errors, _ = inspect_html(output, self.cfg, self.data, require_current=True)
        self.assertTrue(any("完成态报告必须披露" in error for error in errors), errors)
        document = self.render(content)
        self.assertIn("营业收入未能取得或估算", document)
        self.assertIn("unavailable", document)
        checked = check(self.project, output, mode="completed")
        self.assertEqual(checked["revenue_disclosure"]["status"], "unavailable")
        self.assertTrue(any("完成态报告必须披露" in error for error in checked["errors"]))

    # 估算行
    def test_estimate_row_must_match_estimate_workpaper(self):
        estimates, errors, _ = self.write_estimate()
        self.assertEqual(errors, [])
        content = self.content_with_revenue(self.revenue(rows=[self.estimate_row()]))
        self.assertEqual(self.validate(content, estimates)["reader_coverage"]["revenue_disclosure"]["latest_period"], "2024")
        for changes, message in (({"low": 95}, "须与 EST-01 的结果一致"), ({"high": 120}, "须与 EST-01 的结果一致"),
                                 ({"confidence": "high"}, "置信度"), ({"central": 101}, "中枢"),
                                 ({"estimate_id": "EST-02"}, "不存在"), ({"evidence_ids": ["E-0003"]}, "未使用的证据")):
            with self.subTest(changes=changes), self.assertRaisesRegex(InputError, message):
                self.validate(self.content_with_revenue(self.revenue(rows=[self.estimate_row(**changes)])), estimates)
        with self.assertRaisesRegex(InputError, "单位"):
            self.validate(self.content_with_revenue(self.revenue(rows=[self.estimate_row()], unit="亿元")), estimates)
        with self.assertRaisesRegex(InputError, "不是同一会计年度"):
            self.validate(self.content_with_revenue(self.revenue(rows=[self.estimate_row(period="2023")])), estimates)
        result = self.validate(content)
        self.assertTrue(any("未提供估算底稿" in warning for warning in result["warnings"]))
        self.assertEqual(result["reader_coverage"]["revenue_disclosure"]["status"], "disclosed")

    def test_insufficient_estimate_cannot_be_disclosed_but_divergent_uses_method_envelope(self):
        spec = self.estimate_spec()
        spec["methods"] = spec["methods"][:1]
        estimates, _, _ = self.write_estimate(spec)
        with self.assertRaisesRegex(InputError, "独立方法不足"):
            self.validate(self.content_with_revenue(self.revenue(rows=[self.estimate_row()])), estimates)
        spec = self.estimate_spec()
        spec["methods"][1]["inputs"]["productivity"].update(low=4, base=4.5, high=5)
        estimates, _, _ = self.write_estimate(spec)
        self.assertEqual(estimates["EST-01"]["status"], "divergent")
        divergent = self.estimate_row(low=90, high=250)
        divergent.pop("central")
        block = self.revenue(rows=[divergent])
        result = self.validate(self.content_with_revenue(block), estimates)
        self.assertEqual(result["reader_coverage"]["revenue_disclosure"]["status"], "disclosed")
        html = self.render(self.content_with_revenue(block), estimates)
        self.assertIn("各方法区间的外包络，无共同区间", html)
        self.assertIn("90–110 万元", html)
        self.assertIn("200–250 万元", html)
        with self.assertRaisesRegex(InputError, "没有中枢"):
            self.validate(self.content_with_revenue(self.revenue(rows=[self.estimate_row(low=90, high=250)])), estimates)

    # 渲染、构建与检查
    def test_build_renders_revenue_panel_and_reports_status(self):
        estimates, _, _ = self.write_estimate()
        content = self.content_with_revenue(self.revenue(rows=[self.actual_row(), self.estimate_row()]))
        output = self.project / "reports/report.html"
        result = build(self.project, output, content=content)
        self.assertEqual(result["reader_coverage"]["revenue_disclosure"]["status"], "disclosed")
        document = output.read_text(encoding="utf-8")
        self.assertIn('id="revenue-disclosure"', document)
        self.assertIn('<th scope="row">2025</th>', document)
        self.assertIn("20<span>万元</span>", document)
        self.assertIn("90–110<span>万元</span>", document)
        self.assertIn("中枢约 100", document)
        self.assertIn("估算【推断】", document)
        self.assertIn("估算底稿 EST-01", document)
        self.assertEqual(document.count('class="revenue-disclosure'), 1)
        checked = check(self.project, output)
        self.assertEqual(checked["revenue_disclosure"]["rows"], 2)
        self.assertFalse(any("年度收入" in error for error in checked["errors"]))
        self.assertIn("2种独立方法", output.with_name("report-audit.md").read_text(encoding="utf-8"))

    def test_build_rejects_revenue_row_that_disagrees_with_estimate_numbers(self):
        estimates, _, _ = self.write_estimate()
        output = self.project / "reports/report.html"
        with self.assertRaisesRegex(InputError, "须与 EST-01 的结果一致"):
            build(self.project, output, content=self.content_with_revenue(self.revenue(rows=[self.estimate_row(low=1)])))
        self.assertFalse(output.exists())

    def test_html_checker_rejects_edited_revenue_panel(self):
        estimates, _, _ = self.write_estimate()
        output = self.write_html(self.content, estimates)
        _, errors, _ = inspect_html(output, self.cfg, self.data, estimates=estimates)
        self.assertEqual(errors, [])
        changed = output.read_text(encoding="utf-8").replace("年度收入披露</span>", "年度收入披改</span>", 1)
        self.assertNotEqual(changed, output.read_text(encoding="utf-8"))
        output.write_text(changed, encoding="utf-8")
        _, errors, _ = inspect_html(output, self.cfg, self.data, estimates=estimates)
        self.assertTrue(any("可见正文或图形" in error for error in errors), errors)

    # 版本迁移
    def test_version_12_content_remains_draft_readable_but_cannot_build_or_complete(self):
        content = self.content_without_revenue()
        content["version"] = "1.2"
        result = self.validate(content)
        self.assertEqual(result["reader_coverage"]["revenue_disclosure"]["status"], "legacy_unchecked")
        self.assertTrue(any("1.2 阅读稿没有年度收入披露块" in warning for warning in result["warnings"]))
        output = self.write_html(content)
        _, errors, warnings = inspect_html(output, self.cfg, self.data)
        self.assertEqual(errors, [])
        self.assertTrue(any("1.2 阅读稿没有年度收入披露块" in warning for warning in warnings))
        _, errors, _ = inspect_html(output, self.cfg, self.data, require_current=True)
        self.assertTrue(any("完成态报告必须使用 1.3" in error for error in errors))
        with self.assertRaisesRegex(InputError, "version=1.3"):
            build(self.project, self.project / "reports/new.html", content=content)
        content["sections"][0]["blocks"].insert(11, self.revenue())
        with self.assertRaisesRegex(InputError, "需要 version=1.3"):
            self.validate(content)


if __name__ == "__main__":
    unittest.main()
