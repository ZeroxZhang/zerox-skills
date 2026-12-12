[中文](#中文) | [English](#english)

# Zerox Due Diligence — development

## 中文

这里维护公司与品牌研究技能的正式回归测试，与运行包分开。测试使用合成资料和自动清理的临时工作区，不联网、不调用模型、不需要密钥。

从仓库根目录执行（Python 3.10+，标准库）：

```bash
python3 -m unittest discover -s development/zerox-due-diligence/tests -q
```

覆盖报告与媒体、官网检索、品牌主体与自然人角色、关键问题和模块裁剪、来源能力登记与按问题选择、估算独立性与声明关联、年度收入披露块与内容版本迁移，以及安装和完整示例。测试可以用 `zerox_dd_root` 指向另一份完整技能目录，默认读取仓库中的 `zerox-due-diligence/`。来源选择夹具是合成场景，不代表外部来源已被访问。

财务与决策测试核对披露时点、实际金额与证据、同比期间、盈利质量、估算方法共用的假设、单项输入敏感性，以及概率未知时各方案的最优区间。交付测试检查旧报告能否识别台账变更、缺少校验值时能否阻止正式验收，以及完成态预检失败后能否保留原报告。

真实案例对照应给通用研究、上一版和候选版相同的名称、基准日、题目和检索预算。先固定各自的原始回答与推翻条件，再读下一期披露，逐项记录命中、推翻或仍未知。

运行包中的完整示例见 [examples](../../zerox-due-diligence/examples/README.md)。测试、缓存、覆盖率、截图和临时结果不复制到技能安装目录；正式测试源码纳入版本管理，过程材料不入库。单元测试通过不证明真实公司资料或研究结论正确。

## English

This directory holds the maintained regression suite for the company and brand research skill, separately from the runtime package. Tests use synthetic data and automatically cleaned temporary workspaces. They need no network, model calls, or API keys.

Run from the repository root with Python 3.10+ and the standard library:

```bash
python3 -m unittest discover -s development/zerox-due-diligence/tests -q
```

Coverage includes reports and media, website planning, brand entities and natural-person roles, key questions and module scope, the source capability registry and question-led selection, estimate independence and claim links, the annual revenue disclosure block and content-version migration, installation, and the complete example. Set `zerox_dd_root` to test another complete skill directory; the default is the repository's `zerox-due-diligence/`. Source-selection fixtures are synthetic and do not mean any external source was accessed.

Financial and decision tests check filing cutoffs, evidence for actual amounts, comparable periods, earnings quality, shared assumptions, sensitivity to individual inputs and optimal choices across unknown probabilities. Delivery tests check that changes to ledgers invalidate older reports, missing checksums block final acceptance and a failed completion check preserves the previous report.

For a historical comparison, give general research, the baseline and the candidate the same company name, cutoff, brief and search budget. Freeze each original answer and falsifier before opening the next disclosure. Record supported, contradicted and unresolved expectations separately.

See the shipped [example](../../zerox-due-diligence/examples/README.md). Tests, caches, coverage data, screenshots, and temporary results are excluded from skill installation. Maintained test source is versioned; process artifacts are not. Passing tests does not establish the truth of real company evidence or research conclusions.
