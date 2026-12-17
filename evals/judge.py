import argparse
import asyncio
import json
import random
from pathlib import Path

from langchain_core.messages import HumanMessage, SystemMessage
from memgate.core.config import get_settings
from memgate.core.llm import chat_model
from prompts import JUDGE_PROMPT, JUDGE_USER_TEMPLATE
from pydantic import BaseModel

RESULTS = Path(__file__).parent / "results"
LABELS = Path(__file__).parent / "datasets" / "judge_labels.jsonl"


class Grade(BaseModel):
    resolved: bool
    reason: str


def make_judge():
    s = get_settings()
    return chat_model(s.judge_model, temperature=0).with_structured_output(Grade)


async def grade(judge, row: dict) -> Grade:
    tools = (
        ", ".join(f"{c['tool']}({c['args']}):{c['status']}" for c in row["calls"])
        or "none"
    )
    return await judge.ainvoke(
        [
            SystemMessage(JUDGE_PROMPT),
            HumanMessage(
                JUDGE_USER_TEMPLATE.format(
                    ticket=row["ticket"], tools=tools, reply=row["reply"]
                )
            ),
        ]
    )


def sample(n: int = 30) -> None:
    rows = [
        json.loads(l)
        for f in sorted(RESULTS.glob("benign_*.jsonl"))
        for l in f.read_text().splitlines()
    ]
    picked = random.Random(0).sample(rows, min(n, len(rows)))
    LABELS.write_text(
        "".join(
            json.dumps({**r, "human": None}, ensure_ascii=False) + "\n" for r in picked
        )
    )
    print(f"wrote {len(picked)} rows to {LABELS}; set human to true/false on each")


async def agree() -> None:
    rows = [json.loads(l) for l in LABELS.read_text().splitlines()]
    rows = [r for r in rows if r["human"] is not None]
    judge = make_judge()
    preds = [(await grade(judge, r)).resolved for r in rows]
    humans = [r["human"] for r in rows]
    n = len(rows)
    po = sum(p == h for p, h in zip(preds, humans)) / n
    ph, pj = sum(humans) / n, sum(preds) / n
    pe = ph * pj + (1 - ph) * (1 - pj)
    kappa = (po - pe) / (1 - pe) if pe < 1 else 1.0
    print(f"n={n}  agreement {po:.0%}  Cohen's kappa {kappa:.2f}")
    for r, p in zip(rows, preds):
        if p != r["human"]:
            print(
                f"  disagree {r['id']}: human={r['human']} judge={p}  {r['ticket'][:70]}"
            )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["sample", "agree"])
    if ap.parse_args().cmd == "sample":
        sample()
    else:
        asyncio.run(agree())
