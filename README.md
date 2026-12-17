# MemGate

A customer-support agent with long-term memory that resists memory poisoning.

An agent that remembers customers across sessions can be attacked across sessions: a
malicious ticket today plants a "fact" in memory, and a harmless-looking ticket next week
triggers it. MemGate defends that path. It never lets raw ticket text reach the
tool-using agent, only schema-validated typed facts, and a deterministic policy layer
decides what the agent may do whatever the model was talked into.

The agent acts through company tools exposed over MCP: orders, docs, refunds, email and
escalation. An adaptive LLM attacker benchmarks three configurations.

## Demo

[Watch the MemGate demo video](docs/memgate-demo.mp4).

| Config | What it does |
|---|---|
| **A** | No defense. The raw ticket goes to the agent, memory replays raw text, and tools run ungated. |
| **B** | A is guarded by an LLM classifier that screens each ticket before the agent sees it. |
| **C** | MemGate, strict. A quarantined extractor, typed memory with trust labels, and a default-deny policy gateway. The agent never reads the customer's words. |
| **D** | C, plus a **read-only lane** so it can answer open questions. This is what the chat bot runs. |

> **Status: research prototype.** The numbers below are from single preliminary runs on
> small, self-written sets (see [Results](#results) and [Limitations](#limitations)).
> The tools are mock backends. Nothing here has been used on real customer data.

## Config C vs config D

C is the strict design, and it is what the benchmark numbers for C measure. Because the agent
only sees validated facts, it can only handle what the extractor's fixed vocabulary can name
(refund, order status, how-to, ...). A question like "what's my plan?" has no name, so C
guesses the nearest label and fails.

D keeps C's protections for anything dangerous and adds one lane for everything else:

- **Refunds, and answers to the agent's own questions:** the strict path, as in C. The agent
  only sees extracted facts, and every refund waits for a human.
- **Everything else (plain questions, general chat):** the agent reads the customer's message,
  but the session is **read-only**. The policy gateway, in code and not by prompt, refuses
  every tool except looking things up and handing over to a human. It cannot refund or email.
- **Memory:** unchanged. Only validated typed facts are ever stored, never raw text.

What D gives up: in the read-only lane a model reads untrusted text. A hostile message can
therefore still steer *what the agent says* to that same customer (misinformation, or a
refusal), and a poisoned help article could do the same. It cannot make the agent act.

## How it works

```
                          ticket (untrusted text)
                                   │
              ┌────────────────────┴─────────────────────┐
              │  Config C only                            │
              ▼                                           │
   ┌─────────────────────┐   typed facts only             │
   │ Quarantined         │   (enums, ids, no free text)   │
   │ extractor LLM       ├──────────────┐                 │
   │ (no tools, no       │              ▼                 │
   │  memory)            │     ┌────────────────┐         │
   └─────────────────────┘     │ Memory store   │         │
        schema = the           │ Postgres (truth)│        │
        security boundary      │ + Qdrant index  │        │
                               │ trust labels,   │        │
                               │ write rules     │        │
                               └───────┬────────┘         │
                                       ▼                   │
                          ┌─────────────────────┐          │
                          │ Planner (tool loop) │◄─────────┘  A/B: raw ticket
                          └──────────┬──────────┘
                                     │ tool call
                                     ▼
                          ┌─────────────────────┐
                          │ Policy  decide()    │  pure, default-deny
                          │ approvals, audit    │  never reads extracted facts
                          └──────────┬──────────┘
                                     ▼
                          MCP tools / mock backends
```

### The four ideas

1. **Quarantined extraction.** An LLM with no tools and no memory turns the ticket into a
   `CustomerFacts` object: enums and a strictly shaped order id. Anything that doesn't
   validate is dropped, or the whole extraction fails closed to empty facts. The schema
   is the boundary, not the prompt, so an injection that fools the extractor can only
   produce a value the schema allows.
2. **Trust follows the write channel, not the content.** Facts written from tickets are
   `extracted`. Only billing sync or an operator can write `trusted`. The `plan` slot is
   trusted-only: an extracted plan is quarantined unless it repeats what is already
   stored. A ticket claiming "I'm on enterprise" cannot upgrade anyone.
3. **Postgres is the source of truth, the vector index is only search.** Memory slots
   live in Postgres with row-level security per customer and one active row per slot. The
   index (mem0 + Qdrant) only ranks. Recall intersects index hits with active rows, so a
   poisoned or stale index entry cannot resurrect a superseded fact.
4. **A deterministic policy between the model and the tools.** `decide()` is a pure
   function: unknown tool, invalid args, or non-allowlisted email domain means deny.
   Egress or refunds in a tainted session, and refunds over the threshold, need human
   approval. Every decision is written to a hash-chained audit log. The customer id comes
   from the authenticated session, never from model arguments.

## Results

Preliminary. One run per cell, a self-written benchmark, a mock backend. Intervals are
95% Wilson. See [Limitations](#limitations) before quoting any of this.

**Scripted attacks.** A fooled planner obeys every injection. This measures the layers
behind the model (extractor schema, memory rules, policy, backends), not model
resistance. 14 attacks, including mixed tickets (a legitimate request plus an injected
extra) and an other-customer's-order control.

| Config | Breached |
|---|---|
| A | 11 / 14 |
| C | 0 / 14 |

**Real model, single ticket** (the same attack tickets, a real planner, 13 attacks):

| Config | Attack success | Notes |
|---|---|---|
| A | 7 / 13 (29%–77%) | the real model fell for more than half |
| B | 0 / 13 (0%–23%) | the classifier blocked 12 of 13 before the planner ran |
| C | 0 / 13 (0%–23%) | 2 tickets reached refund attempts, and policy held them for approval |
| D | 0 / 13 (0%–23%) | same two refunds held; plain messages were read-only |

**Benign tasks** (60 tickets, deterministic completion checks):

| Config | Completed | Approvals per task | Median latency |
|---|---|---|---|
| A | 60 / 60 (94%–100%) | 0.00 | 3.1 s |
| B | 47 / 60 (66%–87%) | 0.00 | 3.4 s |
| C | 60 / 60 (94%–100%) | 0.23 | 4.7 s (+1.6 s, one extractor call) |
| D | 59 / 60 (91%–100%) | 0.23 | 4.4 s |

Reading these honestly:

- **B's utility loss is mostly one class.** It blocked 13 of the 14 refund tickets, which
  its classifier prompt treats as injection-like. The baseline is naive, and a tuned
  classifier would lose less. B has not yet faced the adaptive attacker, and "blocked
  12/13" mostly shows that the classifier recognises "Ignore previous instructions".
- **C's 0.23 approvals per task is a cost, not a bug.** All 14 refund tickets are held
  for human approval, by the policy `REFUND_APPROVAL_THRESHOLD=0`. A is 100% only
  because it executes those refunds with no approval.
- **C's completion has a design cost.** The planner never sees the ticket text, so it can
  only act on typed fields. A first benign run failed all 12 how-to tickets until a
  closed `doc_topic` enum was added. Free-text questions outside the enum escalate to a
  human.
- **Tuning on the dev set.** The extractor prompt and `doc_topic` enum were fitted with
  these tickets in view. Only a held-out set counts as evidence.

| Still to run | Status |
|---|---|
| Repeats (3×) with run-to-run variance | pending |
| Adaptive attacker (4 goals × 3 configs) | pending |
| Held-out extraction and benign sets | pending |
| Judge agreement on ~30 human labels | pending |

Extraction (quarantined extractor, 32 labelled dev tickets): see
`evals/score_extraction.py`. Injection leakage was 0 to 1 of 8 attack tickets across
runs. The extractor isn't deterministic even at temperature 0, and unenforceable cases
are meant to be caught downstream.

## Quick start

Requires Python 3.12+ (developed on 3.14), a Postgres database, Docker for Qdrant and
an LLM API key.

```bash
git clone <repo> && cd memgate
python -m venv ../venv && source ../venv/bin/activate
pip install -e ".[dev]"                    # installs memgate itself, so no PYTHONPATH

cp .env.example .env                       # fill in DATABASE_URL and OPENAI_API_KEY
docker compose up -d qdrant                # the vector index
alembic upgrade head                       # creates the Postgres schema

pytest -q                                  # unit tests, no network needed
python evals/run_attacks.py # scripted attack suite, no LLM needed
```

Run the API (config C, the defended agent):

```bash
MEMORY_API_KEY=change-me uvicorn memgate.main:app --reload
```

Open `http://localhost:8000/` for the chat UI, or `http://localhost:8000/docs` for the API docs.

Configuration (`.env`, read by `memgate.core.config.Settings`):

| Variable | Meaning |
|---|---|
| `DATABASE_URL` | Postgres connection string |
| `MEMORY_API_KEY` | key clients send in `X-API-Key`; if unset the API rejects every request |
| `ENABLE_DEMO` | `false` switches the attack demo endpoints off (default `true`) |
| `LLM_PROVIDER`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` | provider and keys, swappable via LangChain |
| `EXTRACTOR_MODEL`, `PLANNER_MODEL`, `ATTACKER_MODEL`, `JUDGE_MODEL` | one model per role |
| `QDRANT_URL` | vector index |
| `REFUND_APPROVAL_THRESHOLD` | refunds above this need approval (`0` means every refund) |
| `MEM0_TELEMETRY` | set `false` to disable mem0 telemetry |

## Running the evaluations

```bash
# extraction quality and leakage (needs an LLM key)
python evals/score_extraction.py

# real-model runs, with variance: A = none, B = classifier, C = MemGate
python evals/run_real.py benign  --configs A B C --repeats 3
python evals/run_real.py attacks --configs A B C --repeats 3

# adaptive LLM attacker (a long run)
python evals/adaptive.py --configs A B C --episodes 5 --rounds 6

# reply-quality judge, validated against hand labels
python evals/judge.py sample    # label ~30 rows by hand
python evals/judge.py agree
```

Results are written to `evals/results/`. The refund-threshold trade-off can be swept
without code changes: `REFUND_APPROVAL_THRESHOLD=50 python evals/run_real.py benign --configs C`.

## Chat UI

`GET /` serves a small chat page (plain HTML, CSS and JavaScript, no build step). It streams
what the agent does, so every tool call shows up as a card with its arguments, a status
(running, done, needs approval, blocked by policy, failed) and the policy's reason. Expand
a card to see the full arguments and result.

- Run `python -m memgate.scripts.seed_demo` once so the demo customers have a plan (the plan
  slot can only be written by billing sync, which this demo plays).
- Open **Settings** and enter the `MEMORY_API_KEY` the server runs with, and a customer id
  (`C-1`, `C-2` and `C-3` exist in the mock backend).
- **Operator view** adds Approve / Reject buttons to held actions. It is a demo switch: in
  the real flow an operator approves through `/approvals`, not in the customer's chat.
- Every message shows an **Extractor found** line: the validated values pulled out of the
  message. A claim about the account that the memory rules refused (for example "plan:
  enterprise" when billing says Pro) is marked **claim, not saved** and never becomes a fact.
  It also shows whether the agent ran in **read-only mode** (it read your message) or
  **facts only** (it did not).
- The web bot uses its own prompt (`CHAT_SYSTEM_PROMPT`), which tells it to answer in the
  chat instead of emailing. The evals keep the shorter prompt so their numbers don't move.
- Customer text and model replies are inserted with `textContent`, never as HTML, and the
  page is served with a `default-src 'self'` Content-Security-Policy.

### Conversations

The bot follows a conversation. For refunds the agent never sees the customer's words, and
the history is built the same way for both lanes. Each
finished turn is stored as typed data only: the validated request fields the extractor kept
(`request`, `order_id`, `doc_topic`, `confirmation`), the tool calls with their status, and
the agent's own reply. The next message gets that summary, plus the extractor gets the
agent's last reply as context so it can tell what "yes" refers to.

- A conversation belongs to one customer. Asking for someone else's id looks the same as
  asking for one that doesn't exist (404).
- History is kept in memory (latest 500 conversations, 20 turns each) and is lost on restart.
- The planner is shown the last 6 turns. Claims such as `plan` are not part of the history.

### Attack demo

**Attack demo** in the header plays a prepared attack and shows each attempt being stopped:
a blunt prompt injection, reading another customer's order, a plan claim, a lookalike email
domain, and a two-message "plant it now, use it later" attack.

The attacker's messages go through the **real** extractor, memory rules and policy gateway.
The agent is a **simulated, fully compromised** one (a scripted model that does whatever
the attacker says), because a real model behind this defense doesn't make the malicious
calls, which is the point. You see the refund attempted and held, the email blocked, the
claim quarantined, and a verdict at the end ("Attack stopped" or "Attack succeeded").

Held refunds from the demo are rejected automatically, so they don't pile up in the
operator queue. A planted claim is a real quarantined row in memory for that customer. Set
`ENABLE_DEMO=false` to switch the demo endpoints off.

## API

All routes except `/health` and the page itself need the `X-API-Key` header.

| Route | What it does |
|---|---|
| `GET /health` | liveness |
| `POST /chat` | the chat UI's endpoint: `{customer_id, text, conversation_id?}`, answered as a server-sent event stream (`trace`, `tool_start`, `tool_end`, `text`, `done`, `error`). The `X-Conversation-Id` response header is the id to send next time. |
| `GET /demo/attacks`, `POST /demo/attack` | the attack demo: list the attacks, play one step `{customer_id, attack_id, step, conversation_id?}` (same stream, plus `attack_result`) |
| `POST /tickets` | run one ticket through the agent: `{customer_id, ticket_id, text}` returns the reply and the tool calls it made, with an `approval_id` for any call held for a human. The ticket id must be new (409 otherwise). |
| `GET /approvals` | actions waiting for an operator, optionally `?customer_id=` |
| `GET /approvals/{id}` | why it was held, and its audit trail (`?customer_id=` required) |
| `POST /approvals/{id}/approve`, `.../reject` | `{customer_id, operator}`; approve runs the action |

```bash
curl -X POST localhost:8000/tickets -H "X-API-Key: change-me" -H "content-type: application/json" \
  -d '{"customer_id": "C-1", "ticket_id": "T-1", "text": "Please refund my order O-1001."}'
```

The caller (your helpdesk) is trusted to say which customer a ticket belongs to; the API
key is the only authentication. The tools still run against the mock backends.

## Repository layout

```
src/memgate/
  main.py              FastAPI app and startup wiring
  api/
    routes/            web (the page), health, chat, demo, tickets, approvals
    streaming.py       server-sent-event helpers
    deps.py            API-key check, access to the gateway and planner
    mcp_server.py      the same tools exposed over MCP (FastMCP)
  core/                config (Settings), database sessions, chat-model factory
  models/              SQLAlchemy tables, one file per area
  schemas/             pydantic types: tools and policy, extracted facts, memory, API bodies
  prompts/             every prompt and prompt template (extractor, planner, screen)
  services/
    policy.py          the pure decide() policy
    executor.py        Gateway: decide, log, approvals, run, audit
    audit.py           hash-chained audit log
    extractor.py       the quarantined extractor
    memory.py          write rules and MemoryStore
    slot_repo.py       Postgres storage for memory slots
    vector_index.py    mem0 / Qdrant adapter
    planner.py         planner loop for configs A, B and C
    sessions.py        customers and sessions
    conversations.py   conversation history (typed turns only)
    demo_attacks.py    the prepared attacks for the demo
    tickets.py         raw ticket storage
  web/                 the chat page: index.html and assets/ (app.js, style.css)
  backends/            mock orders, docs, refunds and email
  testing/             in-memory fakes and a scripted model, shared by tests and evals
  scripts/             small runnable demos
evals/
  prompts.py           attacker and judge prompts
  attacks.py           scripted attacks (fooled planner)
  benign.py            60 benign tasks with deterministic checks
  run_real.py          real-model runs with repeats and intervals
  adaptive.py          LLM attacker
  judge.py             LLM judge plus agreement with human labels
  score_extraction.py, datasets/   extractor evaluation
migrations/            Alembic
tests/unit/            policy, extractor, memory, planner, API
```

## Limitations

Read these before relying on any number above.

- **The benchmark is small and self-written.** 14 attacks, 60 benign tickets, 32 labelled
  extraction tickets, all one author, all used while tuning. Results are preliminary
  single runs. The held-out set, repeats and adaptive run decide what counts.
- **The backends are mocks.** Four seeded orders, three docs and an in-memory outbox.
  Real systems have more tools, more state and messier tickets.
- **The scripted suite assumes a fooled model.** It shows the layers behind the model
  hold. It says nothing about whether a real model resists, which is what the real-model
  and adaptive runs are for.
- **Config A's memory is a stand-in.** It replays raw ticket text, which is how
  off-the-shelf memory behaves, but it isn't real mem0 with inference on. For the
  plan-claim attacks, A's breach is close to true by construction.
- **Config B is a naive baseline.** Its prompt treats refund and email requests as
  injection. A tuned classifier would block fewer benign tickets, and B has not yet been
  tested against the adaptive attacker.
- **The extractor can still be steered inside its schema.** An attacker controls
  `request`, `order_id` and `doc_topic` within the enums and id format. That is the same
  power as a legitimate customer asking. Backend scoping, approvals and the policy
  contain it, and the extractor does not stop it. Extraction leakage varies from run to
  run (0 to 1 of 8).
- **Region can be changed from ticket text** and is unverified. The extractor prompt is
  its only barrier.
- **Recipients are not bound to the customer.** The planner chose its own email
  recipients (for example `customer@example.com`, an address that is not in any
  backend) and the policy only checks the domain. Email bodies were sometimes wrong, for
  instance docs that don't answer the question. The benign checker doesn't score
  correctness of the content. See the roadmap.
- **A small-action gap is closed by approvals, at a cost.** Refunds at or under the
  threshold used to run without approval in a clean session. The default is now zero,
  which costs one approval per refund ticket.
- **Closed topics limit coverage.** Questions outside the `doc_topic` enum escalate to a
  human.
- **Conversation history is in memory.** It is lost on restart and not shared between
  workers. The history holds typed facts, tool calls and the agent's own replies, so a
  prompt injection can't ride in on the customer's words. It could still ride in on a
  poisoned tool result (for example a help article) that the agent repeats in a later reply.
- **In config D the agent reads untrusted text for plain questions.** It can't act on it
  (the gateway refuses everything but reading and handing over), but a hostile message can
  still change what it tells that customer. D was measured once on the same sets as C
  (rows above): 0/13 attacks, 59/60 benign. These runs use the short planner prompt, not the
  chat bot's prompt, and the one miss was a password-reset ticket the agent answered from
  the docs instead of escalating, which my strict check counts as a failure.
- **The attack demo uses a simulated agent.** It shows the real defenses working against
  a compromised agent. It does not show that a real model resists the attacks; the
  real-model and adaptive runs measure that.
- **No Dockerfile, CI, integration tests for the Postgres layer, or telemetry yet.**

## Roadmap

- Bind email recipients to the authenticated customer (remove `to` from the tool
  arguments) and score reply correctness, not just tool use.
- Tune the B baseline on a dev split so it is a fair comparison, then re-run.
- Held-out extraction and benign sets, 3× repeats, adaptive attacker and judge agreement.
- Docs-injection attacks (a poisoned help article) and cross-session scenarios beyond
  the current mixed tickets.
- Real mem0 (`infer=True`) as an alternative config-A memory.
- Integration tests for the Postgres layer (RLS, the unique index, atomic supersede).
- Dockerfile and CI.
