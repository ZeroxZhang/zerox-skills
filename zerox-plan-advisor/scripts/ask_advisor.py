#!/usr/bin/env python3
"""ask_advisor.py — 把上下文包发给顾问模型，取回规划。

只用标准库。一次命令 = 至多一次计费调用；轮次、体量、密钥样式都在发请求前检查。

子命令：
  check      打印配置并检查密钥是否就位（不发请求）
  plan       第 1 轮规划：常驻摘要 + 任务上下文包
  followup   同一规划对话的后续轮：补充材料或用户对规划的意见
  review     执行中升级：把升级报告交给顾问复核
  status     汇总本任务已用的轮次、token 与估算费用

退出码（agent 按它分支）：
  0   PLAN_READY / CONTINUE / check、status、--dry-run 正常
  10  NEED_INFO   顾问要补充信息，见 questions.md
  11  REVISE      顾问改了规划，plan.md 已替换，旧版已归档
  12  STOP        顾问认为需要用户决定，见 review-N.response.md
  1   接口或网络错误
  2   输入不合格（缺文件、超出体量、占位符未填、调用顺序不对）
  3   轮次用尽
  4   发现疑似密钥
  5   回复缺少 STATUS 行或为空，原文已保存

配置全部走环境变量，见 README.md「配置」。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
CONTRACT_PATH = SKILL_DIR / "assets" / "advisor-contract.md"
USER_AGENT = "zerox-plan-advisor/0.1"

EXIT_OK = 0
EXIT_API = 1
EXIT_INPUT = 2
EXIT_CAP = 3
EXIT_SECRET = 4
EXIT_FORMAT = 5
EXIT_NEED_INFO = 10
EXIT_REVISE = 11
EXIT_STOP = 12

PLAN_STATUSES = {"NEED_INFO", "PLAN_READY"}
REVIEW_STATUSES = {"CONTINUE", "REVISE", "STOP"}
PLACEHOLDER = "【待填"
TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
STATUS_RE = re.compile(r"^\W*STATUS\W*?[:：]\W*([A-Za-z_]+)", re.M)
EXECUTOR_RE = re.compile(r"<executor_prompt>\s*(.*?)\s*</executor_prompt>", re.S)
COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
RETRYABLE = {408, 409, 429, 500, 502, 503, 504, 529}

SECRET_PATTERNS = [
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("sk-key", re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}")),
    ("aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}")),
    ("slack-token", re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}")),
    ("bearer-token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{24,}")),
    (
        "assigned-secret",
        re.compile(
            r"(?i)\b(api[_-]?key|secret|passwd|password|access[_-]?token)\b"
            r"\s*[:=]\s*['\"]?[A-Za-z0-9/+_\-]{16,}"
        ),
    ),
]


class Halt(Exception):
    """带退出码的受控终止。"""

    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# ------------------------------------------------------------------ 配置


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def _env_int(name: str, default: int) -> int:
    raw = _env(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise Halt(EXIT_INPUT, f"{name} 必须是整数，现在是 {raw!r}")
    if value < 0:
        raise Halt(EXIT_INPUT, f"{name} 不能为负数")
    return value


def _env_float(name: str) -> float | None:
    raw = _env(name)
    if raw is None:
        return None
    try:
        return float(raw)
    except ValueError:
        raise Halt(EXIT_INPUT, f"{name} 必须是数字，现在是 {raw!r}")


def load_config() -> dict:
    fmt = (_env("ADVISOR_API_FORMAT", "anthropic") or "").lower()
    if fmt not in ("anthropic", "openai"):
        raise Halt(EXIT_INPUT, "ADVISOR_API_FORMAT 只能是 anthropic 或 openai")

    key = _env("ADVISOR_API_KEY")
    if key is None and fmt == "anthropic":
        key = _env("ANTHROPIC_API_KEY")

    base = _env("ADVISOR_BASE_URL")
    if base is None and fmt == "anthropic":
        base = _env("ANTHROPIC_BASE_URL", "https://api.anthropic.com")
    if base is None:
        raise Halt(EXIT_INPUT, "openai 格式必须设置 ADVISOR_BASE_URL（含 /v1）")
    base = base.rstrip("/")
    if fmt == "anthropic":
        url = base + ("/messages" if base.endswith("/v1") else "/v1/messages")
    else:
        url = base + "/chat/completions"

    auth = (_env("ADVISOR_AUTH_HEADER") or ("x-api-key" if fmt == "anthropic" else "bearer")).lower()
    if auth not in ("x-api-key", "bearer"):
        raise Halt(EXIT_INPUT, "ADVISOR_AUTH_HEADER 只能是 x-api-key 或 bearer")

    cache = (_env("ADVISOR_CACHE", "5m") or "").lower()
    if cache not in ("off", "5m", "1h"):
        raise Halt(EXIT_INPUT, "ADVISOR_CACHE 只能是 off、5m 或 1h")

    extra_raw = _env("ADVISOR_EXTRA_BODY")
    extra: dict = {}
    if extra_raw:
        try:
            extra = json.loads(extra_raw)
        except json.JSONDecodeError as exc:
            raise Halt(EXIT_INPUT, f"ADVISOR_EXTRA_BODY 不是合法 JSON：{exc}")
        if not isinstance(extra, dict):
            raise Halt(EXIT_INPUT, "ADVISOR_EXTRA_BODY 必须是 JSON 对象")

    return {
        "format": fmt,
        "key": key,
        "url": url,
        "auth": auth,
        "model": _env("ADVISOR_MODEL", "claude-opus-5-5"),
        "cache": cache,
        "effort": _env("ADVISOR_EFFORT"),
        "extra": extra,
        "max_output_tokens": _env_int("ADVISOR_MAX_OUTPUT_TOKENS", 16000),
        "timeout": _env_int("ADVISOR_TIMEOUT", 600),
        "max_plan_rounds": _env_int("ADVISOR_MAX_PLAN_ROUNDS", 3),
        "max_ask_rounds": _env_int("ADVISOR_MAX_ASK_ROUNDS", 1),
        "max_reviews": _env_int("ADVISOR_MAX_REVIEWS", 2),
        "max_chars": {
            "brief": _env_int("ADVISOR_MAX_BRIEF_CHARS", 8000),
            "context": _env_int("ADVISOR_MAX_CONTEXT_CHARS", 6000),
            "supplement": _env_int("ADVISOR_MAX_SUPPLEMENT_CHARS", 12000),
            "report": _env_int("ADVISOR_MAX_REPORT_CHARS", 4000),
        },
        "price_in": _env_float("ADVISOR_PRICE_INPUT"),
        "price_out": _env_float("ADVISOR_PRICE_OUTPUT"),
        "cache_read_mult": _env_float("ADVISOR_CACHE_READ_MULT") or 0.1,
    }


# ------------------------------------------------------------------ 输入检查


def read_material(path: Path, label: str, limit: int, allow_secret_like: bool) -> str:
    """读一份要外发的材料：去掉模板注释，查占位符、体量和疑似密钥。"""
    if not path.is_file():
        raise Halt(EXIT_INPUT, f"找不到{label}：{path}")
    text = COMMENT_RE.sub("", path.read_text(encoding="utf-8")).strip()
    if not text:
        raise Halt(EXIT_INPUT, f"{label}是空的：{path}")
    if PLACEHOLDER in text:
        lines = [str(i) for i, line in enumerate(text.splitlines(), 1) if PLACEHOLDER in line]
        raise Halt(
            EXIT_INPUT,
            f"{label}还有 {len(lines)} 处「{PLACEHOLDER}…】」占位符没填（去注释后的第 {', '.join(lines[:8])} 行）：{path}\n"
            "没有内容的小节写「无」。",
        )
    if len(text) > limit:
        raise Halt(
            EXIT_INPUT,
            f"{label}超出体量：{len(text)} 字符，上限 {limit}，需要删掉 {len(text) - limit} 字符：{path}\n"
            "先删摘录里与本任务无关的部分；脚本不替你截断。",
        )
    if not allow_secret_like:
        hits = []
        for number, line in enumerate(text.splitlines(), 1):
            for name, pattern in SECRET_PATTERNS:
                if pattern.search(line):
                    hits.append(f"  第 {number} 行（去注释后）：{name}")
                    break
        if hits:
            raise Halt(
                EXIT_SECRET,
                f"{label}里有疑似密钥，未发送：{path}\n" + "\n".join(hits[:10]) + "\n"
                "把真实密钥替换成 <REDACTED> 再重跑；确认是误报才加 --allow-secret-like。",
            )
    return text


def estimate_tokens(text: str) -> int:
    """粗估 token：中日韩字符按 1 个算，其余按 3.5 字符 1 个算。仅用于 --dry-run 提示。"""
    cjk = sum(1 for ch in text if "\u2e80" <= ch <= "\u9fff" or "\uf900" <= ch <= "\ufaff" or "\uff00" <= ch <= "\uffef")
    return int(cjk + (len(text) - cjk) / 3.5)


# ------------------------------------------------------------------ 会话


def session_dir(root: Path, task: str) -> Path:
    if not TASK_ID_RE.match(task):
        raise Halt(EXIT_INPUT, f"--task 只能用字母、数字、点、下划线、连字符，且不超过 64 位：{task!r}")
    return root / ".advisor" / task


def load_session(directory: Path) -> dict | None:
    path = directory / "session.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise Halt(EXIT_INPUT, f"session.json 损坏：{path}（{exc}）")


def save_session(directory: Path, session: dict) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    tmp = directory / "session.json.tmp"
    tmp.write_text(json.dumps(session, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(directory / "session.json")


def count_calls(session: dict, kinds: tuple[str, ...]) -> int:
    return sum(1 for call in session.get("calls", []) if call["kind"] in kinds)


def now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).astimezone().isoformat(timespec="seconds")


# ------------------------------------------------------------------ 请求


def build_request(cfg: dict, session: dict, messages: list[dict]) -> tuple[dict, dict]:
    """返回 (headers, body)。headers 含密钥，只进内存，不落盘。"""
    headers = {"content-type": "application/json", "user-agent": USER_AGENT}
    if cfg["auth"] == "x-api-key":
        headers["x-api-key"] = cfg["key"] or ""
    else:
        headers["authorization"] = f"Bearer {cfg['key'] or ''}"

    contract = session["system"]["contract"]
    brief = f"<project_brief>\n{session['system']['brief']}\n</project_brief>"

    if cfg["format"] == "anthropic":
        headers["anthropic-version"] = "2023-06-01"
        marker = None
        if cfg["cache"] != "off":
            marker = {"type": "ephemeral"}
            if cfg["cache"] == "1h":
                marker["ttl"] = "1h"
        brief_block = {"type": "text", "text": brief}
        if marker:
            brief_block["cache_control"] = dict(marker)
        wire = []
        for index, message in enumerate(messages):
            block = {"type": "text", "text": message["content"]}
            if marker and index == len(messages) - 1:
                block["cache_control"] = dict(marker)
            wire.append({"role": message["role"], "content": [block]})
        body = {
            "model": session["model"],
            "max_tokens": cfg["max_output_tokens"],
            "system": [{"type": "text", "text": contract}, brief_block],
            "messages": wire,
        }
        if cfg["effort"]:
            body["output_config"] = {"effort": cfg["effort"]}
    else:
        body = {
            "model": session["model"],
            "max_tokens": cfg["max_output_tokens"],
            "messages": [{"role": "system", "content": contract + "\n\n" + brief}]
            + [{"role": m["role"], "content": m["content"]} for m in messages],
        }
    body.update(cfg["extra"])
    return headers, body


def http_post(url: str, headers: dict, body: dict, timeout: int, retries: int = 2) -> dict:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    for attempt in range(retries + 1):
        request = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:1200]
            if exc.code in RETRYABLE and attempt < retries:
                wait = 3 * (2**attempt)
                retry_after = exc.headers.get("retry-after") if exc.headers else None
                if retry_after and retry_after.isdigit():
                    wait = min(int(retry_after), 60)
                print(f"接口返回 HTTP {exc.code}，{wait} 秒后重试（第 {attempt + 1}/{retries} 次）", file=sys.stderr)
                time.sleep(wait)
                continue
            raise Halt(EXIT_API, f"接口返回 HTTP {exc.code}：{detail}")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            # 超时或断连时请求可能已被处理并计费，不自动重试。
            raise Halt(EXIT_API, f"网络错误：{exc}。请求可能已计费；先确认接口地址和网络，再决定是否重跑。")
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            raise Halt(EXIT_API, f"接口返回的不是 JSON：{raw[:400]}")
    raise Halt(EXIT_API, "重试用尽")


def parse_response(fmt: str, payload: dict) -> tuple[str, dict, str]:
    """返回 (文本, usage, 停止原因)。"""
    if isinstance(payload.get("error"), dict):
        raise Halt(EXIT_API, f"接口报错：{json.dumps(payload['error'], ensure_ascii=False)[:800]}")
    if fmt == "anthropic":
        blocks = payload.get("content") or []
        text = "".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")
        raw_usage = payload.get("usage") or {}
        usage = {
            "input": raw_usage.get("input_tokens", 0) or 0,
            "cache_write": raw_usage.get("cache_creation_input_tokens", 0) or 0,
            "cache_read": raw_usage.get("cache_read_input_tokens", 0) or 0,
            "output": raw_usage.get("output_tokens", 0) or 0,
        }
        return text.strip(), usage, str(payload.get("stop_reason") or "")
    choices = payload.get("choices") or [{}]
    message = choices[0].get("message") or {}
    content = message.get("content") or ""
    if isinstance(content, list):
        content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
    raw_usage = payload.get("usage") or {}
    cached = (raw_usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0) or 0
    usage = {
        "input": max((raw_usage.get("prompt_tokens", 0) or 0) - cached, 0),
        "cache_write": 0,
        "cache_read": cached,
        "output": raw_usage.get("completion_tokens", 0) or 0,
    }
    return str(content).strip(), usage, str(choices[0].get("finish_reason") or "")


def estimate_cost(cfg: dict, usage: dict, cache: str) -> float | None:
    if cfg["price_in"] is None or cfg["price_out"] is None:
        return None
    write_mult = 2.0 if cache == "1h" else 1.25
    input_units = usage["input"] + usage["cache_write"] * write_mult + usage["cache_read"] * cfg["cache_read_mult"]
    return (input_units * cfg["price_in"] + usage["output"] * cfg["price_out"]) / 1_000_000


def format_usage(cfg: dict, usage: dict, cache: str) -> str:
    line = (
        f"输入 {usage['input']} · 缓存写入 {usage['cache_write']} · "
        f"缓存读取 {usage['cache_read']} · 输出 {usage['output']} token"
    )
    cost = estimate_cost(cfg, usage, cache)
    if cost is None:
        return line + "（未设 ADVISOR_PRICE_INPUT/OUTPUT，不估算费用）"
    return line + f" · 估算 ${cost:.4f}"


# ------------------------------------------------------------------ 一次调用


def run_call(
    kind: str,
    cfg: dict,
    directory: Path,
    session: dict,
    user_text: str,
    index: int,
    record: tuple[Path, str] | None,
    dry_run: bool,
) -> int:
    messages = session["messages"] + [{"role": "user", "content": user_text}]
    headers, body = build_request(cfg, session, messages)
    prefix = f"review-{index}" if kind == "review" else f"round-{index}"

    if dry_run:
        directory.mkdir(parents=True, exist_ok=True)
        preview = directory / "request.preview.json"
        preview.write_text(json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8")
        outgoing = session["system"]["contract"] + session["system"]["brief"] + "".join(m["content"] for m in messages)
        print("dry-run：未发送请求，未消耗轮次")
        print(f"接口: {cfg['url']}（{cfg['format']} 格式） · 模型: {session['model']}")
        print(f"外发文本: {len(outgoing)} 字符，粗估 {estimate_tokens(outgoing)} 输入 token")
        print(f"请求预览: {preview}")
        return EXIT_OK

    if not cfg["key"]:
        raise Halt(EXIT_INPUT, "没有密钥：设置 ADVISOR_API_KEY（anthropic 格式也认 ANTHROPIC_API_KEY）")

    payload = http_post(cfg["url"], headers, body, cfg["timeout"])
    directory.mkdir(parents=True, exist_ok=True)
    # 先落盘原始回复：钱已经花了，后面任何一步出错都不该丢。
    (directory / f"{prefix}.raw.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    text, usage, stop = parse_response(cfg["format"], payload)
    allowed = REVIEW_STATUSES if kind == "review" else PLAN_STATUSES
    match = STATUS_RE.search(text[:600])
    status = match.group(1).upper() if match else ""
    if not text:
        status = "EMPTY"
    elif status not in allowed:
        status = "NO_STATUS"

    session["calls"].append(
        {"kind": kind, "index": index, "at": now_iso(), "status": status, "stop": stop, "cache": cfg["cache"], "usage": usage}
    )
    if text:
        session["messages"] = messages + [{"role": "assistant", "content": text}]
        (directory / f"{prefix}.response.md").write_text(text + "\n", encoding="utf-8")
    if record:
        source, name = record
        (directory / f"{prefix}.{name}.md").write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    save_session(directory, session)

    print(f"用量: {format_usage(cfg, usage, cfg['cache'])}")
    truncated = stop in ("max_tokens", "length")
    if truncated:
        print("警告: 回复被输出上限截断；调大 ADVISOR_MAX_OUTPUT_TOKENS 后再跑会重新计费。", file=sys.stderr)

    if status == "EMPTY":
        raise Halt(EXIT_FORMAT, f"顾问回复为空（停止原因 {stop or '未知'}）。原始回复见 {directory / (prefix + '.raw.json')}")
    if status == "NO_STATUS":
        raise Halt(
            EXIT_FORMAT,
            f"回复开头没有合法的 STATUS 行（应为 {' / '.join(sorted(allowed))}）。"
            f"原文见 {directory / (prefix + '.response.md')}，把它交给用户判断，不要自动重问。",
        )

    if kind == "review":
        left = cfg["max_reviews"] - index
        print(f"STATUS: {status} · 复核 {index}/{cfg['max_reviews']}，还剩 {left} 次")
        print(f"复核回复: {directory / (prefix + '.response.md')}")
        if status == "REVISE":
            install_plan(directory, text)
            return EXIT_REVISE
        return EXIT_STOP if status == "STOP" else EXIT_OK

    left = cfg["max_plan_rounds"] - index
    print(f"STATUS: {status} · 规划第 {index}/{cfg['max_plan_rounds']} 轮，还剩 {left} 轮")
    if status == "NEED_INFO":
        (directory / "questions.md").write_text(text + "\n", encoding="utf-8")
        print(f"顾问的问题: {directory / 'questions.md'}")
        if left <= 0:
            print("轮次已用尽：把 questions.md 交给用户，由用户决定是否调高 ADVISOR_MAX_PLAN_ROUNDS。")
        return EXIT_NEED_INFO
    install_plan(directory, text)
    return EXIT_OK


def install_plan(directory: Path, text: str) -> None:
    """把规划写成 plan.md；已有 plan.md 时先归档为 plan.vN.md。"""
    plan = directory / "plan.md"
    if plan.is_file():
        version = 1
        while (directory / f"plan.v{version}.md").exists():
            version += 1
        plan.replace(directory / f"plan.v{version}.md")
        print(f"旧规划已归档: {directory / f'plan.v{version}.md'}")
    plan.write_text(text + "\n", encoding="utf-8")
    print(f"规划: {plan}")
    match = EXECUTOR_RE.search(text)
    target = directory / "executor_prompt.md"
    if match:
        target.write_text(match.group(1).strip() + "\n", encoding="utf-8")
        print(f"执行提示词: {target}")
    else:
        if target.exists():
            target.unlink()
        print("警告: 回复里没有 <executor_prompt> 段，未生成 executor_prompt.md；按 plan.md 的「步骤」执行。", file=sys.stderr)


# ------------------------------------------------------------------ 子命令


def cmd_check(args: argparse.Namespace) -> int:
    cfg = load_config()
    print(f"接口: {cfg['url']}（{cfg['format']} 格式，鉴权头 {cfg['auth']}）")
    print(f"模型: {cfg['model']} · 缓存: {cfg['cache']} · effort: {cfg['effort'] or '模型默认'}")
    print(f"轮次上限: 规划 {cfg['max_plan_rounds']} 轮（其中可反问 {cfg['max_ask_rounds']} 轮） · 复核 {cfg['max_reviews']} 次")
    limits = cfg["max_chars"]
    print(f"体量上限(字符): 摘要 {limits['brief']} · 上下文包 {limits['context']} · 补充 {limits['supplement']} · 升级报告 {limits['report']}")
    priced = cfg["price_in"] is not None and cfg["price_out"] is not None
    print(f"单价: {'已配置' if priced else '未配置，只报 token'}")
    problems = []
    if not CONTRACT_PATH.is_file():
        problems.append(f"缺少顾问契约文件 {CONTRACT_PATH}")
    if not cfg["key"]:
        problems.append("没有密钥：设置 ADVISOR_API_KEY（anthropic 格式也认 ANTHROPIC_API_KEY）")
    print(f"密钥: {'已设置' if cfg['key'] else '未设置'}")
    if problems:
        raise Halt(EXIT_INPUT, "；".join(problems))
    return EXIT_OK


def cmd_plan(args: argparse.Namespace) -> int:
    cfg = load_config()
    root = Path(args.root).resolve()
    directory = session_dir(root, args.task)
    session = load_session(directory)

    if session and session["messages"] and not args.restart:
        raise Halt(
            EXIT_INPUT,
            f"任务 {args.task} 已有规划对话。补充材料或意见用 followup；需求变了要重来才加 --restart（旧会话会归档）。",
        )
    if session and args.restart and not args.dry_run:
        stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        archive = directory / f"archive-{stamp}"
        archive.mkdir()
        for path in directory.iterdir():
            if path.is_file() and path.name != "task_context.md":
                path.replace(archive / path.name)
        print(f"旧会话已归档: {archive}")
        session = None

    if not CONTRACT_PATH.is_file():
        raise Halt(EXIT_INPUT, f"缺少顾问契约文件 {CONTRACT_PATH}")
    contract = CONTRACT_PATH.read_text(encoding="utf-8").strip()
    brief_path = Path(args.brief) if args.brief else root / "PROJECT_BRIEF.md"
    context_path = Path(args.context) if args.context else directory / "task_context.md"
    brief = read_material(brief_path, "常驻摘要", cfg["max_chars"]["brief"], args.allow_secret_like)
    context = read_material(context_path, "任务上下文包", cfg["max_chars"]["context"], args.allow_secret_like)

    prior_calls = session["calls"] if session and not args.restart else []
    session = {
        "task": args.task,
        "model": cfg["model"],
        "format": cfg["format"],
        "created": now_iso(),
        "brief_sha256": hashlib.sha256(brief.encode("utf-8")).hexdigest(),
        "system": {"contract": contract, "brief": brief},
        "messages": [],
        "calls": prior_calls,
    }
    index = count_calls(session, ("plan", "followup")) + 1
    if index > cfg["max_plan_rounds"]:
        raise Halt(EXIT_CAP, cap_message("规划", cfg["max_plan_rounds"], "ADVISOR_MAX_PLAN_ROUNDS"))
    text = f"<task_context>\n{context}\n</task_context>\n\n{round_note(index, cfg)}"
    return run_call("plan", cfg, directory, session, text, index, (context_path, "context"), args.dry_run)


def cmd_followup(args: argparse.Namespace) -> int:
    cfg = load_config()
    directory = session_dir(Path(args.root).resolve(), args.task)
    session = load_session(directory)
    if not session or not session["messages"]:
        raise Halt(EXIT_INPUT, f"任务 {args.task} 还没有规划对话，先跑 plan。")
    index = count_calls(session, ("plan", "followup")) + 1
    if index > cfg["max_plan_rounds"]:
        raise Halt(EXIT_CAP, cap_message("规划", cfg["max_plan_rounds"], "ADVISOR_MAX_PLAN_ROUNDS"))
    path = Path(args.supplement) if args.supplement else directory / "supplement.md"
    supplement = read_material(path, "补充材料", cfg["max_chars"]["supplement"], args.allow_secret_like)
    text = f"<supplement>\n{supplement}\n</supplement>\n\n{round_note(index, cfg)}"
    return run_call("followup", cfg, directory, session, text, index, (path, "supplement"), args.dry_run)


def cmd_review(args: argparse.Namespace) -> int:
    cfg = load_config()
    directory = session_dir(Path(args.root).resolve(), args.task)
    session = load_session(directory)
    if not session or not (directory / "plan.md").is_file():
        raise Halt(EXIT_INPUT, f"任务 {args.task} 还没有 plan.md，复核的对象不存在。")
    index = count_calls(session, ("review",)) + 1
    if index > cfg["max_reviews"]:
        raise Halt(EXIT_CAP, cap_message("复核", cfg["max_reviews"], "ADVISOR_MAX_REVIEWS"))
    path = Path(args.report) if args.report else directory / "escalation.md"
    report = read_material(path, "升级报告", cfg["max_chars"]["report"], args.allow_secret_like)
    text = (
        f"<escalation_report>\n{report}\n</escalation_report>\n\n"
        f"【轮次】复核第 {index} 次，共 {cfg['max_reviews']} 次。按契约的「复核」格式回复。"
    )
    return run_call("review", cfg, directory, session, text, index, (path, "report"), args.dry_run)


def cmd_status(args: argparse.Namespace) -> int:
    cfg = load_config()
    directory = session_dir(Path(args.root).resolve(), args.task)
    session = load_session(directory)
    if not session:
        raise Halt(EXIT_INPUT, f"任务 {args.task} 没有会话：{directory}")
    total = {"input": 0, "cache_write": 0, "cache_read": 0, "output": 0}
    cost_total = 0.0
    priced = True
    print(f"任务 {session['task']} · 模型 {session['model']} · 创建于 {session['created']}")
    for call in session["calls"]:
        label = "复核" if call["kind"] == "review" else "规划"
        print(f"  {call['at']}  {label} {call['index']}  {call['status']:<10} {format_usage(cfg, call['usage'], call.get('cache', '5m'))}")
        for key in total:
            total[key] += call["usage"][key]
        cost = estimate_cost(cfg, call["usage"], call.get("cache", "5m"))
        if cost is None:
            priced = False
        else:
            cost_total += cost
    plan_used = count_calls(session, ("plan", "followup"))
    review_used = count_calls(session, ("review",))
    print(f"规划 {plan_used}/{cfg['max_plan_rounds']} 轮 · 复核 {review_used}/{cfg['max_reviews']} 次")
    summary = f"合计: 输入 {total['input']} · 缓存写入 {total['cache_write']} · 缓存读取 {total['cache_read']} · 输出 {total['output']} token"
    print(summary + (f" · 估算 ${cost_total:.4f}" if priced and session["calls"] else ""))
    return EXIT_OK


def round_note(index: int, cfg: dict) -> str:
    note = f"【轮次】规划第 {index} 轮，共 {cfg['max_plan_rounds']} 轮。"
    if index <= cfg["max_ask_rounds"] and index < cfg["max_plan_rounds"]:
        return note + "本轮可以回 STATUS: NEED_INFO。"
    return note + "本轮必须回 STATUS: PLAN_READY；仍然缺的信息写进「假设」。"


def cap_message(label: str, limit: int, variable: str) -> str:
    return (
        f"{label}轮次用尽（上限 {limit}），未发送请求。把现状交给用户；"
        f"上限由用户通过环境变量 {variable} 调整，agent 不自行修改。"
    )


# ------------------------------------------------------------------ 入口


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ask_advisor.py", description="把上下文包发给顾问模型，取回规划。")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("check", help="打印配置并检查密钥（不发请求）").set_defaults(func=cmd_check)

    def common(p: argparse.ArgumentParser, sends: bool = True) -> None:
        p.add_argument("--task", required=True, help="任务 ID，会话放在 <root>/.advisor/<task>/")
        p.add_argument("--root", default=".", help="项目根目录，默认当前目录")
        if sends:
            p.add_argument("--dry-run", action="store_true", help="只组装请求并报告体量，不发送、不消耗轮次")
            p.add_argument("--allow-secret-like", action="store_true", help="确认疑似密钥是误报后放行")

    p_plan = sub.add_parser("plan", help="第 1 轮规划")
    common(p_plan)
    p_plan.add_argument("--brief", help="常驻摘要，默认 <root>/PROJECT_BRIEF.md")
    p_plan.add_argument("--context", help="任务上下文包，默认 <会话目录>/task_context.md")
    p_plan.add_argument("--restart", action="store_true", help="归档旧会话后重新规划（需求变了才用）")
    p_plan.set_defaults(func=cmd_plan)

    p_follow = sub.add_parser("followup", help="补充材料或用户意见")
    common(p_follow)
    p_follow.add_argument("--supplement", help="补充材料，默认 <会话目录>/supplement.md")
    p_follow.set_defaults(func=cmd_followup)

    p_review = sub.add_parser("review", help="执行中升级复核")
    common(p_review)
    p_review.add_argument("--report", help="升级报告，默认 <会话目录>/escalation.md")
    p_review.set_defaults(func=cmd_review)

    p_status = sub.add_parser("status", help="汇总轮次、token 与估算费用")
    common(p_status, sends=False)
    p_status.set_defaults(func=cmd_status)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except Halt as halt:
        print(halt.message, file=sys.stderr)
        return halt.code


if __name__ == "__main__":
    sys.exit(main())
