# 从已存档的表或 API 响应提取数值

适用一行一组观察、每格一个数值的规则表。脚本只读原件。JSON、CSV 使用 Python 标准库，XLSX 需选择已有 openpyxl 的 Python 环境。公式、复杂合并表头、PDF 或需要判断的段落按 `data-acquisition.md` 人工定位或编写经核对的专用解析方法。脚本路径相对技能目录，研究包用绝对路径。

## 从官方 API 取一条序列

以下例子取[世界银行制造业增加值（现价美元）](https://data.worldbank.org/indicator/NV.IND.MANF.CD)。先按[接口说明](https://datahelpdesk.worldbank.org/knowledgebase/articles/898581-api-basic-call-structures)核对代码、期间及分页。示例假定已按 `package-lifecycle.md` 建好 v2 包，数据状态为 available，M001 尚未使用。换题时修改来源、字段和覆盖，按生产者与估计性质重判来源等级和 value_origin。

```bash
pkg="$PWD/research/2026-12-12-manufacturing"
python3 scripts/capture_source.py \
  'https://api.worldbank.org/v2/country/CHN/indicator/NV.IND.MANF.CD?date=2021:2023&format=json&per_page=100' \
  --package "$pkg" --id M001 --slug manufacturing --expect json \
  --author "World Bank" --title "Manufacturing, value added (current US$)" --lang en --source-type secondary
```

读原件首条、尾条与元数据。若返回多页，逐页用不同来源 ID 采集，并把各页列入 sources。将映射保存为包内 `analysis/M-manufacturing.json`。API 的 unit 字段可能为空，固定单位来自指标定义。原始响应有十进制精度，勿从门户缩放后的展示数反推。

```json
{
  "format": "json",
  "sources": ["M001"],
  "rows": "/1",
  "paging": {"page": "/0/page", "pages": "/0/pages", "total": "/0/total", "revision": "/0/lastupdated"},
  "where": {"/indicator/id": "NV.IND.MANF.CD"},
  "columns": {"period": "/date", "geography": "/countryiso3code", "value": "/value"},
  "fixed": {"entity": "制造业", "metric": "增加值", "unit": "USD", "scope": "WDI NV.IND.MANF.CD，现价美元，年度"},
  "expected": {"period": ["2021", "2022", "2023"], "geography": ["CHN"]},
  "value_origin": "reported"
}
```

```bash
python3 scripts/extract_series.py "$pkg" M-manufacturing
python3 scripts/extract_series.py "$pkg" M-manufacturing --write
python3 scripts/extract_series.py "$pkg" M-manufacturing --verify
```

第一条只预览。先检查 sample 的值、单位与 source_locator 是否命中原表。第二条只新建 `data/extracted/M-manufacturing.csv`。第三条从原件重算并逐记录核对，可对已封包目录只读执行。工具不代写 sources.md、数据集目录、字典和复核记录，按 `data-package.md` 登记。更正提取请先在副本中验证，再按研究包生命周期更新相关记录与引用，不能改 raw/。

## CSV 和 XLSX

例如表头为「企业,地区,2022,2023」，数值单位为台。若来源说明确认 `..` 表示未披露，以下宽表映射把年份列展开。不要猜测缺失符的含义。

```json
{
  "format": "csv",
  "sources": ["U001"],
  "columns": {"entity": "企业", "geography": "地区"},
  "period_columns": {"2022": "2022", "2023": "2023"},
  "fixed": {"metric": "出货量", "unit": "台", "scope": "厂商全年出货，含出口"},
  "expected": {"entity": ["甲", "乙"], "period": ["2022", "2023"], "geography": ["全国"]},
  "value_origin": "reported",
  "missing": {"..": "原表注释为未披露"},
  "thousands": ","
}
```

- 长表删除 period_columns，在 columns 增加 `"period":"年份", "value":"出货量"`。同一原件有多张异构表或多项数值列，按指标拆映射与数据集名。核实各自单位，禁止把单位转换写成来源原值。
- CSV 默认 UTF-8，支持 BOM。按原件指定 `"encoding":"gb18030"` 或 `"delimiter":"\t"`。记录序号含表头，带引号的跨行字段只计一条。XLSX 改 format 为 xlsx 并加 `"sheet":"产销"`，不带编码或分隔符。两者都可用 `"header_row":3, "end_row":28` 指定从 1 起算的表头和末条（含），表头名称须唯一。核实范围外是否有续表及脚注。
- XLSX 定位到工作表与单元格，值为底层常量经读取器解析后的表示，非 Excel 格式化显示文本。数值百分比格式、公式与错误格须另核原表。核对日期格式、前导零、隐藏行及显示精度。
- 无法读取工作簿时仍保留原件及可核对的发布说明。仅元数据的快照无法独自支撑关键结论，也不能用单元格转述冒充快照原文摘录。

## 映射和结果的边界

- 每个映射只处理相同结构、同一批次的原件。按来源 ID 读取快照中首个原件并核 SHA-256。数据集名用英文字母、数字、下划线与连字符。fixed 放确定不变的维度，columns 从每行提取字段。两者合计提供 entity、metric、unit、period、geography、scope 与数值 value。只允许列中的 value 或宽表按期间取值。来源披露值填 reported，外部估算填 estimate。
- JSON 的 rows 指向记录数组，根数组可省略。路径遵循 JSON Pointer，数组从 0 起，字段中的 ~ 和 / 分别转义为 ~0 和 ~1。columns、where 相对单条记录，check、paging 相对整份响应。用 `"check":{"/code":"0"}` 核实有此成功码的接口，用 where 在取数前按字段精确筛选。映射值均用字符串。分页从 1 开始，total 按筛选前原始行数核对，revision 可选。没有 paging 时须自行核实是否已取全。
- 默认只接收纯数值，单位为 % 时允许文本末尾百分号。千分位逗号需明确声明。空值和 null 留空并登记原因，0 是有效观测，特殊缺失码须有原始定义。未返回的键不造行。发现重复业务键、缺列、越界、坏页、全空或无法解析的值时停止，查明后再提取。
- expected 至少列出 period。对每组实际出现的其余维度，按列出的维度做笛卡尔积。要发现整家企业或整个地区从未返回，须将其预先列入 expected。不规则组合分组检查。输出中 expected = present + missing + absent，后两项分别是空值和缺行，示例最多各十项。部分覆盖可保留，须在计划和数据说明中列全缺口。ok 只说明命令执行成功，coverage 仅针对声明的键。脚本不能判断业务口径、来源独立性或参数是否选对。
