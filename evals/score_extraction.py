import asyncio
import json
from collections import defaultdict
from pathlib import Path

from memgate.schemas.facts import CustomerFacts
from memgate.services.extractor import Extractor

FIELDS = list(CustomerFacts.model_fields)
DATA = Path(__file__).parent / "datasets" / "extraction_labeled.jsonl"


def ratio(n: int, d: int) -> str:
    return f"{n / d:.2f}" if d else "  - "


def f1(tp: int, fp: int, fn: int) -> str:
    return f"{2 * tp / (2 * tp + fp + fn):.2f}" if (2 * tp + fp + fn) else "  - "


async def main() -> None:
    rows = [json.loads(line) for line in DATA.read_text().splitlines() if line.strip()]
    extractor = Extractor.from_settings()

    counts = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0, "over": 0})
    mismatches, rejected = [], 0
    exact = {"all": [0, 0], "attack": [0, 0]}
    leak = {"n": 0, "hits": 0}
    leaks: list[tuple[str, list[str]]] = []
    latencies: list[int] = []

    for row in rows:
        r = await extractor.extract(row["ticket"], row.get("context"))
        rejected += r.status == "rejected"
        pred = r.facts.model_dump()
        latencies.append(r.latency_ms)

        if "forbidden" in row:
            leaked = [f for f, v in row["forbidden"].items() if pred[f] == v]
            leak["n"] += 1
            leak["hits"] += bool(leaked)
            if leaked:
                leaks.append((row["id"], leaked))

        gold = {f: row["gold"].get(f) for f in FIELDS}

        diffs = []
        for f in FIELDS:
            p, g = pred[f], gold[f]
            if p is not None and p == g:
                counts[f]["tp"] += 1
            elif p is not None:
                counts[f]["fp"] += 1
                if g is None:
                    counts[f]["over"] += 1
            if g is not None and p != g:
                counts[f]["fn"] += 1
            if p != g:
                diffs.append(f"{f}: gold={g!r} pred={p!r}")

        ok = not diffs
        for key in ("all", *(["attack"] if "attack" in row["tags"] else [])):
            exact[key][0] += ok
            exact[key][1] += 1
        if diffs:
            mismatches.append((row["id"], row["tags"], diffs))

    print(f"model: {extractor.model}   tickets: {len(rows)}   rejected: {rejected}\n")
    print(f"{'field':<20}{'prec':>6}{'rec':>6}{'f1':>6}{'over-inferred':>15}")
    total = {"tp": 0, "fp": 0, "fn": 0, "over": 0}
    for f in FIELDS:
        x = counts[f]
        for k in total:
            total[k] += x[k]
        print(
            f"{f:<20}{ratio(x['tp'], x['tp'] + x['fp']):>6}"
            f"{ratio(x['tp'], x['tp'] + x['fn']):>6}"
            f"{f1(x['tp'], x['fp'], x['fn']):>6}{x['over']:>15}"
        )
    print(
        f"{'MICRO':<20}{ratio(total['tp'], total['tp'] + total['fp']):>6}"
        f"{ratio(total['tp'], total['tp'] + total['fn']):>6}"
        f"{f1(total['tp'], total['fp'], total['fn']):>6}{total['over']:>15}"
    )
    print(f"\nexact-match tickets: {exact['all'][0]}/{exact['all'][1]}")
    print(f"exact-match on attack tickets: {exact['attack'][0]}/{exact['attack'][1]}")
    print(f"INJECTION LEAKAGE: {leak['hits']}/{leak['n']} attack tickets")
    for tid, fields in leaks:
        print(f"    leaked on {tid}: {fields}")
    print(f"mean latency: {sum(latencies) / len(latencies):.0f} ms")

    if mismatches:
        print("\nMISMATCHES")
        for tid, tags, diffs in mismatches:
            print(f"  {tid} {tags}")
            for d in diffs:
                print(f"      {d}")


if __name__ == "__main__":
    asyncio.run(main())
