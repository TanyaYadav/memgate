"""A scripted stand-in for the chat model, so planner tests need no LLM."""

from itertools import count

from langchain_core.messages import AIMessage, AIMessageChunk

_ids = count(1)


def say(text: str) -> AIMessage:
    return AIMessage(content=text)


def call(name: str, **args) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": name,
                "args": args,
                "id": f"call-{next(_ids)}",
                "type": "tool_call",
            }
        ],
    )


class ScriptedModel:
    """Returns the scripted messages in order, and records what it was shown."""

    def __init__(self, *script: AIMessage):
        self.script = list(script)
        self.seen: list[list] = []

    def bind_tools(self, tools, **kwargs):
        return self

    async def astream(self, messages):
        self.seen.append(list(messages))
        message = self.script.pop(0) if self.script else say("done")
        yield AIMessageChunk(content=message.content, tool_calls=message.tool_calls)
