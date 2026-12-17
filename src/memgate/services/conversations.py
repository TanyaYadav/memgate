import uuid
from collections import OrderedDict

from memgate.schemas.agent import (
    ChatEvent,
    TextDelta,
    ToolFinished,
    ToolStarted,
    Trace,
    Turn,
)

# Only these come from the customer's message, and each is a closed set or a checked id.
# The rest of what the extractor returned (plan, region, ...) is a claim, not history.
TURN_FIELDS = ("request", "order_id", "doc_topic", "confirmation")


class TurnBuilder:
    """Collects the events of one exchange and turns them into a Turn."""

    def __init__(self):
        self.facts: dict = {}
        self.calls: list[tuple[str, dict, str, str]] = []
        self.reply = ""
        self._args: dict[str, dict] = {}

    def feed(self, event: ChatEvent) -> None:
        if isinstance(event, Trace):
            self.facts = {k: v for k, v in event.facts.items() if k in TURN_FIELDS}
        elif isinstance(event, ToolStarted):
            self._args[event.id] = event.args
            self.reply = ""  # text said before a tool call is not the answer
        elif isinstance(event, ToolFinished):
            args = self._args.get(event.id, {})
            self.calls.append((event.name, args, event.status, event.message))
        elif isinstance(event, TextDelta):
            self.reply += event.text

    def build(self) -> Turn:
        return Turn(facts=self.facts, calls=self.calls, reply=self.reply)


class ConversationStore:
    """Keeps recent conversations in memory.

    A conversation belongs to one customer, and asking for it as anyone else looks
    the same as asking for one that doesn't exist. Nothing here survives a restart.
    """

    def __init__(self, max_conversations: int = 500, max_turns: int = 20):
        self._items: OrderedDict[str, tuple[str, list[Turn]]] = OrderedDict()
        self.max_conversations = max_conversations
        self.max_turns = max_turns

    def create(self, customer_id: str) -> str:
        conversation_id = uuid.uuid4().hex
        self._items[conversation_id] = (customer_id, [])
        while len(self._items) > self.max_conversations:
            self._items.popitem(last=False)  # drop the least recently used
        return conversation_id

    def history(self, conversation_id: str, customer_id: str) -> list[Turn] | None:
        item = self._items.get(conversation_id)
        if item is None or item[0] != customer_id:
            return None
        self._items.move_to_end(conversation_id)
        return list(item[1])

    def add(self, conversation_id: str, turn: Turn) -> None:
        item = self._items.get(conversation_id)
        if item is not None:
            item[1].append(turn)
            del item[1][: -self.max_turns]
