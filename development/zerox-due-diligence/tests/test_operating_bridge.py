"""两期经营变动的归属、互动项和缺口语义。"""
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
from operating_bridge import calculate


def example():
    return {"metric": "营业收入", "scope": "合成甲公司单体", "unit": "人民币万元",
            "periods": ["2024全年", "2025全年"], "total": {"values": [120, 151], "source": "总表"},
            "components": [{"name": "产品", "price": [10, 11], "quantity": [10, 12], "source": "量价表"},
                           {"name": "服务", "values": [20, 14], "source": "分部附注"}]}


class OperatingBridgeTests(unittest.TestCase):
    def test_volume_price_interaction_and_uncategorized_remainder(self):
        result = calculate(example())
        row = result["components"][0]
        self.assertEqual(row["contributions"], {"quantity": "20", "price": "10", "interaction": "2"})
        self.assertEqual(row["change"], "32")
        self.assertEqual(result["known_contribution"], "26")
        self.assertEqual(result["reported_change"], "31")
        self.assertEqual(result["unexplained_change"], "5")
        self.assertEqual(result["unallocated_by_period"], ["0", "5"])
        self.assertEqual(result["status"], "partial")

    def test_change_can_tie_even_when_both_periods_omit_a_business(self):
        data = example()
        data["total"]["values"] = [125, 151]
        result = calculate(data)
        self.assertEqual(result["unexplained_change"], "0")
        self.assertEqual(result["unallocated_by_period"], ["5", "5"])
        self.assertEqual(result["status"], "partial")

    def test_missing_price_preserves_known_volume_effect(self):
        data = example()
        data["components"][0]["price"][1] = None
        result = calculate(data)
        self.assertEqual(result["components"][0]["contributions"],
                         {"price": None, "quantity": "20", "interaction": None})
        self.assertIsNone(result["components"][0]["change"])
        self.assertEqual(result["known_contribution"], "14")
        self.assertEqual(result["unexplained_change"], "17")
        self.assertEqual(result["unallocated_by_period"], ["0", "137"])

    def test_unknown_total_and_unknown_contributions_are_not_observed_zero(self):
        data = example()
        data["components"] = [{"name": "存量业务", "values": [110, None], "source": "明细"}]
        data["total"]["values"] = [120, None]
        result = calculate(data)
        self.assertIsNone(result["reported_change"])
        self.assertIsNone(result["known_contribution"])
        self.assertIsNone(result["unexplained_change"])
        self.assertEqual(result["unallocated_by_period"], ["10", None])
        data["total"]["values"][1] = 130
        self.assertEqual(calculate(data)["unexplained_change"], "10")

    def test_openings_and_closures_can_offset(self):
        data = example()
        data["components"] = [{"name": "新店", "values": [0, 25], "source": "门店账"},
                              {"name": "闭店", "values": [25, 0], "source": "门店账"}]
        data["total"]["values"] = [25, 25]
        result = calculate(data)
        self.assertEqual(result["status"], "reconciled")
        self.assertEqual([r["change"] for r in result["components"]], ["25", "-25"])
        self.assertEqual(result["known_contribution"], "0")

    def test_overlapping_input_modes_and_conflicting_scopes_are_not_ignored(self):
        for changes in ({"values": [1, 3]}, {"scope": "另外一家企业"}, {"price": [True, 11]}):
            data = example()
            data["components"][0].update(changes)
            with self.subTest(changes=changes), self.assertRaises(InputError):
                calculate(data)

    def test_cli_retains_precision_from_supplied_decimal_literals(self):
        data = example()
        data["components"] = [{"name": "服务", "values": [12345, 23456], "source": "账本"}]
        data["total"]["values"] = [12345, 23456]
        raw = json.dumps(data).replace("12345", "1.100000000000000001").replace("23456", "1.100000000000000002")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bridge.json"
            path.write_text(raw)
            proc = subprocess.run([sys.executable, "-B", ROOT / "scripts/operating_bridge.py", "--input", path],
                                  capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual(result["reported_change"], "0.000000000000000001")
        self.assertEqual(result["status"], "reconciled")


if __name__ == "__main__":
    unittest.main()
