# CLI 使用说明

在 Skill 根目录执行，Python 3.10+，标准库；Windows 可按环境改用 `py -3`。中文 UTF-8 输入输出。默认不联网、不外发文件，不依赖私有插件或密钥。命令中的 `/tmp` 是示例，可替换为有权限的工作目录。

## 从名称查原件、重建现金、比较行动

短答或单项核验也可直接使用相应命令。

```bash
python3 scripts/discover_filings.py --name "Badger Meter, Inc." --as-of 2025-02-28
python3 scripts/earnings_quality.py --input earnings.json --output cash-bridge.json
python3 scripts/decision_options.py --input options.json --output decision-at-cutoff.json
```

披露发现命令默认生成跨市场候选路线。查询 SEC 时，用 `--snapshot` 读取已保存的索引，或设置含机构和公开联系方式的 `SEC_USER_AGENT` 后用 `--online` 取得官方索引。按申报日筛选，命中后打开对应正文和附件。

现金重建和行动比较均从对应的 JSON 示例起步，逐项填写同一主体、期间和单位下有依据的数据。要从当期经营现金核至期末余额，在财务输入中加入 `cash_rollforward`。把计算结果保存到项目工作区，后续证据与当时的决策分别留档。

- [现金重建示例](../references/economic-reconstruction.md)并列已识别扩张可容纳的维持投入与扣除全部购建、其他必付款后的余缺。两项覆盖的支出不同。
- [行动比较示例](../references/decision-tests.md)的 `role` 填专项目的编码，采购用 `supplier`。收益齐全时可看 `stress_test` 的保底收益和最大后悔值。两种情景可直接看 `probability_frontier` 的最优区间和精确切换点，先验未知填 `null`。有适用概率时再看期望收益、信号后的 `posterior_by_outcome` 和补证净价值。

## 工作区与配置

```bash
python3 scripts/init_project.py --output /tmp/dd-example --target "待核验法定名称" --purpose company_research --depth Standard
# 用户给的是品牌名时：
python3 scripts/init_project.py --output /tmp/dd-brand --target "品牌名" --target-type brand --purpose company_research
```

初始化还会创建待编辑的 `report-content.json`（HTML 主报告内容模板，含年度收入披露块，不代表已完成分析）和空的 `estimates/` 目录。`--target-type brand` 把目标登记为品牌：在以已核实的 `operator` 或 `brand_of` 关系查明经营主体之前，控制链与上市关系保持待核实，完成态检查也会拒绝。

`--as-of YYYY-MM-DD` 可设置历史截止日；默认按 `--timezone Asia/Shanghai` 的执行当日。平台没有 IANA 时区数据时可显式选 `--timezone UTC` 并注明时区差异。`--listing-status listed --exchange 交易所 --security-code 代码` 只是输入信息，会预建研报需求，身份仍待核实。

目的编码：company_research 公司研究；investment 投资、acquisition 并购、partnership 合作、credit 授信、supplier 供应商、competitor 竞品为专项。明确了解公司是已确认目的；未给目的才保留 null/pending。所有项目评分默认关闭；六类专项确实需要评分时可用 `--enable-scoring` 初始化评分行，再确认项目评分条件。改变目的或权重后同步评分行，不能沿用旧目的分数。

`key_questions` 记录研究开始时约定的关键问题，每项为 `{kq_id, question, why_it_matters, sub_questions, claim_ids, status, answer}`；`kq_id` 形如 KQ-01，`status` 为 open/answered/answered_with_limits/unanswerable。已回答须写 `answer` 并关联声明，判定无法回答须写原因。仍有 open 或 unanswerable 时不能完成约定范围。

配置 `module_scope` 对01–18分别给 pending/applicable/deferred/not_applicable：deferred 表示适用但本次未展开，not_applicable 表示确实不适用，两者都必须写理由。模块01、02、03、05、09、12、15不能 deferred 或 not_applicable；上市关系触发后模块18同样不能。`events` 每项包含 date/entity_id/description；`industry_keywords`、`languages` 控制计划；`peer_required` 表示关键问题需要可比/上下游补证。

`identity_status=resolved` 要与实体台账一致；`control_chain_checked=true` 和 `control_evidence_ids` 需实证。关系表记录多条边；待核实边允许 effective_from 为空，verified 则须真实生效日期与证据。有效区间为左闭右开，proposed 不等于已交割。品牌角色关系 `trademark_holder/operator/brand_of/licensee/manufacturer/distributor` 的下层（child）须为品牌或业务单元。上层通常为法律主体、集团或分支，`trademark_holder` 可指向自然人，`brand_of` 可指向仍需追溯经营公司的主品牌。前三种参与相关主体的控制链检索；商标归属与经营控制分开解释，授权、生产和经销不构成控制。`category_exemptions` 仅可用于制度不适用或尚无相应期的官方中期材料，必须说明依据；不能豁免难取得的研报。

旧配置缺少新增字段时只读补默认（评分关闭、范围审核为空、关键问题为空、来源选择使用模板预算），不自动重写文件。数据契约 1.0.0 的工作区可以继续使用。旧项目要重新声明完成或发布评分，应按当前规则复核。

`report_status` 为 draft/limited/complete；complete 只表示约定研究范围完成，需 `completion_review` 复核。`research_gate` 独立记录研报资料覆盖，仍有未读或未取得资料时保持 partial/incomplete。`declared_complete` 更严格，表示全部工作完成，有开放缺口或计划动作时不得设为 true。`last_refresh_at` 是实际最后复查的带时区时间。`published_score` 仅记录经检查可发布的实际总分。

`completion_review` 默认 null；结束范围时填写 `scope`（与用户约定的范围）、`key_claim_ids`（实际采用的关键结论）、`gap_assessments` 和带时区的 `reviewed_at`。每个开放缺口对应一项 `{gap_id, impact, disposition}`；`disposition` 为 non_blocking（不妨碍范围）、limits_conclusion（限制非核心结论）或 blocks_completion（阻断核心问题）。关键结论须有已核验的依据；缺口、重大冲突、必要检索未执行不能靠状态改写消失。未知妨碍核心问题时保持 limited，不事后缩小范围绕过。语义充分性仍需分析者复核。

## 检索计划

地域优先取项目 `geography`，留空再取目标实体登记地域。中国内地支持 China、CN 和中文写法，香港、澳门单独识别。多地经营时显式列出各适用辖区。

```bash
python3 scripts/search_plan.py --project /tmp/dd-example --output /tmp/dd-plan.json
```

计划按优先级排列：未回答的关键问题、关键声明与开放缺口的核验、官网基础阅读（含网页存档）、品牌追溯（`brand_trace`，仅品牌目标）与品牌层信号（`brand_signal`）、管理层言行追踪（`guidance_tracking`，上市主体另含业绩说明会与互动平台）、年度收入披露挖掘与估算驱动数据（`revenue_disclosure`、`revenue_drivers`），然后是按问题、主体和地域选择的来源能力任务，最后才是按模块、别名和语言展开的候选关键词、研报滚动时间窗与事件后检索。品牌先确认经营主体，再以各主体法定名称生成营收任务。`revenue_disclosure` 对应“先穷尽披露”的渠道清单，`revenue_drivers` 依赖它，对应估算模型的输入来源。`deferred` 与 `not_applicable` 模块不生成候选关键词；没有问题信号的能力任务也同样跳过。所有任务都是 not_executed，不会写搜索日志；Agent 实际访问后另填 `search-log.csv`，发现新问题再更新计划。

`source_selection` 可选。缺省时按辖区和问题自动选择，并使用模板里的预算：发现 3、深化 2、社交 2、能力任务合计 8。`profile` 可指定 `domestic_consumer`、`overseas_product`、`b2b_tech`、`listed_company` 或 `controversy`；`social` 为 auto/on/off。`include_capability_ids` 会额外列入并保持未执行，`exclude_capability_ids` 会移除。放不下的来源出现在计划的 `deferred`，不是已检索。目录核验日期不是本次访问。旧项目没有该字段时，读取会补上默认值且不改写文件。校验登记本身：

```bash
python3 scripts/source_registry.py --validate
```

该命令校验本地 JSON。来源可用性以本次访问为准。社交和评价只按问题抽查公开或获授权的样本，并记录取样限制。

### 根据已有发现反查另一方

第一轮材料出现具名客户、供应商、加盟商或竞品，且换一个记录主体有助于回答关键问题时，把线索写入技能包外的 JSON 文件。用已有证据 ID 和材料中的项目号、SKU、门店地址等标识定位同一笔业务。下面的公司、编号和问题均为虚构示意，运行时换成项目记录。

```json
[
  {"evidence_id": "E-0005", "role": "customer", "counterparty": "青屿运维公司",
   "lookup_key": "青屿三期 B 标段", "question": "本期增长来自已交付设备，还是仅签订了框架采购协议？",
   "record": "框架采购结果公告"}
]
```

```bash
python3 scripts/search_plan.py --project /tmp/dd-example --follow-leads /tmp/leads.json
```

`role` 可为 `customer`、`supplier`、`franchisee`、`distributor` 或 `competitor`。`record` 可选，用已知文件或表名替代默认起点。命令只输出本轮反查任务，包含下一份材料、查询式、原观察与判读边界。项目处于离线模式时，在获授权材料内查找。普通检索计划沿用原命令。

当问题取决于特定交易事件，线索可写 `wanted_event`，登记新原件后再写 `observed_event`。支持 `contract` 签约、`shipment` 发货、`receipt` 收货、`acceptance` 验收、`payment` 回款、`sell_through` 终端售出。例如目标是回款而独立原件只证实发货，哪怕 `finding=execution`，仍会查到账与订单核销。经销商入库而待核终端售出时，继续查按 SKU 的终端净销售及退货。按原件核对真实事件日期，预付款可能先于发运。

预测、估算、意见和来源待验真的记录不能终止履约核查。基准日后才取得且无法证明当时可得的文件留作回溯材料。

实际查过后，在同一条线索中补 `search_id` 并重跑。日志未命中或受限时，计划换到另一形成路径；命中但尚未形成证据时，先列出待阅读的来源。读过原文并登记证据后，再加 `result_evidence_id` 和 `finding`。后者由研究员按原文判读，可选 `commitment`（承诺/安排）、`execution`（对应环节的实际履行）、`conflict`（记录矛盾）、`inconclusive`（未区分两种解释）。例如本项目的 `Q-0004` 若只找到了框架协议，关联其新证据并填 `finding: "commitment"`，计划会按标段去找验收或结算记录。若新证据为转载，优先找独立形成的记录。校对两次材料的主体、标识、范围和年份，再将结果写回原声明与缺口；需要沿新项目号追查时，以新证据开启下一条线索。

## 两期经营变动复算

要解释营收、毛利额或经营现金流变化，先准备两期同口径金额，在 `components` 中填互斥分项或可核实的量价。运行 `python3 scripts/operating_bridge.py --input bridge.json`。可用 `--output` 保存计算底稿；根据 `reconciled` 或 `partial` 选取能解释的贡献，保留尚未归属的差额。

## 估算与三角验证

```bash
cp templates/estimate-input.json /tmp/dd-example/estimates/EST-01-营收.json
# 填写各方法的公式与输入区间后：
python3 scripts/triangulate.py --input /tmp/dd-example/estimates/EST-01-营收.json --project /tmp/dd-example
```

每种方法写公式（只允许输入名、数字、括号和 `+ - * /`）、可选的 `unit_factor`（结果单位换算）和 `model`（估算模型标签），以及每个输入的 low/base/high、单位、`basis`（evidence 或 assumption）、证据 ID 与理由。一个文件可写 1–10 种方法。共用样本或关键假设时，给相关方法填写相同的 `dependency_groups` 标识，例如 `["旗舰店样本2025"]`。证据、转载链同源组或已登记依赖重合的方法不能相互印证。参与印证的证据输入与声明用 `supports` 和 `bridge` 关联。

脚本输出以下结果。

- `status`：triangulated（已核对来源，至少两种独立方法且所有有证据方法无区间冲突）、divergent（存在有证据方法的区间冲突，不能取平均）或 insufficient（独立的有证据方法不足两种，或未提供项目核对来源）；
- `overlap`、`envelope`、`backed_envelope`、全部独立组合、冲突方法、各方法区间与完整输入依据；
- `methods[].sensitivity` 固定其他输入，列出单项在低、基准、高三点的结果极差 `swing`，用于选择下一份原件。需联合变化的输入另做情景。
- `central`：独立方法重叠区间的中点，只作阅读锚点；方法分歧或独立方法不足时为空；
- `confidence` 与 `confidence_basis`：高、中、低三级。按独立组分别评定，取最低等级。高需要有披露锚定方法（`model=disclosure` 且 `anchor_evidence_id` 经核对）参与交叉验证、至少两种独立方法且方法中点最大偏差不超过 15%；中需要至少两种独立方法、偏差不超过 30%，并且有披露锚定或独立方法达到三种；其余为低；
- `presentation`：证据与独立性足够时提供可放入 `report-content.json` 的 `range` 区间图（`kind=estimate`）；insufficient 时为空。

`model` 取值为 `disclosure`、`top_down`、`bottom_up`、`supply`、`headcount`、`expense`、`valuation`、`value_chain`、`comparable`、`regression`。其中 `valuation`（估值反推）只作数量级参照：脚本照常计算并在底稿列出，但不计入交叉验证，避免估值与收入互相印证。

退出码 0 表示得到可用的估算结果，1 表示 insufficient，2 表示输入错误。`--project` 用于核对证据存在、同源组和关联声明。声明须为【推断】、estimate、numeric，且主体/范围一致、输入证据均通过带 `bridge` 的声明关联保留；期间、单位与原文含义仍需人工核对。未提供项目只试算，不宣称交叉印证。`check_report.py` 会检查 `estimates/` 下的全部文件，`build_report.py` 把估算汇总表、各方法的输入与依据写入底稿。

## 台账维护

无原始发布日期的来源可把 `published_date` 留空，在 `grade_reason` 说明未知及其时点限制。访问日单独记录。历史研究中，发布和修订日均未知且在截止日后才取得的材料标为 `retrospective`。研报日期按原件发布或修订日核对。

十三张CSV表头与规则在 [data-contract.json](../schemas/data-contract.json)。多值为 JSON 数组，CSV 负责引号转义；推荐 JSON 批量写入，避免手工引号错误。

`--input` 文件格式为表名到完整记录数组的映射，例如：

```json
{
  "source-register": [
    {
      "source_id": "S-0001",
      "title": "实际访问材料的真实标题",
      "source_type": "official",
      "publisher": "实际发布机构",
      "published_date": "2026-10-01",
      "accessed_date": "2026-10-20",
      "locator": "真实URL或有权限的本地路径",
      "grade": "S",
      "origin_group": "该原始材料的同源标识",
      "access_status": "full_text",
      "authenticity": "pending",
      "authorization": "实际允许的使用范围",
      "time_scope": "as_of"
    }
  ]
}
```

以上是格式示意，不是真实资料，执行前必须换成实际内容。一个批次可同时包含实体、来源、证据、声明及其关联，以满足循环引用。非必填字段可省略；更新采用完整行替换，省略字段会变为空，不是局部补丁。

```bash
python3 scripts/evidence_ledger.py --project /tmp/dd-example add --input /tmp/records.json
python3 scripts/evidence_ledger.py --project /tmp/dd-example add --input /tmp/updated-records.json --replace
python3 scripts/evidence_ledger.py --project /tmp/dd-example query --table source-register --field source_id --value S-0001
python3 scripts/evidence_ledger.py --project /tmp/dd-example sync-coverage
python3 scripts/evidence_ledger.py --project /tmp/dd-example validate
python3 scripts/evidence_ledger.py --project /tmp/dd-example export --output /tmp/dd-ledgers.json
```

`add` 默认拒绝重复主键；`--replace` 显式更新已有主键。每次修改会保存 `.ledger-backup-*` 完整快照。多表写入并非数据库事务，若中断，可检查快照后恢复对应文件；不要同时启动多个写入进程。

`sync-coverage` 预建必读类别/开放缺口，推导最新发现/全文/已读指针和门槛。**不会搜索、阅读全文或自动关闭缺口**。取得材料后，真实填写报告状态、类别相关性、阅读笔记、检索ID和最新性时间；核实已补齐后关闭相应缺口并给理由，再同步。

若增加事件、新报告或控制关系，必须重新同步并校验。新报告造成原已关闭缺口重新失效时，需人工重开原缺口或登记新缺口；检查器会拒绝未完成类别没有开放缺口的状态。

如果台账中的最新年度/中期/事件官方披露晚于已知公司跟踪报告，同步会自动补建事件后类别；其他重大事件仍须由分析者识别并写入配置。`constraints.network` 为 offline 或 unknown 时，不能把上市研报整体门槛提升为完成；声明 online 本身也不证明真实执行，仍需检索和阅读记录。

## 财务计算

```bash
python3 scripts/financial_ratios.py --input /tmp/dd-example/financial-input.json --output /tmp/dd-financial.json
```

先填写主体、范围、日期/天数、币种/单位、会计政策、实际预测、审计属性、来源和 `values`。每个非空数值在 `input_evidence` 中给证据 ID 数组。实际金额引用的定量来源尚未验真时，项目草稿检查会提示，正式验收会报错。多条金额共同支持一个值时仍需人工核算。

支持的 `values`：

| 类别 | 字段 |
| --- | --- |
| 收入利润现金 | revenue、cost、operating_profit、net_profit、operating_cashflow、capex |
| 流动与速动 | current_assets、current_liabilities、inventory、prepayments |
| 平均资产权益 | assets_begin/end、equity_begin/end |
| 周转 | receivables_begin/end、inventory_begin/end、payables_begin/end、credit_sales、purchases |
| 跑道 | available_cash、monthly_net_burn |
| 补充债务资产输入 | total_debt、total_assets（保留输入，当前不单列杠杆指标） |

`prior` 是同结构上期对象或 null。实际同比须相邻年度、起止月日相同（允许二月末闰日差），主体、范围、币种、单位、会计政策一致。52/53 周财年等非同日比较另附调节说明。阈值按未舍入数值严格比较。`operating_profit` 可算营业利润率。收入为估算时不算毛利率、营业利润率或净利率。

默认需平均余额。`options.allow_end_balance=true`、`allow_revenue_proxy=true`、`allow_cost_proxy=true` 分别显式允许期末余额、营收代赊销、成本代采购近似；输出保留标记。`quick_deductions` 默认 inventory/prepayments，缺失不会补零。

`capex_sign` 明确 positive_outflow 或 negative_outflow；简化自由现金流不冒充 FCFF/FCFE。跑道须给 `cash_burn_basis`，明确可用现金已剔除受限资金、历史/前瞻消耗定义、是否包括必要资本开支/偿债/已承诺支出。零现金可以得到零月，非正消耗不计算永久期限。

`thresholds` 数组每项为 `{metric, operator: "lt"或"gt", value, scope, source}`，输出作为核查线索。单独计算不验证证据 ID。项目检查会复核来源清单、时点和实际金额的口径。单条直接收入、成本、营业利润、净利润或经营现金流金额须与证据及期间相符。可补充合同等定性解释。多项加总、净额和调整由研究者逐项核查。

## 评分

```bash
python3 scripts/scoring.py --project /tmp/dd-example --output /tmp/dd-score.json
```

`company_research` 不评分。专项仅在 `scoring_enabled=true` 时计算；启用后先用 `scoring_override` 给完整 weights、critical_dimensions 和 reason，解释它们与核心问题的对应，即使采用候选权重也需确认。未确认时不发布综合分。已启用的所有维度均留行；缺失分数为空并写 reason，不适用须有依据。非空分数必须有充分证据、项目具体锚点及高/中置信度；契约的共用 scale 和各目的 criteria 供选择量尺，不替代判断。

输出 coverage、partial_score、overall_score 与独立 research_gate。低于门槛、关键维度未覆盖或有重大未解冲突时 overall_score=null；局部分数不包装为总分。

## HTML 主报告与独立底稿

模块分析放在工作区 `modules/01-名称.md` 至 `18-名称.md`；同一编号只保留一个本次版本。从模块和已核验台账中提炼读者问题、结论与图表，单独编辑工作区 `report-content.json`（`version: "1.3"`）。其中 `type=revenue` 的年度收入披露块为必填：放在 `financial_performance` 解释所在的章节，逐个会计年度写出披露实数、企业自述或估算区间；营收估算文件须有 `metric_type=annual_revenue`、`currency`、有效 `claim_id` 和完整期间；旧文件可继续单独试算，重新构建时补齐。估算行的区间、中枢和置信度须与 `triangulate.py` 的结果一致，构建与检查时会自动核对。最近三个完整会计年度都没有数据时，`gap_id` 关联开放缺口并在 `note` 说明原因、影响与补证路径。

按[内容模板](../templates/report-content.json)填写 11 个理解主题、业务图、公司时间线与有依据的人物、图片、比较矩阵。品牌关系图和营收估算区间图按适用情形编排。每种内容块的字段和图表类型由[内容契约](../schemas/report-content.schema.json)定义。

```bash
python3 scripts/build_report.py \
  --project /tmp/dd-example \
  --content /tmp/dd-example/report-content.json \
  --output /tmp/dd-example/reports/report.html

python3 scripts/check_report.py \
  --project /tmp/dd-example \
  --report /tmp/dd-example/reports/report.html \
  --mode draft \
  --output /tmp/dd-example/reports/report-check.json

# 只有研究实际满足完成门槛时，才使用完成态检查。
python3 scripts/check_report.py \
  --project /tmp/dd-example \
  --report /tmp/dd-example/reports/report.html \
  --mode completed
```

构建生成离线 HTML（内联样式与图表）和同目录 `report-audit.md`；后者保留完整模块、关键问题、研究状态、估算底稿、台账及后续请求。HTML 保存底稿生成部分的校验值，人工复核可追加到该底稿文末。默认拒绝覆盖，`--overwrite` 将重建两份输出。运行前自行另存已有人工补记，需要时再追加到新底稿末尾。生成不会自动升级配置完成状态；未编辑的模板不能生成主报告。单文件 HTML 中仍可能包含项目材料，分享范围由用户授权决定。

检查输出区分 `errors`、`warnings`、`manual_review`，并附 `visual_review`、`brand_resolution`（品牌目标）、`revenue_disclosure`（年度收入披露的状态、主体、口径与最近披露年度）与 `key_questions` 状态。检查同时校验工作区 `estimates/` 下的全部估算文件。完成态另要求年度收入已披露；未能披露时保持 `limited`。

### 交付前核对

新构建还会记录 `audit_snapshot.inputs_sha256`，涵盖配置、台账、模块、估算、财务输入、资料请求及访谈提纲。检查时若发现变更，先复核结论再重新构建。原件内容、未采用的阅读稿版本和人工补记不在此校验范围。核对 `key_questions` 各题下的声明、支持、反驳、开放冲突及缺口 ID，补齐反证处理理由。只有状态为 `complete` 的 HTML 配对底稿才能通过完成态检查。

配置已声明完成时，`build_report.py` 在临时目录先执行完成态预检，未通过则不写入最终文件。研究仍受限时按实际情况以 `limited` 交付，并保留缺口。

### 旧 HTML 内容迁移

`check_report.py --mode draft` 可读取历史 1.0/1.1/1.2 HTML，并提示它未通过新版要求；`--mode completed` 拒绝旧版。`build_report.py` 只接受 1.3 内容。迁移时按新版模板补齐 11 个解释主题、业务图、公司时间线（或契约允许的真实未知说明）、年度收入披露块，按证据补充人物、图片及比较矩阵，保留原有证据及适用分析，再把 `version` 改为 `"1.3"`；只改版本号不算迁移。1.2 稿已有除年度收入披露块以外的全部内容。

### 兼容旧 Markdown 底稿

原有 `--sections` + `.md` 用法保留，适合单独导出完整底稿。`--sections` 的 JSON 字段为 summary、highlights、recommendation、research_comparison、data_bridge、judgment、next_steps，各值为已有分析的 Markdown。此路径不会把 18 模块改写成阅读型主报告。

```bash
python3 scripts/build_report.py --project /tmp/dd-example --sections /tmp/sections.json --output /tmp/dd-audit.md
python3 scripts/check_report.py --project /tmp/dd-example --report /tmp/dd-audit.md --mode draft
python3 scripts/check_report.py --mode template --report templates/report-full.md
```

## 可视化编辑检查

HTML 构建输出和检查输出的 `visual_review` 按章节列出视觉类型、计数和编辑线索，摘要写入同名 `-audit.md`。警告不自动改变研究状态，也不证明文字中的数字足够可比；分析者逐项决定转图或说明保留原因。

## 退出码与安全写入

- `0`：命令成功，或结构校验通过。与研究真实性、充分性无等价关系。
- `1`：validate/check_report 检测到硬错误。
- `2`：参数、输入、格式或文件/权限错误，输出可定位的错误消息。

初始化不允许已存在路径；新增导出默认不覆盖；台账更新在写入前验证并保留快照。不要将包含秘密或商业资料的项目工作区提交至公开仓库。
