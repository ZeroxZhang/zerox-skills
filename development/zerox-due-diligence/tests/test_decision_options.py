"""情景、取证价值和不可覆盖决策记录。"""

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(os.environ.get("zerox_dd_root", Path(__file__).resolve().parents[3] / "zerox-due-diligence"))
sys.path.insert(0, str(ROOT / "scripts"))
from common import InputError
from decision_options import evaluate


def example():
    guide = (ROOT / "references/decision-tests.md").read_text()
    return json.loads(re.search(r"```json\n(.+?)\n```", guide, re.S).group(1))


class DecisionOptionsTests(unittest.TestCase):
    def test_three_actions_and_unknown_probabilities(self):
        spec = example()
        spec["states"] = dict.fromkeys(spec["states"])
        spec["actions"]["分批"] = {"按时": 54, "延误": 12}
        spec["actions"]["劣选"] = {"按时": 2, "延误": -1}
        result = evaluate(spec)
        self.assertNotIn("current_best", result)
        frontier = result["probability_frontier"]
        self.assertEqual([p["exact"] for p in frontier["breakpoints"]], ["3/7", "2/3"])
        self.assertEqual(frontier["optimal_intervals"]["分批"], {"low": 3/7, "high": 2/3})
        self.assertEqual(frontier["never_optimal"], ["劣选"])
        self.assertEqual(result["stress_test"]["minimax_regret"], ["分批"])
        self.assertEqual(result["stress_test"]["max_regret"]["分批"], 26)
        self.assertEqual(result["stress_test"]["maximin"], ["备援"])

    def test_prior_order_conditioning_and_impossible_observation(self):
        spec = example()
        result = evaluate(spec)
        self.assertEqual(result["probability_frontier"]["breakpoints"][0]["exact"], "7/12")
        self.assertEqual(result["posterior_by_outcome"]["通过"]["按时"], 6/7)
        spec["states"] = dict(reversed(spec["states"].items()))
        spec["evidence"]["signals"] = {"无": dict.fromkeys(spec["states"], 0), "有": dict.fromkeys(spec["states"], 1)}
        result = evaluate(spec)
        self.assertEqual(result["probability_frontier"]["state"], "延误")
        self.assertEqual(result["probability_frontier"]["breakpoints"][0]["exact"], "5/12")
        self.assertIsNone(result["posterior_by_outcome"]["无"])

    def test_missing_payoff_and_parallel_actions_do_not_create_switches(self):
        spec = example()
        spec["actions"]["主供"] = spec["actions"]["备援"].copy()
        self.assertEqual(evaluate(spec)["probability_frontier"]["breakpoints"], [])
        spec["actions"]["主供"]["按时"] = None
        result = evaluate(spec)
        self.assertNotIn("stress_test", result)
        self.assertEqual(result["probability_frontier"]["status"], "unknown_payoff")

    def test_guide_prior_perfect_imperfect_and_cost(self):
        result = evaluate(example())
        self.assertEqual(result["expected_payoff"], {"主供": 32, "备援": 30})
        self.assertEqual(result["current_best"], ["主供"])
        self.assertEqual(result["perfect_information_upper_bound"], 28)
        self.assertEqual(result["outcomes"]["通过"], {"probability": .56, "best": ["主供"]})
        self.assertEqual(result["outcomes"]["未过"], {"probability": .44, "best": ["备援"]})
        self.assertEqual(result["evidence_gross_value"], 16.4)
        self.assertEqual(result["expected_payoff_after_signal"], 48.4)
        self.assertEqual(result["evidence_net_value"], 14.4)

    def test_uninformative_test_is_only_a_cost(self):
        spec = example()
        spec["evidence"]["signals"] = {"有": {"按时": .2, "延误": .2}, "无": {"按时": .8, "延误": .8}}
        result = evaluate(spec)
        self.assertEqual(result["evidence_gross_value"], 0)
        self.assertEqual(result["evidence_net_value"], -2)

    def test_exact_ties_and_impossible_outcome(self):
        spec = example()
        spec["actions"]["备援"] = spec["actions"]["主供"].copy()
        spec["evidence"]["signals"] = {"有": {"按时": 1, "延误": 1}, "无": {"按时": 0, "延误": 0}}
        result = evaluate(spec)
        self.assertEqual(result["current_best"], ["主供", "备援"])
        self.assertEqual(result["outcomes"]["无"]["best"], [])
        self.assertEqual(result["perfect_information_upper_bound"], 0)

    def test_unknown_prior_and_payoff_preserve_scenario_comparisons(self):
        spec = example()
        spec["states"]["按时"] = None
        result = evaluate(spec)
        self.assertEqual(result["status"], "conditional")
        self.assertNotIn("current_best", result)
        self.assertEqual(result["best_if_state_known"], {"按时": ["主供"], "延误": ["备援"]})
        spec = example()
        spec["actions"]["备援"]["按时"] = None
        self.assertIsNone(evaluate(spec)["best_if_state_known"]["按时"])
        self.assertNotIn("evidence_net_value", evaluate(spec))

    def test_unknown_signal_or_price_preserves_known_estimates(self):
        spec = example()
        spec["evidence"]["cost"] = None
        result = evaluate(spec)
        self.assertEqual(result["evidence_gross_value"], 16.4)
        self.assertIsNone(result["evidence_net_value"])
        spec["evidence"]["signals"]["通过"]["按时"] = None
        result = evaluate(spec)
        self.assertEqual(result["current_best"], ["主供"])
        self.assertEqual(result["evidence_status"], "unknown_signal_accuracy")
        self.assertNotIn("evidence_gross_value", result)

    def test_null_in_zero_mass_state(self):
        spec = example()
        spec["states"] = {"按时": 0, "延误": 1}
        spec["actions"]["主供"]["按时"] = None
        self.assertEqual(evaluate(spec)["current_best"], ["备援"])

    def test_invalid_model_does_not_generate_a_recommendation(self):
        for field, key, value in [("states", "按时", .8), ("states", "按时", True),
                                  ("evidence", "cost", -1), ("actions", "主供", {"按时": 80})]:
            with self.subTest(field=field, key=key, value=value):
                spec = example()
                spec[field][key] = value
                with self.assertRaises(InputError):
                    evaluate(spec)
        spec = example()
        spec["evidence"]["signals"]["通过"]["按时"] = .5
        with self.assertRaises(InputError):
            evaluate(spec)

    def test_cli_retains_original_inputs_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            source, dest = Path(temp) / "options.json", Path(temp) / "decision.json"
            spec = example()
            spec["review_trigger"] = "复检结果、交付窗口或预算变化"
            source.write_text(json.dumps(spec, ensure_ascii=False))
            cmd = [sys.executable, str(ROOT / "scripts/decision_options.py"),
                   "--input", str(source), "--output", str(dest)]
            first = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(first.returncode, 0, first.stderr)
            original = dest.read_bytes()
            self.assertEqual(json.loads(original)["input"], spec)
            spec["states"] = {"按时": .4, "延误": .6}
            source.write_text(json.dumps(spec, ensure_ascii=False))
            self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 2)
            self.assertEqual(original, dest.read_bytes())
