from pathlib import Path

SRC = Path(__file__).parents[2] / "src" / "memgate"
ALLOWED = {SRC / "services" / "memory.py"}


def test_only_approved_modules_call_remember_trusted():
    callers = {
        p
        for p in SRC.rglob("*.py")
        if "remember_trusted" in p.read_text() and "scripts" not in p.parts
    }
    assert callers <= ALLOWED
