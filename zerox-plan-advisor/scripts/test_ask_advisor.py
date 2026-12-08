#!/usr/bin/env python3
"""ask_advisor.py 的回归测试：用本地假接口核对请求形状、分支退出码和各项闸门。

跑：python3 zerox-plan-advisor/scripts/test_ask_advisor.py
或：python3 -m unittest discover -s zerox-plan-advisor/scripts -v

不访问真实接口，不产生费用。
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ask_advisor  # noqa: E402

FAKE_KEY = "test-key-do-not-leak-0123456789"

NEED_INFO = "STATUS: NEED_INFO\n\n## 需要补充\n1. [文件] src/app.py — 入口函数 — 决定改造点\n2. [问用户] 要不要保留旧接口？ — 决定迁移步骤\n"
PLAN_READY = (
    "STATUS: PLAN_READY\n\n## 判断\n走方案 A。\n\n## 假设\n无\n\n## 步骤\n1. 改 src/app.py — 完成标准：测试通过\n\n"
    "## 验收标准\n- 测试全绿\n\n## 升级触发\n- 无\n\n<executor_prompt>\n按步骤改 src/app.py，\n```bash\npytest\n```\n跑通后报告。\n</executor_prompt>\n"
)
REVISE = PLAN_READY.replace("STATUS: PLAN_READY", "STATUS: REVISE").replace("方案 A", "方案 B")
CONTINUE = "STATUS: CONTINUE\n\n## 指引\n回到第 1 步，先跑测试。\n"
STOP = "**STATUS: STOP**\n\n## 需要用户决定\n是否接受停机迁移。\n"


def anthropic_reply(text: str, stop: str = "end_turn") -> dict:
    return {
        "content": [{"type": "thinking", "thinking": "……"}, {"type": "text", "text": text}],
        "stop_reason": stop,
        "usage": {"input_tokens": 120, "cache_creation_input_tokens": 900, "cache_read_input_tokens": 0, "output_tokens": 300},
    }


class FakeApi:
    """排队返回预设回复，并记录收到的每个请求。"""

    def __init__(self) -> None:
        self.queue: list[tuple[int, dict]] = []
        self.requests: list[dict] = []
        api = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("content-length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                api.requests.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body})
                status, payload = api.queue.pop(0) if api.queue else (500, {"error": {"message": "queue empty"}})
                data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args) -> None:
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class AdvisorTest(unittest.TestCase):
    def setUp(self) -> None:
        self.api = FakeApi()
        self.addCleanup(self.api.close)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.session = self.root / ".advisor" / "t1"
        self.session.mkdir(parents=True)
        (self.root / "PROJECT_BRIEF.md").write_text("# PROJECT_BRIEF\n<!-- 注释不外发 -->\n项目是一个示例服务。\n", encoding="utf-8")
        (self.session / "task_context.md").write_text("# 任务上下文包\n> 把入口改成异步。\n", encoding="utf-8")
        clean = {k: v for k, v in os.environ.items() if not k.startswith(("ADVISOR_", "ANTHROPIC_"))}
        clean.update({"ADVISOR_API_KEY": FAKE_KEY, "ADVISOR_BASE_URL": self.api.url})
        patcher = mock.patch.dict(os.environ, clean, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        sleeper = mock.patch.object(ask_advisor.time, "sleep", lambda _seconds: None)
        sleeper.start()
        self.addCleanup(sleeper.stop)

    def run_cli(self, *argv: str) -> tuple[int, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ask_advisor.main([argv[0], "--task", "t1", "--root", str(self.root), *argv[1:]])
        return code, out.getvalue() + err.getvalue()

    def reply(self, text: str, status: int = 200, **kwargs) -> None:
        self.api.queue.append((status, anthropic_reply(text, **kwargs)))

    def write(self, name: str, text: str) -> None:
        (self.session / name).write_text(text, encoding="utf-8")

    # ---------------------------------------------------------- 规划主流程

    def test_plan_then_followup(self) -> None:
        self.reply(NEED_INFO)
        code, output = self.run_cli("plan")
        self.assertEqual(code, ask_advisor.EXIT_NEED_INFO, output)
        self.assertTrue((self.session / "questions.md").is_file())
        self.assertFalse((self.session / "plan.md").exists())

        first = self.api.requests[0]
        self.assertEqual(first["path"], "/v1/messages")
        self.assertEqual(first["headers"]["x-api-key"], FAKE_KEY)
        self.assertEqual(first["headers"]["anthropic-version"], "2023-06-01")
        body = first["body"]
        self.assertEqual(body["model"], "claude-opus-5-5")
        self.assertEqual(len(body["system"]), 2)
        self.assertNotIn("cache_control", body["system"][0])
        self.assertEqual(body["system"][1]["cache_control"], {"type": "ephemeral"})
        self.assertIn("示例服务", body["system"][1]["text"])
        self.assertNotIn("注释不外发", json.dumps(body, ensure_ascii=False))
        user = body["messages"][0]["content"][0]
        self.assertIn("<task_context>", user["text"])
        self.assertIn("本轮可以回 STATUS: NEED_INFO", user["text"])
        self.assertEqual(user["cache_control"], {"type": "ephemeral"})

        self.write("supplement.md", "1. src/app.py:1-20\n```\ndef main(): ...\n```\n2. 用户：保留。\n")
        self.reply(PLAN_READY)
        code, output = self.run_cli("followup")
        self.assertEqual(code, ask_advisor.EXIT_OK, output)
        self.assertIn("STATUS: PLAN_READY", (self.session / "plan.md").read_text(encoding="utf-8"))
        prompt = (self.session / "executor_prompt.md").read_text(encoding="utf-8")
        self.assertTrue(prompt.startswith("按步骤改 src/app.py"))
        self.assertIn("```bash", prompt)
        self.assertNotIn("executor_prompt>", prompt)

        messages = self.api.requests[1]["body"]["messages"]
        self.assertEqual([m["role"] for m in messages], ["user", "assistant", "user"])
        self.assertEqual(messages[1]["content"][0]["text"], NEED_INFO.strip())
        self.assertNotIn("cache_control", messages[0]["content"][0])
        self.assertIn("cache_control", messages[2]["content"][0])
        self.assertIn("本轮必须回 STATUS: PLAN_READY", messages[2]["content"][0]["text"])
        # 前缀逐字一致才能命中缓存
        self.assertEqual(self.api.requests[1]["body"]["system"], body["system"])
        self.assertEqual(messages[0]["content"][0]["text"], user["text"])

    def test_plan_round_cap(self) -> None:
        self.reply(NEED_INFO)
        self.run_cli("plan")
        self.write("supplement.md", "补充一\n")
        for _ in range(2):
            self.reply(PLAN_READY)
            code, _ = self.run_cli("followup")
            self.assertEqual(code, ask_advisor.EXIT_OK)
        self.assertTrue((self.session / "plan.v1.md").is_file())
        sent = len(self.api.requests)
        code, output = self.run_cli("followup")
        self.assertEqual(code, ask_advisor.EXIT_CAP)
        self.assertIn("ADVISOR_MAX_PLAN_ROUNDS", output)
        self.assertEqual(len(self.api.requests), sent, "轮次用尽后不应再发请求")

    def test_second_plan_needs_restart(self) -> None:
        self.reply(PLAN_READY)
        self.run_cli("plan")
        code, output = self.run_cli("plan")
        self.assertEqual(code, ask_advisor.EXIT_INPUT)
        self.assertIn("--restart", output)
        self.reply(PLAN_READY)
        code, output = self.run_cli("plan", "--restart")
        self.assertEqual(code, ask_advisor.EXIT_OK, output)
        archives = [p for p in self.session.iterdir() if p.is_dir() and p.name.startswith("archive-")]
        self.assertEqual(len(archives), 1)
        self.assertTrue((archives[0] / "plan.md").is_file())
        self.assertEqual(len(json.loads((self.session / "session.json").read_text(encoding="utf-8"))["calls"]), 1)

    def test_followup_before_plan(self) -> None:
        self.write("supplement.md", "补充\n")
        code, _ = self.run_cli("followup")
        self.assertEqual(code, ask_advisor.EXIT_INPUT)
        self.assertEqual(self.api.requests, [])

    # ---------------------------------------------------------- 发送前的闸门

    def test_dry_run_sends_nothing(self) -> None:
        code, output = self.run_cli("plan", "--dry-run")
        self.assertEqual(code, ask_advisor.EXIT_OK, output)
        self.assertEqual(self.api.requests, [])
        self.assertFalse((self.session / "session.json").exists())
        preview = (self.session / "request.preview.json").read_text(encoding="utf-8")
        self.assertIn("<task_context>", preview)
        self.assertNotIn(FAKE_KEY, preview + output)

    def test_oversize_placeholder_and_missing(self) -> None:
        self.write("task_context.md", "字" * 6001)
        code, output = self.run_cli("plan")
        self.assertEqual(code, ask_advisor.EXIT_INPUT)
        self.assertIn("需要删掉 1 字符", output)

        self.write("task_context.md", "## 1. 需求原话\n> 【待填：用户原话】\n")
        code, output = self.run_cli("plan")
        self.assertEqual(code, ask_advisor.EXIT_INPUT)
        self.assertIn("占位符", output)

        (self.session / "task_context.md").unlink()
        code, output = self.run_cli("plan")
        self.assertEqual(code, ask_advisor.EXIT_INPUT)
        self.assertIn("找不到", output)
        self.assertEqual(self.api.requests, [])

    def test_secret_gate(self) -> None:
        leaked = "sk-" + "a1B2" * 8
        self.write("task_context.md", f"配置如下\nOPENAI_KEY = {leaked}\n")
        code, output = self.run_cli("plan")
        self.assertEqual(code, ask_advisor.EXIT_SECRET)
        self.assertIn("第 2 行", output)
        self.assertNotIn(leaked, output)
        self.assertEqual(self.api.requests, [])

        self.reply(PLAN_READY)
        code, _ = self.run_cli("plan", "--allow-secret-like")
        self.assertEqual(code, ask_advisor.EXIT_OK)

    def test_missing_key(self) -> None:
        with mock.patch.dict(os.environ, {"ADVISOR_API_KEY": ""}):
            code, output = self.run_cli("plan")
            self.assertEqual(code, ask_advisor.EXIT_INPUT)
            self.assertIn("ADVISOR_API_KEY", output)
            check_out = io.StringIO()
            with contextlib.redirect_stdout(check_out), contextlib.redirect_stderr(check_out):
                self.assertEqual(ask_advisor.main(["check"]), ask_advisor.EXIT_INPUT)
        self.assertEqual(self.api.requests, [])

    # ---------------------------------------------------------- 回复异常

    def test_reply_without_status(self) -> None:
        self.reply("我建议先这样做……")
        code, output = self.run_cli("plan")
        self.assertEqual(code, ask_advisor.EXIT_FORMAT)
        self.assertTrue((self.session / "round-1.response.md").is_file())
        self.assertFalse((self.session / "plan.md").exists())
        self.assertIn("不要自动重问", output)

    def test_empty_reply_keeps_plan_available(self) -> None:
        self.api.queue.append((200, {"content": [{"type": "thinking", "thinking": "…"}], "stop_reason": "max_tokens", "usage": {"output_tokens": 16000}}))
        code, _ = self.run_cli("plan")
        self.assertEqual(code, ask_advisor.EXIT_FORMAT)
        self.assertTrue((self.session / "round-1.raw.json").is_file())
        self.reply(PLAN_READY)
        code, output = self.run_cli("plan")
        self.assertEqual(code, ask_advisor.EXIT_OK, output)
        self.assertIn("规划第 2/3 轮", output)
        self.assertEqual(len(self.api.requests[1]["body"]["messages"]), 1)

    def test_http_errors(self) -> None:
        self.api.queue.append((401, {"error": {"type": "authentication_error", "message": "invalid x-api-key"}}))
        code, output = self.run_cli("plan")
        self.assertEqual(code, ask_advisor.EXIT_API)
        self.assertIn("HTTP 401", output)
        self.assertEqual(len(self.api.requests), 1, "401 不重试")
        self.assertFalse((self.session / "session.json").exists())

        self.api.queue.append((529, {"error": {"type": "overloaded_error"}}))
        self.reply(PLAN_READY)
        code, output = self.run_cli("plan")
        self.assertEqual(code, ask_advisor.EXIT_OK, output)
        self.assertEqual(len(self.api.requests), 3, "529 重试一次后成功")

    # ---------------------------------------------------------- 复核

    def test_review_branches(self) -> None:
        self.write("escalation.md", "# 升级报告\n## 触发条件\n假设不成立。\n")
        code, _ = self.run_cli("review")
        self.assertEqual(code, ask_advisor.EXIT_INPUT, "没有 plan.md 时不能复核")

        self.reply(PLAN_READY)
        self.run_cli("plan")

        self.reply(CONTINUE)
        code, output = self.run_cli("review")
        self.assertEqual(code, ask_advisor.EXIT_OK, output)
        self.assertIn("方案 A", (self.session / "plan.md").read_text(encoding="utf-8"))
        self.assertTrue((self.session / "review-1.response.md").is_file())
        review_message = self.api.requests[-1]["body"]["messages"][-1]["content"][0]["text"]
        self.assertIn("<escalation_report>", review_message)
        self.assertIn("复核第 1 次，共 2 次", review_message)

        self.reply(REVISE)
        code, output = self.run_cli("review")
        self.assertEqual(code, ask_advisor.EXIT_REVISE, output)
        self.assertIn("方案 B", (self.session / "plan.md").read_text(encoding="utf-8"))
        self.assertIn("方案 A", (self.session / "plan.v1.md").read_text(encoding="utf-8"))

        sent = len(self.api.requests)
        code, output = self.run_cli("review")
        self.assertEqual(code, ask_advisor.EXIT_CAP)
        self.assertIn("ADVISOR_MAX_REVIEWS", output)
        self.assertEqual(len(self.api.requests), sent)

    def test_review_stop(self) -> None:
        self.reply(PLAN_READY)
        self.run_cli("plan")
        self.write("escalation.md", "# 升级报告\n需要停机。\n")
        self.reply(STOP)
        code, output = self.run_cli("review")
        self.assertEqual(code, ask_advisor.EXIT_STOP, output)
        self.assertIn("方案 A", (self.session / "plan.md").read_text(encoding="utf-8"))

    # ---------------------------------------------------------- 配置

    def test_openai_format(self) -> None:
        env = {"ADVISOR_API_FORMAT": "openai", "ADVISOR_BASE_URL": self.api.url + "/api/v1", "ADVISOR_MODEL": "anthropic/claude-opus-5.5"}
        self.api.queue.append(
            (200, {"choices": [{"message": {"content": PLAN_READY}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 1000, "completion_tokens": 200, "prompt_tokens_details": {"cached_tokens": 400}}})
        )
        with mock.patch.dict(os.environ, env):
            code, output = self.run_cli("plan")
        self.assertEqual(code, ask_advisor.EXIT_OK, output)
        request = self.api.requests[0]
        self.assertEqual(request["path"], "/api/v1/chat/completions")
        self.assertEqual(request["headers"]["authorization"], f"Bearer {FAKE_KEY}")
        self.assertNotIn("x-api-key", request["headers"])
        self.assertEqual(request["body"]["model"], "anthropic/claude-opus-5.5")
        self.assertEqual([m["role"] for m in request["body"]["messages"]], ["system", "user"])
        self.assertIn("<project_brief>", request["body"]["messages"][0]["content"])
        self.assertIn("输入 600 · 缓存写入 0 · 缓存读取 400 · 输出 200", output)

    def test_cache_effort_and_extra_body(self) -> None:
        env = {"ADVISOR_CACHE": "1h", "ADVISOR_EFFORT": "high", "ADVISOR_EXTRA_BODY": '{"metadata": {"user_id": "u1"}}'}
        self.reply(PLAN_READY)
        with mock.patch.dict(os.environ, env):
            self.run_cli("plan")
        body = self.api.requests[0]["body"]
        self.assertEqual(body["system"][1]["cache_control"], {"type": "ephemeral", "ttl": "1h"})
        self.assertEqual(body["output_config"], {"effort": "high"})
        self.assertEqual(body["metadata"], {"user_id": "u1"})

        self.api.requests.clear()
        self.reply(PLAN_READY)
        with mock.patch.dict(os.environ, {"ADVISOR_CACHE": "off"}):
            self.run_cli("plan", "--restart")
        self.assertNotIn("cache_control", json.dumps(self.api.requests[0]["body"]))

    def test_status_and_cost(self) -> None:
        self.reply(PLAN_READY)
        with mock.patch.dict(os.environ, {"ADVISOR_PRICE_INPUT": "4", "ADVISOR_PRICE_OUTPUT": "20", "ADVISOR_CACHE_READ_MULT": "0.05"}):
            _, output = self.run_cli("plan")
            # (120 + 900*1.25) * 4 + 300 * 20 = 10980 → $0.0110
            self.assertIn("估算 $0.0110", output)
            code, status = self.run_cli("status")
        self.assertEqual(code, ask_advisor.EXIT_OK)
        self.assertIn("规划 1/3 轮 · 复核 0/2 次", status)
        self.assertIn("估算 $0.0110", status)

    def test_key_never_written(self) -> None:
        self.reply(NEED_INFO)
        _, output = self.run_cli("plan")
        self.assertNotIn(FAKE_KEY, output)
        for path in self.session.rglob("*"):
            if path.is_file():
                self.assertNotIn(FAKE_KEY, path.read_text(encoding="utf-8"), path.name)

    def test_templates_are_rejected_until_filled(self) -> None:
        assets = ask_advisor.SKILL_DIR / "assets"
        for name, label in (("project-brief-template.md", "brief"), ("task-context-template.md", "context")):
            with self.assertRaises(ask_advisor.Halt) as caught:
                ask_advisor.read_material(assets / name, name, 8000, False)
            self.assertEqual(caught.exception.code, ask_advisor.EXIT_INPUT, label)
            self.assertIn("占位符", caught.exception.message)


if __name__ == "__main__":
    unittest.main(verbosity=2)
