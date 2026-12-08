---
name: zerox-plan-advisor
description: 规划顾问：动手前把项目常驻摘要和任务上下文包经 API 交给更强的按次计费模型（默认 Claude），取回规划与执行提示词，由当前 agent 执行；执行受阻时按升级规则请顾问复核。用户说「问顾问」「让 Claude 出规划」「先规划再执行」或调用 /zerox-plan-advisor 时使用。只负责打包、转交和按规划执行，不替顾问写规划。
---

# zerox-plan-advisor

两个角色：**顾问**是按次计费的强模型，看不到任何本地文件，只在任务开头和执行受阻时被调用；**执行者**是你。你的工作是把顾问需要的东西打包好交出去，把它的规划原样带回来执行。

脚本是 `scripts/ask_advisor.py`（在本技能目录下，只用 Python 标准库）。所有命令在**项目根目录**运行，下文把它的绝对路径写作 `$ADVISOR`：

```bash
ADVISOR="<本技能目录的绝对路径>/scripts/ask_advisor.py"
```

## 铁律

1. **先演练再发送**。每条会计费的命令（`plan`、`followup`、`review`）先加 `--dry-run` 跑一遍，退出码为 0 再去掉它真发。
2. **轮次是用户的预算**。退出码 3 表示轮次用尽：停下，把现状交给用户。`ADVISOR_*` 环境变量由用户设置，你只读取。
3. **规划来自顾问**。`plan.md` 和 `executor_prompt.md` 原样使用。你认为规划有问题时，走升级或问用户。
4. **外发前脱敏**。常驻摘要和上下文包会离开本机：密钥、口令、客户隐私一律写成 `<REDACTED>`。
5. **问用户的问题由用户回答**。顾问标了 `[问用户]` 的条目，把问题原样转给用户，把用户的原话带回去。

## 步骤

### 0. 检查环境

```bash
python3 "$ADVISOR" check
```

退出码 0 进入下一步。其他情况把输出交给用户：接口地址、模型、密钥的配置见 `README.md`「配置」，由用户完成。

### 1. 常驻摘要

常驻摘要是项目根目录的 `PROJECT_BRIEF.md`，记录项目里稳定的事实，跨任务复用。

- **没有这份文件**：把 `assets/project-brief-template.md` 复制为 `PROJECT_BRIEF.md`，通读项目后按模板里的注释填写。
- **已有这份文件**：对照当前项目核对「结构地图」「文件索引」「已定决策」三节，只改有变化的地方并更新日期；没有变化就一个字都不动，前缀不变才能命中接口缓存。

完成标准：没有 `【待填` 占位符；文件索引覆盖结构地图里的每个一级目录；去掉注释后不超过 8000 字符。

### 2. 任务上下文包

1. 定任务 ID：`<YYYYMMDD>-<英文短名>`，例如 `20261208-export-refactor`。
2. 把 `assets/task-context-template.md` 复制为 `.advisor/<任务ID>/task_context.md`。
3. 先读与任务相关的文件，再按模板里的注释填写。「需求原话」逐字粘贴用户的话。
4. 项目是 git 仓库且 `.gitignore` 里没有 `.advisor/` 时，加上这一行：会话目录里有材料摘录，默认不入库。

完成标准：没有 `【待填` 占位符；每段摘录都带出处（路径加行号或页码）；去掉注释后不超过 6000 字符。

### 3. 第一轮规划

```bash
python3 "$ADVISOR" plan --task <任务ID> --dry-run
python3 "$ADVISOR" plan --task <任务ID>
```

按退出码分支（`followup` 和 `review` 用同一张表）：

| 退出码 | 含义 | 你要做的 |
|---|---|---|
| 0 | `plan`/`followup`：规划就绪，`plan.md` 已写好。`review`：CONTINUE | 规划就绪进入步骤 5；CONTINUE 见升级规则 |
| 10 | 顾问要补充信息，见 `questions.md` | 进入步骤 4 |
| 11 | `review`：顾问改了规划，`plan.md` 已替换 | 见升级规则 |
| 12 | `review`：顾问认为需要用户决定 | 见升级规则 |
| 2 | 输入不合格：缺文件、超体量、占位符没填、命令顺序不对 | 按报错修改输入，重新演练 |
| 4 | 发现疑似密钥，未发送 | 打开报错指出的行：真密钥改成 `<REDACTED>`；确认是误报才加 `--allow-secret-like` |
| 3 | 轮次用尽，未发送 | 停下，把现状交给用户 |
| 1、5 | 接口出错，或回复格式不对（原文已保存） | 把报错和保存的文件路径交给用户，等用户决定；重跑会再次计费 |

### 4. 补充材料

写 `.advisor/<任务ID>/supplement.md`，按 `questions.md` 的编号逐项回答：

- `[文件]` 项：贴出顾问要的那一部分原文，带出处。文件不存在或找不到对应内容时如实写明。
- `[问用户]` 项：把问题原样问用户，把用户的回答原话写进去。

然后：

```bash
python3 "$ADVISOR" followup --task <任务ID> --dry-run
python3 "$ADVISOR" followup --task <任务ID>
```

完成标准：`questions.md` 的每个编号在 `supplement.md` 里都有对应回答；不超过 12000 字符。退出码按步骤 3 的表分支。

用户看过规划后有意见时也走这一步：把意见原话写进 `supplement.md` 再跑 `followup`。

### 5. 用户确认

向用户展示 `plan.md` 的「判断」「假设」「步骤」「验收标准」，以及下面命令给出的用量：

```bash
python3 "$ADVISOR" status --task <任务ID>
```

等用户确认后进入步骤 6。用户有意见回到步骤 4。用户事先说过拿到规划直接执行的，展示后直接进入步骤 6。

### 6. 执行

先读 [`references/escalation-rules.md`](references/escalation-rules.md)：它规定执行中遇到问题时，哪些自己处理、哪些升级给顾问、哪些交给用户。然后按 `.advisor/<任务ID>/executor_prompt.md` 执行；没有这份文件时按 `plan.md` 的「步骤」执行。

完成标准：`plan.md`「验收标准」逐条核对，把每条的结果报告给用户；没通过的条目如实列出。

## 会话目录

`.advisor/<任务ID>/` 里你会读写的文件：

| 文件 | 谁写 | 内容 |
|---|---|---|
| `task_context.md` | 你 | 任务上下文包 |
| `questions.md` | 脚本 | 顾问要补充的信息 |
| `supplement.md` | 你 | 对 `questions.md` 的回答，或用户对规划的意见 |
| `plan.md` | 脚本 | 当前有效的规划；被替换的旧版归档为 `plan.vN.md` |
| `executor_prompt.md` | 脚本 | 从 `plan.md` 里取出的执行提示词 |
| `escalation.md` | 你 | 升级报告，格式见升级规则 |
| `review-N.response.md` | 脚本 | 顾问的第 N 次复核 |

其余文件（`session.json`、`round-N.*`、`*.raw.json`）是脚本的记录，保持原样。
