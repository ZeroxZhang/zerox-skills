<p align="center">
  <a href="#zh">中文</a> · <a href="#en">English</a>
</p>

# Zerox Due Diligence

<p>
  <a href="https://github.com/ZeroxZhang/zerox-skills"><img src="https://img.shields.io/badge/GitHub-ZeroxZhang%2Fzerox--skills-181717?logo=github" alt="GitHub repository"></a>
  <a href="https://github.com/ZeroxZhang/zerox-skills/stargazers"><img src="https://img.shields.io/github/stars/ZeroxZhang/zerox-skills?style=flat" alt="GitHub stars"></a>
  <a href="./scripts/README.md"><img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python 3.10+"></a>
  <a href="https://github.com/ZeroxZhang/zerox-skills/tree/zerox-due-diligence-v1.0.0/zerox-due-diligence"><img src="https://img.shields.io/badge/first_release-v1.0.0-236839" alt="First release v1.0.0"></a>
  <a href="./SKILL.md"><img src="https://img.shields.io/badge/Agent_Skill-Company_%26_Brand_Research-2563EB" alt="Company and brand research skill"></a>
</p>

<a id="zh"></a>

## 中文

准备和一个品牌签约时，你可能只知道店招上的名字。谁收款，谁负责交货，母公司公布的收入跟这笔生意有什么关系？Zerox Due Diligence 帮 AI 智能体从公司名或品牌名查起，查清谁在做生意，再看这家公司的收入、成本和现金能核实到哪一步。

完整研究交付一份**可离线阅读的 HTML 报告**。你可以先看业务图、年度收入和关键判断，遇到有疑问的数字，再按证据编号翻到独立的 Markdown 底稿和结构化台账，核对原件位置、计算过程和仍缺的材料。

[看样例](#zh-example) · [适用场景](#zh-capabilities) · [开始使用](#zh-use) · [本地命令](#zh-tools) · [证据边界](#zh-limits) · [文档](#zh-docs)

<a id="zh-example"></a>

### 看一份报告怎么回答问题

虚构品牌「枝间茶铺」由一家公司持有商标，另一家公司经营门店。想知道开店赚不赚钱，得先找到付租金、收款和处理退款的零售公司。以下材料和数字均为教学设定。

**这家零售公司一年卖了多少？** 按门店和线上渠道推算，2025 年营收约为 1,640–2,220 万元。按员工人数和人均产出推算，约为 1,800–2,200 万元。两个区间重叠在 **1,800–2,200 万元**，中点为 2,000 万元，置信度低。缺少利润和现金流记录，开店赚不赚钱仍无法判断，报告保持 `limited`。

**下一份材料先查什么？** 在[门店及线上渠道法](./examples/branch-tea/reports/report-audit.md#估算与三角验证)中，每次只改变一个假设。12 家店的单店年收入从 120 万元调到 160 万元，全年营收估算相差 **480 万元**。线上收入从 200 万元调到 300 万元，估算只差 **100 万元**。如果核查成本相近，先查各店流水和实际营业月份。

下载或克隆仓库后，用浏览器打开 HTML 即可阅读，也可打印为 PDF。GitHub 文件页显示的是源码。[HTML 主报告](./examples/branch-tea/reports/report.html) · [研究底稿](./examples/branch-tea/reports/report-audit.md) · [可编辑内容](./examples/branch-tea/report-content.json) · [示例说明与原材料](./examples/README.md)

<a id="zh-capabilities"></a>

### 哪些时候值得用

| 手里的问题 | 报告能帮你看清什么 |
| --- | --- |
| 第一次接触一家公司，想弄懂它怎么赚钱 | 从官网、披露和业务原件还原公司沿革与团队分工，讲清谁买、谁付款、如何交付、靠什么盈利，并核对营销效果、主要竞品和客户的替代选择。 |
| 品牌很有名，经营公司却少有财报 | 分清商标权利人、经营公司与控制方。年度收入先查法定披露，再核企业自述。确需估算时至少用两种独立方法，尽量找到三种。区间相交才给中枢，依据不足就列出补证路径。 |
| 公司说增长很快，想判断能否自己负担扩张 | 拆开销量、价格和一次性因素，再把利润核到经营现金，对照维持经营所需投入、扩张、收购和现金储备。比较同行前先调整渠道、产品组合和成本列报差异。 |
| 采购要决定是否付预付款，或授信要判断到期能否还钱 | 沿合同号或项目别名查交易另一方的原件，分清签约、交付、验收和回款。按投资、并购、战略或商业合作、供应商准入、客户授信、竞品研究等目的，写清目前能采取的行动，以及哪份材料或哪个门槛会改变判断。 |

研究围绕 3–5 个关键问题，从 18 个模块中选择适用部分。普通公司研究不打综合分，专项需要比较时才启用评分。**Quick** 适合快速摸清情况，**Standard**（默认）会交叉核实业务、竞争与财务判断，**Deep** 适合追溯更长历史、细分客户或区域并做情景分析。只想核算某一年的营收，可以直接要数字、依据和缺口。[深度与目的](./references/purpose-playbooks.md)

<a id="zh-use"></a>

### 开始使用

```bash
git clone https://github.com/ZeroxZhang/zerox-skills.git
cd zerox-skills/zerox-due-diligence
```

支持本地文件的智能体可直接加载本目录的 [SKILL.md](./SKILL.md)。使用 Codex 时，也可从本目录运行下面的安装命令。技能会放在 `~/.codex/skills/` 下，目标目录已存在时命令会退出。核心脚本使用 Python 3.10+ 标准库。

<details>
<summary>将技能和完整示例安装到 Codex</summary>

```bash
python3 - <<'PY'
from pathlib import Path
import shutil

names = ("SKILL.md", "agents", "references", "schemas", "templates", "scripts", "assets", "examples")
missing = [name for name in names if not Path(name).exists()]
if missing:
    raise SystemExit(f"Incomplete skill package: {missing}")
destination = Path.home() / ".codex" / "skills" / "zerox-due-diligence"
destination.mkdir(parents=True, exist_ok=False)
try:
    for name in names:
        source = Path(name)
        if source.is_dir():
            shutil.copytree(source, destination / name,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            shutil.copy2(source, destination / name)
except Exception:
    shutil.rmtree(destination)
    raise
print(destination)
PY
```

</details>

安装后，下面三种问法都可以直接使用。

> 使用 $zerox-due-diligence 研究「公司名或官网」。我第一次接触这家公司，请讲清谁是客户、怎么赚钱、客户还有什么选择，给我一份离线报告和底稿。
>
> 使用 $zerox-due-diligence 只核算「品牌名」背后经营公司最近一个完整财年的收入。说明是哪家公司、收入按什么口径算，给出数字的依据。
>
> 使用 $zerox-due-diligence 评估「公司名」能否做主力供应商。核对交货、验收和回款记录。根据我提供的按时和延误两种情景收益，比较主供、分批采购和备用供应商。按时率不明时，告诉我达到什么水平才值得换方案。

<a id="zh-tools"></a>

### 本地复现与新建项目

下面的 macOS / Linux 命令在临时目录重建示例。预期草稿检查通过，并提示缺少真实企业图片、部分口径仍需人工核对。正式项目另建在技能包外，输出目录需尚不存在。[示例检查结果](./examples/README.md)

```bash
demo_dir="$(mktemp -d "${TMPDIR:-/tmp}/zerox-dd-demo.XXXXXX")"
cp -R examples/branch-tea "$demo_dir/project"
python3 scripts/build_report.py \
  --project "$demo_dir/project" \
  --content "$demo_dir/project/report-content.json" \
  --output "$demo_dir/project/reports/report.html" --overwrite
python3 scripts/check_report.py \
  --project "$demo_dir/project" \
  --report "$demo_dir/project/reports/report.html" --mode draft
printf '\nReport: %s\n' "$demo_dir/project/reports/report.html"
```

```bash
python3 scripts/init_project.py \
  --output /tmp/zerox-dd-company \
  --target "待核验公司法定名称" \
  --purpose company_research --depth Standard

# 先编辑 project-config.json 中的 key_questions，再生成检索计划。
python3 scripts/search_plan.py \
  --project /tmp/zerox-dd-company \
  --output /tmp/zerox-dd-company/search-plan.json
```

品牌目标加 `--target-type brand`。检索计划列出接下来该查什么。取得并阅读材料后再登记证据、编辑 `report-content.json`，构建报告与底稿。[完整命令](./scripts/README.md)

**复核旧项目**　先另存底稿末尾的人工补记，或给新版报告换一个文件名。`--overwrite` 会重建 HTML 和底稿。内容版本 1.0–1.2 需先按 [1.3 模板](./templates/report-content.json)补齐年度收入等字段。旧版 1.3 报告若缺少底稿或研究输入校验值，也要在正式验收前重建。已标记完成的项目即使用 `--mode draft` 也会执行[完成态检查](./references/quality-gates.md)。

<a id="zh-limits"></a>

### 证据能支持到哪一步

底稿逐题列出声明、支持和反驳证据、未解冲突与待补材料。两种估算如果共用关键样本或假设，在 [估算输入](./templates/estimate-input.json) 的 `dependency_groups` 里填入相同标识，工具就会排除这两种方法之间的相互印证。独立方法结果分歧时，分别列出区间和原因，省略中点。

**按时交付的概率不清楚，怎么选供应商？** 在[采购算例](./references/decision-tests.md#概率未知时也能找到改判条件)中，按时和延误两种情景覆盖全部结果，每个方案在两种情景下的收益都已给出。按时概率低于 3/7 时，备用供应商的期望收益最高。介于 3/7 和 2/3 时，分批采购更划算。高于 2/3 时，主供更划算。临界点上相邻方案并列。换一组收益，分界点也要重算。

智能体先核实官网归属，再直接读相关页面。目标或经营公司上市、或受上市公司控制时，还需查截至基准日可得的最新官方披露、公司及行业研报，分别记录找到、取得全文和实际读到的材料。调查只使用公开或获准访问的资料。工具默认离线。显式联网的 SEC 工具可找美国申报索引，原文和附件仍须核读。订阅库、访谈和数据室需要相应权限。

报告区分实绩、预测、估算与未知。估算区间取决于输入假设，不能当作统计置信区间，也不能把估算收入拿来算利润率或估值。系统会检查引用、结构及部分数字的一致性。口径可比性、因果解释和关键缺口仍需研究者判断。企业图片须记录来源与使用范围。HTML 支持桌面、手机和浏览器打印，Word 需另行制作。

<a id="zh-docs"></a>

### 按需查阅

- **查主体与资料**　[品牌追溯](./references/brand-to-company.md) · [原始披露发现](./references/original-source-discovery.md) · [来源策略](./references/sources/source-strategy.md) · [交易对手查证](./references/sources/source-strategy.md#沿交易另一方查证) · [来源能力目录](./references/sources/source-capabilities.json) · [社交证据](./references/sources/social-evidence.md)
- **判断数字与决策**　[年度收入](./references/revenue-estimation.md) · [区间估算](./references/estimation-triangulation.md) · [经营驱动](./references/operating-drivers.md) · [利润与现金](./references/economic-reconstruction.md) · [改判条件](./references/decision-tests.md)
- **制作与复核**　[研究流程](./references/workflow.md) · [报告设计](./references/report-design.md) · [图表示例](./references/visual-examples.json) · [台账契约](./schemas/data-contract.json) · [报告内容契约 1.3](./schemas/report-content.schema.json) · [开发与回归测试](../development/zerox-due-diligence/README.md)

在仓库中运行 `git checkout --detach zerox-due-diligence-v1.0.0` 可复现首个独立发布版本。

---

<a id="en"></a>

## English

A brand may appear on the storefront while a different company collects payment and owes you delivery. Zerox Due Diligence helps an AI agent start with either name, identify the business behind it, and examine how that business earns and spends its money.

A full engagement produces an **offline HTML report** with business diagrams, annual revenue and key findings. Follow the evidence IDs into a separate Markdown workpaper and structured ledgers to check a source location, reproduce a calculation or see which documents are still missing.

[Example](#en-example) · [When to use it](#en-capabilities) · [Get started](#en-use) · [Local commands](#en-tools) · [Evidence limits](#en-limits) · [Documentation](#en-docs)

<a id="en-example"></a>

### Read a worked example

At Branch Tea, one company owns the trademark and another runs the stores. To assess store profitability, start with the retailer that pays rent, collects payments and handles refunds. All entities, sources and figures in this example are fictional.

**How much did the retailer sell?** Stores plus online sales imply 2025 revenue of RMB 16.4–22.2 million. Headcount and revenue per employee imply RMB 18–22 million. The ranges overlap at **RMB 18–22 million**, with a midpoint of RMB 20 million and low confidence. Profit and cash-flow records are missing, so store profitability remains unknown and the report stays `limited`.

**Which records should you request first?** Change one assumption at a time in the [store and online sales model](./examples/branch-tea/reports/report-audit.md#估算与三角验证). Across 12 stores, moving annual sales per store from RMB 1.2 million to 1.6 million changes the estimate by **RMB 4.8 million**. Moving online revenue from RMB 2 million to 3 million changes it by **RMB 1 million**. If verification costs are similar, check store receipts and months of operation first.

Download or clone the repository and open the HTML in a browser to read it or print to PDF. GitHub displays the source. [HTML report](./examples/branch-tea/reports/report.html) · [Workpaper](./examples/branch-tea/reports/report-audit.md) · [Editable report content](./examples/branch-tea/report-content.json) · [Example guide and source materials](./examples/README.md)

<a id="en-capabilities"></a>

### When to use it

| Question | What the research can establish |
| --- | --- |
| How does an unfamiliar company make money? | Trace its history and team through its website, filings and operating records. Identify who buys, who pays, how the company delivers and earns a margin, how it attracts customers and what alternatives they have. |
| The brand is well known, but the operator publishes few financials. What is its revenue? | Separate the owner, operator and controlling entity. Look for filed revenue first, then attributable company statements. Estimates require at least two independent methods, with three or more preferred. The report gives a midpoint only when the methods agree. Insufficient evidence leaves an explicit gap. |
| Can the company fund its own expansion? | Separate price, volume and one-off effects. Reconcile earnings to operating cash and distinguish required investment, expansion, acquisitions and cash reserves. Adjust for channel, mix and cost-classification differences before comparing peers. |
| Should a buyer pay in advance or a lender extend credit? | Follow contract IDs and project aliases into counterparty records to distinguish signing, delivery, acceptance and payment. For investment, M&A, partnerships, supplier qualification, customer credit or competitive research, identify the action, the missing evidence and the threshold that would change the decision. |

Research centers on 3–5 key questions and selects from 18 modules. General company research does not produce a composite score. Purpose-specific scoring is opt-in. **Quick** establishes a profile and the main risks, **Standard** (default) cross-checks business, competitive and financial findings, and **Deep** can extend the history, examine customer or regional detail, and test scenarios. A request for a single year’s revenue can return the figure, its basis and any unresolved gap directly. [Purpose and depth guide](./references/purpose-playbooks.md)

<a id="en-use"></a>

### Get started

```bash
git clone https://github.com/ZeroxZhang/zerox-skills.git
cd zerox-skills/zerox-due-diligence
```

An agent with local file access can load [SKILL.md](./SKILL.md) directly. For Codex, run the installer below from the skill directory to copy the package to `~/.codex/skills/`. It stops if the destination already exists. Core scripts use Python 3.10+ and the standard library.

<details>
<summary>Install the skill and complete example in Codex</summary>

```bash
python3 - <<'PY'
from pathlib import Path
import shutil

names = ("SKILL.md", "agents", "references", "schemas", "templates", "scripts", "assets", "examples")
missing = [name for name in names if not Path(name).exists()]
if missing:
    raise SystemExit(f"Incomplete skill package: {missing}")
destination = Path.home() / ".codex" / "skills" / "zerox-due-diligence"
destination.mkdir(parents=True, exist_ok=False)
try:
    for name in names:
        source = Path(name)
        if source.is_dir():
            shutil.copytree(source, destination / name,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            shutil.copy2(source, destination / name)
except Exception:
    shutil.rmtree(destination)
    raise
print(destination)
PY
```

</details>

These requests illustrate the scope.

> Use $zerox-due-diligence to research [company or website]. Who buys from this business, how does it earn money, and what alternatives do buyers have? Give me an offline report and the supporting workpaper.
>
> Use $zerox-due-diligence to estimate just the last full fiscal year’s revenue for the company operating [brand]. Identify the legal entity and accounting scope, and show the basis for the figure.
>
> Use $zerox-due-diligence to assess [company] as our primary supplier. Verify deliveries, acceptance and payments. Use the payoffs I provide for on-time and delayed delivery to compare the primary supplier, split orders and a backup. If the on-time rate is unknown, tell me when to switch options.

<a id="en-tools"></a>

### Rebuild the example or start a project

Run these macOS / Linux commands to rebuild the example in a temporary directory. The draft check should pass. A notice about missing company images and a request for manual review of definitions are expected. Start real projects outside the skill package using a new output directory. [Expected checks](./examples/README.md)

```bash
demo_dir="$(mktemp -d "${TMPDIR:-/tmp}/zerox-dd-demo.XXXXXX")"
cp -R examples/branch-tea "$demo_dir/project"
python3 scripts/build_report.py \
  --project "$demo_dir/project" \
  --content "$demo_dir/project/report-content.json" \
  --output "$demo_dir/project/reports/report.html" --overwrite
python3 scripts/check_report.py \
  --project "$demo_dir/project" \
  --report "$demo_dir/project/reports/report.html" --mode draft
printf '\nReport: %s\n' "$demo_dir/project/reports/report.html"
```

```bash
python3 scripts/init_project.py \
  --output /tmp/zerox-dd-company \
  --target "Legal company name to verify" \
  --purpose company_research --depth Standard

# Edit key_questions in project-config.json before generating the search plan.
python3 scripts/search_plan.py \
  --project /tmp/zerox-dd-company \
  --output /tmp/zerox-dd-company/search-plan.json
```

Add `--target-type brand` for a brand. The search plan lists work to do. Record evidence after reading the sources, then edit `report-content.json` and build the report and workpaper. [CLI guide](./scripts/README.md)

**Reviewing an older project**　Save any notes appended to the workpaper or choose a new report filename. The `--overwrite` flag rebuilds both files. For content versions 1.0–1.2, use the [1.3 template](./templates/report-content.json) to add annual revenue and other required fields. Rebuild older 1.3 reports that lack a workpaper or research input checksum before final review. Projects marked complete receive [completion checks](./references/quality-gates.md) even with `--mode draft`.

<a id="en-limits"></a>

### What the evidence can support

For each question, the workpaper lists claims, supporting and opposing evidence, unresolved conflicts and missing records. If two estimates rely on the same key sample or assumption, give both methods the same identifier in `dependency_groups` in the [estimate input](./templates/estimate-input.json). The tool then excludes that pair from independent corroboration. When independent methods disagree, report each range and explain the difference without giving a midpoint.

**What if the supplier’s on-time rate is unknown?** The [purchasing example](./references/decision-tests.md#概率未知时也能找到改判条件) provides payoffs for each option under two exhaustive outcomes, on-time and delayed delivery. Below an on-time probability of 3/7, the backup has the highest expected payoff. Between 3/7 and 2/3, split orders lead. Above 2/3, the primary supplier leads. Adjacent options tie at each threshold. Recalculate the thresholds when payoffs change.

The agent verifies ownership of the official website before reading the relevant pages. For listed targets, listed operators or businesses under listed-company control, it seeks the latest available official filings, company research and industry reports as of the cutoff. Discovery, full-text access and actual reading are recorded separately. Research uses public or authorized sources. Tools default to offline use. The SEC discovery command can explicitly fetch US filing indexes. Original filings and exhibits still need review. Subscription databases, interviews and data rooms require appropriate access.

Reports distinguish actuals, forecasts, estimates and unknowns. Estimated ranges reflect input assumptions. They are unsuitable as statistical confidence intervals or as the basis for margins or valuation. Automated checks cover references, structure and some numerical consistency. Researchers still assess comparability, causality and remaining gaps. Company images require source and usage records. HTML supports desktop and mobile reading and browser printing to PDF. Word output requires a separate conversion.

<a id="en-docs"></a>

### Documentation

- **Entities and sources** · [Brand tracing](./references/brand-to-company.md) · [Original filings](./references/original-source-discovery.md) · [Source strategy](./references/sources/source-strategy.md) · [Counterparty records](./references/sources/source-strategy.md#沿交易另一方查证) · [Source capability registry](./references/sources/source-capabilities.json) · [Social evidence](./references/sources/social-evidence.md)
- **Financial analysis and decisions** · [Annual revenue](./references/revenue-estimation.md) · [Range estimation](./references/estimation-triangulation.md) · [Operating drivers](./references/operating-drivers.md) · [Earnings and cash](./references/economic-reconstruction.md) · [Decision thresholds](./references/decision-tests.md)
- **Reporting and verification** · [Research workflow](./references/workflow.md) · [Report design](./references/report-design.md) · [Visual examples](./references/visual-examples.json) · [Ledger contract](./schemas/data-contract.json) · [Report content contract 1.3](./schemas/report-content.schema.json) · [Development and regression tests](../development/zerox-due-diligence/README.md)

The first independent release tag is `zerox-due-diligence-v1.0.0`. Run `git checkout --detach zerox-due-diligence-v1.0.0` in the repository to reproduce that version.
