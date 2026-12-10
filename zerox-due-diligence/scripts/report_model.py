"""阅读稿数据校验。只验证可机器判断的约束，事实支持关系仍须人工复核。"""
from decimal import Decimal, localcontext
import re
from datetime import date
from urllib.parse import urlsplit

from common import brand_resolution, fail, finite, iso_date
from triangulate import significant

CURRENT_VERSION = "1.3"
VISUAL_VERSIONS = ("1.2", "1.3")
EXPLAINED_VERSIONS = ("1.1", "1.2", "1.3")
KINDS = {"actual": "历史数据", "estimate": "估算", "forecast": "预测", "company_claim": "企业自述", "mixed": "含不同数据属性"}
PROCESS_TITLES = r"检索日志|模块适用|研究完成范围|评分覆盖|完整声明核验|访谈提纲|资料请求清单|research coverage|search log"
# 年度收入是主报告的必披露项：每个报告用一个 revenue 块给出最近年度的实数、企业自述或估算区间。
REVENUE_BLOCK = ["type", "title", "entity_id", "scope", "unit", "currency", "basis_note", "rows", "gap_id", "note"]
REVENUE_ROW_COMMON = ["period", "kind", "evidence_ids", "note"]
REVENUE_KINDS = {"actual": "披露数据", "company_claim": "企业自述", "estimate": "估算【推断】"}
REVENUE_CONFIDENCE = {"high": "高", "medium": "中", "low": "低"}
RECENT_YEARS = 3
READER_TOPICS = {
    "identity": "公司是什么类型的业务，品牌与法律主体如何区分",
    "history_team": "何时创立、谁创办、处于什么发展阶段",
    "offering": "卖什么产品或服务，怎样定位与定价",
    "customers_markets": "谁使用、谁付款，面向哪些客户与市场",
    "transaction_flow": "一笔典型交易如何从需求走到交付和回款",
    "operating_model": "谁设计、生产、交付与服务，哪些自营、哪些依赖外部",
    "revenue_costs": "收入如何产生，主要成本与利润驱动是什么",
    "differentiation": "客户为什么选择它，差异化有哪些依据和边界",
}
EXTRA_TOPICS = {
    "financial_performance": "营收规模、营收构成、毛利率和净利率分别有什么依据、口径及缺口",
    "marketing": "通过什么渠道和营销方式获取客户，转化与复购效果如何",
    "competition": "主要竞争对手是谁，为什么可比，哪些维度相近或不同",
}
LEGACY_TOPICS = dict(READER_TOPICS)
READER_TOPICS.update(EXTRA_TOPICS)
BASIS = {"evidence": "资料支持", "company_claim": "公司口径", "inference": "分析示意", "unknown": "待核实"}


def annual_period(label, source_periods=()):
    """自然年用年份。跨年财年用具体日期，FY 年份简称按有依据的结算日解释。"""
    label = label.strip()
    year = re.fullmatch(r"([0-9]{4})\s*(?:自然年|年度|年)?", label)
    if year:
        year = int(year[1])
        if year:
            return date(year, 1, 1), date(year, 12, 31)
    span = re.fullmatch(r"(\d{4}-\d{2}-\d{2})\s*/\s*(\d{4}-\d{2}-\d{2})", label)
    if span:
        start, end = iso_date(span[1]), iso_date(span[2])
        if (end - start).days + 1 in (364, 365, 366, 371):
            return start, end
    fiscal = re.fullmatch(r"(?:FY\s*([0-9]{4})|([0-9]{4})\s*财年)", label, re.I)
    if fiscal:
        year = int(fiscal[1] or fiscal[2])
        candidates = {(start, end) for start, end in source_periods
                      if end.year == year and (end - start).days + 1 in (364, 365, 366, 371)}
        if len(candidates) == 1:
            return candidates.pop()
    fail(f"需写明完整会计年度：{label}；自然年写 YYYY，跨年或 52/53 周财年写 YYYY-MM-DD/YYYY-MM-DD")


def amount_matches(evidence, block, value):
    """等额披露只做同币种的单位换算，外汇换算须另交代依据。"""
    if (not evidence["numeric"] or evidence["value"] is None or evidence["attribute"] != "actual"
            or evidence["currency"] != block["currency"] or not evidence["unit"]):
        return False
    source_unit, report_unit = evidence["unit"].strip(), block["unit"].strip()
    scales = {"元": 1, "千元": 1000, "万元": 10000, "百万元": 1000000, "亿元": 100000000}
    if source_unit != report_unit and (source_unit not in scales or report_unit not in scales):
        return False
    return (Decimal(str(evidence["value"])) * scales.get(source_unit, 1)
            == Decimal(str(value)) * scales.get(report_unit, 1))


def validate_content(content, cfg, data, estimates=None):
    """estimates 为工作区估算结果 {estimate_id: 结果}；提供时核对收入披露块与估算底稿一致。"""
    evidence = {r["evidence_id"]: r for r in data["evidence-ledger"]}
    entities = {r["entity_id"] for r in data["entity-map"]} | {"industry"}
    entity_types = {r["entity_id"]: r["entity_type"] for r in data["entity-map"]}
    gaps = {r["gap_id"]: r for r in data["gap-register"]}
    sources = {r["source_id"]: r for r in data["source-register"]}
    people = {r["entity_id"] for r in data["entity-map"] if r["entity_type"] == "person"}
    brand_target = any(r["entity_id"] == cfg["target_id"] and r["entity_type"] == "brand" for r in data["entity-map"])
    used = set()
    chart_count = 0
    warnings = []
    explanations = {}
    business_flows = 0
    ownership_maps = 0
    history_sections = []
    people_sections = []
    images = 0
    matrices = 0
    diagrams = 0
    revenue = {"status": None, "section_id": None, "entity_id": None, "scope": None, "rows": 0,
               "gap_id": None, "latest_period": None}

    def obj(value, required, optional, label):
        if not isinstance(value, dict):
            fail(f"{label} 必须为对象")
        missing, extra = set(required) - value.keys(), value.keys() - set(required) - set(optional)
        if missing or extra:
            fail(f"{label} 字段不符：缺少 {sorted(missing)}；未知 {sorted(extra)}")

    def text(value, label):
        if not isinstance(value, str) or not value.strip():
            fail(f"{label} 必须为非空文字")
        if "{{" in value or "}}" in value:
            fail(f"{label} 残留模板占位符")
        for token in re.findall(r"\[(E-[^\]\s]+)\]", value):
            refs([token], label)

    def array(value, label, minimum=1):
        if not isinstance(value, list) or len(value) < minimum:
            fail(f"{label} 必须为至少 {minimum} 项的数组")

    def refs(value, label):
        array(value, f"{label} 证据")
        for eid in value:
            if not isinstance(eid, str) or eid not in evidence:
                fail(f"{label} 引用不存在：{eid}")
            used.add(eid)

    def numeric(item, label, allow_null=False):
        if allow_null and item["value"] is None:
            return
        finite(item["value"], label)

    def scope(item, label):
        for field in ("unit", "period", "entity_id", "note"):
            text(item[field], f"{label}.{field}")
        if item["entity_id"] not in entities:
            fail(f"{label} 主体不存在：{item['entity_id']}")
        if item["entity_id"] in people:
            fail(f"{label} 不能以自然人作为经营数字主体；股权图以公司为主体、人物为标签")
        if not isinstance(item["kind"], str) or item["kind"] not in KINDS:
            fail(f"{label} 数据属性非法：{item['kind']}")
        refs(item["evidence_ids"], label)

    def attribute(kind, ids):
        if kind == "actual" and any(evidence[eid]["attribute"] in ("forecast", "estimate") for eid in ids):
            fail("预测或估算证据不得标为历史实际数据")

    def same(a, b):
        return abs(a - b) <= 1e-9 * max(1.0, abs(a), abs(b))

    def check_estimate_row(row, block, period, span):
        low, high = finite(row["low"], "估算区间下限"), finite(row["high"], "估算区间上限")
        if not 0 <= low <= high:
            fail(f"{period} 年度收入估算区间需满足 0 ≤ 下限 ≤ 上限")
        if row["confidence"] not in REVENUE_CONFIDENCE:
            fail(f"{period} 年度收入估算的 confidence 需为 high / medium / low")
        central = row.get("central")
        if central is not None and not low <= finite(central, "估算中枢") <= high:
            fail(f"{period} 年度收入估算中枢须落在估算区间内")
        estimate_id = row["estimate_id"]
        if not isinstance(estimate_id, str) or not re.fullmatch(r"EST-[0-9]{2,}", estimate_id):
            fail(f"{period} 年度收入估算的 estimate_id 格式为 EST-01")
        if estimates is None:
            warnings.append(f"{period} 年度收入估算关联 {estimate_id}：未提供估算底稿，未核对区间、置信度与主体范围是否一致。")
            return
        result = estimates.get(estimate_id)
        if result is None:
            fail(f"{period} 年度收入估算引用的估算不存在或无法计算：{estimate_id}")
        if result["status"] == "insufficient":
            fail(f"{estimate_id} 的独立方法不足，不能作为年度收入披露；补充证据或登记缺口")
        for key, name in (("entity_id", "主体"), ("scope", "范围"), ("unit", "单位")):
            if result[key] != block[key]:
                fail(f"{period} 年度收入估算与 {estimate_id} 的{name}不一致；先统一估算输出口径")
        if result.get("metric_type") != "annual_revenue" or result.get("currency") != block["currency"]:
            fail(f"{estimate_id} 需在估算输入中确认 metric_type=annual_revenue 并填写与披露块一致的 currency")
        claim = next((c for c in data["claim-register"] if c["claim_id"] == result["claim_id"]), None)
        if not claim or claim["verification"] in ("refuted", "unsupported"):
            fail(f"{estimate_id} 进入年度收入正文须关联有依据且未被推翻的推断声明 claim_id")
        grades = {"unknown": 0, "low": 1, "medium": 2, "high": 3}
        if grades[claim["confidence"]] > grades[result["confidence"]]:
            fail(f"{estimate_id} 对应的营收声明 {claim['claim_id']} 置信度高于估算底稿；核实并同步台账")
        bounds = result["overlap"] if result["status"] == "triangulated" else result["backed_envelope"]
        expected = [significant(bounds["low"]), significant(bounds["high"])]
        if not (same(low, expected[0]) and same(high, expected[1])):
            fail(f"{period} 年度收入估算区间须与 {estimate_id} 的结果一致（{expected[0]}–{expected[1]} {block['unit']}），不能手工改数")
        if row["confidence"] != result["confidence"]:
            fail(f"{period} 年度收入估算的置信度须与 {estimate_id} 的评级一致：{REVENUE_CONFIDENCE[result['confidence']]}")
        if result["central"] is None:
            if central is not None:
                fail(f"{estimate_id} 的方法存在分歧，没有中枢；不能为 {period} 年度收入填写 central")
        elif central is None or not same(central, result["central"]):
            fail(f"{period} 年度收入估算中枢须与 {estimate_id} 的结果一致：{result['central']}")
        eligible = {eid for method in result["methods"] if method["evidence_backed"] and not method["check_only"]
                    for eid in method["evidence_ids"]}
        if not set(row["evidence_ids"]) <= eligible:
            fail(f"{period} 年度收入估算引用了 {estimate_id} 未使用的证据或只作参照的方法")
        if annual_period(result["period"], [span]) != span:
            fail(f"{period} 年度收入估算与 {estimate_id} 的期间（{result['period']}）不是同一会计年度")

    def check_revenue(block, sid):
        if revenue["status"] is not None:
            fail("年度收入披露块只能有一个")
        obj(block, REVENUE_BLOCK, [], "年度收入披露")
        for field in ("title", "unit", "currency", "basis_note", "note"):
            text(block[field], f"年度收入披露.{field}")
        if block["scope"] not in ("consolidated", "standalone", "segment"):
            fail("年度收入披露的 scope 需为 consolidated / standalone / segment")
        entity = block["entity_id"]
        if entity not in entities:
            fail(f"年度收入披露主体不存在：{entity}")
        rows = block["rows"]
        if not isinstance(rows, list):
            fail("年度收入披露 rows 必须为数组")
        target = cfg["target_id"]
        operators = brand_resolution(cfg, data)["operating"] if brand_target else []
        unresolved_brand = brand_target and not operators and not rows and entity == target
        if entity == "industry" or entity in people or (entity_types.get(entity) == "brand" and not unresolved_brand):
            fail("年度收入属于经营主体或集团；品牌和自然人不是收入主体，先查明经营主体再披露")
        if brand_target and not unresolved_brand and entity not in operators:
            fail("品牌年度收入披露须对应已核实的经营主体；其他主体的收入可在正文另作背景")
        if entity_types.get(target) in ("legal_entity", "group") and entity != target:
            fail("年度收入须对应本次研究的目标主体；关联方和竞品收入应另列")
        as_of = iso_date(cfg["as_of_date"])
        periods, years = set(), []
        for row in rows:
            kind = row.get("kind") if isinstance(row, dict) else None
            if kind not in REVENUE_KINDS:
                fail("年度收入披露行的 kind 需为 actual / company_claim / estimate")
            obj(row, REVENUE_ROW_COMMON + (["low", "high", "confidence", "estimate_id"] if kind == "estimate" else ["value"]),
                ["central"] if kind == "estimate" else [], "年度收入披露行")
            period = row["period"]
            text(period, "年度收入披露期间")
            refs(row["evidence_ids"], f"{period} 年度收入")
            citations = [evidence[eid] for eid in row["evidence_ids"]]
            source_periods = [(iso_date(e["period_start"]), iso_date(e["period_end"])) for e in citations
                              if e.get("period_start") and e.get("period_end")]
            estimate_id = row.get("estimate_id")
            estimate = (estimates or {}).get(estimate_id) if isinstance(estimate_id, str) else None
            if kind == "estimate":
                # 经营输入可来自其他年度。财年简称须由本行或估算文件的具体日期界定。
                source_periods = [annual_period(estimate["period"])] if estimate and "/" in estimate["period"] else []
            span = annual_period(period, source_periods)
            if span[1] > as_of:
                fail(f"年度收入只能披露已结束的会计年度：{period} 尚未结束")
            if span in periods:
                fail(f"年度收入披露行期间重复：{period}")
            periods.add(span)
            years.append((span[1], period))
            text(row["note"], f"{period} 年度收入说明")
            if kind == "estimate":
                check_estimate_row(row, block, period, span)
            else:
                numeric(row, f"{period} 年度收入")
                if row["value"] < 0:
                    fail(f"{period} 年度收入不能为负")
                attribute(kind, row["evidence_ids"])
                for eid in row["evidence_ids"]:
                    if evidence[eid].get("entity_id") != entity or evidence[eid].get("scope") != block["scope"]:
                        fail(f"{period} 年度收入的证据 {eid} 属于其他主体或范围；跨主体数据须先换算并登记为推断")
                if not any(amount_matches(e, block, row["value"]) and sources[e["source_id"]]["time_scope"] == "as_of"
                           and (e["period_start"], e["period_end"]) == (span[0].isoformat(), span[1].isoformat())
                           for e in citations):
                    fail(f"{period} 年度收入缺少与金额、币种、单位和完整期间一致的数值证据；核对营业收入原文并登记对应台账行")
        cutoff = (as_of.year - RECENT_YEARS, as_of.month, as_of.day)
        recent = max((item for item in years if (item[0].year, item[0].month, item[0].day) > cutoff), default=None)
        if block["gap_id"] is not None and block["gap_id"] not in gaps:
            fail(f"年度收入披露关联的缺口不存在：{block['gap_id']}")
        if block["gap_id"] is not None and gaps[block["gap_id"]]["status"] != "open":
            fail(f"年度收入披露关联的缺口 {block['gap_id']} 已关闭；已有数据时删除 gap_id，仍缺失时改用开放缺口")
        if block["gap_id"] and gaps[block["gap_id"]]["entity_id"] not in (entity, target):
            fail("年度收入缺口属于其他主体，须关联本次研究对象的开放缺口")
        if recent is None and block["gap_id"] is None:
            fail(f"最近 {RECENT_YEARS} 个完整会计年度没有可披露的年度收入：关联开放缺口 gap_id，并在 note 说明原因、影响与补证路径")
        revenue.update(status="disclosed" if recent else "unavailable", section_id=sid, entity_id=entity,
                       scope=block["scope"], rows=len(rows), gap_id=block["gap_id"],
                       latest_period=recent[1] if recent else None,
                       periods_newest_first=[label for _, label in sorted(years, reverse=True)])

    def basis_refs(item, label):
        if not isinstance(item["basis"], str) or item["basis"] not in BASIS:
            fail(f"{label} 依据非法")
        array(item["evidence_ids"], f"{label} 证据", 0 if item["basis"] == "unknown" else 1)
        if item["evidence_ids"]:
            refs(item["evidence_ids"], label)

    def point_attributes(point, block):
        point_kind = point.get("kind", block["kind"])
        if not isinstance(point_kind, str) or point_kind not in KINDS or point_kind == "mixed":
            fail("mixed 图表的每个数据点或分项必须给出独立 kind")
        if block["kind"] != "mixed" and point_kind != block["kind"]:
            fail("图级与分项数据属性不一致；不同属性须将图级 kind 标为 mixed")
        if "period" in point:
            text(point["period"], "数据点期间")
        point_refs = point.get("evidence_ids", block["evidence_ids"])
        refs(point_refs, "数据点")
        attribute(point_kind, point_refs)

    def extended_chart(block):
        chart_type = block["chart_type"]
        attribute(block["kind"], block["evidence_ids"])
        minimum = 1 if chart_type in ("range", "proportion") else 2
        maximum = {"waterfall": 12, "stacked_bar": 8, "proportion": 8}.get(chart_type, 24)
        array(block["points"], "数据点", minimum)
        if len(block["points"]) > maximum:
            fail(f"{chart_type} 单图最多 {maximum} 个数据点")
        if chart_type == "proportion":
            finite(block["scale_max"], "比例量尺上限")
            if block["scale_max"] <= 0:
                fail("比例量尺上限须为正数")
            if ("%" in block["unit"] or "％" in block["unit"] or "百分比" in block["unit"]) and block["scale_max"] != 100:
                fail("百分比的 scale_max 必须为 100")
        labels, known, segment_labels, segment_total = set(), [], None, 0
        running = None
        for index, point in enumerate(block["points"]):
            fields = ["label", "low", "high"] if chart_type == "range" else ["label", "value"]
            optional = ["kind", "period", "evidence_ids"]
            if chart_type == "waterfall":
                fields += ["role"]
            elif chart_type == "stacked_bar":
                fields, optional = ["label", "segments"], ["period"]
            obj(point, fields, optional, "数据点")
            text(point["label"], "数据点标签")
            if point["label"] in labels:
                fail("图表数据点标签重复")
            labels.add(point["label"])
            if chart_type == "stacked_bar":
                if "period" in point:
                    text(point["period"], "数据点期间")
                array(point["segments"], "堆叠系列", 2)
                if len(point["segments"]) > 6:
                    fail("堆叠图最多六个系列")
                current_labels = []
                total = 0
                for segment in point["segments"]:
                    obj(segment, ["label", "value"], ["kind", "evidence_ids"], "堆叠分项")
                    text(segment["label"], "堆叠分项标签")
                    numeric(segment, "堆叠分项")
                    if segment["value"] < 0:
                        fail("堆叠图分项必须完整且非负")
                    point_attributes(segment, block)
                    current_labels.append(segment["label"])
                    total += segment["value"]
                if len(set(current_labels)) != len(current_labels):
                    fail("堆叠系列标签重复")
                if segment_labels is not None and current_labels != segment_labels:
                    fail("堆叠图各组系列标签和顺序必须一致")
                segment_labels = current_labels
                segment_total += len(point["segments"])
                finite(total, "堆叠分项合计")
                known.append(total)
                continue
            point_attributes(point, block)
            if chart_type == "range":
                if (point["low"] is None) != (point["high"] is None):
                    fail("缺失区间的上下界必须同时为 null")
                if point["low"] is not None:
                    finite(point["low"], "区间下界")
                    finite(point["high"], "区间上界")
                    if point["low"] > point["high"]:
                        fail("区间下界不得大于上界")
                    finite(point["high"] - point["low"], "区间跨度")
                    known.append(point["low"])
                continue
            numeric(point, "图表数值", allow_null=chart_type != "waterfall")
            value = point["value"]
            if value is not None:
                known.append(value)
            if chart_type == "proportion" and value is not None and not 0 <= value <= block["scale_max"]:
                fail("比例数值必须处于 0 与 scale_max 之间")
            if chart_type == "waterfall":
                role = point["role"]
                if role not in ("start", "delta", "total"):
                    fail("瀑布图 role 需为 start / delta / total")
                if index == 0:
                    if role != "start":
                        fail("瀑布图首项必须为 start")
                    running = Decimal(str(value))
                elif role == "start":
                    fail("瀑布图只有首项可为 start")
                elif role == "delta":
                    with localcontext() as arithmetic:
                        arithmetic.prec = 700
                        running += Decimal(str(value))
                    finite(float(running), "瀑布累计值")
                elif abs(Decimal(str(value)) - running) > Decimal("1e-9"):
                    fail("瀑布图 total 与起点及已列 delta 的累计值不符；不得省略差额")
                if index == len(block["points"]) - 1 and role != "total":
                    fail("瀑布图末项必须为 total")
        if len(known) < minimum:
            fail("区间或比例图至少需要一组已知值，其他比较图至少需要两个已知值")
        extents = [value for point in block["points"] for value in (point["low"], point["high"]) if value is not None] if chart_type == "range" else known
        finite(max(0, max(extents)) - min(0, min(extents)), "图表量尺跨度")
        if chart_type == "stacked_bar" and segment_total > 24:
            fail("堆叠图单图最多 24 个分项；应拆图以便阅读")

    obj(content, ["version", "title", "subtitle", "language", "summary", "scope_note", "sections"], [], "阅读稿")
    if content["version"] not in ("1.0", "1.1", "1.2", "1.3") or content["language"] not in ("zh-CN", "en"):
        fail("阅读稿版本需为 1.3（历史稿兼容 1.0/1.1/1.2）；language 需为 zh-CN 或 en")
    current = content["version"] == CURRENT_VERSION
    visual = content["version"] in VISUAL_VERSIONS
    explained = content["version"] in EXPLAINED_VERSIONS
    topics = READER_TOPICS if visual else LEGACY_TOPICS
    for field in ("title", "subtitle", "summary", "scope_note"):
        text(content[field], field)
    array(content["sections"], "sections")
    ids = {"main", "overview", "sources", "evidence", "report-data", "toc-toggle"}
    for section in content["sections"]:
        obj(section, ["id", "title", "blocks"], ["summary"], "章节")
        sid = section["id"]
        if not isinstance(sid, str) or not re.fullmatch(r"[a-z][a-z0-9-]*", sid) or sid in ids or sid.startswith(("chart-", "ref-", "topic-", "revenue-")):
            fail(f"章节 ID 不合法或重复：{sid}")
        ids.add(sid)
        text(section["title"], "章节标题")
        if re.search(PROCESS_TITLES, section["title"], re.I):
            fail(f"过程章节应移到底稿：{section['title']}")
        if "summary" in section:
            text(section["summary"], "章节摘要")
        array(section["blocks"], "blocks")
        for block in section["blocks"]:
            if not isinstance(block, dict):
                fail("内容块必须为对象")
            kind = block.get("type")
            if kind in ("people", "image", "matrix", "diagram") and not visual:
                fail(f"{kind} 内容需要 version=1.2")
            if kind == "explanation":
                if not explained:
                    fail("explanation 内容需要 version=1.1 及以上")
                obj(block, ["type", "topic", "title", "text", "status", "evidence_ids", "limitations"], [], kind)
                topic = block["topic"]
                if not isinstance(topic, str) or topic not in topics:
                    fail(f"未知理解主题：{topic}")
                if topic in explanations:
                    fail(f"理解主题重复：{topic}；同一主题集中解释，其他章节可补充")
                if block["status"] not in ("supported", "partial", "unknown"):
                    fail(f"理解主题状态非法：{topic}")
                text(block["title"], f"{topic} 标题")
                text(block["text"], f"{topic} 正文")
                if not isinstance(block["limitations"], str):
                    fail(f"{topic} limitations 必须为文字")
                if block["status"] in ("partial", "unknown"):
                    text(block["limitations"], f"{topic} 未知范围与影响")
                elif block["limitations"]:
                    text(block["limitations"], f"{topic} 边界")
                array(block["evidence_ids"], f"{topic} 证据", 0 if block["status"] == "unknown" else 1)
                if block["evidence_ids"]:
                    refs(block["evidence_ids"], topic)
                explanations[topic] = {"status": block["status"], "section_id": sid,
                                       "evidence_ids": block["evidence_ids"], "limitations": block["limitations"]}
            elif kind == "people":
                obj(block, ["type", "title", "profiles"], [], kind)
                text(block["title"], "人物介绍标题")
                array(block["profiles"], "人物")
                people_sections.append(sid)
                for person in block["profiles"]:
                    obj(person, ["name", "role", "period", "background", "contribution", "limitations", "evidence_ids"], [], "人物")
                    for field in ("name", "role", "period", "background", "contribution"):
                        text(person[field], f"人物.{field}")
                    if not isinstance(person["limitations"], str):
                        fail("人物 limitations 必须为文字")
                    if person["limitations"]:
                        text(person["limitations"], "人物边界")
                    refs(person["evidence_ids"], "人物")
            elif kind == "image":
                obj(block, ["type", "role", "path", "title", "alt", "caption", "source_url", "captured_at", "usage_note", "evidence_ids"], [], kind)
                for field in ("path", "title", "alt", "caption", "captured_at", "usage_note"):
                    text(block[field], f"图片.{field}")
                if block["role"] not in ("logo", "website", "product", "store", "people", "other"):
                    fail("图片 role 非法")
                if not isinstance(block["source_url"], str):
                    fail("图片 source_url 必须为网址文字或空串；本地材料通过证据台账定位")
                try:
                    if block["source_url"]:
                        url = urlsplit(block["source_url"])
                        if url.scheme not in ("https", "http") or not url.netloc or url.username or url.password:
                            raise ValueError("不安全的 URL")
                    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", block["captured_at"]):
                        raise ValueError("日期格式")
                    date.fromisoformat(block["captured_at"])
                except ValueError:
                    fail("图片非空来源须为安全 HTTP(S) URL，取得日期须为 YYYY-MM-DD")
                refs(block["evidence_ids"], "图片")
                if block["captured_at"] > cfg["as_of_date"]:
                    warnings.append("图片取得时间晚于研究截止日，须确认历史状态可比性，不得把当前图片当历史实景。")
                images += 1
            elif kind == "matrix":
                obj(block, ["type", "title", "columns", "rows", "note"], ["purpose"], kind)
                text(block["title"], "矩阵标题")
                text(block["note"], "矩阵口径")
                if block.get("purpose", "other") not in ("competition", "marketing", "financial", "other"):
                    fail("矩阵 purpose 非法")
                array(block["columns"], "矩阵列", 2)
                for label in block["columns"]:
                    text(label, "矩阵列标题")
                array(block["rows"], "矩阵行")
                for row in block["rows"]:
                    obj(row, ["label", "cells"], [], "矩阵行")
                    text(row["label"], "矩阵行标题")
                    array(row["cells"], "矩阵单元格")
                    if len(row["cells"]) != len(block["columns"]):
                        fail("矩阵行列数量不符")
                    for cell in row["cells"]:
                        obj(cell, ["text", "basis", "evidence_ids"], [], "矩阵单元格")
                        text(cell["text"], "矩阵单元格")
                        if not isinstance(cell["basis"], str) or cell["basis"] not in BASIS:
                            fail("矩阵依据非法")
                        array(cell["evidence_ids"], "矩阵证据", 0 if cell["basis"] == "unknown" else 1)
                        if cell["evidence_ids"]:
                            refs(cell["evidence_ids"], "矩阵")
                matrices += 1
            elif kind == "text":
                obj(block, ["type", "text"], [], kind)
                text(block["text"], kind)
            elif kind == "bullets":
                obj(block, ["type", "items"], [], kind)
                array(block["items"], kind)
                for item in block["items"]:
                    text(item, kind)
            elif kind == "callout":
                obj(block, ["type", "title", "text"], [], kind)
                text(block["title"], kind)
                text(block["text"], kind)
            elif kind == "table":
                obj(block, ["type", "title", "columns", "rows", "note"], [], kind)
                text(block["title"], kind)
                text(block["note"], kind)
                array(block["columns"], kind)
                array(block["rows"], kind)
                for col in block["columns"]:
                    text(col, "列名")
                for row in block["rows"]:
                    array(row, "数据行")
                    if len(row) != len(block["columns"]):
                        fail("表格行列数量不符")
                    for cell in row:
                        text(cell, "单元格")
            elif kind == "metrics":
                obj(block, ["type", "items"], [], kind)
                array(block["items"], kind)
                for item in block["items"]:
                    obj(item, ["label", "value", "unit", "period", "entity_id", "kind", "evidence_ids", "note"], [], "指标")
                    text(item["label"], "指标名")
                    scope(item, "指标")
                    numeric(item, "指标")
                    attribute(item["kind"], item["evidence_ids"])
                    if item["kind"] == "mixed":
                        fail("单个指标不能为 mixed")
            elif kind == "chart":
                extended = block.get("chart_type") in ("column", "range", "waterfall", "stacked_bar", "proportion")
                required = ["type", "chart_type", "title", "unit", "period", "entity_id", "kind", "evidence_ids", "note", "points"]
                if block.get("chart_type") == "proportion":
                    required += ["scale_max"]
                obj(block, required, [], kind)
                text(block["title"], "图题")
                scope(block, "图表")
                if extended:
                    if not visual:
                        fail("扩展图表需要 version=1.2")
                    extended_chart(block)
                    chart_count += 1
                    continue
                if block["chart_type"] not in ("bar", "line", "donut"):
                    fail("chart_type 仅支持 bar / column / line / donut / range / waterfall / stacked_bar / proportion")
                array(block["points"], "数据点", 2)
                if len(block["points"]) > 24:
                    fail("单图最多 24 个数据点；应拆图以便阅读")
                labels = set()
                known = []
                for point in block["points"]:
                    obj(point, ["label", "value"], ["kind", "period", "evidence_ids"], "数据点")
                    text(point["label"], "数据点标签")
                    if point["label"] in labels:
                        fail("图表数据点标签重复")
                    labels.add(point["label"])
                    numeric(point, "图表数值", allow_null=True)
                    point_kind = point.get("kind", block["kind"])
                    if not isinstance(point_kind, str) or point_kind not in KINDS or point_kind == "mixed":
                        fail("mixed 图表的每个数据点必须给出独立 kind")
                    if "period" in point:
                        text(point["period"], "数据点期间")
                    point_refs = point.get("evidence_ids", block["evidence_ids"])
                    refs(point_refs, "数据点")
                    attribute(point_kind, point_refs)
                    if point["value"] is not None:
                        known.append(point["value"])
                    if block["chart_type"] == "donut" and (point["value"] is None or point["value"] < 0):
                        fail("构成图不允许缺失或负值")
                if len(known) < 2:
                    fail("可比较的已知数值不足两个，改用指标或文字说明")
                if block["chart_type"] == "donut" and (sum(known) <= 0 or len(known) > 6):
                    fail("构成图需要正总量且不超过六项")
                chart_count += 1
            elif kind == "diagram":
                obj(block, ["type", "title", "purpose", "period", "entity_id", "note", "nodes", "edges"], [], kind)
                for field in ("title", "period", "entity_id", "note"):
                    text(block[field], f"关系图.{field}")
                if block["entity_id"] not in entities:
                    fail("关系图主体不存在")
                if block["purpose"] not in ("business_model", "ownership", "marketing", "other"):
                    fail("关系图 purpose 非法")
                array(block["nodes"], "关系图节点", 2)
                array(block["edges"], "关系图连线")
                if len(block["nodes"]) > 6 or len(block["edges"]) > 10:
                    fail("关系图最多六个节点、十条连线；应拆图")
                node_ids = set()
                for node in block["nodes"]:
                    obj(node, ["id", "label", "text", "basis", "evidence_ids"], [], "关系图节点")
                    if not isinstance(node["id"], str) or not re.fullmatch(r"[a-z][a-z0-9-]*", node["id"]) or node["id"] in node_ids:
                        fail("关系图节点 ID 不合法或重复")
                    node_ids.add(node["id"])
                    text(node["label"], "节点标签")
                    text(node["text"], "节点说明")
                    basis_refs(node, "关系图节点")
                edge_keys = set()
                connected = set()
                for edge in block["edges"]:
                    obj(edge, ["source", "target", "label", "flow", "basis", "evidence_ids"], [], "关系图连线")
                    if not isinstance(edge["source"], str) or not isinstance(edge["target"], str) or edge["source"] not in node_ids or edge["target"] not in node_ids:
                        fail("关系图连线端点不存在")
                    if edge["source"] == edge["target"]:
                        fail("关系图不允许自连接")
                    if edge["flow"] not in ("product", "money", "information", "relationship"):
                        fail("关系图 flow 非法")
                    text(edge["label"], "连线标签")
                    basis_refs(edge, "关系图连线")
                    edge_key = (edge["source"], edge["target"], edge["flow"], edge["label"])
                    if edge_key in edge_keys:
                        fail("关系图连线重复")
                    edge_keys.add(edge_key)
                    connected.update((edge["source"], edge["target"]))
                if connected != node_ids:
                    fail("关系图存在孤立节点；无已知关系的角色应移到说明中")
                diagrams += 1
                if block["purpose"] == "business_model":
                    business_flows += 1
                elif block["purpose"] == "ownership":
                    ownership_maps += 1
            elif kind == "revenue":
                if not current:
                    fail("年度收入披露块需要 version=1.3")
                check_revenue(block, sid)
            elif kind in ("timeline", "process"):
                obj(block, ["type", "title", "items"], ["purpose", "ordering"] if kind == "process" else (["purpose"] if visual else []), kind)
                text(block["title"], kind)
                array(block["items"], kind)
                if kind == "timeline" and "purpose" in block:
                    if block["purpose"] not in ("company_history", "other"):
                        fail("时间线 purpose 需为 company_history / other")
                    if block["purpose"] == "company_history":
                        array(block["items"], "公司发展时间线", 2)
                        history_sections.append(sid)
                business = kind == "process" and block.get("purpose") == "business_model"
                if kind == "process" and block.get("purpose", "other") not in ("business_model", "recommendation", "other"):
                    fail("流程 purpose 需为 business_model / recommendation / other")
                if kind == "process" and block.get("ordering", "sequence") not in ("sequence", "conceptual"):
                    fail("流程 ordering 需为 sequence / conceptual")
                if business:
                    array(block["items"], "业务过程图", 2)
                    business_flows += 1
                for item in block["items"]:
                    required = ["title", "text", "evidence_ids"]
                    if kind == "timeline":
                        required += ["date", "status"]
                    elif business:
                        required += ["basis"]
                    obj(item, required, ["basis"] if kind == "process" and not business else [], kind)
                    text(item["title"], kind)
                    text(item["text"], kind)
                    basis = item.get("basis", "evidence")
                    if not isinstance(basis, str) or basis not in BASIS:
                        fail("流程依据需为 evidence / company_claim / inference / unknown")
                    if basis == "unknown":
                        array(item["evidence_ids"], "未知环节证据", 0)
                        if item["evidence_ids"]:
                            refs(item["evidence_ids"], kind)
                    else:
                        refs(item["evidence_ids"], kind)
                    if kind == "timeline":
                        text(item["date"], "时间")
                        if item["status"] not in ("completed", "planned"):
                            fail("时间线状态需为 completed 或 planned")
                        if block.get("purpose") == "company_history" and item["status"] == "completed" and any(evidence[eid]["attribute"] == "forecast" for eid in item["evidence_ids"]):
                            fail("预测事件不得写成已完成的公司发展节点")
            else:
                fail(f"未知内容块：{kind}")
    if chart_count == 0:
        warnings.append("正文没有定量图表；人工核查是否确实无可比数据，不能用指标卡或定性图替代可用的数字分析。")
    if explained:
        missing = topics.keys() - explanations.keys()
        if missing:
            fail("正文遗漏理解主题：" + "；".join(f"{key}（{READER_TOPICS[key]}）" for key in topics if key in missing))
        if not business_flows and explanations["transaction_flow"]["status"] != "unknown":
            fail("缺少 purpose=business_model 的业务过程图或关系图；合作建议流程不能替代业务解释")
        if not business_flows:
            warnings.append("交易过程尚不清楚，已披露限制并免画业务图；不得据此宣称已理解或验证商业模式。")
        if all(item["status"] == "unknown" for item in explanations.values()):
            warnings.append("全部理解主题均未知；当前只能交付问题边界，不能形成公司的实质评价。")
        if brand_target and visual and not ownership_maps:
            if explanations["identity"]["status"] != "unknown":
                fail("目标是品牌：需要 purpose=ownership 的关系图说明品牌背后的经营主体、商标权利人及所属集团")
            warnings.append("品牌背后的主体仍未查明，已免画品牌—主体关系图；公司层判断不能形成。")
    if visual:
        identity_section = explanations["identity"]["section_id"]
        if history_sections and any(sid != identity_section for sid in history_sections):
            fail("公司发展时间线需放在公司介绍所在章节")
        if not history_sections:
            history = explanations["history_team"]
            if history["status"] == "supported" or not history["limitations"].strip():
                fail("缺少公司发展时间线；不足两个有据事件时须在 history_team 中说明限制")
            warnings.append("未绘公司发展时间线：人工核查确实不足两个有据事件，不能省略已有沿革资料。")
        if identity_section in people_sections:
            fail("创始人/合伙人介绍需使用独立章节，不能混入公司身份章节")
        if not people_sections:
            warnings.append("未单列人物介绍：核查是否确实无足够公开资料；有材料时应以独立章节介绍创始人/合伙人。")
        if not images:
            warnings.append("未使用真实企业素材：核查官网Logo、产品/门店或官网截图是否可取得并适当使用，不能以占位或生成图冒充。")
    else:
        warnings.append(f"旧版 {content['version']} 阅读稿未通过 1.2 财务、营销、竞争及展示契约；新生成请迁移至 1.3。")
    if current:
        if revenue["status"] is None:
            fail("正文缺少年度收入披露块：每个报告须用一个 type=revenue 块披露最近年度的年度收入，未能取得或估算时关联开放缺口")
        financial = explanations["financial_performance"]
        if financial["section_id"] != revenue["section_id"]:
            fail("年度收入披露块须与 financial_performance 解释放在同一章节")
        if revenue["status"] == "disclosed" and financial["status"] == "unknown":
            fail("已披露年度收入时，financial_performance 不能标为 unknown")
        if revenue["status"] == "unavailable":
            if financial["status"] == "supported":
                fail("年度收入未能披露时，financial_performance 不能标为 supported")
            if cfg["report_status"] == "complete" or cfg["declared_complete"]:
                fail("年度收入未能披露时报告应保持 limited；完成态报告必须披露年度收入")
            warnings.append("年度收入未能披露：正文已说明原因与影响并关联开放缺口；报告不得标记完成。")
    else:
        revenue["status"] = "legacy_unchecked"
        if content["version"] == "1.2":
            warnings.append("1.2 阅读稿没有年度收入披露块：迁移到 1.3 并在财务章节加入 type=revenue 块后，才能重新生成或通过完成态验收。")
    return {"used_evidence": sorted(used), "chart_count": chart_count, "warnings": warnings,
            "reader_coverage": {"status": "mapped" if current else "legacy_unchecked",
                                "topics": explanations, "business_flow_count": business_flows,
                                "ownership_map_count": ownership_maps,
                                "company_timeline_count": len(history_sections), "people_block_count": len(people_sections),
                                "image_count": images, "matrix_count": matrices, "diagram_count": diagrams,
                                "revenue_disclosure": revenue,
                                "meaning": "只检查必答主题的结构映射；须独立阅读正文并复述，不能据此认定解释充分或事实正确。"}}
