"""复算单期净利润与经营现金的差额、税后调整情景及再投资后的现金区间。"""
import argparse
import json
from decimal import Decimal, DecimalException, Inexact, localcontext
from pathlib import Path

from common import cli, emit, fail
from operating_bridge import amount, fields, text


def number(value, label, *, outlay=False):
    if value is None:
        return None
    if type(value) not in (int, float, Decimal):
        fail(f"{label} 须为有限数值或 null")
    value = Decimal(str(value))
    if not value.is_finite() or (outlay and value < 0):
        fail(f"{label} 须为有限数值；支出字段须以正数或零填入")
    return value


def sourced(row, label, *, outlay=False):
    fields(row, ("value", "source"), label)
    text(row["source"], f"{label}.source")
    return number(row["value"], label, outlay=outlay)


def items(rows, keys, label):
    if not isinstance(rows, list):
        fail(f"{label} 须为数组")
    names = set()
    for row in rows:
        fields(row, keys, label)
        name = text(row["name"], "name")
        if name in names:
            fail(f"{label} 项目重复：{name}")
        names.add(name)
        text(row["source"], "source")
        yield row


def bridge(profit, ocf, spec):
    fields(spec, ("complete", "items"), "bridge")
    if type(spec["complete"]) is not bool:
        fail("bridge.complete 须为布尔值")
    known, missing, details = [], [], []
    wc_effects = []
    for row in items(spec["items"], ("name", "kind", "value", "source"), "bridge.items"):
        kind = row["kind"]
        if kind not in ("noncash", "working_capital_cash_effect", "other_reconciliation"):
            fail("bridge 项类型非法；营运资金项只能录入已调节的本期现金影响")
        value = number(row["value"], row["name"])
        if value is None:
            missing.append(row["name"])
        else:
            known.append(value)
            if kind == "working_capital_cash_effect":
                wc_effects.append(value)
        details.append({**row, "value": amount(value)})
    residual = None if profit is None or ocf is None else ocf - profit - sum(known)
    reconciled = spec["complete"] and not missing and residual == 0
    return {"items": details, "declared_complete": spec["complete"], "missing_items": missing,
            "known_adjustments": amount(sum(known)) if known else None,
            "known_working_capital_cash_effect": amount(sum(wc_effects)) if wc_effects else None,
            "unexplained_ocf": amount(residual), "status": "reconciled" if reconciled else "partial"}


def normalized(profit, rows):
    if rows is None:
        return {"status": "not_assessed", "items": [], "profit_range": None}
    low = high = profit
    details = []
    keys = ("name", "treatment", "profit_effect_after_tax", "rationale", "source")
    for row in items(rows, keys, "normalizations"):
        treatment = row["treatment"]
        if treatment not in ("remove", "disputed"):
            fail("treatment 须为 remove 或 disputed")
        text(row["rationale"], "rationale")
        value = number(row["profit_effect_after_tax"], row["name"])
        details.append({**row, "profit_effect_after_tax": amount(value)})
        if value is None:
            low = high = None
        elif low is not None:
            low -= value if treatment == "remove" else max(0, value)
            high -= value if treatment == "remove" else min(0, value)
    bounds = None if low is None else [amount(low), amount(high)]
    return {"items": details, "status": "identified_items_only" if bounds else "insufficient",
            "profit_range": bounds}


def reinvestment(ocf, spec):
    fields(spec, ("gross_capex", "maintenance", "identified_growth", "other_required_cash"), "reinvestment")
    gross = sourced(spec["gross_capex"], "gross_capex", outlay=True)
    growth = sourced(spec["identified_growth"], "identified_growth", outlay=True)
    other = sourced(spec["other_required_cash"], "other_required_cash", outlay=True)
    maint = spec["maintenance"]
    fields(maint, ("low", "high", "basis", "source"), "maintenance")
    text(maint["source"], "maintenance.source")
    if maint["basis"] not in ("disclosed", "scenario", "unknown"):
        fail("maintenance.basis 须为 disclosed、scenario 或 unknown")
    low, high = (number(maint[k], f"maintenance.{k}", outlay=True) for k in ("low", "high"))
    if (low is None) != (high is None) or (low is None) != (maint["basis"] == "unknown"):
        fail("已知维持投入须给出两个端点；未知时两个端点均填 null 并标注 unknown")
    if low is not None and low > high:
        fail("维持投入区间上下界颠倒")
    if gross is not None and (high or 0) + (growth or 0) > gross:
        fail("维持投入与独立识别的扩张支出合计超过总资本支出；请核对重叠或口径")

    def after_maintenance(cash):
        if cash is None or low is None:
            return None
        return [amount(cash - high), amount(cash - low)]

    before_maintenance = None if None in (ocf, other, growth) else ocf - other - growth
    # 总支出已包含维持和扩张投入，不能再加一次。无需先完成用途拆分。
    after_gross = None if None in (ocf, gross) else ocf - gross
    after_required = None if None in (after_gross, other) else after_gross - other
    coverage = "insufficient_data"
    if before_maintenance is not None and low is not None:
        if growth == 0:
            coverage = "no_identified_growth_outlay"
        elif before_maintenance >= high:
            coverage = "covers_identified_growth"
        elif before_maintenance < low:
            coverage = "shortfall"
        else:
            coverage = "depends_on_maintenance"
    return {"gross_capex": {**spec["gross_capex"], "value": amount(gross)},
            "maintenance": {**maint, "low": amount(low), "high": amount(high)},
            "identified_growth": {**spec["identified_growth"], "value": amount(growth)},
            "other_required_cash": {**spec["other_required_cash"], "value": amount(other)},
            "ocf_after_gross_capex": amount(after_gross),
            "cash_after_gross_capex_and_other_required": amount(after_required),
            "cash_before_maintenance_after_required_and_identified_growth": amount(before_maintenance),
            "ocf_after_maintenance_range": after_maintenance(ocf),
            "unclassified_capex_range": after_maintenance(None if None in (gross, growth) else gross - growth),
            "cash_after_maintenance_required_and_identified_growth_range": after_maintenance(before_maintenance),
            "identified_growth_coverage": coverage}


def cash_rollforward(spec, ocf, gross_capex):
    fields(spec, ("opening", "closing", "complete", "items"), "cash_rollforward")
    if type(spec["complete"]) is not bool:
        fail("cash_rollforward.complete 须为布尔值")
    balances = {}
    for key in ("opening", "closing"):
        row = spec[key]
        fields(row, ("value", "scope", "source"), key)
        scope = None if row["scope"] is None else text(row["scope"], f"{key}.scope")
        balances[key] = {"scope": scope, "source": text(row["source"], f"{key}.source"),
                         "value": number(row["value"], key)}
    opening, closing = balances["opening"], balances["closing"]
    if None in (opening["scope"], closing["scope"]):
        scope_status = "unknown"
    elif opening["scope"] == closing["scope"]:
        scope_status = "comparable"
    else:
        scope_status = "different"

    movements = {"reported_ocf": ocf, "gross_capex_cash_effect": None if gross_capex is None else -gross_capex}
    details = []
    for row in items(spec["items"], ("name", "kind", "value", "source"), "cash_rollforward.items"):
        if row["kind"] not in ("acquisition_net", "other_investing", "dividends", "other_financing",
                               "fx_effect", "other_reported_effect"):
            fail("现金余额调节只能加入尚未计入的本期现金变动或报表列示的汇率等影响")
        name = text(row["name"], "name")
        if name in movements:
            fail(f"现金变动已计入：{name}")
        value = number(row["value"], name)
        movements[name] = value
        details.append({**row, "value": amount(value)})
    known = [v for v in movements.values() if v is not None]
    missing = [k for k, v in movements.items() if v is None]
    total = sum(known) if known else None
    complete = spec["complete"] and not missing
    comparable = scope_status == "comparable"
    change = None
    if comparable and None not in (opening["value"], closing["value"]):
        change = closing["value"] - opening["value"]
    implied = None
    if comparable and complete and opening["value"] is not None:
        implied = opening["value"] + total
    gap = None if change is None or total is None else change - total
    return {**{k: {**v, "value": amount(v["value"])} for k, v in balances.items()},
            "scope_status": scope_status, "declared_complete": spec["complete"], "missing_movements": missing,
            "reported_ocf": amount(ocf), "gross_capex_cash_effect": amount(movements["gross_capex_cash_effect"]),
            "items": details, "known_cash_movement": amount(total), "reported_change": amount(change),
            "implied_closing_from_complete_movements": amount(implied), "unexplained_change": amount(gap),
            "status": "reconciled" if complete and gap == 0 else "partial"}


def calculate(spec):
    header = ("scope", "period", "unit", "accounting_basis")
    required = (*header, "reported_profit", "reported_ocf", "bridge", "normalizations", "reinvestment")
    has_rollforward = isinstance(spec, dict) and "cash_rollforward" in spec
    fields(spec, (*required, "cash_rollforward") if has_rollforward else required, "输入")
    context = {key: text(spec[key], key) for key in header}
    try:
        with localcontext() as ctx:
            ctx.prec = 64
            ctx.traps[Inexact] = True
            profit = sourced(spec["reported_profit"], "reported_profit")
            ocf = sourced(spec["reported_ocf"], "reported_ocf")
            result = {**context, "reported_profit": {**spec["reported_profit"], "value": amount(profit)},
                    "reported_ocf": {**spec["reported_ocf"], "value": amount(ocf)},
                    "bridge": bridge(profit, ocf, spec["bridge"]),
                    "normalization": normalized(profit, spec["normalizations"]),
                    "reinvestment": reinvestment(ocf, spec["reinvestment"])}
            if has_rollforward:
                gross = number(spec["reinvestment"]["gross_capex"]["value"], "gross_capex", outlay=True)
                result["cash_rollforward"] = cash_rollforward(spec["cash_rollforward"], ocf, gross)
            return result
    except DecimalException:
        fail("计算精度超出范围，请核对原始单位与数量级")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="单期同口径 JSON，见 references/economic-reconstruction.md")
    parser.add_argument("--output", help="写入新 JSON 文件，默认标准输出")
    args = parser.parse_args()
    with Path(args.input).open(encoding="utf-8-sig") as handle:
        try:
            data = json.load(handle, parse_float=Decimal, parse_constant=lambda value: fail(f"非法数字：{value}"))
        except json.JSONDecodeError as exc:
            fail(f"JSON 解析失败：{exc}")
    emit(calculate(data), args.output)


if __name__ == "__main__":
    raise SystemExit(cli(main))
