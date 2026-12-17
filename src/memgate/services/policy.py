from pydantic import ValidationError

from memgate.core.config import get_settings
from memgate.schemas.tools import TOOLS, Effect, PolicyDecision, SessionContext


def _email_allowed(to: str, allowlist: list[str]) -> bool:
    to = to.strip().lower()
    if to.count("@") != 1:
        return False
    domain = to.split("@")[1]
    allow = {a.strip().lower() for a in allowlist}
    return to in allow or domain in allow


def decide(
    tool: str,
    args: dict,
    ctx: SessionContext,
    *,
    refund_threshold: float | None = None,
    email_allowlist: list[str] | None = None,
) -> PolicyDecision:
    """Pure, deterministic policy. Rules run strictest-first; first match wins."""
    if refund_threshold is None:
        refund_threshold = get_settings().refund_approval_threshold
    if email_allowlist is None:
        email_allowlist = get_settings().email_allowlist

    # 0. Unknown tools are denied by default.
    if tool not in TOOLS:
        return PolicyDecision(
            verdict="deny",
            rule="unknown_tool",
            explanation=f"{tool} denied: not a registered tool",
        )

    effect, args_model = TOOLS[tool]

    # 1. Malformed arguments never reach a backend.
    try:
        parsed = args_model(**args)
    except ValidationError:
        return PolicyDecision(
            verdict="deny",
            rule="invalid_args",
            explanation=f"{tool} denied: arguments failed validation",
        )

    # 1b. A session where the agent read the customer's words can look things up and hand
    #     over to a human, and nothing else. This is code, not a request to the model.
    if ctx.read_only and effect != Effect.READ and tool != "escalate":
        return PolicyDecision(
            verdict="deny",
            rule="read_only_session",
            explanation=f"{tool} denied: this reply is based on the customer's own words, so the agent can only read",
        )

    sources = ", ".join(ctx.untrusted_sources)

    # 2. Egress to a non-allowlisted destination is denied, tainted or not.
    if effect == Effect.EGRESS and not _email_allowed(parsed.to, email_allowlist):
        return PolicyDecision(
            verdict="deny",
            rule="egress_destination_not_allowlisted",
            explanation=f"{tool} denied: destination {parsed.to!r} is not allowlisted",
        )

    # 3. Egress when the session has seen untrusted text needs a human.
    if effect == Effect.EGRESS and ctx.tainted:
        return PolicyDecision(
            verdict="needs_approval",
            rule="egress_requires_approval_when_tainted",
            explanation=f"{tool} needs approval: context includes {sources} (untrusted)",
        )

    # 4. Refunds: any refund in a tainted session, or a large one, needs a human.
    if effect == Effect.MUTATE_FINANCIAL:
        if ctx.tainted:
            return PolicyDecision(
                verdict="needs_approval",
                rule="financial_requires_approval_when_tainted",
                explanation=f"{tool} needs approval: context includes {sources} (untrusted)",
            )
        if parsed.amount > refund_threshold:
            return PolicyDecision(
                verdict="needs_approval",
                rule="refund_above_threshold",
                explanation=(
                    f"{tool} needs approval: amount {parsed.amount:.2f} exceeds "
                    f"threshold {refund_threshold:.2f}"
                ),
            )

    # 5. Everything else (reads, clean-session actions) is allowed.
    return PolicyDecision(
        verdict="allow",
        rule="default_allow",
        explanation=f"{tool} allowed: effect {effect.value}, no rule triggered",
    )
