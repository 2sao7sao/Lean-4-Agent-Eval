"""在线 DeepSeek FDE agent 测试（不访问网络）。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from lean_eval.fde.agent import (
    DeepSeekClient,
    DeepSeekFdeAgent,
    FdeProposal,
    FdeRequest,
    LLMError,
    load_api_key,
)
from lean_eval.fde.self_correction import EvalResponse
from lean_eval.fde_loop import run_dynamic_loop

GATES = {g: "pass" for g in ("G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8", "G9")}


def fake_transport(content: str, usage=None, request_id="req-test"):
    calls = []

    def transport(url, headers, payload, timeout):
        calls.append({"url": url, "payload": payload, "headers": headers})
        return ({
            "id": request_id,
            "model": payload.get("model"),
            "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
            "usage": usage or {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
        }, {"x-request-id": request_id})

    transport.calls = calls
    return transport


class LLMAgentTest(unittest.TestCase):
    def test_load_api_key_from_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "apikey.md"
            p.write_text("平台：deepseek\napi key：sk-test-123\n", encoding="utf-8")
            self.assertEqual(load_api_key(p), "sk-test-123")
            self.assertEqual(load_api_key(None) if __import__("os").environ.get("DEEPSEEK_API_KEY") else "sk-test-123",
                             "sk-test-123")

    def test_missing_api_key_raises_without_echo(self):
        with self.assertRaises(LLMError) as ctx:
            load_api_key(Path("/nonexistent/apikey.md"))
        self.assertIn("不存在", str(ctx.exception))

    def test_structured_proposal_and_call_record(self):
        content = json.dumps({
            "schema_patches": [{"id": "SP-1", "patch": "add_precondition:prev_nonzero"}],
            "propositions": ["∀ s, prev = 0 → growth = Undefined"],
            "assumptions": ["dimensions are complete"],
        }, ensure_ascii=False)
        transport = fake_transport(content)
        client = DeepSeekClient("sk-test-123", model="deepseek-v4-pro", transport=transport)
        agent = DeepSeekFdeAgent(client, max_tokens=123)
        proposal = agent.propose(FdeRequest("task", {"row_count": 5}, "zero base"))
        self.assertEqual(len(proposal.schema_patches), 1)
        self.assertIn("SP-1", proposal.schema_patches[0])
        self.assertEqual(proposal.propositions, ["∀ s, prev = 0 → growth = Undefined"])
        rec = proposal.call_record
        self.assertEqual(rec["provider"], "deepseek")
        self.assertEqual(rec["model"], "deepseek-v4-pro")
        self.assertEqual(rec["usage"]["total_tokens"], 30)
        self.assertNotIn("sk-test-123", json.dumps(rec))
        payload = transport.calls[0]["payload"]
        self.assertEqual(payload["response_format"], {"type": "json_object"})
        self.assertNotIn("Authorization", json.dumps(payload))

    def test_invalid_json_raises(self):
        client = DeepSeekClient("sk-test-123", transport=fake_transport("not json"))
        agent = DeepSeekFdeAgent(client)
        with self.assertRaises(json.JSONDecodeError):
            agent.propose(FdeRequest("task"))


class FakeFdeAgent:
    def __init__(self):
        self.calls = []

    def propose(self, request):
        self.calls.append(request)
        return FdeProposal(schema_patches=["llm_patch:prev_nonzero"],
                           propositions=["prev=0 -> growth none"],
                           assumptions=["llm candidate"],
                           call_record={"role": "fde_agent", "provider": "fake",
                                        "model": "deepseek-v4-pro", "latency_ms": 1})


class DynamicLoopWithAgentTest(unittest.TestCase):
    def test_agent_patches_dynamic_schema(self):
        bad = EvalResponse(
            task_id="task", gate_verdicts={**GATES, "G4": "fail"},
            counterexamples=[{"gate": "G4", "sample": {"key": "north"}}],
            proof_status="proved", proof_tier="T3", proof_theorems=["conservation"],
        )
        good = EvalResponse(task_id="task", gate_verdicts=GATES,
                            proof_status="proved", proof_tier="T3",
                            proof_theorems=["conservation"])
        responses = [bad, good]
        agent = FakeFdeAgent()
        with tempfile.TemporaryDirectory() as tmp:
            report = run_dynamic_loop("task", tmp, lambda r, schema: responses[r - 1],
                                      max_rounds=3, max_schema_evolutions=2,
                                      fde_agent=agent,
                                      agent_context={"proposition": "zero base",
                                                     "data_profile": {"row_count": 5}})
            self.assertTrue(report["converged"])
            self.assertTrue(report["llm_calls"])
            self.assertIn("llm_patch:prev_nonzero", report["state_machine"]["schema"]["constraints"])
            self.assertEqual(agent.calls[0].proposition, "zero base")
            self.assertEqual(len(agent.calls), 1)
