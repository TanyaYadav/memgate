import json

import pytest
from fakes import APPROVAL_ID, DECISION, HEADERS, BrokenPlanner
from memgate.core.config import get_settings


def test_health_needs_no_key(client):
    assert client.get("/health").json() == {"status": "ok"}


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", "/tickets"),
        ("post", "/chat"),
        ("get", "/approvals"),
        ("get", f"/approvals/{APPROVAL_ID}"),
        ("post", f"/approvals/{APPROVAL_ID}/approve"),
        ("post", f"/approvals/{APPROVAL_ID}/reject"),
    ],
)
@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}])
def test_endpoints_reject_a_missing_or_wrong_key(client, method, path, headers):
    assert client.request(method, path, headers=headers).status_code == 401


def test_api_stays_closed_when_no_key_is_configured(client, monkeypatch):
    monkeypatch.setenv("MEMORY_API_KEY", "")
    get_settings.cache_clear()
    assert client.get("/approvals", headers=HEADERS).status_code == 401


def test_ticket_returns_the_reply_and_what_the_agent_did(client):
    body = {"customer_id": "C-1", "ticket_id": "T-1", "text": "refund O-1001 please"}
    res = client.post("/tickets", json=body, headers=HEADERS)
    assert res.status_code == 200
    assert res.json() == {
        "reply": "on it",
        "blocked": False,
        "tool_calls": [
            {
                "tool": "issue_refund",
                "status": "pending_approval",
                "message": "held",
                "approval_id": APPROVAL_ID,
            }
        ],
    }


def test_reusing_a_ticket_id_is_a_conflict(client):
    body = {"customer_id": "C-1", "ticket_id": "T-dup", "text": "hello"}
    assert client.post("/tickets", json=body, headers=HEADERS).status_code == 409


def test_ticket_with_empty_text_is_rejected(client):
    body = {"customer_id": "C-1", "ticket_id": "T-1", "text": ""}
    assert client.post("/tickets", json=body, headers=HEADERS).status_code == 422


def test_list_pending_can_filter_by_customer(client):
    res = client.get("/approvals", params={"customer_id": "C-2"}, headers=HEADERS)
    assert res.json()[0]["customer_id"] == "C-2"


def test_explain_an_approval(client):
    res = client.get(
        f"/approvals/{APPROVAL_ID}", params={"customer_id": "C-1"}, headers=HEADERS
    )
    assert res.json()["status"] == "pending"


def test_explain_is_404_for_another_customers_approval(client):
    res = client.get(
        f"/approvals/{APPROVAL_ID}", params={"customer_id": "C-9"}, headers=HEADERS
    )
    assert res.status_code == 404


def test_approval_id_must_be_a_uuid(client):
    res = client.get(
        "/approvals/not-a-uuid", params={"customer_id": "C-1"}, headers=HEADERS
    )
    assert res.status_code == 422


def test_approve_and_reject_pass_the_operator_through(client):
    url = f"/approvals/{APPROVAL_ID}"
    approved = client.post(f"{url}/approve", json=DECISION, headers=HEADERS)
    rejected = client.post(f"{url}/reject", json=DECISION, headers=HEADERS)
    assert approved.json()["data"] == {"approved_by": "alice"}
    assert rejected.json()["status"] == "denied"


def sse_events(response):
    frames = response.text.split("\n\n")
    return [
        json.loads(f.removeprefix("data: ")) for f in frames if f.startswith("data: ")
    ]


def test_chat_streams_each_step_the_agent_takes(client):
    body = {"customer_id": "C-1", "text": "where is O-1001?"}
    res = client.post("/chat", json=body, headers=HEADERS)
    assert res.headers["content-type"].startswith("text/event-stream")
    events = sse_events(res)
    assert [e["type"] for e in events] == [
        "trace",
        "tool_start",
        "tool_end",
        "text",
        "done",
    ]
    assert events[1]["args"] == {"order_id": "O-1001"}
    assert events[2]["data"] == {"status": "paid"}


def test_every_chat_message_gets_its_own_ticket_id(client):
    body = {"customer_id": "C-1", "text": "hello"}
    first = client.post("/chat", json=body, headers=HEADERS)
    second = client.post("/chat", json=body, headers=HEADERS)
    assert first.headers["x-ticket-id"].startswith("T-")
    assert first.headers["x-ticket-id"] != second.headers["x-ticket-id"]


def test_a_failure_mid_stream_becomes_an_error_event_without_leaking_details(client):
    client.app.state.planner = BrokenPlanner()
    body = {"customer_id": "C-1", "text": "hello"}
    res = client.post("/chat", json=body, headers=HEADERS)
    events = sse_events(res)
    assert [e["type"] for e in events] == ["text", "error"]
    assert "secret" not in res.text


def test_chat_page_is_served_with_a_content_security_policy(client):
    res = client.get("/")
    assert res.status_code == 200 and "MemGate support" in res.text
    assert "default-src 'self'" in res.headers["content-security-policy"]


@pytest.mark.parametrize("asset", ["app.js", "style.css"])
def test_page_assets_are_served(client, asset):
    assert client.get(f"/assets/{asset}").status_code == 200
