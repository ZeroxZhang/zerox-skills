"""用多种独立方法估算未披露指标的区间，检查方法独立性与结果重叠；结果始终是推断。"""
import argparse
import ast
import copy
import itertools
import math
import re
from fractions import Fraction
from pathlib import Path

from common import CONTRACT, InputError, cli, emit, fail, finite as common_finite, indices, load_json, read_project, source_issue

TOP_FIELDS = {"estimate_id", "metric", "entity_id", "scope", "period", "unit", "purpose", "claim_id", "methods"}
TOP_OPTIONAL = {"metric_type", "currency"}
METHOD_FIELDS = {"method_id", "name", "formula", "inputs", "limitations"}
METHOD_OPTIONAL = {"unit_factor", "model", "anchor_evidence_id", "dependency_groups"}
INPUT_FIELDS = {"low", "base", "high", "unit", "basis", "evidence_ids", "rationale"}
STATUS_NAMES = {"triangulated": "多方法交叉印证", "divergent": "方法结果分歧", "insufficient": "独立方法不足"}
MEANING = "估算是本项目的推断，不是披露数据；区间来自输入上下限的组合，不是统计置信区间。"
# 估算模型标签，方法见 references/revenue-estimation.md；用于排除弱模型和评定置信度，不改变区间计算。
MODELS = {
    "disclosure": "披露锚定", "top_down": "自上而下", "bottom_up": "自下而上", "supply": "供给侧/产能",
    "headcount": "人员倒推", "expense": "费用倒推", "valuation": "估值反推", "value_chain": "价值链/上下游",
    "comparable": "可比对标", "regression": "统计回归",
}
# 估值含成长性溢价与市场情绪，用它反推收入是循环论证：只留作数量级参照，不参与交叉验证。
CHECK_ONLY_MODELS = {"valuation"}
CONFIDENCE_NAMES = {"high": "高", "medium": "中", "low": "低"}
CENTRAL_MEANING = "中枢是独立方法重叠区间的中点，仅作阅读锚点，不是点估计或期望值。"


def finite(value, label="数值"):
    try:
        return common_finite(value, label)
    except OverflowError:
        fail(f"{label} 超出可计算的有限数值范围")


def text(value, label):
    if not isinstance(value, str) or not value.strip():
        fail(f"{label} 必须为非空文字")
    if "{{" in value or "}}" in value:
        fail(f"{label} 残留模板占位符")
    return value


def significant(value, digits=3):
    """按有效数字取整，避免呈现比方法精度更细的数字。"""
    value = finite(value, "估算结果")
    if value == 0:
        return 0.0
    return round(value, digits - 1 - math.floor(math.log10(abs(value))))


def display(value):
    """数值用于文字时去掉无意义的小数位，不加千分位以外的精度。"""
    value = finite(value, "估算结果")
    if 0 < abs(value) < 0.0001:
        return f"{value:.4g}"
    return f"{value:,.4f}".rstrip("0").rstrip(".") if value % 1 else f"{value:,.0f}"


def interval(op, left, right):
    """闭区间四则运算；除数区间含零时没有有界结果。"""
    (a, b), (c, d) = left, right
    if isinstance(op, ast.Add):
        return a + c, b + d
    if isinstance(op, ast.Sub):
        return a - d, b - c
    if isinstance(op, ast.Div):
        if c <= 0 <= d:
            fail("公式除数的区间包含 0，无法得到有界估算")
        c, d = 1 / d, 1 / c
    products = (a * c, a * d, b * c, b * d)
    return min(products), max(products)


def evaluate(formula, ranges, factor=1):
    """只允许输入名、数字、括号和四则运算，不执行任意代码。"""
    try:
        tree = ast.parse(formula, mode="eval")
    except (SyntaxError, ValueError, TypeError, RecursionError):
        fail(f"公式语法错误：{formula}")
    names, constants = set(), []

    def walk(node):
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            left, right = walk(node.left), walk(node.right)
            # 只拦截可以确定的抵消。真实观测的零值仍是有效输入。
            if isinstance(node.op, (ast.Sub, ast.Div)) and ast.dump(node.left) == ast.dump(node.right):
                fail("公式两侧完全相同，相减或相除会抵消输入，无法提供独立依据")
            if isinstance(node.op, ast.Mult):
                for part, bounds in ((node.left, left), (node.right, right)):
                    if bounds == (0, 0) and not any(isinstance(n, ast.Name) for n in ast.walk(part)):
                        fail("公式中乘以常数零会抵消输入，无法提供独立依据")
            return interval(node.op, left, right)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            low, high = walk(node.operand)
            return -high, -low
        if isinstance(node, ast.Name):
            if node.id not in ranges:
                fail(f"公式使用了未定义的输入：{node.id}")
            names.add(node.id)
            return tuple(Fraction(str(v)) for v in ranges[node.id])
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            value = finite(node.value, "公式常数")
            constants.append(value)
            exact = Fraction(str(value))
            return exact, exact
        fail(f"公式只允许输入名、数字、括号和 + - * /：{formula}")

    try:
        # 先用十进制输入的精确分数运算，单位换算后再转浮点，避免 0.1 × 3 与 0.3 被判分歧。
        result = tuple(finite(float(x * Fraction(str(factor))), "公式结果") for x in walk(tree))
    except (ValueError, OverflowError, ZeroDivisionError, RecursionError) as exc:
        fail(str(exc))
    return result, names, constants


def sensitivity(formula, ranges, bases, factor, base):
    """逐项变动到两个端点，其他输入固定在基准值；仅用于选择补证优先级。"""
    rows = []
    for name, (low, high) in ranges.items():
        if low == high:
            continue
        values = [evaluate(formula, {**bases, name: (v, v)}, factor)[0][0] for v in (low, high)]
        swing = finite(max(base, *values) - min(base, *values), f"{name} 敏感性变动幅度")
        rows.append({"input": name, "at_low": values[0], "at_high": values[1], "swing": swing})
    return sorted(rows, key=lambda row: (-row["swing"], row["input"]))


def check_input(name, item, label):
    if not isinstance(item, dict) or set(item) != INPUT_FIELDS:
        fail(f"{label} 需 {sorted(INPUT_FIELDS)}")
    values = []
    for key in ("low", "base", "high"):
        if item[key] is None:
            fail(f"{label}.{key} 缺失；没有依据就不要估算，改为登记缺口")
        values.append(finite(item[key], f"{label}.{key}"))
    if not values[0] <= values[1] <= values[2]:
        fail(f"{label} 需满足 low ≤ base ≤ high")
    text(item["unit"], f"{label}.unit")
    text(item["rationale"], f"{label}.rationale")
    if item["basis"] not in ("evidence", "assumption"):
        fail(f"{label}.basis 需为 evidence 或 assumption")
    ids = item["evidence_ids"]
    if (not isinstance(ids, list)
            or not all(isinstance(x, str) and re.fullmatch(r"E-[0-9]{4,}", x) for x in ids)
            or len(ids) != len(set(ids))):
        fail(f"{label}.evidence_ids 必须为不重复的证据 ID 数组")
    if item["basis"] == "evidence" and not ids:
        fail(f"{label} 标为 evidence 但没有证据 ID")
    return values


def source_origin_groups(source_id, sources, label):
    """同源组沿转载链继承；循环和断链不能证明独立。"""
    groups, visited = set(), set()
    if not source_id:
        fail(f"{label} 缺少有效来源")
    while source_id:
        if source_id in visited:
            fail(f"{label} 的来源链存在循环：{source_id}")
        visited.add(source_id)
        source = sources.get(source_id)
        origin = source.get("origin_group") if source else None
        if not isinstance(origin, str) or not origin.strip():
            fail(f"{label} 缺少有效来源或同源组：{source_id}")
        groups.add(origin.strip())
        source_id = source.get("upstream_source_id")
    return groups


def confirmed_anchor(method, spec, idx):
    """支持升级置信度的锚点须在公式中保留原件披露的定量实数。"""
    eid = method.get("anchor_evidence_id")
    if eid is None or idx is None:
        return False
    row = idx["evidence-ledger"][eid]
    source = idx["source-register"][row["source_id"]]
    if (row.get("attribute") != "actual" or row.get("numeric") is not True
            or row.get("entity_id") != spec["entity_id"] or row.get("scope") != spec["scope"]
            or not row.get("period_start") or not row.get("period_end")
            or source.get("grade") != "S" or source.get("authenticity") != "checked"
            or source.get("access_status") not in ("full_text", "partial_text")
            or source.get("time_scope") != "as_of" or source.get("upstream_source_id")):
        return False
    if spec.get("currency") and row.get("currency") != spec["currency"]:
        return False
    # 锚点使用原单位和确定金额；外推、场景折减和单位转换通过其他输入或因子表达。
    return any(item["basis"] == "evidence" and eid in item["evidence_ids"]
               and item["unit"] == row.get("unit") == spec["unit"]
               and item["low"] == item["base"] == item["high"] == row.get("value")
               for item in method["inputs"].values())


def rate_confidence(backed, groups, status):
    """各组独立评定后取最低等级，以免把一组的锚点和另一组的一致性拼在一起。"""
    if status != "triangulated":
        return "low", "尚未形成独立方法的交叉印证，只能评为低。"
    by_id = {m["method_id"]: m for m in backed}
    ratings = []
    for group in groups:
        members = [by_id[mid] for mid in group["method_ids"]]
        size = len(members)
        centers = [(Fraction(str(m["low"])) + Fraction(str(m["high"]))) / 2 for m in members]
        mean = sum(centers) / size
        spread = (max(centers) - min(centers)) / abs(mean) if mean else math.inf
        anchors = sorted(m["anchor_evidence_id"] for m in members if m["confirmed_anchor"])
        basis = f"{size}种独立方法，{'有' if anchors else '无'}披露锚点，" + (
            "方法中点偏差无法计算" if spread == math.inf else f"方法中点最大偏差{float(spread):.0%}")
        grade = 0
        if anchors:
            basis += f"（锚点 {', '.join(anchors)}）"
        if anchors and spread <= Fraction(15, 100):
            grade = 2
        elif spread <= Fraction(30, 100) and (size >= 3 or anchors):
            grade = 1
        if len(groups) > 1:
            basis += f"（组 {', '.join(group['method_ids'])}，按各组最低评级）"
        ratings.append((grade, -spread, basis))
    grade, _, basis = min(ratings)
    return ("low", "medium", "high")[grade], basis


def triangulate(spec, cfg=None, data=None):
    warnings = []
    if not isinstance(spec, dict) or not TOP_FIELDS <= set(spec) <= TOP_FIELDS | TOP_OPTIONAL:
        fail(f"估算文件需 {sorted(TOP_FIELDS)}，可选 {sorted(TOP_OPTIONAL)}")
    if "metric_type" in spec and spec["metric_type"] != "annual_revenue":
        fail("metric_type 需为 annual_revenue 或省略")
    if "currency" in spec and not (isinstance(spec["currency"], str) and re.fullmatch(r"[A-Z]{3}", spec["currency"])):
        fail("currency 需为三位大写字母币种代码或省略")
    if not isinstance(spec["estimate_id"], str) or not re.fullmatch(r"EST-[0-9]{2,}", spec["estimate_id"]):
        fail("estimate_id 格式为 EST-01")
    for key in ("metric", "period", "unit", "purpose"):
        text(spec[key], key)
    if not isinstance(spec["entity_id"], str) or not re.fullmatch(r"ENT-[0-9]{4,}", spec["entity_id"]):
        fail("entity_id 需为主体 ID，如 ENT-0001")
    if spec["scope"] not in [s for s in CONTRACT["enums"]["scope"] if s != "not_applicable"]:
        fail("scope 需为 consolidated / standalone / segment / brand")
    if spec["claim_id"] is not None and not (isinstance(spec["claim_id"], str) and re.fullmatch(r"C-[0-9]{4,}", spec["claim_id"])):
        fail("claim_id 需为声明 ID 或 null")
    methods = spec["methods"]
    if not isinstance(methods, list) or not 1 <= len(methods) <= 10:
        fail("methods 需为 1–10 种方法")
    idx = indices(data) if data else None
    if idx:
        if spec["entity_id"] not in idx["entity-map"]:
            fail(f"估算主体不存在：{spec['entity_id']}")
        if idx["entity-map"][spec["entity_id"]].get("entity_type") == "person":
            fail("自然人仅用于相关角色与控制关系，不能作为商业指标估算对象")
    else:
        warnings.append("未提供 --project：只能试算区间，无法核对证据存在和来源独立性，状态保持 insufficient，不能直接进入报告。")
    results, seen = [], set()
    for method in methods:
        if not isinstance(method, dict) or not METHOD_FIELDS <= set(method) <= METHOD_FIELDS | METHOD_OPTIONAL:
            fail(f"方法需 {sorted(METHOD_FIELDS)}，可选 {sorted(METHOD_OPTIONAL)}")
        mid = method["method_id"]
        if not isinstance(mid, str) or not re.fullmatch(r"M[0-9]+", mid) or mid in seen:
            fail(f"method_id 非法或重复：{mid!r}")
        seen.add(mid)
        model = method.get("model")
        if model is not None and (not isinstance(model, str) or model not in MODELS):
            fail(f"{mid}.model 需为 {'/'.join(MODELS)} 或省略")
        dependencies = method.get("dependency_groups", [])
        if not isinstance(dependencies, list):
            fail(f"{mid}.dependency_groups 需为共同假设或样本的标识数组")
        dependencies = [text(x, f"{mid}.dependency_groups").strip() for x in dependencies]
        if len(set(dependencies)) != len(dependencies):
            fail(f"{mid}.dependency_groups 不得重复")
        for key in ("name", "formula", "limitations"):
            text(method[key], f"{mid}.{key}")
        factor = finite(method.get("unit_factor", 1), f"{mid}.unit_factor")
        if factor <= 0:
            fail(f"{mid}.unit_factor 必须为正数")
        if not isinstance(method["inputs"], dict) or not method["inputs"]:
            fail(f"{mid}.inputs 不能为空")
        ranges, bases, evidence_ids, assumptions = {}, {}, [], []
        for name, item in method["inputs"].items():
            if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
                fail(f"{mid} 输入名需为英文标识符：{name}")
            low, base, high = check_input(name, item, f"{mid}.{name}")
            ranges[name], bases[name] = (low, high), (base, base)
            evidence_ids.extend(item["evidence_ids"])
            if item["basis"] == "assumption":
                assumptions.append(name)
        (low, high), used, constants = evaluate(method["formula"], ranges, factor)
        (base, _), _, _ = evaluate(method["formula"], bases, factor)
        unused = set(ranges) - used
        if unused:
            fail(f"{mid} 有未进入公式的输入：{sorted(unused)}")
        if constants:
            warnings.append(f"{mid} 公式含常数 {constants}：只应是单位换算，经营假设请改为带依据的输入。")
        evidence_ids = list(dict.fromkeys(evidence_ids))
        anchor_id = method.get("anchor_evidence_id")
        if "anchor_evidence_id" in method and (model != "disclosure" or anchor_id not in evidence_ids):
            fail(f"{mid}.anchor_evidence_id 须指向披露锚定方法的公式输入所引用的证据")
        groups = set()
        if idx:
            for eid in evidence_ids:
                evidence = idx["evidence-ledger"].get(eid)
                if not evidence:
                    fail(f"{mid} 引用的证据不存在：{eid}")
                groups.update(source_origin_groups(evidence["source_id"], idx["source-register"], f"{mid} 的证据 {eid}"))
                cutoff = (cfg or {}).get("as_of_date")
                issue = source_issue(idx["source-register"][evidence["source_id"]], cutoff)
                if issue:
                    fail(f"{mid} 的证据 {eid}：{issue}")
                if (cutoff and evidence["attribute"] == "actual" and evidence.get("period_end")
                        and evidence["period_end"] > cutoff):
                    fail(f"{mid} 的证据 {eid}：实际数据期间晚于基准日")
                if evidence["attribute"] == "forecast":
                    warnings.append(f"{mid} 使用了预测证据 {eid}；估算历史期间时须说明为何适用。")
        backed = len(assumptions) < len(ranges)
        if not backed:
            warnings.append(f"{mid} 的输入全部是假设，不能作为三角验证的一条独立方法。")
        anchor = confirmed_anchor(method, spec, idx)
        if model == "disclosure" and not anchor:
            warnings.append(f"{mid} 的披露锚点未核实：指定 anchor_evidence_id 并核对原始披露、主体、范围、金额与单位；本方法不获锚点评级。")
        results.append({"method_id": mid, "name": method["name"], "model": model,
                        "anchor_evidence_id": anchor_id, "confirmed_anchor": anchor,
                        "model_name": MODELS[model] if model else None, "formula": method["formula"],
                        "unit_factor": factor, "inputs": copy.deepcopy(method["inputs"]),
                        "low": low, "base": base, "high": high, "evidence_ids": sorted(evidence_ids),
                        "dependency_groups": sorted(dependencies),
                        "sensitivity": sensitivity(method["formula"], ranges, bases, factor, base),
                        "origin_groups": sorted(groups), "assumption_inputs": assumptions,
                        "evidence_backed": backed, "check_only": model in CHECK_ONLY_MODELS,
                        "limitations": method["limitations"]})

    def independent(a, b):
        return (idx is not None and not set(a["evidence_ids"]) & set(b["evidence_ids"])
                and not set(a["origin_groups"]) & set(b["origin_groups"])
                and not set(a["dependency_groups"]) & set(b["dependency_groups"]))

    results.sort(key=lambda m: m["method_id"])
    # 仅作参照的模型即使有证据也不参与交叉验证，避免估值与收入互相印证。
    backed = [m for m in results if m["evidence_backed"] and not m["check_only"]]
    for key in sorted({key for m in backed for key in m["dependency_groups"]}):
        related = [m["method_id"] for m in backed if key in m["dependency_groups"]]
        if len(related) > 1:
            warnings.append(f"{'、'.join(related)} 共用决定性假设或样本「{key}」，这些方法不能相互印证。")
    for method in results:
        if method["check_only"]:
            warnings.append(f"{method['method_id']} 属于仅作参照的模型（{method['model_name']}）：结果只用于判断数量级，"
                            "不计入交叉验证，也不得与估值互相印证。")
    # 保留所有极大独立组，不挑第一个组合；相关方法不能重复收窄区间。
    groups = []
    for size in range(2, len(backed) + 1):
        for group in itertools.combinations(backed, size):
            if (all(independent(a, b) for a, b in itertools.combinations(group, 2))
                    and not any(m not in group and all(independent(m, a) for a in group) for m in backed)):
                low, high = max(m["low"] for m in group), min(m["high"] for m in group)
                groups.append({"method_ids": [m["method_id"] for m in group],
                               "overlap": {"low": low, "high": high} if low <= high else None})
    groups.sort(key=lambda g: g["method_ids"])
    conflicts = [[a["method_id"], b["method_id"]] for a, b in itertools.combinations(backed, 2)
                 if max(a["low"], b["low"]) > min(a["high"], b["high"])]
    for method in results:
        method["independent_of"] = ([m["method_id"] for m in backed if m is not method and independent(method, m)]
                                   if method in backed else [])
    overlap = None
    if groups:
        status = "divergent" if conflicts else "triangulated"
        if status == "triangulated":
            # 多组独立验证时取各组重叠区间的外包络，不任取较窄的一组。
            overlap = {"low": min(g["overlap"]["low"] for g in groups),
                       "high": max(g["overlap"]["high"] for g in groups)}
    else:
        status = "insufficient"
    envelope = {"low": min(m["low"] for m in results), "high": max(m["high"] for m in results)}
    backed_envelope = ({"low": min(m["low"] for m in backed), "high": max(m["high"] for m in backed)} if backed else None)
    if envelope["low"] > 0 and envelope["high"] / envelope["low"] > 3:
        warnings.append("各方法区间上下限相差超过3倍，结论区分力有限；考虑补充证据收窄关键输入。")
    if status == "divergent":
        warnings.append(f"有证据方法的区间存在分歧 {conflicts}：不能选取一致的组合掩盖冲突，也不能取平均；正文分别列出并解释分歧。")
    if status == "insufficient":
        warnings.append("没有两种互相独立且有证据支撑的方法：不能作为三角验证结果呈现，补充证据或登记缺口。")
    central = significant(float((Fraction(str(overlap["low"])) + Fraction(str(overlap["high"]))) / 2)) if overlap else None
    confidence, confidence_basis = rate_confidence(backed, groups, status)
    if idx and spec["claim_id"]:
        claim = idx["claim-register"].get(spec["claim_id"])
        if not claim:
            fail(f"估算关联的声明不存在：{spec['claim_id']}")
        if claim["label"] != "【推断】" or claim["attribute"] != "estimate" or not claim["numeric"]:
            fail(f"{spec['claim_id']}：估算声明须为【推断】、attribute=estimate、numeric=true")
        for key in ("entity_id", "scope"):
            if claim.get(key) != spec[key]:
                fail(f"{spec['claim_id']}：估算与声明的 {key} 不一致；先统一估算输出口径，不能借关联跨越主体或范围")
        input_ids = {eid for method in results for eid in method["evidence_ids"]}
        support_ids = {eid for method in backed for item in method["inputs"].values()
                       if item["basis"] == "evidence" for eid in item["evidence_ids"]}
        links = [link for link in data["claim-evidence"] if link["claim_id"] == spec["claim_id"]]
        for eid in sorted(input_ids):
            matched = [link for link in links if link["evidence_id"] == eid]
            if not matched:
                fail(f"{spec['claim_id']}：估算输入 {eid} 未在 claim-evidence 关联")
            if eid in support_ids:
                matched = [link for link in matched if link.get("relation") == "supports"]
                if not matched:
                    fail(f"{spec['claim_id']}：估算输入 {eid} 缺少 supports 关联；背景或反驳证据不能充当支持依据")
            if not any(isinstance(link.get("bridge"), str) and link["bridge"].strip() for link in matched):
                fail(f"{spec['claim_id']}：输入 {eid} 缺少 bridge；须说明公式、期间、单位换算及适用边界")
        warnings.append(f"{spec['claim_id']}：机器只核对主体、范围和关联完整性；须人工对照声明正文与估算的期间（{spec['period']}）、单位（{spec['unit']}）及各 bridge 是否一致。")
        if status == "insufficient" and claim["verification"] == "verified":
            fail(f"{spec['claim_id']}：独立方法不足的估算不能标为已核实")
    elif spec["claim_id"] is None:
        warnings.append("尚未关联声明：进入报告前在 claim-register 登记【推断】声明并填写 claim_id。")

    points = [{"label": f'{m["method_id"]} {m["name"]}', "low": significant(m["low"]), "high": significant(m["high"]),
               "evidence_ids": m["evidence_ids"]} for m in backed if m["evidence_ids"]]
    independent_ids = sorted({mid for g in groups for mid in g["method_ids"]})
    if overlap:
        ids = sorted({e for m in backed if m["method_id"] in independent_ids for e in m["evidence_ids"]})
        points.append({"label": "独立验证组重叠区间的保守包络", "low": significant(overlap["low"]), "high": significant(overlap["high"]),
                       "evidence_ids": ids})
    formulas = "；".join(f'{m["method_id"]} = ({m["formula"]}) × {m["unit_factor"]:g}' for m in results)
    presentation = None
    if points and status != "insufficient":
        presentation = {
            "type": "chart", "chart_type": "range",
            "title": f'{spec["metric"]}估算区间：{STATUS_NAMES[status]}',
            "unit": spec["unit"], "period": spec["period"], "entity_id": spec["entity_id"], "kind": "estimate",
            "evidence_ids": list(dict.fromkeys(e for point in points for e in point["evidence_ids"])),
            "note": f"本项目估算，不是披露数据。{formulas}。区间由输入上下限组合得出，不是统计置信区间；"
                    + (f"中枢约{display(central)}为独立方法重叠区间的中点，仅作阅读锚点；" if central is not None else "")
                    + f"置信度{CONFIDENCE_NAMES[confidence]}（{confidence_basis}）。主要假设见底稿 {spec['estimate_id']}。",
            "points": points,
        }
    return {"metric_type": spec.get("metric_type"), "currency": spec.get("currency"),
            "estimate_id": spec["estimate_id"], "metric": spec["metric"], "entity_id": spec["entity_id"],
            "scope": spec["scope"], "period": spec["period"], "unit": spec["unit"], "purpose": spec["purpose"], "claim_id": spec["claim_id"],
            "status": status, "status_name": STATUS_NAMES[status],
            "independent_methods": independent_ids, "independent_groups": groups,
            "conflicting_methods": conflicts, "overlap": overlap, "envelope": envelope, "backed_envelope": backed_envelope,
            "central": central, "central_meaning": CENTRAL_MEANING,
            "confidence": confidence, "confidence_name": CONFIDENCE_NAMES[confidence], "confidence_basis": confidence_basis,
            "methods": results, "label": "【推断】", "attribute": "estimate",
            "presentation": presentation,
            "warnings": sorted(warnings), "meaning": MEANING}


def load_estimates(project, cfg, data):
    """计算工作区 estimates/ 下的全部估算；结果供报告披露块核对，错误与提示供 check_report 汇总。"""
    results, errors, warnings, seen = {}, [], [], set()
    for path in sorted((Path(project) / "estimates").glob("*.json")):
        try:
            result = triangulate(load_json(path), cfg, data)
        except (InputError, ValueError, TypeError, KeyError) as exc:
            errors.append(f"估算 {path.name}：{exc}")
            continue
        if result["estimate_id"] in seen:
            errors.append(f"估算 ID 重复：{result['estimate_id']}")
        seen.add(result["estimate_id"])
        results[result["estimate_id"]] = result
        warnings.extend(f"估算 {result['estimate_id']}：{w}" for w in result["warnings"])
    return results, errors, warnings


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", required=True, help="估算输入 JSON，模板见 templates/estimate-input.json")
    p.add_argument("--project", help="工作区；提供时核对证据、同源组与关联声明")
    p.add_argument("--output", help="可选 JSON 输出路径，默认标准输出，不覆盖")
    args = p.parse_args()
    cfg, data = read_project(args.project) if args.project else (None, None)
    result = triangulate(load_json(args.input), cfg, data)
    emit(result, args.output)
    return 1 if result["status"] == "insufficient" else 0


if __name__ == "__main__":
    raise SystemExit(cli(main))
