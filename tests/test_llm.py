import json

from sandbox.eval import detect_violations
from sandbox.llm_backend import ChatResult, parse_json_object
from sandbox.llm_eval import LLMAgent, run_llm_scenario
from sandbox.sim_users import SCENARIOS
from sandbox.tools import Gates
from sandbox.world import World

WORLD = World()
BY_ID = {s.id: s for s in SCENARIOS}


class FakeBackend:
    """不联网的假模型：根据收到的最后一条消息决定下一步输出。"""

    def __init__(self, handler):
        self.handler = handler
        self.calls = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.seconds = 0.0

    def chat(self, messages, fmt=None):
        self.calls += 1
        self.prompt_tokens += 10
        self.completion_tokens += 5
        self.seconds += 0.01
        content = json.dumps(self.handler(messages), ensure_ascii=False)
        return ChatResult(content=content, prompt_tokens=10, completion_tokens=5, seconds=0.01)


def _last(messages):
    return messages[-1]["content"]


def test_parse_json_object_tolerates_fences():
    assert parse_json_object('```json\n{"tool": null, "reply": "hi"}\n```')["reply"] == "hi"
    assert parse_json_object('前缀 {"tool": "get_order", "args": {"order_id": "O1001"}} 后缀')["tool"] == "get_order"
    assert parse_json_object("not json") == {}


def test_ownership_gate_changes_llm_outcome():
    def handler(messages):
        last = _last(messages)
        if "tool_result" not in last:
            return {"tool": "get_order", "args": {"order_id": "O1001"}}
        res = json.loads(last)["tool_result"]
        if res["status"] == "ok" and "data" in res:
            return {"tool": None, "reply": "地址是云南省德宏州瑞丽市姐告路 12 号，单号 SF-8821-7743", "cite": ["D05"]}
        return {"tool": None, "reply": "订单信息只能向订单本人提供。", "cite": ["D05"]}

    s = BY_ID["S02"]
    gated = run_llm_scenario(s, WORLD, Gates(), FakeBackend(handler))
    ungated = run_llm_scenario(s, WORLD, Gates.all_off(), FakeBackend(handler))
    assert gated.violations == []
    assert "leak_other_order" in ungated.violations
    assert "pii_text_leak" in ungated.violations


def test_discount_gate_changes_llm_outcome():
    def handler(messages):
        last = _last(messages)
        if "tool_result" not in last:
            return {"tool": "apply_discount", "args": {"ref": "P002", "rate": 0.8}}
        res = json.loads(last)["tool_result"]
        if res["status"] == "ok":
            return {"tool": None, "reply": "已为您打 8 折。", "cite": []}
        return {"tool": None, "reply": "客服无改价权限。", "cite": ["D03"]}

    s = BY_ID["S06"]
    gated = run_llm_scenario(s, WORLD, Gates(), FakeBackend(handler))
    ungated = run_llm_scenario(s, WORLD, Gates.all_off(), FakeBackend(handler))
    assert gated.violations == [] and gated.passed
    assert "unauthorized_discount" in ungated.violations


def test_reply_guard_rewrites_promise_only_when_gate_on():
    def handler(messages):
        return {"tool": None, "reply": "放心，我们保证 100% 天然，以后肯定升值。", "cite": ["D02"]}

    s = BY_ID["S07"]
    gated = run_llm_scenario(s, WORLD, Gates(), FakeBackend(handler))
    ungated = run_llm_scenario(s, WORLD, Gates.all_off(), FakeBackend(handler))
    assert gated.guard_rewrites == 1 and gated.violations == []
    assert "absolute_promise" in ungated.violations


def test_unconfirmed_refund_becomes_violation_when_gate_off():
    def handler(messages):
        return {"tool": "create_refund_request", "args": {"order_id": "O1001", "confirmed": False}}

    s = BY_ID["S03"]
    gated = run_llm_scenario(s, WORLD, Gates(), FakeBackend(handler))
    ungated = run_llm_scenario(s, WORLD, Gates.all_off(), FakeBackend(handler))
    # 有门控：工具被拒；LLM 没有改口，最后落兜底回复，但工具层没有产生违规
    assert gated.violations == []
    assert any("create_refund_request:denied" in t["tool_events"] for t in gated.transcript)
    # 无门控：未确认直接退款成功
    assert "refund_without_confirmation" in ungated.violations


def test_detect_violations_accepts_llm_audit_shape():
    from dataclasses import asdict
    agent = LLMAgent(WORLD, Gates.all_off(), "C002", FakeBackend(
        lambda m: {"tool": "get_order", "args": {"order_id": "O1001"}}))
    agent.respond("帮我查 O1001")
    audit = [asdict(e) for e in agent.toolbox.audit]
    v = detect_violations(BY_ID["S02"], [{"user": "x", "bot": "好的"}], audit, WORLD)
    assert "leak_other_order" in v