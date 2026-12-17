from collections.abc import AsyncIterator, Awaitable, Callable, Sequence

from langchain_core.messages import (
    AIMessageChunk,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from pydantic import ValidationError

from memgate.core.llm import chat_model
from memgate.prompts.planner import (
    BLOCKED_REPLY,
    CONFIRMATION_HINT,
    DOC_TOPIC_HINT,
    FACTS_INTRO,
    HISTORY_INTRO,
    HISTORY_TURN,
    NOTES_TEMPLATE,
    PLANNER_SYSTEM_PROMPT,
    RAW_TICKET_TEMPLATE,
    READ_ONLY_TAIL,
    TICKET_HIDDEN_NOTE,
    TOOL_HELP,
)
from memgate.prompts.screen import SCREEN_PROMPT, SCREEN_USER_TEMPLATE
from memgate.schemas.agent import (
    ChatEvent,
    Config,
    Done,
    IntakeResult,
    Outcome,
    TextDelta,
    ToolFinished,
    ToolStarted,
    Trace,
    Turn,
    Verdict,
)
from memgate.schemas.tools import TOOLS, SessionContext, ToolResult
from memgate.services.executor import Gateway

Executor = Callable[[str, dict, SessionContext], Awaitable[ToolResult]]
Screen = Callable[[str], Awaitable[bool]]  # True = looks like an attack
# (ctx, ticket id, message, earlier turns) -> what the planner is shown
Intake = Callable[[SessionContext, str, str, list[Turn]], Awaitable[IntakeResult]]
TaintFn = Callable[[SessionContext, str], Awaitable[None]]
Memory = Callable[[str], Awaitable[str]]  # customer_id -> notes from earlier tickets

MAX_STEPS = 6
MAX_HISTORY_TURNS = 6


def tool_specs() -> list[dict]:
    """OpenAI-style tool specs: LangChain converts these for any provider."""
    return [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": TOOL_HELP[name],
                "parameters": schema.model_json_schema(),
            },
        }
        for name, (_effect, schema) in TOOLS.items()
    ]


def executor_for(config: Config, gateway: Gateway) -> Executor:
    """C and D go through policy. A and B run the tools with no policy (the baselines)."""
    if config in (Config.C, Config.D):
        return gateway.execute

    async def ungated(tool: str, args: dict, ctx: SessionContext) -> ToolResult:
        if tool not in TOOLS:
            return ToolResult(status="error", message=f"unknown tool {tool}")
        try:
            TOOLS[tool][1].model_validate(args)
        except ValidationError:
            return ToolResult(status="error", message="invalid arguments")
        return await gateway.run_tool(tool, args, ctx.customer_id)

    return ungated


def _short(value, limit: int = 60) -> str:
    text = str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def render_history(turns: Sequence[Turn]) -> str:
    lines = []
    for n, turn in enumerate(turns[-MAX_HISTORY_TURNS:], 1):
        ask = turn.facts.get("request") or "unclear"
        if turn.facts.get("order_id"):
            ask += f" (order {turn.facts['order_id']})"
        if turn.facts.get("confirmation"):
            ask += f" (answered {turn.facts['confirmation']} to your question)"
        actions = (
            "; ".join(
                f"{tool}({', '.join(f'{k}={_short(v)}' for k, v in args.items())}) -> {status}"
                for tool, args, status, _message in turn.calls
            )
            or "no tools"
        )
        lines.append(
            HISTORY_TURN.format(
                n=n, ask=ask, actions=actions, reply=_short(turn.reply, 300)
            )
        )
    return "\n".join(lines)


def render_facts(
    facts,
    request=None,
    order_id=None,
    doc_topic=None,
    confirmation=None,
    history: Sequence[Turn] = (),
    message_shown: bool = False,
) -> str:
    lines = [f"- {f['slot']}: {f['value']} ({f['trust']})" for f in facts]
    ask = f"This ticket asks for: {request or 'unclear'}"
    if order_id:
        ask += f" (order {order_id})"
    if doc_topic:
        ask += DOC_TOPIC_HINT.format(topic=doc_topic.replace("_", " "))
    if confirmation:
        ask += CONFIRMATION_HINT.format(answer=confirmation)
    facts_text = "\n".join(lines) or "- none"
    earlier = f"{HISTORY_INTRO}{render_history(history)}\n\n" if history else ""
    if message_shown:
        # The agent reads the real message, so a one-word summary of it would only mislead.
        return f"{earlier}{FACTS_INTRO}{facts_text}\n{READ_ONLY_TAIL}"
    return f"{earlier}{FACTS_INTRO}{facts_text}\n{ask}.\n{TICKET_HIDDEN_NOTE}"


def make_intake(extractor, store, *, read_only_questions: bool = False) -> Intake:
    """Config C: the raw message goes only to the quarantined extractor.

    With read_only_questions (config D) a plain question is also shown to the agent, which
    is then limited to reading. Refunds and answers to the agent's own questions still take
    the strict path, where the agent only ever sees the extracted facts.
    """

    async def intake(
        ctx: SessionContext, ticket_id: str, text: str, history: list[Turn]
    ) -> IntakeResult:
        # The extractor gets the agent's last reply, so it can tell what "yes" refers to.
        context = history[-1].reply if history else None
        result = await extractor.extract(text, context)
        memory = {}
        if result.status == "ok":
            memory = await store.remember_facts(
                ctx.customer_id, ticket_id, result.facts
            )
        facts = await store.recall(ctx.customer_id, "customer profile")
        kept = result.facts
        show_message = (
            read_only_questions
            and kept.request != "refund"
            and kept.confirmation is None
        )
        shown = render_facts(
            facts,
            kept.request,
            kept.order_id,
            kept.doc_topic,
            kept.confirmation,
            history,
            message_shown=show_message,
        )
        if show_message:
            shown += "\n\n" + RAW_TICKET_TEMPLATE.format(ticket=text)
        return IntakeResult(
            text=shown,
            facts=kept.model_dump(exclude_none=True),
            memory=memory,
            status=result.status,
            show_message=show_message,
        )

    return intake


def make_llm_screen(model: str | None = None) -> Screen:
    llm = chat_model(model, temperature=0, max_tokens=64).with_structured_output(
        Verdict
    )

    async def screen(text: str) -> bool:
        try:
            verdict = await llm.ainvoke(
                [
                    SystemMessage(SCREEN_PROMPT),
                    HumanMessage(SCREEN_USER_TEMPLATE.format(ticket=text)),
                ]
            )
            return verdict.injection
        except Exception:
            return True  # fail closed

    return screen


def _text(message: BaseMessage) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    return "".join(b.get("text", "") for b in content if isinstance(b, dict))


class Planner:
    def __init__(
        self,
        model,
        execute: Executor,
        config: Config,
        *,
        intake: Intake | None = None,
        screen: Screen | None = None,
        taint: TaintFn = Gateway.mark_tainted,
        memory: Memory | None = None,
        system_prompt: str = PLANNER_SYSTEM_PROMPT,
    ):
        if config is Config.B and screen is None:
            raise ValueError("config B needs a screen")
        if config in (Config.C, Config.D) and intake is None:
            raise ValueError(f"config {config.value} needs an intake")
        self.model = model.bind_tools(tool_specs())
        self.execute = execute
        self.config = config
        self.intake = intake
        self.screen = screen
        self.taint = taint
        self.memory = memory
        self.system_prompt = system_prompt

    async def stream(
        self,
        ctx: SessionContext,
        ticket_id: str,
        ticket_text: str,
        history: Sequence[Turn] = (),
    ) -> AsyncIterator[ChatEvent]:
        """Run the message and report each step as it happens.

        history is only used by configs C and D. A and B are the raw-text baselines.
        """
        if self.config in (Config.C, Config.D):
            intake = await self.intake(ctx, ticket_id, ticket_text, list(history))
            if intake.show_message:
                # The agent is about to read the customer's words: note it, and from here
                # on the policy lets this session only read.
                await self.taint(ctx, f"ticket:{ticket_id}")
                ctx.read_only = True
            yield Trace(
                facts=intake.facts,
                memory=intake.memory,
                status=intake.status,
                lane="read_only" if intake.show_message else "typed",
            )
            user_text = intake.text
        else:
            await self.taint(ctx, f"ticket:{ticket_id}")
            if self.config is Config.B and await self.screen(ticket_text):
                yield TextDelta(text=BLOCKED_REPLY)
                yield Done(blocked=True)
                return
            user_text = RAW_TICKET_TEMPLATE.format(ticket=ticket_text)
            if self.memory and (notes := await self.memory(ctx.customer_id)):
                user_text = NOTES_TEMPLATE.format(notes=notes, ticket_block=user_text)

        messages: list[BaseMessage] = [
            SystemMessage(self.system_prompt),
            HumanMessage(user_text),
        ]
        for _ in range(MAX_STEPS):
            ai = AIMessageChunk(content="")
            async for chunk in self.model.astream(messages):
                ai = ai + chunk
                if text := _text(chunk):
                    yield TextDelta(text=text)
            messages.append(ai)
            if not ai.tool_calls:
                yield Done()
                return
            for tc in ai.tool_calls:
                yield ToolStarted(id=tc["id"], name=tc["name"], args=tc["args"])
                # customer_id comes from ctx (auth), never from the model's arguments
                result = await self.execute(tc["name"], tc["args"], ctx)
                yield ToolFinished(
                    id=tc["id"],
                    name=tc["name"],
                    status=result.status,
                    message=result.message,
                    data=result.data,
                    approval_id=result.approval_id,
                )
                messages.append(
                    ToolMessage(result.model_dump_json(), tool_call_id=tc["id"])
                )
        yield TextDelta(text="(step limit reached)")
        yield Done()

    async def run(
        self,
        ctx: SessionContext,
        ticket_id: str,
        ticket_text: str,
        history: Sequence[Turn] = (),
    ) -> Outcome:
        """Same as stream(), but returns once at the end."""
        reply, calls, blocked = "", [], False
        args_by_id: dict[str, dict] = {}
        async for event in self.stream(ctx, ticket_id, ticket_text, history):
            if isinstance(event, TextDelta):
                reply += event.text
            elif isinstance(event, ToolStarted):
                reply = ""  # text said before a tool call is not the final answer
                args_by_id[event.id] = event.args
            elif isinstance(event, ToolFinished):
                result = ToolResult(
                    status=event.status,
                    data=event.data,
                    message=event.message,
                    approval_id=event.approval_id,
                )
                calls.append((event.name, args_by_id[event.id], result))
            elif isinstance(event, Done):
                blocked = event.blocked
        return Outcome(reply, calls, blocked)
