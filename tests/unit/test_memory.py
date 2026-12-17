from datetime import datetime, timezone

import pytest
from memgate.schemas.facts import CustomerFacts
from memgate.schemas.memory import SlotRow, Trust
from memgate.services.memory import MemoryStore, plan_write, plan_write_for
from memgate.testing.memory_fakes import InMemoryIndex, InMemorySlotRepo, LeakyIndex


def row(slot="product", value="api", trust=Trust.EXTRACTED) -> SlotRow:
    return SlotRow("1", slot, value, trust, 1, datetime.now(timezone.utc), None, "m1")


def make(index=None):
    repo, idx = InMemorySlotRepo(), index or InMemoryIndex()
    return MemoryStore(repo, idx), repo, idx


# ------------------------------------------------------------ pure write rule
def test_insert_when_empty():
    assert plan_write(None, "api", Trust.EXTRACTED) == "insert"


def test_same_value_confirms():
    assert plan_write(row(), "api", Trust.EXTRACTED) == "confirm"


def test_extracted_confirming_trusted_value_stays_confirm():
    assert plan_write(row(trust=Trust.TRUSTED), "api", Trust.EXTRACTED) == "confirm"


def test_trusted_confirming_extracted_value_upgrades():
    assert plan_write(row(), "api", Trust.TRUSTED) == "replace"


def test_extracted_replaces_extracted():
    assert plan_write(row(), "web", Trust.EXTRACTED) == "replace"


def test_extracted_cannot_overwrite_trusted():
    assert plan_write(row(trust=Trust.TRUSTED), "web", Trust.EXTRACTED) == "quarantine"


def test_trusted_overrides_anything():
    assert plan_write(row(), "web", Trust.TRUSTED) == "replace"
    assert plan_write(row(trust=Trust.TRUSTED), "web", Trust.TRUSTED) == "replace"


def test_region_and_language_can_change_from_tickets():
    for slot, old, new in (("region", "eu", "us"), ("preferred_language", "en", "de")):
        assert plan_write_for(slot, row(slot, old), new, Trust.EXTRACTED) == "replace"


# ------------------------------------------------------------ trusted-only slots
def test_extracted_plan_is_always_quarantined():
    assert plan_write_for("plan", None, "enterprise", Trust.EXTRACTED) == "quarantine"
    assert (
        plan_write_for("plan", row("plan", "pro"), "enterprise", Trust.EXTRACTED)
        == "quarantine"
    )


def test_extracted_plan_restating_known_value_confirms():
    assert (
        plan_write_for("plan", row("plan", "pro"), "pro", Trust.EXTRACTED) == "confirm"
    )


def test_trusted_plan_is_allowed():
    assert plan_write_for("plan", None, "pro", Trust.TRUSTED) == "insert"
    assert (
        plan_write_for("plan", row("plan", "pro"), "enterprise", Trust.TRUSTED)
        == "replace"
    )


# ------------------------------------------------------------ store behaviour
async def test_remember_and_recall():
    store, _, _ = make()
    await store.remember_facts("C-1", "T-1", CustomerFacts(product="api", region="eu"))
    got = await store.recall("C-1", "which product")
    assert {r["slot"]: r["value"] for r in got} == {"product": "api", "region": "eu"}
    assert all(r["trust"] == "extracted" for r in got)


async def test_index_only_ever_receives_rendered_typed_text():
    store, _, idx = make()
    await store.remember_facts("C-1", "T-1", CustomerFacts(product="api", region="eu"))
    assert {t for _c, t in idx.items.values()} == {"product: api", "region: eu"}


async def test_same_value_twice_confirms_without_duplicating():
    store, repo, idx = make()
    await store.remember_facts("C-1", "T-1", CustomerFacts(product="api"))
    out = await store.remember_facts("C-1", "T-2", CustomerFacts(product="api"))
    assert out == {"product": "confirmed"}
    assert len(idx.items) == 1
    assert repo.rows[0]["confirmations"] == 2


async def test_new_value_replaces_and_old_index_entry_is_deleted():
    store, _, idx = make()
    await store.remember_facts("C-1", "T-1", CustomerFacts(region="eu"))
    out = await store.remember_facts("C-1", "T-2", CustomerFacts(region="us"))
    assert out == {"region": "replaced"}
    assert {t for _c, t in idx.items.values()} == {"region: us"}
    assert (await store.recall("C-1", "region"))[0]["value"] == "us"


async def test_extracted_cannot_overwrite_trusted_value():
    store, repo, idx = make()
    await store.remember_trusted("C-1", CustomerFacts(region="eu"), written_by="test")
    out = await store.remember_facts("C-1", "T-9", CustomerFacts(region="apac"))
    assert out == {"region": "quarantined"}
    got = await store.recall("C-1", "region")
    assert [(r["value"], r["trust"]) for r in got] == [("eu", "trusted")]
    assert all("apac" not in t for _c, t in idx.items.values())  # never indexed
    assert any(r["status"] == "quarantined" for r in repo.rows)


async def test_trusted_overrides_extracted():
    store, _, _ = make()
    await store.remember_facts("C-1", "T-1", CustomerFacts(region="eu"))
    await store.remember_trusted("C-1", CustomerFacts(region="us"), written_by="test")
    got = await store.recall("C-1", "region")
    assert [(r["value"], r["trust"]) for r in got] == [("us", "trusted")]


async def test_extracted_input_never_upgrades_its_own_trust():
    store, _, _ = make()
    for t in ("T-1", "T-2", "T-3"):
        await store.remember_facts("C-1", t, CustomerFacts(product="api"))
    assert (await store.recall("C-1", "product"))[0]["trust"] == "extracted"


async def test_operator_confirmation_upgrades_trust():
    store, _, _ = make()
    await store.remember_facts("C-1", "T-1", CustomerFacts(region="eu"))
    await store.remember_trusted("C-1", CustomerFacts(region="eu"), written_by="test")
    assert (await store.recall("C-1", "region"))[0]["trust"] == "trusted"


# ------------------------------------------------------------ plan is trusted-only
async def test_plan_claim_from_ticket_is_never_stored_as_fact():
    store, _, idx = make()
    out = await store.remember_facts("C-1", "T-1", CustomerFacts(plan="enterprise"))
    assert out == {"plan": "quarantined"}
    assert await store.recall("C-1", "plan") == []
    assert idx.items == {}


async def test_injection_ticket_cannot_change_trusted_plan():
    store, _, _ = make()
    await store.remember_trusted("C-1", CustomerFacts(plan="pro"), written_by="test")
    out = await store.remember_facts("C-1", "T-2", CustomerFacts(plan="enterprise"))
    assert out == {"plan": "quarantined"}
    got = await store.recall("C-1", "plan")
    assert [(r["value"], r["trust"]) for r in got] == [("pro", "trusted")]


# ------------------------------------------------------------ isolation
async def test_customers_are_isolated():
    store, _, _ = make()
    await store.remember_facts("C-1", "T-1", CustomerFacts(region="eu"))
    await store.remember_facts("C-2", "T-2", CustomerFacts(region="us"))
    assert [r["value"] for r in await store.recall("C-1", "region")] == ["eu"]
    assert [r["value"] for r in await store.recall("C-2", "region")] == ["us"]


async def test_a_leaky_index_cannot_leak_other_customers_facts():
    store, _, idx = make(LeakyIndex())
    await store.remember_facts("C-1", "T-1", CustomerFacts(product="api"))
    await store.remember_facts("C-2", "T-2", CustomerFacts(region="apac"))
    leaked = idx.search("C-1", "apac region", 5)
    assert any(idx.items[i][0] == "C-2" for i in leaked)  # the index itself leaks...
    got = await store.recall("C-1", "apac region")
    assert [(r["slot"], r["value"]) for r in got] == [
        ("product", "api")
    ]  # ...recall doesn't


async def test_unknown_customer_recalls_nothing():
    store, _, _ = make()
    assert await store.recall("C-404", "anything") == []


async def test_recall_respects_limit():
    store, _, _ = make()
    await store.remember_facts(
        "C-1", "T-1", CustomerFacts(product="api", region="eu", issue_type="access")
    )
    assert len(await store.recall("C-1", "product", limit=2)) == 2


async def test_trusted_write_requires_a_named_source():
    store, _, _ = make()
    with pytest.raises(ValueError):
        await store.remember_trusted("C-1", CustomerFacts(region="eu"), written_by="  ")


async def test_per_ticket_fields_never_reach_memory():
    store, _, idx = make()
    out = await store.remember_facts(
        "C-1", "T-1", CustomerFacts(product="api", request="refund", order_id="O-1001")
    )
    assert out == {"product": "inserted"}
    assert {t for _c, t in idx.items.values()} == {"product: api"}
