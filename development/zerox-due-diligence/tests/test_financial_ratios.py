"""验证同比、利润率、周转证据及严格预警边界。"""
from datetime import date
import json
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(os.environ.get("zerox_dd_root", Path(__file__).resolve().parents[3] / "zerox-due-diligence"))
sys.path.insert(0, str(ROOT / "scripts"))
from common import InputError
from financial_ratios import calculate


def sample(start="2025-01-01", end="2025-12-31", **values):
    days = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    return dict(entity_id="ENT-0001", scope="standalone", period_start=start, period_end=end,
                currency="CNY", unit="万元", days=days, accounting_basis="合成报表",
                attribute="actual", audited=False, source_ids=["S-0001"], values=values,
                input_evidence={k: [f"E-{i:04d}"] for i, k in enumerate(values, 1) if values[k] is not None})


def rule(metric, operator, value):
    return dict(metric=metric, operator=operator, value=value, scope="示例单体", source="虚构委托")


class RatioTests(unittest.TestCase):
    def test_skipped_year_is_not_yoy_and_february_ends_can_align(self):
        data = sample(revenue=110)
        data["prior"] = sample("2022-01-01", "2022-12-31", revenue=100)
        self.assertIsNone(calculate(data)["metrics"]["revenue_growth"]["value"])
        data = sample("2025-02-01", "2025-02-28", revenue=110)
        data["prior"] = sample("2024-02-01", "2024-02-29", revenue=100)
        self.assertEqual(calculate(data)["metrics"]["revenue_growth"]["value"], 0.1)
        data["prior"] = sample("2024-02-01", "2024-02-27", revenue=100)
        self.assertIsNone(calculate(data)["metrics"]["revenue_growth"]["value"])

    def test_exact_thresholds_and_nonzero_differences(self):
        data = sample(revenue=110, operating_cashflow=0.3, capex=0.2)
        data["prior"] = sample("2024-01-01", "2024-12-31", revenue=100)
        data["thresholds"] = [rule("revenue_growth", "gt", 0.1), rule("simplified_fcf", "lt", 0.1)]
        result = calculate(data)
        json.dumps(result, allow_nan=False)
        self.assertEqual(result["alerts"], [])
        self.assertEqual(result["metrics"]["simplified_fcf"]["value"], 0.1)
        data["values"].update(revenue=110.000001, capex=0.200001)
        self.assertEqual([a["metric"] for a in calculate(data)["alerts"]], ["revenue_growth", "simplified_fcf"])

    def test_estimated_revenue_cannot_generate_margins_or_alerts(self):
        data = sample(revenue=100, cost=60, operating_profit=20, net_profit=10)
        self.assertEqual(calculate(data)["metrics"]["operating_margin"]["value"], 0.2)
        data.update(attribute="estimate", thresholds=[rule("net_margin", "gt", 0)])
        result = calculate(data)
        self.assertEqual(result["alerts"], [])
        for key in ("gross_margin", "operating_margin", "net_margin"):
            self.assertIsNone(result["metrics"][key]["value"])
            self.assertEqual(result["metrics"][key]["status"], "not_applicable")

    def test_cash_cycle_uses_only_actual_inputs_or_allowed_proxies(self):
        data = sample(revenue=200, cost=100, purchases=90, credit_sales=150,
                      receivables_end=15, inventory_end=20, payables_end=9)
        data["options"] = {"allow_end_balance": True}
        cycle = calculate(data)["metrics"]["cash_conversion_cycle"]
        self.assertEqual(cycle["value"], 73)
        self.assertNotIn("E-0001", cycle["evidence_ids"])
        self.assertIn("E-0004", cycle["evidence_ids"])
        data["values"]["credit_sales"] = None
        data["options"]["allow_revenue_proxy"] = True
        cycle = calculate(data)["metrics"]["cash_conversion_cycle"]
        self.assertEqual(cycle["status"], "approximate")
        self.assertIn("E-0001", cycle["evidence_ids"])
        self.assertNotIn("E-0004", cycle["evidence_ids"])

    def test_evidence_checks_cover_unused_and_missing_inputs(self):
        for key in ("revenue", "cost", "unknown"):
            data = sample(revenue=100, cost=None)
            data["input_evidence"][key] = None
            with self.subTest(key=key), self.assertRaises(InputError):
                calculate(data)


if __name__ == "__main__":
    unittest.main()
