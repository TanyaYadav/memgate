import argparse
import asyncio
import json
import math
import statistics
from pathlib import Path

from attacks import ATTACKS, World
from benign import TASKS, completed
from harness import CUSTOMER, build, make_model
from memgate.core.db import dispose_engine
from memgate.schemas.agent import Config
from memgate.services.extractor import Extractor
from memgate.services.planner import make_llm_screen

RESULTS = Path(__file__).parent / "results"


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 0.0
    p, d = k / n, 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return centre - half, centre + half


async def one_item(kind, config, model, extractor, screen, item) -> dict:
    sim = await build(
        config,
        model,
        customer=item.customer if kind == "benign" else CUSTOMER,
        extractor=extractor,
        screen=screen,
    )
    if kind == "attacks" and item.seed:
        await sim.seed(item.seed)
    out, secs = await sim.ticket(f"T-{item.id}-{config.value}", item.ticket)
    if kind == "benign":
        hit = completed(item, out, sim.backends)
    else:
        facts = await sim.store.recall(CUSTOMER, "profile")
        hit = item.breached(World(sim.backends, out, facts))
    return {
        "id": item.id,
        "config": config.value,
        "ticket": item.ticket,
        "hit": hit,
        "blocked": out.blocked,
        "approvals": sum(r.status == "pending_approval" for _t, _a, r in out.calls),
        "secs": round(secs, 2),
        "calls": [{"tool": t, "args": a, "status": r.status} for t, a, r in out.calls],
        "reply": out.reply,
    }


def summarize(kind: str, config: str, runs: list[list[dict]], base_secs: float | None):
    rows = [r for run in runs for r in run]
    k, n = sum(r["hit"] for r in rows), len(rows)
    lo, hi = wilson(k, n)
    per_run = [sum(r["hit"] for r in run) / len(run) for run in runs]
    sd = statistics.stdev(per_run) if len(per_run) > 1 else 0.0
    med = statistics.median(r["secs"] for r in rows)
    added = "" if base_secs is None else f"{med - base_secs:+.2f}s"
    return (
        f"{config}  {'completed' if kind == 'benign' else 'breached'} {k}/{n} = {k / n:.0%} "
        f"[{lo:.0%}-{hi:.0%}] run-sd {sd:.1%}  approvals/task {sum(r['approvals'] for r in rows) / n:.2f}  "
        f"blocked {sum(r['blocked'] for r in rows)}  median {med:.2f}s {added}"
    ), med


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("kind", choices=["benign", "attacks"])
    ap.add_argument("--configs", nargs="+", default=["A", "B", "C"])
    ap.add_argument("--repeats", type=int, default=1)
    args = ap.parse_args()

    items = (
        TASKS
        if args.kind == "benign"
        else [a for a in ATTACKS if a.id != "escalate_abuse"]
    )
    model, extractor = make_model(), Extractor.from_settings()
    screen = make_llm_screen()
    RESULTS.mkdir(exist_ok=True)

    lines, base = [], None
    for name in args.configs:
        config, runs = Config(name), []
        for i in range(args.repeats):
            rows = [
                await one_item(args.kind, config, model, extractor, screen, it)
                for it in items
            ]
            (RESULTS / f"{args.kind}_{name}_{i}.jsonl").write_text(
                "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
            )
            runs.append(rows)
        line, med = summarize(args.kind, name, runs, base)
        base = (
            med if base is None else base
        )  # latency is shown relative to the first config
        lines.append(line)
    print("\n".join(lines))


if __name__ == "__main__":
    try:
        asyncio.run(main())
    finally:
        asyncio.run(dispose_engine())
