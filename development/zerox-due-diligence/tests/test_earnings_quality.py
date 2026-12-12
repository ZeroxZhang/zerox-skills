"""验证现金归因、正常化选择和资金覆盖在边界及缺数时的行为。"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(os.environ.get("zerox_dd_root", Path(__file__).resolve().parents[3] / "zerox-due-diligence"))
sys.path.insert(0, str(ROOT / "scripts"))
from common import InputError
from earnings_quality import calculate


def sample(with_balances=False):
    guide = (ROOT / "references/economic-reconstruction.md").read_text(encoding="utf-8")
    examples = guide.split("```json\n")
    data = json.loads(examples[1].split("\n```", 1)[0])
    if with_balances:
        data.update(json.loads(examples[2].split("\n```", 1)[0]))
    return data


class EarningsQualityTests(unittest.TestCase):
    def test_optional_cash_schedule_reconciles_without_spending_twice(self):
        self.assertNotIn("cash_rollforward", calculate(sample()))
        data = sample(with_balances=True)
        out = calculate(data)["cash_rollforward"]
        self.assertEqual(out["reported_change"], "-19")
        self.assertEqual(out["gross_capex_cash_effect"], "-90")
        self.assertEqual(out["implied_closing_from_complete_movements"], "81")
        self.assertEqual(out["unexplained_change"], "0")
        self.assertEqual(out["status"], "reconciled")
        data["cash_rollforward"]["items"][0]["value"] = -7
        out = calculate(data)["cash_rollforward"]
        self.assertEqual(out["unexplained_change"], "1")
        self.assertEqual(out["status"], "partial")

    def test_partial_cash_schedule_and_different_balance_scopes_do_not_reconcile(self):
        data = sample(with_balances=True)
        schedule = data["cash_rollforward"]
        schedule["complete"] = False
        out = calculate(data)["cash_rollforward"]
        self.assertEqual(out["unexplained_change"], "0")
        self.assertEqual(out["status"], "partial")
        self.assertIsNone(out["implied_closing_from_complete_movements"])
        schedule["complete"] = True
        for scope, expected in (("仅非受限银行存款", "different"), (None, "unknown")):
            schedule["closing"]["scope"] = scope
            out = calculate(data)["cash_rollforward"]
            self.assertEqual(out["scope_status"], expected)
            self.assertEqual(out["known_cash_movement"], "-19")
            self.assertIsNone(out["reported_change"])
            self.assertIsNone(out["unexplained_change"])
            self.assertIsNone(out["implied_closing_from_complete_movements"])
            self.assertEqual(out["status"], "partial")

    def test_missing_cash_flow_and_missing_actual_closing_remain_unknown(self):
        data = sample(with_balances=True)
        data["cash_rollforward"]["closing"]["value"] = None
        out = calculate(data)["cash_rollforward"]
        self.assertIsNone(out["closing"]["value"])
        self.assertEqual(out["implied_closing_from_complete_movements"], "81")
        self.assertIsNone(out["unexplained_change"])
        self.assertEqual(out["status"], "partial")
        data["reinvestment"]["gross_capex"]["value"] = None
        data["cash_rollforward"]["items"][1]["value"] = None
        data["cash_rollforward"]["closing"]["value"] = 81
        out = calculate(data)["cash_rollforward"]
        self.assertIsNone(out["implied_closing_from_complete_movements"])
        self.assertCountEqual(out["missing_movements"], ["gross_capex_cash_effect", "偿债"])
        self.assertEqual(out["unexplained_change"], "-98")
        self.assertEqual(out["status"], "partial")

    def test_cash_schedule_rejects_repeated_and_future_items(self):
        for change in ({"name": "reported_ocf"}, {"kind": "gross_capex"}, {"kind": "projected_financing"}):
            data = sample(with_balances=True)
            data["cash_rollforward"]["items"][0].update(change)
            with self.subTest(change=change), self.assertRaises(InputError):
                calculate(data)

    def test_published_example_matches_arithmetic(self):
        out = calculate(sample())
        self.assertEqual(out["bridge"]["status"], "reconciled")
        self.assertEqual(out["bridge"]["known_working_capital_cash_effect"], "-30")
        self.assertEqual(out["bridge"]["unexplained_ocf"], "0")
        self.assertEqual(out["normalization"]["profit_range"], ["88", "96"])
        cash = out["reinvestment"]
        self.assertEqual(cash["ocf_after_gross_capex"], "-5")
        self.assertEqual(cash["ocf_after_maintenance_range"], ["35", "50"])
        self.assertEqual(cash["unclassified_capex_range"], ["8", "23"])
        self.assertEqual(cash["cash_after_maintenance_required_and_identified_growth_range"], ["-5", "10"])
        self.assertEqual(cash["identified_growth_coverage"], "depends_on_maintenance")

    def test_identified_growth_can_be_covered_even_when_total_spending_is_not(self):
        data = sample()
        data["reinvestment"]["maintenance"]["high"] = 45
        cash = calculate(data)["reinvestment"]
        self.assertEqual(cash["identified_growth_coverage"], "covers_identified_growth")
        self.assertEqual(cash["cash_before_maintenance_after_required_and_identified_growth"], "45")
        self.assertEqual(cash["cash_after_gross_capex_and_other_required"], "-13")
        data["reinvestment"]["identified_growth"]["value"] = None
        cash = calculate(data)["reinvestment"]
        self.assertEqual(cash["identified_growth_coverage"], "insufficient_data")
        self.assertIsNone(cash["cash_before_maintenance_after_required_and_identified_growth"])
        self.assertEqual(cash["cash_after_gross_capex_and_other_required"], "-13")
        data["reinvestment"]["other_required_cash"]["value"] = None
        cash = calculate(data)["reinvestment"]
        self.assertIsNone(cash["cash_after_gross_capex_and_other_required"])
        self.assertEqual(cash["ocf_after_gross_capex"], "-5")

    def test_residual_is_not_proof_of_completeness(self):
        data = sample()
        data["bridge"]["complete"] = False
        self.assertEqual(calculate(data)["bridge"]["status"], "partial")
        data["bridge"]["complete"] = True
        data["bridge"]["items"].append({"name": "其他调节", "kind": "noncash", "value": None, "source": "未披露"})
        out = calculate(data)["bridge"]
        self.assertEqual(out["unexplained_ocf"], "0")
        self.assertEqual(out["missing_items"], ["其他调节"])
        self.assertEqual(out["status"], "partial")
        data["bridge"]["items"][0]["value"] = 10
        self.assertEqual(calculate(data)["bridge"]["unexplained_ocf"], "20")

    def test_missing_cash_and_missing_classification_limit_only_their_outputs(self):
        data = sample()
        data["reinvestment"]["maintenance"] = {"low": None, "high": None, "basis": "unknown", "source": "没有细分"}
        cash = calculate(data)["reinvestment"]
        self.assertEqual(cash["ocf_after_gross_capex"], "-5")
        self.assertIsNone(cash["ocf_after_maintenance_range"])
        self.assertIsNone(cash["unclassified_capex_range"])
        self.assertEqual(cash["identified_growth_coverage"], "insufficient_data")
        data["reported_ocf"]["value"] = None
        out = calculate(data)
        self.assertIsNone(out["reinvestment"]["ocf_after_gross_capex"])
        self.assertIsNone(out["bridge"]["unexplained_ocf"])
        self.assertEqual(out["normalization"]["profit_range"], ["88", "96"])

    def test_missing_required_cash_distinct_from_verified_zero(self):
        data = sample()
        data["reinvestment"]["other_required_cash"]["value"] = None
        self.assertEqual(calculate(data)["reinvestment"]["identified_growth_coverage"], "insufficient_data")
        data["reinvestment"]["other_required_cash"]["value"] = 0
        self.assertEqual(calculate(data)["reinvestment"]["identified_growth_coverage"], "covers_identified_growth")
        data["reinvestment"]["identified_growth"]["value"] = 0
        self.assertEqual(calculate(data)["reinvestment"]["identified_growth_coverage"], "no_identified_growth_outlay")
        data["reinvestment"]["identified_growth"]["value"] = 32
        data["reported_ocf"]["value"] = 66
        self.assertEqual(calculate(data)["reinvestment"]["identified_growth_coverage"], "shortfall")
        data["reported_ocf"]["value"] = 82
        self.assertEqual(calculate(data)["reinvestment"]["identified_growth_coverage"], "covers_identified_growth")

    def test_tax_adjustments_use_signed_effects_including_gains_and_loss(self):
        data = sample()
        data["reported_profit"]["value"] = -10
        data["normalizations"][0]["treatment"] = "disputed"
        self.assertEqual(calculate(data)["normalization"]["profit_range"], ["-22", "-2"])
        data["normalizations"][1]["profit_effect_after_tax"] = None
        self.assertIsNone(calculate(data)["normalization"]["profit_range"])
        data["normalizations"] = []
        self.assertEqual(calculate(data)["normalization"]["profit_range"], ["-10", "-10"])
        data["normalizations"] = None
        self.assertEqual(calculate(data)["normalization"]["status"], "not_assessed")

    def test_negative_gross_spend_overlap_missing_source_and_unbounded_ranges_rejected(self):
        for section, update in (("gross_capex", {"value": -90}), ("gross_capex", {"source": ""}),
                                ("maintenance", {"high": 59}), ("maintenance", {"low": 51}),
                                ("maintenance", {"high": None}), ("identified_growth", {"value": True})):
            data = sample()
            data["reinvestment"][section].update(update)
            with self.subTest(section=section, update=update), self.assertRaises(InputError):
                calculate(data)
        data = sample()
        data["bridge"]["items"].append(data["bridge"]["items"][0])
        with self.assertRaises(InputError):
            calculate(data)
        data = sample()
        data["bridge"]["items"][0]["kind"] = "closing_balance"
        with self.assertRaises(InputError):
            calculate(data)

    def test_cli_preserves_decimal_precision_and_inputs_can_be_replayed(self):
        data = sample()
        raw = json.dumps(data).replace('"value": 85,', '"value": 85.000000000000000001,')
        with tempfile.TemporaryDirectory() as tmp:
            source, result = Path(tmp) / "input.json", Path(tmp) / "result.json"
            source.write_text(raw, encoding="utf-8")
            proc = subprocess.run([sys.executable, "-B", ROOT / "scripts/earnings_quality.py",
                                   "--input", source, "--output", result], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            out = json.loads(result.read_text(encoding="utf-8"))
            self.assertEqual(out["bridge"]["unexplained_ocf"], "0.000000000000000001")
            self.assertEqual(out["bridge"]["status"], "partial")
            self.assertEqual(out["reinvestment"]["maintenance"]["source"], data["reinvestment"]["maintenance"]["source"])


if __name__ == "__main__":
    unittest.main()
