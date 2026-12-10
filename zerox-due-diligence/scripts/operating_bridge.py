"""根据可比期间的已知金额或量价数据复算经营变动，保留未能归属的差额。"""
import argparse
import json
from decimal import Decimal, DecimalException, Inexact, localcontext
from pathlib import Path

from common import cli, emit, fail


def fields(obj, required, label):
    if not isinstance(obj, dict) or set(obj) != set(required):
        fail(f"{label} 需要以下字段：{', '.join(required)}")


def text(value, label):
    if not isinstance(value, str) or not value.strip():
        fail(f"{label} 须为非空文字")
    return value.strip()


def pair(value, label):
    if not isinstance(value, list) or len(value) != 2:
        fail(f"{label} 须为按两期顺序排列的数组")
    numbers = []
    for item in value:
        if item is None:
            numbers.append(None)
        elif type(item) in (int, float, Decimal) and Decimal(str(item)).is_finite():
            numbers.append(Decimal(str(item)))
        else:
            fail(f"{label} 只能填写有限数字或 null")
    return numbers


def difference(before, after):
    return None if before is None or after is None else after - before


def product(a, b):
    return None if a is None or b is None else a * b


def amount(value):
    """在输出中保留十进制精度；原始数据期间内允许负贡献和显式零。"""
    if value is None:
        return None
    if value == 0:
        return "0"
    return format(value.normalize(), "f")


def calculate(spec):
    try:
        with localcontext() as ctx:
            ctx.prec = 64
            ctx.traps[Inexact] = True
            return bridge(spec)
    except DecimalException:
        fail("计算精度超过 64 位有效数字或指数超出范围；请核对原始单位与数量级")


def bridge(spec):
    required = ("metric", "scope", "unit", "periods", "total", "components")
    fields(spec, required, "输入")
    header = {key: text(spec[key], key) for key in ("metric", "scope", "unit")}
    periods = spec["periods"]
    if not isinstance(periods, list) or len(periods) != 2:
        fail("periods 须按前期、本期填写两个不同的期间")
    periods = [text(label, "periods") for label in periods]
    if periods[0] == periods[1]:
        fail("两个比较期间不能相同")
    fields(spec["total"], ("values", "source"), "total")
    total = pair(spec["total"]["values"], "total.values")
    total_source = text(spec["total"]["source"], "total.source")
    if not isinstance(spec["components"], list) or not spec["components"]:
        fail("components 须列出至少一个待分析分项")

    rows, names = [], set()
    level_sums = [Decimal(0), Decimal(0)]
    known_change = Decimal(0)
    incomplete = False
    has_known_change = False
    for component in spec["components"]:
        if not isinstance(component, dict):
            fail("每个分项须为对象")
        drivers = {}
        if "values" in component:
            fields(component, ("name", "source", "values"), "金额分项")
            levels = pair(component["values"], "values")
            effects = {"change": difference(*levels)}
        else:
            fields(component, ("name", "source", "price", "quantity"), "量价分项")
            prices = pair(component["price"], "price")
            quantities = pair(component["quantity"], "quantity")
            drivers = {"price": list(map(amount, prices)), "quantity": list(map(amount, quantities))}
            dp, dq = difference(*prices), difference(*quantities)
            levels = [product(p, q) for p, q in zip(prices, quantities)]
            effects = {"quantity": product(prices[0], dq), "price": product(quantities[0], dp),
                       "interaction": product(dp, dq)}
        name = text(component["name"], "name")
        if name in names:
            fail(f"分项名重复：{name}")
        names.add(name)
        for index, value in enumerate(levels):
            if value is not None:
                level_sums[index] += value
        for value in effects.values():
            if value is None:
                incomplete = True
            else:
                known_change += value
                has_known_change = True
        rows.append({"name": name, "source": text(component["source"], "source"), **drivers,
                     "amounts": [amount(value) for value in levels], "change": amount(difference(*levels)),
                     "contributions": {k: amount(v) for k, v in effects.items()}})

    total_change = difference(*total)
    residual = difference(known_change, total_change)
    level_gaps = [difference(known, reported) for known, reported in zip(level_sums, total)]
    reconciled = not incomplete and residual == 0 and all(gap == 0 for gap in level_gaps)
    return {**header, "periods": periods, "total": {"values": list(map(amount, total)), "source": total_source},
            "reported_change": amount(total_change), "components": rows,
            "known_contribution": amount(known_change) if has_known_change else None,
            "unexplained_change": amount(residual), "unallocated_by_period": list(map(amount, level_gaps)),
            "status": "reconciled" if reconciled else "partial"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="两期经营驱动输入 JSON；示例见 references/operating-drivers.md")
    parser.add_argument("--output", help="写入新的 JSON 文件，默认标准输出")
    args = parser.parse_args()
    with Path(args.input).open(encoding="utf-8-sig") as handle:
        try:
            spec = json.load(handle, parse_float=Decimal, parse_constant=lambda value: fail(f"非法数值：{value}"))
        except json.JSONDecodeError as exc:
            fail(f"无法读取输入 JSON：{exc}")
    emit(calculate(spec), args.output)


if __name__ == "__main__":
    raise SystemExit(cli(main))
