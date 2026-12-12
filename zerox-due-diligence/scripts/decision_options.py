#!/usr/bin/env python3
"""比较已授权考虑的备选行动，评估一项可区分情景的证据。"""

import argparse
from decimal import Decimal
from fractions import Fraction

from common import cli, emit, fail, iso_date, load_json


ROLES = ("investment", "credit", "supplier", "acquisition", "partnership", "competitor")
PROB_TOL = Fraction(1, 1_000_000_000)


def label(value, field):
    if not isinstance(value, str) or not value.strip():
        fail(f"{field} 须填写非空文本")
    return value


def mapping(value, field, minimum=1):
    if not isinstance(value, dict) or len(value) < minimum:
        fail(f"{field} 至少需 {minimum} 项")
    for key in value:
        label(key, field)
    return value


def number(value, field, probability=False):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        fail(f"{field} 须为数值或 null")
    value = Decimal(str(value))
    if not value.is_finite() or value.adjusted() > 100:
        fail(f"{field} 超出支持的数值范围")
    if probability and not 0 <= value <= 1:
        fail(f"{field} 概率须在 0 和 1 之间")
    return Fraction(value)


def distribution(values, field):
    known = sum(v for v in values if v is not None)
    if known > 1 + PROB_TOL or (None not in values and abs(known - 1) > PROB_TOL):
        fail(f"{field} 概率必须能加总至 1")


def scenario_rows(raw, field, states, probability=False):
    output = {}
    for key, row in mapping(raw, field, 2).items():
        if not isinstance(row, dict) or set(row) != set(states):
            fail(f"{field}.{key} 须列出相同的一组情景，未知填 null")
        output[key] = {s: number(row[s], f"{key}.{s}", probability) for s in states}
    return output


def best(scores):
    top = max(scores.values())
    return [name for name, value in scores.items() if value == top]


def weighted(actions, weights):
    return {a: sum(row[s] * weights[s] for s in weights) for a, row in actions.items()}


def probability_frontier(actions, states):
    """两个互斥状态下，逐项求出该行动不劣于所有其他行动的概率闭区间。"""
    first, other = states
    if any(None in row.values() for row in actions.values()):
        return {"state": first, "status": "unknown_payoff"}
    intervals = {}
    for action, row in actions.items():
        low, high = Fraction(0), Fraction(1)
        for rival in actions.values():
            # 相对收益 = intercept + p * slope。与每个对手比较后取交集。
            intercept = row[other] - rival[other]
            slope = row[first] - rival[first] - intercept
            if slope > 0:
                low = max(low, -intercept / slope)
            elif slope < 0:
                high = min(high, -intercept / slope)
            elif intercept < 0:
                break
            if low > high:
                break
        else:
            intervals[action] = (low, high)
    boundaries = sorted({p for interval in intervals.values() for p in interval})
    ties = []
    for p in boundaries:
        names = [a for a, (lo, hi) in intervals.items() if lo <= p <= hi]
        if len(names) > 1 and (0 < p < 1 or (p, p) in intervals.values()):
            ties.append({"probability": float(p), "exact": str(p), "best": names})
    return {"state": first, "other_state": other, "status": "calculated",
            "optimal_intervals": {a: {"low": float(lo), "high": float(hi)} for a, (lo, hi) in intervals.items()},
            "breakpoints": ties, "never_optimal": [a for a in actions if a not in intervals]}


def evaluate(spec):
    mapping(spec, "输入")
    iso_date(spec.get("as_of"))
    if spec.get("role") not in ROLES:
        fail("role 应为专项研究目的编码：" + " / ".join(ROLES) + "（采购准入用 supplier）")
    for field in ("scope", "basis", "unit"):
        label(spec.get(field), field)
    priors = {s: number(p, s, True) for s, p in mapping(spec.get("states"), "states", 2).items()}
    distribution(list(priors.values()), "states")
    actions = scenario_rows(spec.get("actions"), "actions", priors)
    signal = spec.get("evidence")
    if signal is not None:
        mapping(signal, "evidence")
        for field in ("record", "basis"):
            label(signal.get(field), f"evidence.{field}")
        cost = number(signal.get("cost"), "evidence.cost")
        if cost is not None and cost < 0:
            fail("evidence.cost 不能小于零")
        signals = scenario_rows(signal.get("signals"), "signals", priors, True)
        for state in priors:
            distribution([row[state] for row in signals.values()], f"signals.{state}")

    choices = {}
    for state in priors:
        scores = {a: row[state] for a, row in actions.items()}
        choices[state] = best(scores) if None not in scores.values() else None
    result = {"input": spec, "best_if_state_known": choices, "status": "conditional"}
    if len(priors) == 2:
        result["probability_frontier"] = probability_frontier(actions, priors)
    if all(choices.values()):
        # 压力测试包含给定的全部状态，不代替委托人的风险偏好。
        peak = {s: max(row[s] for row in actions.values()) for s in priors}
        floors = {a: min(row.values()) for a, row in actions.items()}
        regret = {a: max(peak[s] - row[s] for s in priors) for a, row in actions.items()}
        result["stress_test"] = {
            "worst_payoff": {a: float(v) for a, v in floors.items()}, "maximin": best(floors),
            "max_regret": {a: float(v) for a, v in regret.items()},
            "minimax_regret": best({a: -v for a, v in regret.items()}),
        }
    if None in priors.values() or any(choices[s] is None and priors[s] > 0 for s in priors):
        return result
    # 已知概率为零的情景不会带来风险暴露，允许其收益为空。
    mass = sum(priors.values())
    weights = {s: p / mass for s, p in priors.items() if p > 0}
    scores = weighted(actions, weights)
    baseline = max(scores.values())
    perfect = sum(weights[s] * max(row[s] for row in actions.values()) for s in weights)
    result.update(status="compared", expected_payoff={a: float(v) for a, v in scores.items()},
                  current_best=best(scores), perfect_information_upper_bound=float(perfect - baseline))
    if signal is None:
        return result
    if any(row[s] is None for row in signals.values() for s in weights):
        result["evidence_status"] = "unknown_signal_accuracy"
        return result
    after = Fraction(0)
    outcomes = {}
    posterior = {}
    totals = {s: sum(row[s] for row in signals.values()) for s in weights}
    for outcome, row in signals.items():
        joint = {s: weights[s] * row[s] / totals[s] for s in weights}
        chance = sum(joint.values())
        options = weighted(actions, joint)
        after += max(options.values())
        outcomes[outcome] = {"probability": float(chance), "best": best(options) if chance else []}
        posterior[outcome] = ({s: float(joint.get(s, 0) / chance) for s in priors}
                              if chance else None)
    value = after - baseline
    result.update(evidence_status="compared" if cost is not None else "unknown_cost",
                  outcomes=outcomes, posterior_by_outcome=posterior, expected_payoff_after_signal=float(after),
                  evidence_gross_value=float(value),
                  evidence_net_value=None if cost is None else float(value - cost))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="行动、情景、依据与可选证据的 JSON 文件")
    parser.add_argument("--output", help="独占创建决策快照，已存在会报错；省略则写至标准输出")
    args = parser.parse_args()
    emit(evaluate(load_json(args.input)), args.output)


if __name__ == "__main__":
    raise SystemExit(cli(main))
