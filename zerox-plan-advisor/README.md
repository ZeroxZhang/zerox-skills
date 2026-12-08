# zerox-plan-advisor

维护地址 / Maintained at: [zerox-plan-advisor](https://github.com/ZeroxZhang/zerox-skills/tree/main/zerox-plan-advisor) · 调用 / Invoke: `/zerox-plan-advisor`

[中文](#中文) | [English](#english)

<a id="中文"></a>

## 中文

让按次计费的强模型只做规划，让便宜的 agent 负责执行。

适用的处境：你只能通过 API 使用 Claude 这类强模型，直接让它驱动 agent 太贵；而项目上下文都在本地文件里，API 那一侧看不到。这个技能让执行 agent 先把上下文压成两份有体量上限的摘要，用一次调用换回规划和执行提示词，执行受阻时再按规则回头复核。

### 流程

```text
PROJECT_BRIEF.md ──┐
（常驻摘要，跨任务复用）  ├─ plan ──▶ 顾问 ──┬─ PLAN_READY ─▶ plan.md + executor_prompt.md ─▶ 用户确认 ─▶ 执行
task_context.md ───┘               │
（任务上下文包，每个任务一份）          └─ NEED_INFO ──▶ questions.md ─▶ supplement.md ─▶ followup ─▶ 顾问

执行受阻 ─▶ escalation.md ─▶ review ─▶ 顾问 ─▶ CONTINUE（给指引） / REVISE（换规划） / STOP（交给用户）
```

- 顾问只能在第 1 轮反问一次，之后必须给规划，缺的信息写进「假设」。
- 每个任务默认最多 3 轮规划、2 次复核，用尽后脚本拒绝发送，由你决定是否放宽。
- 每条会计费的命令都支持 `--dry-run`：只组装请求、报告体量，不发送。

### 目录

```text
zerox-plan-advisor/
├── SKILL.md                         执行 agent 的操作步骤
├── assets/
│   ├── project-brief-template.md    模板一：项目常驻摘要
│   ├── task-context-template.md     模板二：任务上下文包
│   └── advisor-contract.md          顾问的系统提示词：输出格式与轮次规则
├── references/
│   └── escalation-rules.md          升级规则与升级报告格式
└── scripts/
    ├── ask_advisor.py               调用脚本（仅标准库，Python 3.9+）
    └── test_ask_advisor.py          回归测试（本地假接口，不产生费用）
```

### 安装

```bash
npx skills add ZeroxZhang/zerox-skills --skill zerox-plan-advisor
```

### 配置

配置全部走环境变量，由你设置；执行 agent 只读取。先跑一次检查：

```bash
python3 zerox-plan-advisor/scripts/ask_advisor.py check
```

| 变量 | 默认值 | 说明 |
|---|---|---|
| `ADVISOR_API_KEY` | 无 | 密钥。`anthropic` 格式下未设置时回退到 `ANTHROPIC_API_KEY` |
| `ADVISOR_API_FORMAT` | `anthropic` | `anthropic`（Messages API）或 `openai`（Chat Completions 兼容接口，多数中转服务用这种） |
| `ADVISOR_BASE_URL` | `https://api.anthropic.com` | 接口地址。`openai` 格式必须设置，并写到 `/v1` 为止 |
| `ADVISOR_MODEL` | `claude-opus-5-5` | 模型 ID。中转服务的写法以服务方为准 |
| `ADVISOR_AUTH_HEADER` | 随格式 | `x-api-key` 或 `bearer`。走 `anthropic` 格式但要求 Bearer 鉴权的中转服务设为 `bearer` |
| `ADVISOR_CACHE` | `5m` | 提示缓存：`off`、`5m`、`1h`。仅 `anthropic` 格式生效 |
| `ADVISOR_EFFORT` | 模型默认 | 写入 `output_config.effort`，如 `low`、`medium`、`high`。仅 `anthropic` 格式生效 |
| `ADVISOR_MAX_OUTPUT_TOKENS` | `16000` | 单次回复上限，含思考 |
| `ADVISOR_MAX_PLAN_ROUNDS` | `3` | 每个任务的规划轮数上限 |
| `ADVISOR_MAX_ASK_ROUNDS` | `1` | 其中允许顾问反问的轮数 |
| `ADVISOR_MAX_REVIEWS` | `2` | 每个任务的复核次数上限 |
| `ADVISOR_MAX_BRIEF_CHARS` | `8000` | 常驻摘要的字符上限（去掉 HTML 注释后） |
| `ADVISOR_MAX_CONTEXT_CHARS` | `6000` | 任务上下文包的字符上限 |
| `ADVISOR_MAX_SUPPLEMENT_CHARS` | `12000` | 单次补充材料的字符上限 |
| `ADVISOR_MAX_REPORT_CHARS` | `4000` | 升级报告的字符上限 |
| `ADVISOR_PRICE_INPUT` / `ADVISOR_PRICE_OUTPUT` | 无 | 每百万 token 的美元单价。两个都设置后，脚本按用量估算费用 |
| `ADVISOR_CACHE_READ_MULT` | `0.1` | 缓存读取相对输入单价的倍数，用于估算 |
| `ADVISOR_EXTRA_BODY` | 无 | 合并进请求体的 JSON 对象，用于中转服务的特殊参数 |
| `ADVISOR_TIMEOUT` | `600` | 单次请求超时，秒 |

### 使用

对执行 agent 说：

```text
用 zerox-plan-advisor：先问顾问拿规划，我确认后再执行。任务是……
```

也可以自己手动跑，命令和退出码见 `SKILL.md` 步骤 3 的表，或 `python3 scripts/ask_advisor.py --help`。每个任务的全部往来记录在项目的 `.advisor/<任务ID>/` 下，`status` 子命令汇总轮次、token 和估算费用。

### 钱花在哪

- **输出比输入贵得多**。以 2026-12-08 的官方价目为例，Claude Opus 5.5 输入每百万 token 4 美元、输出 20 美元（[模型一览](https://platform.claude.com/docs/en/about-claude/models/overview)），思考过程也按输出计费。假设一次调用输入约 8000 token、输出约 4000 token，费用约 0.11 美元，其中输出占七成以上。所以真正的省钱手段是限制调用次数和回复篇幅，这也是轮次上限和顾问契约里字数要求的用意。
- **缓存省的是重复发送的前缀**。常驻摘要和已有对话在同一任务的后续轮里会按缓存价读取；Opus 5.5 的读取价是输入价的 0.05 倍，5 分钟缓存的写入价是 1.25 倍、1 小时缓存是 2 倍（[提示缓存文档](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)）。同一任务几轮调用间隔常超过 5 分钟时用 `ADVISOR_CACHE=1h`；每个任务通常只调一次时用 `off` 更省。
- 价格会变，估算以你设置的 `ADVISOR_PRICE_*` 为准，最终以服务方账单为准。

### 隐私

常驻摘要、上下文包、补充材料和升级报告会发给你配置的接口。模板要求把密钥和隐私写成 `<REDACTED>`；脚本在发送前按常见密钥样式再扫一遍，命中就拒绝发送。这只是样式匹配，拦不住客户名称、经营数据这类内容，外发什么仍由你把关。密钥只从环境变量读取，不写入任何文件。

### 边界

- 顾问看不到文件，规划质量取决于两份摘要的质量，尤其是文件索引。
- 脚本不流式输出，单次回复上限默认 16000 token。
- `openai` 格式不发送缓存标记，是否缓存取决于中转服务。
- 接口超时或断连时请求可能已经计费，脚本不自动重试；HTTP 429 和 5xx 这类未处理的请求会重试两次。

### 验证状态

```bash
python3 zerox-plan-advisor/scripts/test_ask_advisor.py
```

18 项测试覆盖请求形状、退出码分支、轮次与体量闸门、密钥拦截、两种接口格式和费用估算，全部跑在本地假接口上。截至 0.1 版，尚未对真实的 Anthropic 接口或任何中转服务做过端到端调用；首次使用请先 `check`，再用一个小任务试跑。

---

<a id="english"></a>

## English

Use a pay-per-call frontier model only for planning, and a cheaper agent for execution.

The executing agent compresses local project context into two size-capped files: `PROJECT_BRIEF.md` (stable, reused across tasks) and a per-task context pack. `scripts/ask_advisor.py` sends them to the advisor model (Claude by default, Anthropic Messages or OpenAI-compatible endpoints) and writes back `plan.md` and `executor_prompt.md`. The advisor may ask for more information once; after that it must plan and list its assumptions. During execution, `references/escalation-rules.md` decides what the agent handles itself, what goes back to the advisor for review, and what goes to the user.

Every billable command supports `--dry-run`. Rounds, input sizes and secret-like strings are checked before any request is sent, and the per-task caps (3 planning rounds, 2 reviews by default) are set by the user through `ADVISOR_*` environment variables. See the configuration table above for all variables.

The skill's instructions, templates and advisor contract are written in Chinese; the advisor replies in the language of the user's original request.

Tests run against a local fake API (`python3 zerox-plan-advisor/scripts/test_ask_advisor.py`). As of version 0.1 the script has not been exercised end to end against the live Anthropic API or a relay service.
