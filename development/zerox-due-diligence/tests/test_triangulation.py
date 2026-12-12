"""估算判定、证据边界和可复算底稿的回归检查。"""
import copy
import itertools
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(os.environ.get("zerox_dd_root", Path(__file__).resolve().parents[3] / "zerox-due-diligence"))
sys.path.insert(0, str(ROOT / "scripts"))
from common import CONTRACT, InputError, dumps
from triangulate import evaluate, load_estimates, triangulate
from build_audit_report import estimate_audit


def fixture():
    data = {name: [] for name in CONTRACT["tables"]}
    data["entity-map"] = [{"entity_id": "ENT-0001", "entity_type": "brand"},
                          {"entity_id": "ENT-0002", "entity_type": "legal_entity"}]
    for i in range(1, 5):
        data["source-register"].append({"source_id": f"S-{i:04}", "origin_group": f"ORIGIN-{i}"})
        data["evidence-ledger"].append({"evidence_id": f"E-{i:04}", "source_id": f"S-{i:04}", "attribute": "actual"})
    spec = {"estimate_id": "EST-01", "metric": "年营收", "entity_id": "ENT-0001", "scope": "brand",
            "period": "2025年", "unit": "亿元", "purpose": "核对规模区间", "claim_id": None, "methods": []}
    for i in (1, 2):
        spec["methods"].append({"method_id": f"M{i}", "name": f"方法{i}", "formula": "x", "inputs": {
            "x": {"low": 1, "base": 1.5, "high": 2, "unit": "亿元", "basis": "evidence",
                  "evidence_ids": [f"E-{i:04}"], "rationale": f"来源{i}提供上下限"}},
            "limitations": "数据覆盖范围待人工核对"})
    return spec, data


def link_claim(spec, data):
    spec["claim_id"] = "C-0001"
    data["claim-register"] = [{"claim_id": "C-0001", "entity_id": spec["entity_id"], "scope": spec["scope"],
                               "label": "【推断】", "attribute": "estimate", "numeric": True, "verification": "pending"}]
    ids = sorted({eid for method in spec["methods"] for item in method["inputs"].values() for eid in item["evidence_ids"]})
    data["claim-evidence"] = [{"link_id": f"CE-{i:04}", "claim_id": "C-0001", "evidence_id": eid,
                               "relation": "supports",
                               "bridge": "输入按 x 公式计算；2025 年品牌营收，单位亿元，范围由对应原件支持"}
                              for i, eid in enumerate(ids, 1)]


class TriangulationTests(unittest.TestCase):
    def test_shared_calibration_prevents_independence_and_overconfident_narrowing(self):
        spec, data = fixture()
        spec["methods"][0]["dependency_groups"] = ["共用样本", "折扣"]
        spec["methods"][1]["dependency_groups"] = [" 共用样本 "]
        spec["methods"][1]["inputs"]["x"].update(low=1.4, high=1.6)
        result = triangulate(spec, data=data)
        self.assertEqual(result["status"], "insufficient")
        self.assertIsNone(result["presentation"])
        self.assertTrue(any("共用样本" in w for w in result["warnings"]))
        spec["methods"].append(self.independent_method(3))
        result = triangulate(spec, data=data)
        self.assertEqual([g["method_ids"] for g in result["independent_groups"]], [["M1", "M3"], ["M2", "M3"]])
        self.assertEqual(result["overlap"], {"low": 1, "high": 2})
        self.assertEqual(result["confidence"], "low")
        for bad in (None, "共用样本", [" "], ["A", " A "], [123]):
            spec["methods"][0]["dependency_groups"] = bad
            with self.subTest(bad=bad), self.assertRaisesRegex(InputError, "dependency_groups"):
                triangulate(spec, data=data)

    def test_unavailable_evidence_cannot_be_an_estimation_input(self):
        for changes in ({"time_scope": "retrospective"}, {"access_status": "metadata_only"},
                        {"revised_date": "2026-01-02"}, {"accessed_date": "2026-02-28"}):
            spec, data = fixture()
            data["source-register"][0].update(changes)
            with self.subTest(changes=changes), self.assertRaisesRegex(InputError, "M1.*E-0001"):
                triangulate(spec, cfg={"as_of_date": "2026-01-01"}, data=data)
        spec, data = fixture()
        data["evidence-ledger"][0]["period_end"] = "2026-01-31"
        with self.assertRaisesRegex(InputError, "E-0001"):
            triangulate(spec, cfg={"as_of_date": "2026-01-01"}, data=data)

    def test_input_requires_supporting_bridge_on_the_same_link(self):
        spec, data = fixture()
        link_claim(spec, data)
        for relation in ("context", "contradicts"):
            data["claim-evidence"][0]["relation"] = relation
            with self.subTest(relation=relation), self.assertRaisesRegex(InputError, "supports"):
                triangulate(spec, data=data)
        data["claim-evidence"].append({**data["claim-evidence"][0], "link_id": "CE-0003",
                                       "relation": "supports", "bridge": ""})
        with self.assertRaisesRegex(InputError, "bridge"):
            triangulate(spec, data=data)

    def test_input_cancelled_by_formula_does_not_count(self):
        spec, data = fixture()
        for formula in ("x * 0 + 1.5", "x - x + 1.5", "1.5 * (x / x)"):
            spec["methods"][0]["formula"] = formula
            with self.subTest(formula=formula), self.assertRaisesRegex(InputError, "抵消"):
                triangulate(spec, data=data)
        spec["methods"][0]["formula"] = "x * 3 + 1.5"
        spec["methods"][0]["inputs"]["x"].update(low=0, base=0, high=0)
        self.assertEqual(triangulate(spec, data=data)["status"], "triangulated")

    def test_decimal_boundaries_and_nearby_real_gap(self):
        spec, data = fixture()
        spec["methods"][0]["inputs"]["x"].update(low=0.1, base=0.1, high=0.1)
        spec["methods"][0].update(formula="x * 30", unit_factor=0.1)
        spec["methods"][1]["inputs"]["x"].update(low=0.3, base=0.3, high=0.3)
        self.assertEqual(triangulate(spec, data=data)["overlap"], {"low": 0.3, "high": 0.3})
        spec["methods"][1]["inputs"]["x"].update(high=0.29999999999, low=0.2, base=0.25)
        self.assertEqual(triangulate(spec, data=data)["status"], "divergent")

    def test_sensitivity_respects_units_and_decreasing_inputs(self):
        spec, data = fixture()
        method = spec["methods"][0]
        method.update(formula="x / ratio", unit_factor=0.1)
        method["inputs"]["ratio"] = {"basis": "assumption", "unit": "占比", "low": 0.05, "base": 0.1,
                                      "high": 0.2, "evidence_ids": [], "rationale": "教学渠道占比"}
        result = triangulate(spec, data=data)
        self.assertEqual(result["methods"][0]["sensitivity"], [
            {"input": "ratio", "at_low": 3.0, "at_high": 0.75, "swing": 2.25},
            {"input": "x", "at_low": 1.0, "at_high": 2.0, "swing": 1.0},
        ])

    def test_overlapping_independent_methods(self):
        spec, data = fixture()
        result = triangulate(spec, data=data)
        self.assertEqual(result["status"], "triangulated")
        self.assertEqual(result["overlap"], {"low": 1, "high": 2})
        self.assertEqual(result["independent_methods"], ["M1", "M2"])
        self.assertEqual(result["presentation"]["kind"], "estimate")

    def test_conflict_cannot_be_hidden_by_method_order(self):
        spec, data = fixture()
        third = copy.deepcopy(spec["methods"][1])
        third.update(method_id="M3", name="同源材料的另一种算法")
        third["inputs"]["x"].update(low=9, base=9.5, high=10)
        spec["methods"].append(third)
        for methods in itertools.permutations(spec["methods"]):
            with self.subTest(order=[m["method_id"] for m in methods]):
                result = triangulate({**spec, "methods": list(methods)}, data=data)
                self.assertEqual(result["status"], "divergent")
                self.assertIsNone(result["overlap"])
                self.assertIn(["M1", "M3"], result["conflicting_methods"])
                self.assertEqual([g["method_ids"] for g in result["independent_groups"]], [["M1", "M2"], ["M1", "M3"]])

    def test_correlated_methods_do_not_artificially_narrow_result(self):
        spec, data = fixture()
        spec["methods"][0]["inputs"]["x"].update(low=1, base=5, high=10)
        spec["methods"][1]["inputs"]["x"].update(low=4, base=6, high=8)
        third = copy.deepcopy(spec["methods"][1])
        third.update(method_id="M3", name="同源的窄区间")
        third["inputs"]["x"].update(low=5, base=6, high=7)
        spec["methods"].append(third)
        result = triangulate(spec, data=data)
        self.assertEqual(result["status"], "triangulated")
        self.assertEqual(result["overlap"], {"low": 4, "high": 8})

    def test_shared_origin_is_not_independent(self):
        spec, data = fixture()
        data["source-register"][1]["origin_group"] = "ORIGIN-1"
        result = triangulate(spec, data=data)
        self.assertEqual(result["status"], "insufficient")
        self.assertIsNone(result["presentation"])

    def test_shared_ultimate_source_is_not_independent(self):
        spec, data = fixture()
        sources = data["source-register"]
        sources[0]["upstream_source_id"] = "S-0003"
        sources[2]["upstream_source_id"] = "S-0004"
        sources[1]["upstream_source_id"] = "S-0004"
        result = triangulate(spec, data=data)
        self.assertEqual(result["status"], "insufficient")
        self.assertEqual(result["methods"][0]["origin_groups"], ["ORIGIN-1", "ORIGIN-3", "ORIGIN-4"])

    def test_invalid_lineage_cannot_establish_independence(self):
        for upstream in ("S-0001", "S-0099"):
            with self.subTest(upstream=upstream):
                spec, data = fixture()
                data["source-register"][0]["upstream_source_id"] = "S-0003"
                data["source-register"][2]["upstream_source_id"] = upstream
                with self.assertRaisesRegex(InputError, "循环|有效来源"):
                    triangulate(spec, data=data)

    def test_metric_classification_and_currency_round_trip(self):
        spec, data = fixture()
        spec.update(metric_type="annual_revenue", currency="CNY")
        result = triangulate(spec, data=data)
        self.assertEqual((result["metric_type"], result["currency"]), ("annual_revenue", "CNY"))
        for changes in ({"metric_type": "gmv"}, {"currency": "cny"}, {"currency": []}):
            with self.subTest(changes=changes), self.assertRaises(InputError):
                triangulate({**spec, **changes}, data=data)

    def test_same_evidence_is_not_independent(self):
        spec, data = fixture()
        spec["methods"][1]["inputs"]["x"]["evidence_ids"] = ["E-0001"]
        self.assertEqual(triangulate(spec, data=data)["status"], "insufficient")

    def test_without_project_is_a_calculation_only(self):
        spec, _ = fixture()
        result = triangulate(spec)
        self.assertEqual(result["status"], "insufficient")
        self.assertIsNone(result["presentation"])
        self.assertEqual(len(result["methods"]), 2)

    def test_assumption_only_never_counts_even_with_context_evidence(self):
        spec, data = fixture()
        for method in spec["methods"]:
            method["inputs"]["x"]["basis"] = "assumption"
        result = triangulate(spec, data=data)
        self.assertEqual(result["status"], "insufficient")
        self.assertIsNone(result["presentation"])

    def test_missing_evidence_source_or_origin_rejected(self):
        for issue in ("evidence", "source", "origin"):
            spec, data = fixture()
            if issue == "evidence":
                data["evidence-ledger"] = []
            elif issue == "source":
                data["source-register"] = []
            else:
                data["source-register"][0]["origin_group"] = ""
            with self.subTest(issue=issue), self.assertRaises(InputError):
                triangulate(spec, data=data)

    def test_claim_entity_and_scope_must_match(self):
        for field, bad in (("entity_id", "ENT-0002"), ("scope", "standalone")):
            spec, data = fixture()
            link_claim(spec, data)
            data["claim-register"][0][field] = bad
            with self.subTest(field=field), self.assertRaisesRegex(InputError, field):
                triangulate(spec, data=data)

    def test_claim_requires_every_input_link_and_bridge(self):
        for issue in ("missing_link", "missing_bridge"):
            spec, data = fixture()
            link_claim(spec, data)
            if issue == "missing_link":
                data["claim-evidence"].pop()
            else:
                data["claim-evidence"][0]["bridge"] = ""
            with self.subTest(issue=issue), self.assertRaises(InputError):
                triangulate(spec, data=data)

    def test_matching_claim_retains_explicit_semantic_review(self):
        spec, data = fixture()
        link_claim(spec, data)
        result = triangulate(spec, data=data)
        self.assertTrue(any("期间（2025年）" in warning and "单位（亿元）" in warning for warning in result["warnings"]))

    def test_insufficient_estimate_cannot_be_verified_claim(self):
        spec, data = fixture()
        spec["methods"] = spec["methods"][:1]
        link_claim(spec, data)
        data["claim-register"][0]["verification"] = "verified"
        with self.assertRaisesRegex(InputError, "独立方法不足"):
            triangulate(spec, data=data)

    def test_natural_person_cannot_be_estimated(self):
        spec, data = fixture()
        data["entity-map"][0]["entity_type"] = "person"
        with self.assertRaisesRegex(InputError, "自然人"):
            triangulate(spec, data=data)

    def test_invalid_or_nonfinite_formula_is_input_error(self):
        for formula in ("x +", "__import__('os')", "x ** 2", "x / 0", "x * 1e309", "x * 1e308 * 1e308"):
            spec, data = fixture()
            spec["methods"][0]["formula"] = formula
            with self.subTest(formula=formula), self.assertRaises(InputError):
                triangulate(spec, data=data)

    def test_factor_and_huge_input_are_finite(self):
        spec, data = fixture()
        spec["methods"][0]["inputs"]["x"].update(low=1e308, base=1e308, high=1e308)
        spec["methods"][0]["unit_factor"] = 10
        with self.assertRaises(InputError):
            triangulate(spec, data=data)
        spec["methods"][0]["inputs"]["x"].update(low=10**1000, base=10**1000, high=10**1000)
        with self.assertRaises(InputError):
            triangulate(spec, data=data)

    def test_audit_contains_inputs_and_supports_recalculation(self):
        spec, data = fixture()
        for method in spec["methods"]:
            method["unit_factor"] = 0.0001
            method["inputs"]["x"].update(low=10000, base=15000, high=20000, unit="万元")
        result = triangulate(spec, data=data)
        for method in result["methods"]:
            ranges = {name: (item["low"], item["high"]) for name, item in method["inputs"].items()}
            interval, _, _ = evaluate(method["formula"], ranges)
            self.assertEqual([value * method["unit_factor"] for value in interval], [method["low"], method["high"]])
        audit = estimate_audit(result)
        for detail in ("10000", "15000", "20000", "0.0001", "万元", "2025年", "亿元", "evidence", "来源1提供上下限", "数据覆盖范围待人工核对", "E-0001"):
            self.assertIn(detail, audit)
        self.assertIn("× 0.0001", result["presentation"]["note"])

    def test_project_estimate_invalid_formula_is_reported(self):
        spec, data = fixture()
        spec["methods"][0]["formula"] = "x +"
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "estimates"
            directory.mkdir()
            (directory / "bad.json").write_text(dumps(spec), encoding="utf-8")
            _, errors, _ = load_estimates(tmp, {}, data)
        self.assertEqual(len(errors), 1)
        self.assertIn("公式语法错误", errors[0])

    def independent_method(self, number, low=1, base=1.5, high=2, model=None):
        method = {"method_id": f"M{number}", "name": f"独立方法{number}", "formula": "x", "inputs": {
            "x": {"low": low, "base": base, "high": high, "unit": "亿元", "basis": "evidence",
                  "evidence_ids": [f"E-{number:04}"], "rationale": f"来源{number}提供上下限"}},
            "limitations": "数据覆盖范围待人工核对"}
        if model:
            method["model"] = model
        return method

    def test_model_tag_is_validated_and_reported(self):
        spec, data = fixture()
        spec["methods"][0]["model"] = "bottom_up"
        result = triangulate(spec, data=data)
        self.assertEqual((result["methods"][0]["model"], result["methods"][0]["model_name"]), ("bottom_up", "自下而上"))
        self.assertIsNone(result["methods"][1]["model"])
        self.assertIn("bottom_up·自下而上", estimate_audit(result))
        spec["methods"][0]["model"] = "gut_feeling"
        with self.assertRaisesRegex(InputError, "M1.model"):
            triangulate(spec, data=data)

    def test_valuation_back_solve_never_counts_as_independent_validation(self):
        spec, data = fixture()
        spec["methods"].append(self.independent_method(3, low=0.2, base=0.5, high=1, model="valuation"))
        data["source-register"].append({"source_id": "S-0005", "origin_group": "ORIGIN-5"})
        data["evidence-ledger"].append({"evidence_id": "E-0005", "source_id": "S-0005", "attribute": "actual"})
        spec["methods"][2]["inputs"]["x"]["evidence_ids"] = ["E-0005"]
        spec["methods"][0]["model"] = spec["methods"][1]["model"] = "bottom_up"
        result = triangulate(spec, data=data)
        # 估值法区间（0.2–1）与另两种方法冲突；若计入交叉验证，结果会变为 divergent。
        self.assertEqual(result["status"], "triangulated")
        self.assertEqual(result["overlap"], {"low": 1, "high": 2})
        self.assertEqual(result["independent_methods"], ["M1", "M2"])
        self.assertEqual(result["methods"][2]["independent_of"], [])
        self.assertTrue(result["methods"][2]["check_only"])
        self.assertTrue(any("仅作参照的模型" in warning and "M3" in warning for warning in result["warnings"]))
        spec["methods"] = spec["methods"][2:]
        self.assertEqual(triangulate(spec, data=data)["status"], "insufficient")

    def test_central_and_confidence_follow_method_count_anchor_and_agreement(self):
        spec, data = fixture()
        result = triangulate(spec, data=data)
        # 两种独立方法、无披露锚点：区间一致也只能评为低。
        self.assertEqual((result["status"], result["central"], result["confidence"]), ("triangulated", 1.5, "low"))
        self.assertIn("中枢约1.5", result["presentation"]["note"])
        self.assertIn("置信度低", result["presentation"]["note"])
        self.assertIn("2种独立方法，无披露锚点", result["confidence_basis"])
        spec["methods"].append(self.independent_method(3))
        data["source-register"].append({"source_id": "S-0005", "origin_group": "ORIGIN-5"})
        data["evidence-ledger"].append({"evidence_id": "E-0005", "source_id": "S-0005", "attribute": "actual"})
        spec["methods"][2]["inputs"]["x"]["evidence_ids"] = ["E-0005"]
        three = triangulate(spec, data=data)
        self.assertEqual((three["confidence"], three["central"]), ("medium", 1.5))
        spec["methods"][2]["model"] = "disclosure"
        # 模型名与来源 ID 均不能替代对原始披露金额的核对。
        self.assertEqual(triangulate(spec, data=data)["confidence"], "medium")
        method = spec["methods"][2]
        method["anchor_evidence_id"] = "E-0005"
        self.assertEqual(triangulate(spec, data=data)["confidence"], "medium")
        evidence = data["evidence-ledger"][-1]
        evidence.update(entity_id=spec["entity_id"], scope=spec["scope"], unit="亿元", numeric=True, value=1.5,
                        period_start="2024-01-01", period_end="2024-12-31")
        source = data["source-register"][-1]
        source.update(grade="S", access_status="full_text", time_scope="as_of", authenticity="checked")
        method["formula"] = "x + change"
        method["inputs"]["x"].update(low=1.5, high=1.5)
        method["inputs"]["change"] = {"basis": "assumption", "unit": "亿元", "low": -0.5, "base": 0, "high": 0.5,
                                      "evidence_ids": [], "rationale": "独立的教学增长情景"}
        anchored = triangulate(spec, data=data)
        self.assertEqual((anchored["confidence"], anchored["confidence_name"]), ("high", "高"))
        self.assertIn("有披露锚点", anchored["confidence_basis"])
        # 有锚点但方法中点偏差超过 15%：降为中；超过 30%：降为低。
        for change in ({"value": 15}, {"unit": "人"}, {"scope": "segment"}, {"attribute": "forecast"}):
            with self.subTest(change=change):
                modified = copy.deepcopy(data)
                modified["evidence-ledger"][-1].update(change)
                self.assertEqual(triangulate(spec, data=modified)["confidence"], "medium")
        method["inputs"]["change"].update(low=-0.5, base=-0.3, high=-0.2)
        self.assertEqual(triangulate(spec, data=data)["confidence"], "medium")
        method["inputs"]["change"].update(low=-0.5, base=-0.49, high=-0.48)
        self.assertEqual(triangulate(spec, data=data)["confidence"], "low")
        divergent = copy.deepcopy(spec)
        divergent["methods"][2]["inputs"]["change"].update(low=1.5, base=1.5, high=2.5)
        self.assertEqual(triangulate(divergent, data=data)["confidence"], "low")

    def test_each_independent_group_must_earn_its_own_grade(self):
        spec, data = fixture()
        for n in (3, 4):
            spec["methods"].append(self.independent_method(n))
        # M4 引用 M2 和 M3 的原件，只能与 M1 成组。两者的证据不能抬高另一组评级。
        anchor = spec["methods"][-1]
        anchor.update(model="disclosure", anchor_evidence_id="E-0004")
        anchor["inputs"]["x"].update(low=1.5, high=1.5, evidence_ids=["E-0002", "E-0003", "E-0004"])
        data["evidence-ledger"][-1].update(entity_id=spec["entity_id"], scope=spec["scope"], unit="亿元",
                                           numeric=True, value=1.5, period_start="2024-01-01", period_end="2024-12-31")
        data["source-register"][-1].update(grade="S", access_status="full_text", time_scope="as_of",
                                           authenticity="checked")
        result = triangulate(spec, data=data)
        self.assertTrue(result["methods"][-1]["confirmed_anchor"])
        self.assertEqual(result["confidence"], "medium")
        self.assertIn("M1, M2, M3", result["confidence_basis"])

    def test_method_limit_is_ten_and_results_load_for_report(self):
        spec, data = fixture()
        for number in range(3, 11):
            spec["methods"].append(self.independent_method(number))
            data["source-register"].append({"source_id": f"S-{number:04}", "origin_group": f"ORIGIN-{number}"})
            data["evidence-ledger"].append({"evidence_id": f"E-{number:04}", "source_id": f"S-{number:04}", "attribute": "actual"})
            spec["methods"][-1]["inputs"]["x"]["evidence_ids"] = [f"E-{number:04}"]
        result = triangulate(spec, data=data)
        self.assertEqual(len(result["methods"]), 10)
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "estimates").mkdir()
            (Path(tmp) / "estimates" / "EST-01.json").write_text(dumps(spec), encoding="utf-8")
            results, errors, warnings = load_estimates(tmp, {}, data)
            self.assertEqual(errors, [])
            self.assertEqual(results["EST-01"]["confidence"], "medium")
            self.assertTrue(any("EST-01" in warning for warning in warnings))
            (Path(tmp) / "estimates" / "bad.json").write_text("{", encoding="utf-8")
            _, errors, _ = load_estimates(tmp, {}, data)
            self.assertEqual(len(errors), 1)
        spec["methods"].append(self.independent_method(11))
        with self.assertRaisesRegex(InputError, "1–10"):
            triangulate(spec, data=data)

    def test_cli_invalid_formula_returns_standard_error(self):
        spec, _ = fixture()
        spec["methods"][0]["formula"] = "x +"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "input.json"
            path.write_text(dumps(spec), encoding="utf-8")
            result = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/triangulate.py"), "--input", str(path)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
