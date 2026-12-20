from types import SimpleNamespace as NS

from business_agents.orchestrator import Orchestrator
from business_agents.review import AutoApprove



class FakeMessages:
    """Scripted Claude: first asks to run the blog agent, then replies with text."""

    def __init__(self):
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if len(self.calls) == 1:
            tool = NS(type="tool_use", id="tu_1", name="run_agent",
                      input={"agent": "blog-agent", "title": "Onboarding", "brief": "Explain onboarding."})
            return NS(stop_reason="tool_use", content=[tool])
        return NS(stop_reason="end_turn", content=[NS(type="text", text="Done — your post is ready.")])



class _Ctx:
    def __init__(self, message):
        self.message = message

    def __enter__(self):
        return NS(get_final_message=lambda: self.message)

    def __exit__(self, *a):
        return False


def test_orchestrator_delegates_to_specialist(settings):
    messages = FakeMessages()
    messages.stream = lambda **kw: _Ctx(NS(stop_reason="end_turn", content=[NS(type="text", text="stage output")]))
    client = NS(beta=NS(messages=messages))
    orch = Orchestrator(settings, reviewer=AutoApprove(), client=client)

    reply = orch.send("Write a blog post about onboarding")

    assert reply == "Done — your post is ready."
    # Conversation: user, assistant (tool_use), user (tool_result), assistant (final text)
    tool_result = orch.messages[2]["content"][0]
    assert tool_result["type"] == "tool_result" and not tool_result["is_error"]
    assert "blog-agent finished" in tool_result["content"]
    assert messages.calls[0]["fallbacks"] == "default"
    runs = settings.store().list_runs()
    assert len(runs) == 1 and runs[0].agent == "blog-agent" and runs[0].source == "chat"
