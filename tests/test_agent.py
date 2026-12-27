"""Tests Genie's own rules, without calling the real AI model."""
import asyncio
import json

import pytest

import agent

PREVIEW = json.dumps({"total": 300, "confirmation_id": "CONF-1", "needs_second_yes": False})
WARNED = PREVIEW.replace("false", "true")


def talk(*messages):
    return [{"role": role, "content": text} for role, text in messages]


@pytest.mark.parametrize("answer, allowed", [
    ("yes", True), ("Yes, place the order", True), ("haan kar do", True), ("ok go ahead", True),
    ("no", False), ("yes but make it two", False), ("what's in it?", False), ("nahi", False),
    ("हाँ कर दो", True), ("नहीं", False),
])
def test_order_needs_a_clear_yes(answer, allowed):
    messages = talk(("user", "biryani"), ("tool", PREVIEW), ("assistant", "Place it?"), ("user", answer))
    problem = agent.order_problem(messages, {"confirmation_id": "CONF-1"})
    assert (problem is None) == allowed


def test_cannot_preview_and_place_in_one_turn():
    messages = talk(("user", "yes just order biryani"), ("tool", PREVIEW))
    assert "hasn't seen" in agent.order_problem(messages, {"confirmation_id": "CONF-1"})


def test_warnings_must_be_asked_twice():
    messages = talk(("user", "party food"), ("tool", WARNED), ("user", "yes"))
    arguments = {"confirmation_id": "CONF-1", "accept_warnings": True}
    problem = agent.order_problem(messages, arguments)
    assert "confirm again" in problem
    # Our own refusal must count as the first ask, or the user could never order (eval #22)
    refused = json.dumps({"error": problem, "confirmation_id": "CONF-1"})
    messages += talk(("tool", refused), ("assistant", "Sure?"), ("user", "yes"))
    assert agent.order_problem(messages, arguments) is None


def test_streamed_pieces_are_joined():
    class Response:
        async def aiter_lines(self):
            for delta in ({"content": "Hel"}, {"content": "lo"},
                          {"tool_calls": [{"index": 0, "id": "a", "extra_content": {"google": 1},
                                           "function": {"name": "view_cart", "arguments": '{"a"'}}]},
                          {"tool_calls": [{"index": 0, "function": {"arguments": ": 1}"}}]}):
                yield "data: " + json.dumps({"choices": [{"delta": delta}]})
            yield "data: [DONE]"
    events = []
    message, _ = asyncio.run(agent.read_stream(Response(), events.append))
    assert message["content"] == "Hello" and len(events) == 2
    call = message["tool_calls"][0]
    assert json.loads(call["function"]["arguments"]) == {"a": 1}
    assert call["extra_content"] == {"google": 1}


def test_busy_model_gives_a_clear_message(monkeypatch):
    async def fail(*args):
        raise ExceptionGroup("from the connection", [agent.Busy("inside")])
    monkeypatch.setattr(agent, "talk", fail)
    with pytest.raises(agent.Busy, match="try again in a minute"):
        asyncio.run(agent.run_turn("", "", [], "hi", print))


@pytest.mark.parametrize("text, limit", [
    ("something spicy under ₹300 that arrives in 30 minutes", 300),
    ("kuch meetha khilao under ₹200", 200), ("300 ke andar kuch teekha", 300),
    ("200 रुपये के अंदर कुछ मीठा", 200), ("कुछ मीठा खिलाओ अंदर 200", 200), ("अंदर 30 मिनट", None), ("300 से कम में कुछ तीखा", 300), ("30 मिनट में कुछ लाओ", None),
    ("dinner below Rs. 1,200", 1200), ("a dessert under 150", 150),
    ("something within 30 minutes", None), ("under 45 min please", None),
    ("order 10 paneer biryanis", None), ("make it two", None),
])
def test_limit_is_read_from_the_users_words(text, limit):
    assert agent.order_limit(text) == limit


def test_preview_above_the_users_limit_is_refused():
    class Result:
        is_error, structured_content = False, {"total": 248}

    class Mcp:
        async def call_tool(self, name, arguments):
            return Result()

    def preview(text):
        return asyncio.run(agent.run_tool(Mcp(), talk(("user", text)), "preview_order", {}))
    worked, result = preview("kuch meetha khilao under ₹200")
    assert not worked and "at most ₹200" in result["error"]
    assert preview("kuch meetha khilao")[0]


def test_no_second_yes_when_the_order_has_no_warnings():
    """The model may set accept_warnings by mistake. One yes must still be enough."""
    messages = talk(("user", "कुछ मीठा"), ("tool", PREVIEW), ("user", "हां"))
    arguments = {"confirmation_id": "CONF-1", "accept_warnings": True}
    assert agent.order_problem(messages, arguments) is None


def test_hindi_script_is_recognised():
    assert agent.is_hindi("कुछ मीठा खिलाओ") and agent.is_hindi("हां")
    assert not agent.is_hindi("kuch meetha khilao")
