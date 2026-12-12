"""沿已登记的经营线索反查另一方的文件，只规划下一次阅读。"""
from common import fail, indices
from triangulate import source_origin_groups


# 先找哪份记录、怎样查到实际履约、去哪里找不同形成路径的佐证。
RECORDS = {
    "customer": ("采购合同或中标公告", "验收或结算明细", "项目业主采购档案或获授权的收货记录",
                 "区分入围、签约、验收、付款；明确采购主体、标段、验收金额及日期。"),
    "supplier": ("供应合同或主要客户附注", "逐笔交付或对账明细", "获授权的收货方入库台账或物流签收凭据",
                 "核实收货地点、期间、发货量及退货；上游出货量只能说明对应交易环节。"),
    "franchisee": ("加盟门店或项目公告", "按店结算或开业记录", "商场开业档案或获授权的门店首次结算记录",
                   "对照签约、开业、首笔结算与闭店日期；单店样本的结论限于该门店和期间。"),
    "distributor": ("经销协议或出入库明细", "逐 SKU 的终端净销售明细", "获授权的零售商 POS 或门店进销存核对记录",
                    "区分经销商进货、库存、退货和终端净售，核对渠道样本覆盖。"),
    "competitor": ("可比产品价格或分部附注", "同客户成交或合同条款", "共同客户的招采结果或渠道成交记录",
                   "对齐产品、含税价格、渠道、返利和期间；竞品宣传价只能用于核对报价。"),
}


# 事件是核验目标，无固定先后顺序。订金可能先于发货，收货也可能早于验收。
EVENTS = {
    "contract": ("签约", "生效合同", "双方签署的合同及变更", "采购方合同档案或获授权的签署副本"),
    "shipment": ("发货", "发运单", "发货方的出库与发运记录", "承运方签运记录"),
    "receipt": ("收货", "收货入库单", "接收方的签收与入库台账", "获授权的承运交付凭据与收货方对账记录"),
    "acceptance": ("验收", "验收报告", "验收方具名的验收文件及范围", "项目业主的终验记录或获授权的分项验收附件"),
    "payment": ("回款", "到账核销明细", "收款方获授权的到账流水与订单核销记录", "付款方付款凭据与收款方到账、退款记录"),
    "sell_through": ("终端售出", "终端净销售明细", "销售终端获授权的按 SKU 净销售及退货记录", "零售方 POS 或可核对退货的终端结算记录"),
}


def readable_evidence(idx, evidence_id, cutoff):
    row = idx["evidence-ledger"].get(evidence_id)
    if row is None:
        fail(f"找不到线索证据 {evidence_id}，请先登记已阅读的材料")
    source = idx["source-register"].get(row["source_id"])
    if not source or source["access_status"] not in ("full_text", "partial_text"):
        fail(f"{evidence_id} 缺少已取得正文的来源")
    published = source["revised_date"] or source["published_date"]
    if (source["time_scope"] != "as_of" or (published or source["accessed_date"]) > cutoff):
        fail(f"{evidence_id} 的来源不在研究基准日可用范围内")
    return row, source


def follow_leads(cfg, data, leads):
    if not isinstance(leads, list) or not leads:
        fail("--follow-leads 需要包含具体线索的非空 JSON 数组")
    idx = indices(data)
    tasks = []
    required = {"evidence_id", "role", "counterparty", "lookup_key", "question"}
    optional = {"record", "search_id", "result_evidence_id", "finding", "wanted_event", "observed_event"}
    for position, lead in enumerate(leads, 1):
        if not isinstance(lead, dict) or not required <= lead.keys() <= required | optional:
            fail(f"第 {position} 条线索需要 {sorted(required)}，可选 {sorted(optional)}")
        if any(not isinstance(v, str) or not v.strip() for v in lead.values()):
            fail(f"第 {position} 条线索的字段必须为非空文字")
        role = lead["role"]
        if role not in RECORDS:
            fail(f"role 应为 {' / '.join(RECORDS)}")
        first, fulfillment, alternate, limit = RECORDS[role]
        seed, seed_source = readable_evidence(idx, lead["evidence_id"], cfg["as_of_date"])
        party, key = lead["counterparty"], lead["lookup_key"]
        wanted, observed = lead.get("wanted_event"), lead.get("observed_event")
        if any(event not in EVENTS for event in (wanted, observed) if event is not None):
            fail(f"事件需为 {' / '.join(EVENTS)}")
        if observed and not lead.get("result_evidence_id"):
            fail("observed_event 需要关联登记过的新证据 result_evidence_id")
        next_source = f"{party}的{fulfillment}"
        if wanted:
            _, fulfillment, next_source, alternate = EVENTS[wanted]
        record = lead.get("record", fulfillment if wanted else first)
        task = {"task_type": "counterparty_followup", "entity_id": seed["entity_id"], "module": seed["module"],
                "status": "not_executed", "to": cfg["as_of_date"], "question": lead["question"],
                "evidence_id": seed["evidence_id"], "observation": seed["excerpt"], "source_id": seed["source_id"],
                "counterparty": party, "role": role, "lookup_key": key,
                "source": f"{party}自行形成的{record}", "query": f'"{party}" "{key}" {record}',
                "goal": limit, "next": "先核对标识、法人、期间；记录原件位置和该记录能区分的解释。"}
        if wanted:
            task["wanted_event"] = wanted
            if not lead.get("record"):
                task["source"] = next_source
        if observed:
            task["observed_event"] = observed
        search_id, result_id, finding = (lead.get(k) for k in ("search_id", "result_evidence_id", "finding"))
        if bool(result_id) != bool(finding) or (result_id and not search_id):
            fail("判读新材料需同时提供 search_id、result_evidence_id、finding")
        if search_id:
            log = idx["search-log"].get(search_id)
            if not log:
                fail(f"找不到真实检索日志 {search_id}")
            task["prior_search_id"] = search_id
            task["prior_search_status"] = log["status"]
            task["prior_search_query"] = log["query"]
            if result_id:
                if log["status"] != "found" or finding not in ("commitment", "execution", "conflict", "inconclusive"):
                    fail("判读须来自 found 日志，finding 应为 commitment / execution / conflict / inconclusive")
                result, source = readable_evidence(idx, result_id, cfg["as_of_date"])
                if result["source_id"] not in (log["source_ids"] or []):
                    fail(f"{result_id} 的来源未关联检索日志 {search_id}")
                task.update(result_evidence_id=result_id, result_source_id=source["source_id"],
                            result_locator=result["locator"], result_observation=result["excerpt"], finding=finding)
                origins = idx["source-register"]
                common_origin = (source_origin_groups(seed_source["source_id"], origins, seed["evidence_id"])
                                 & source_origin_groups(source["source_id"], origins, result_id))
                if common_origin or finding == "inconclusive":
                    task.update(source=alternate, query=f'"{key}" {fulfillment}',
                                next=("两份材料共享原始来源，同一事实只计一次。" if common_origin else "")
                                     + "到指定的另一方记录中核对原始交易；仍无独立依据时保留缺口。")
                elif finding == "conflict":
                    task.update(source=alternate, query=f'"{key}" 更正 变更 {fulfillment}',
                                next="列出两份材料各自的法人、期间、范围和版本，查更正或终验；未能调和时保留双方记录。")
                elif (source["authenticity"] != "checked"
                      or result["attribute"] in ("forecast", "estimate", "opinion")
                      or (result["period_end"] or result["period_start"] or "") > cfg["as_of_date"]):
                    # 保留研究员原判读供复查，但不据此结束对交易事实的核验。
                    task.update(source=next_source, query=f'"{party}" "{key}" {fulfillment}',
                                next=f"{result_id} 只作线索（真实性 {source['authenticity']}，属性 {result['attribute']}，"
                                     f"期间 {result['period_start'] or '未知'} 至 {result['period_end'] or '未知'}）。"
                                     f"按同一标识查{fulfillment}，核实原件真实性及基准日前已发生的交易范围。")
                elif wanted and (observed != wanted or (finding == "commitment" and wanted != "contract")):
                    covered = f"原件覆盖{EVENTS[observed][0]}。" if observed and observed != wanted else ""
                    task.update(source=next_source, query=f'"{party}" "{key}" {fulfillment}',
                                next=covered + f"待证事件为{EVENTS[wanted][0]}，按同一标识查{fulfillment}，核对金额或数量、日期与范围。")
                elif finding == "commitment" and not wanted:
                    task.update(source=next_source, query=f'"{party}" "{key}" {fulfillment}',
                                next=f"记录仅支持承诺或安排。按同一标识追查{fulfillment}，核对实绩再更新判断。")
                else:
                    task.update(source=alternate, query=None,
                                next=f"先更新原件覆盖的交易环节，保留其他环节的未知。若问题涉及全公司规模或代表性，再用{alternate}核对总体分母与样本覆盖。")
            elif log["status"] == "found":
                source_ids = log["source_ids"] or []
                if not source_ids or any(s not in idx["source-register"] for s in source_ids):
                    fail(f"命中日志 {search_id} 缺少可定位的来源")
                task.update(query=None, source="按日志定位材料", source_ids=source_ids,
                            next="查看来源的公开或授权正文并定位原句。取得后登记证据再判读；只有目录或访问受限时保留限制。")
            elif log["status"] in ("not_found", "access_blocked", "failed"):
                task.update(source=alternate, query=f'"{key}" {fulfillment}',
                            next="换用同一交易标识查另一形成路径。无结果或访问失败只说明该路径尚缺证据。")
        tasks.append(task)
    return {"type": "plan_only", "target": cfg["target"], "as_of_date": cfg["as_of_date"],
            "network": cfg["constraints"]["network"], "tasks": tasks}
