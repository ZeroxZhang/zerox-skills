# 从名称追到原始披露

输入可以只有一个品牌、简称、当地文字名称或证券代码。先确定研究截止日和最需要回答的问题。例如要确认收入，首轮先找年报和审计附注。目标已有官网时，同步执行官网必读页。

## 跨市场执行

1. 用输入原文执行一次精确名称搜索，打开候选官网的条款、投资者关系或法律信息页，提取当地文字法定全称、显式声明的运营主体、注册号或证券代码。搜索引擎摘要记为线索。域名、产品名或近似译名只能用于找候选。
2. 按经营地、注册地与上市地选择原始登记或披露入口，在平台内用号码复查，再以旧名或本地文字补搜。保存查询名称、地区、窗口、实际执行时间与命中。两个同名主体并存时对照注册号、地址、上市地及品牌权属原件；仍有多个候选就分别保留。子公司、品牌与上市集团分别建档。
3. 打开带发布日期和标题的披露记录，核对申报人、报告期间、原始版本，以及截至研究日已发布的修订。下载或读取原件并定位页码、表名、附注、口径及单位。把实际命中登记到 search-log，阅读记录与可回查原件登记到 source-register，具体事实进入 evidence-ledger。未能读取正文时保留访问状态、入口与缺口。
4. 从正文提取能改变结论的下一条线索，如证券代码、并购对象旧名、子公司注册号、合同标号或审计附注。去对手方披露或监管原件查同一标识；两份材料引用同一公告时记录共同来源。出现修订则回查修订说明和受影响段落。无全文、无匹配主体或持续只有转述时，保留可能反转判断的具体缺口并转向其他已获授权的来源。

如果决定依赖采购承诺、付款或解除责任，沿议案编号打开协议附件，检查合同双方、签署栏、生效条件、最低采购量或按需下单、验收与终止条款。将授权金额、已签义务、已验收金额和已付款分别表述。附件只有供应商签字时，再找城市一方签署或执行记录；材料读不到时标明可确认到哪一步。

| 目标线索 | 可执行查询 | 如何取原件 |
|---|---|---|
| 美国申报人 | 用下一节的 SEC 适配器；模糊、旧名或已退市时在 EDGAR 以名称变体、CIK 或已知披露关键词检索。 | 进入 filing index，核对 filing date、表单与 accession，打开 primary document 或相应 exhibit。[SEC EDGAR](https://www.sec.gov/edgar/search/) |
| 英国主体 | 在 Companies House 输入公司名称，核对 company number、状态和曾用名。 | 以公司号码打开 Filing history，按日期与 accounts 等类型筛选，取对应原件及附注。[Companies House](https://find-and-update.company-information.service.gov.uk/) |
| 香港上市主体 | 在披露易标题检索选股票代码、截止日、公告类别，以中英文标题补检修订公告。 | 核对发行人和发布时间，进入年报或公告附件；同一发行人的两种语言版本列为同源。[披露易](https://www1.hkexnews.hk/search/titlesearch.xhtml?lang=en) |
| 中国内地上市主体 | 在巨潮资讯用证券代码与日期查定期报告和更正公告，再用交易所入口交叉定位。 | 读取完整公告、财务附注和更正涉及的原表，记录公告编号与披露时间。[巨潮资讯](https://www.cninfo.com.cn/) |
| 其他市场、未上市主体或无公开财报 | 用当地语言搜索“法定全称 + 注册号/年度账目/采购公告/许可”，优先打开登记机关、行业监管或买方页面。 | 保留专属编号，核对合同责任方、辖区与披露日期。只有母公司合并数据时，单独标明可归属子公司的证据。 |

## SEC 索引适配器

在技能目录运行。第一条默认离线，输出待执行的跨市场搜索式与 SEC 入口。第二条按实际 SEC 名称或证券代码搜索，显式联网前设置 `SEC_USER_AGENT` 说明实际机构和公开联系方式，SEC 的示例使用管理员邮箱。第三条在离线 JSON 快照中复现。

```bash
python3 scripts/discover_filings.py --name AAPL --as-of 2023-12-31
python3 scripts/discover_filings.py --online --name AAPL --since 2023-01-01 --as-of 2023-12-31 --forms 10-K,10-K/A
python3 scripts/discover_filings.py --snapshot ./sec-snapshot --cik 320193 --since 2023-01-01 --as-of 2023-12-31 --forms 10-K,10-K/A
```

快照文件保留官方文件名。按名称查时需要 `company_tickers.json`；按 CIK 查时直接读取 `CIK0000320193.json` 一类的申报主体索引。把其 `filings.files` 中与日期窗口相交的历史 JSON 放入同一目录。记录快照取得时间和来源。SEC 当前名称表覆盖部分申报主体，索引也可能经过事后更正；历史研究另找同时期资料证实当时名称、关系及可得性。[SEC 名称索引及归档说明](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data) · [SEC submissions API](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)

| 状态或字段 | 后续动作 |
|---|---|
| `plan_only` | 用户要求实际尽调且有检索工具时，按主体线索执行相关搜索式和平台内检索。 |
| `identity_unresolved` | 查候选或历史主体。唯一的部分字符串匹配仍须核对注册身份，拿到 CIK 后重跑。 |
| `index_unavailable` / `partial` | 查看 `issues` 中的 URL，补齐不可读的索引或历史分片。程序返回 2，保留已取得结果。遇到 HTTP 403，可用已知公司名、CIK、报告期和表单类型在 EDGAR 或网页搜索中定位 Archives 原件，再从申报目录打开附件；也可以使用已有授权的离线快照。 |
| `index_searched` | 已扫描给定窗口的可用 SEC 索引，按 `filingDate` 截止。查询指定 forms 时精确匹配，将原件与需要的 /A 修订表单一并列入。 |
| `matched_count`、`truncated` | 条数上限只限制展示，按需增加 `--limit` 或缩小日期和表单范围。 |
| `document_url`、`index_url`、`reading_status` | 指向申报原件与披露目录。若原文件名缺失，使用披露目录查附件。每条均为 `metadata_only`，须打开并定位正文后再提取证据。 |

空结果只覆盖指定索引、日期和表单。其他司法辖区、纸质记录、后来撤回的记录、品牌关联及报告正文须另行核查。日期粒度为披露日，同日盘中时点另核对原件的接受时间和公开时间。
