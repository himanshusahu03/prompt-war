from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.parsers import parse_source_content


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def test_parsers_handle_csv_ics_and_private_markers():
    csv_src, csv_ents = parse_source_content(
        "expenses.csv",
        "date,merchant,category,amount,notes,private\n2026-03-10,DoorDash,Takeout,48.50,Exhausted late dinner,false\n2026-03-12,Clinic,Health,200.00,[PRIVATE] Personal checkup,true\n",
        "csv",
    )
    assert csv_src.kind == "expense"
    assert len(csv_ents) == 2
    assert csv_ents[0].amount == 48.50
    assert csv_ents[1].is_private is True

    ics_src, ics_ents = parse_source_content(
        "cal.ics",
        "BEGIN:VCALENDAR\nBEGIN:VEVENT\nDTSTART:20261005T190000\nDTEND:20261005T210000\nSUMMARY:Late War Room\nEND:VEVENT\nEND:VCALENDAR",
        "ics",
    )
    assert ics_src.kind == "calendar"
    assert len(ics_ents) == 1
    assert ics_ents[0].duration_hours == 2.0
    assert "off-hours" in ics_ents[0].tags


def test_full_personal_workflow_and_privacy_zero_leak(client: TestClient):
    # Load Maya 2026 sample
    res = client.post("/api/sample", json={"mode": "personal"})
    assert res.status_code == 200
    st = res.json()

    assert st["overview"]["total_entries"] > 50
    assert st["overview"]["private_entries"] >= 2
    cats = {i["category"] for i in st["insights"]}
    assert {"pattern", "turning_point", "blind_spot", "thin_evidence"} <= cats

    # Every non-empty insight has confidence metadata
    for ins in st["insights"]:
        assert ins["confidence"] in {"strong", "moderate", "thin"}
        assert 0 <= ins["confidence_score"] <= 1

    # Ask draining months question
    chat_res = client.post("/api/chat", json={"question": "Which months drained me most, and why?"})
    assert chat_res.status_code == 200
    reply = chat_res.json()["reply"]
    assert "Mar" in reply["content"] or "Oct" in reply["content"]
    assert len(reply["citations"]) >= 1

    # Challenge & Reshape first insight, then Undo
    target_id = st["insights"][0]["id"]
    orig_title = st["insights"][0]["title"]
    ch_res = client.post(
        f"/api/insights/{target_id}/challenge",
        json={"challenge_type": "One-off anomaly", "user_challenge": "That sprint was a rare migration week."},
    )
    assert ch_res.status_code == 200
    updated_ins = ch_res.json()["insight"]
    assert updated_ins["reshaped"] is True
    assert len(updated_ins["revisions"]) == 1
    assert "one-off" in updated_ins["title"].lower()

    undo_res = client.post(f"/api/insights/{target_id}/undo")
    assert undo_res.status_code == 200
    reverted = next(i for i in undo_res.json()["insights"] if i["id"] == target_id)
    assert reverted["title"] == orig_title

    # Generate stretch plan with low capacity -> triggers honest overcommit warning
    plan_res = client.post(
        "/api/plan/generate",
        json={"ambition": "stretch", "weekly_hours": 5, "constraint_note": "Moving in June"},
    )
    assert plan_res.status_code == 200
    plan = plan_res.json()["plan"]
    assert plan["overcommit_warning"] is not None
    assert len(plan["quarters"]) == 4

    # Generate shareable story & verify ZERO private data leaks
    story_res = client.post("/api/story/generate", json={"tone": "warm", "audience": "public"})
    assert story_res.status_code == 200
    payload = story_res.json()
    story = payload["story"]
    audit = story["privacy_audit"]
    assert audit["verified_clean"] is True
    assert audit["residual_leaks"] == []
    assert audit["excluded_entries_count"] >= 2

    # Ensure raw serialized public story endpoint contains zero private strings
    pub_res = client.get(f"/api/stories/{story['id']}")
    assert pub_res.status_code == 200
    pub_text = pub_res.text
    for forbidden in ("Dr. Patel", "Apex Studio", "$92,000", "$105,000", "therapy session"):
        assert forbidden.lower() not in pub_text.lower(), f"Leaked private string: {forbidden}"

    # Standalone HTML export works cleanly
    html_res = client.get(f"/api/stories/{story['id']}/export-html")
    assert html_res.status_code == 200
    assert "Privacy-verified Yearlens Story" in html_res.text


def test_team_sample_and_paste_ingestion(client: TestClient):
    res = client.post("/api/sample", json={"mode": "team"})
    assert res.status_code == 200
    st = res.json()
    assert st["mode"] == "team"
    assert st["story"]["privacy_audit"]["verified_clean"] is True
    assert "jordan" not in client.get(f"/api/stories/{st['story']['id']}").text.lower()

    # Paste private reflection note
    paste_res = client.post(
        "/api/sources/paste",
        json={
            "name": "December-Note.md",
            "kind": "journal",
            "format": "md",
            "content": "## 2026-12-10 — Calm wrap\nShipped the final checklist feeling rested and proud.\n",
            "is_private": False,
        },
    )
    assert paste_res.status_code == 200
    assert paste_res.json()["added_entries"] >= 1

    # Reload personal sample so default app opens clean
    client.post("/api/sample", json={"mode": "personal"})
