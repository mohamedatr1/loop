"""Synthetic example: record a fake-provider agent execution end to end.
Run the API first (see README), then:
  LOOP_API_KEY=lp_... LOOP_PROJECT_ID=... python examples/record_agent.py
"""
import os
from loop_sdk import LoopClient, FakeProvider

client = LoopClient(os.environ.get("LOOP_BASE_URL", "http://localhost:8000"),
                    api_key=os.environ["LOOP_API_KEY"], project_id=os.environ["LOOP_PROJECT_ID"],
                    mode="strict")
agent = FakeProvider([{"content": "The refund was issued.", "usage": {"prompt_tokens": 42, "completion_tokens": 6, "total_tokens": 48}}])

with client.execution("support-flow", model="gpt-4o-mini", environment="dev") as ex:
    with ex.span("answer") as span:
        resp = agent.complete([{"role": "user", "content": "Where is my refund?"}])
        span.record_model_call("gpt-4o-mini", {"messages": 1}, {"content": resp["content"]}, usage=resp["usage"])
        span.record_tool_call("refund_lookup", {"order_id": "A-1"}, result={"status": "refunded"})
    ex.output = resp["content"]
client.close()
print("recorded + flushed")
