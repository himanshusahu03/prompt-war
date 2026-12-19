from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.engine import _retrieve_relevant_entries
from app.main import app
from app.models import PrivacyConfig, StorySlide, YearEntry, YearStory
from app.parsers import parse_source_content, score_sentiment_and_energy
from app.privacy import audit_story_for_leaks, redact_text
from app.samples import build_sample_workspace


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def test_parsers_handle_csv_ics_json_and_private_markers():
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

    json_src, json_ents = parse_source_content(
        "notes.json",
        '[{"date":"2026-05-01","title":"Deep flow","text":"Energized morning writing session"}]',
        "json",
    )
    assert json_src.format == "json"
    assert len(json_ents) == 1
    assert json_ents[0].month == 5


def test_sentiment_negation_and_undated_markdown():
    pos_s, pos_e = score_sentiment_and_energy("Felt energized, calm, and proud after shipping.")
    neg_s, neg_e = score_sentiment_and_energy("Exhausted, burned out, and drained by late meetings.")
    negated_s, _ = score_sentiment_and_energy("Not energized at all, never rested.")
    assert pos_s > 0 and pos_e > 0
    assert neg_s < 0 and neg_e < 0
    assert negated_s < pos_s

    _, ents = parse_source_content("loose.md", "## Random Thought\nJust an undated reflection note.", "md")
    assert len(ents) == 1
    assert ents[0].date is None and ents[0].month is None


def test_redaction_and_residual_leak_detector():
    cfg = PrivacyConfig(
        redaction_terms=["SecretClient", "Dr. Smith"],
        auto_redact_emails=True,
        auto_redact_currency=True,
    )
    cleaned, count, hits = redact_text(
        "Met Dr. Smith for SecretClient (a@b.com) about $92,000 invoice.",
        cfg,
    )
    assert count == 4
    assert "dr. smith" not in cleaned.lower()
    assert "secretclient" not in cleaned.lower()
    assert "a@b.com" not in cleaned
    assert "$92,000" not in cleaned
    assert "email address" in hits

    # Verify audit actually catches a simulated residual leak
    st = build_sample_workspace("personal")
    leaky_story = YearStory(
        id="yr_testleak",
        title="Year Review",
        subtitle="Test",
        author_label="Maya",
        mode="personal",
        year=2026,
        created_at="2026-12-19T00:00:00Z",
        slides=[StorySlide(id="s1", type="cover", eyebrow="Test", title="Title", body="Mentioned Dr. Patel privately")],
    )
    report = audit_story_for_leaks(leaky_story, st, 0, [], [])
    assert report.verified_clean is False
    assert any("Dr. Patel" in leak for leak in report.residual_leaks)


def test_tfidf_retriever_ranks_relevant_entries_first():
    entries = [
        YearEntry(id="e1", source_id="s1", source_name="j.md", kind="journal", date="2026-03-04", month=3, title="Takeout spike", text="Ordered late night takeout after five calls"),
        YearEntry(id="e2", source_id="s1", source_name="j.md", kind="journal", date="2026-05-06", month=5, title="Morning writing flow", text="Protected mornings for essay drafting and river walk"),
        YearEntry(id="e3", source_id="s1", source_name="j.md", kind="journal", date="2026-06-11", month=6, title="Migration QA", text="Finished client migration smoothly early"),
    ]
    hits = _retrieve_relevant_entries("morning essay writing", entries, top_k=2)
    assert hits and hits[0].id == "e2"


def test_full_personal_workflow_and_privacy_zero_leak(client: TestClient):
    res = client.post("/api/sample", json={"mode": "personal"})
    assert res.status_code == 200
    st = res.json()

    assert st["overview"]["total_entries"] > 50
    assert st["overview"]["private_entries"] >= 2
    cats = {i["category"] for i in st["insights"]}
    assert {"pattern", "turning_point", "blind_spot", "thin_evidence"} <= cats

    for ins in st["insights"]:
        assert ins["confidence"] in {"strong", "moderate", "thin"}
        assert 0 <= ins["confidence_score"] <= 1

    # Ask draining months
    chat_res = client.post("/api/chat", json={"question": "Which months drained me most, and why?"})
    assert chat_res.status_code == 200
    reply = chat_res.json()["reply"]
    assert "Mar" in reply["content"] or "Oct" in reply["content"]
    assert len(reply["citations"]) >= 1

    # Challenge & Reshape then Undo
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

    # Overcommit warning on stretch plan with low capacity
    plan_res = client.post(
        "/api/plan/generate",
        json={"ambition": "stretch", "weekly_hours": 5, "constraint_note": "Moving in June"},
    )
    assert plan_res.status_code == 200
    plan = plan_res.json()["plan"]
    assert plan["overcommit_warning"] is not None
    assert len(plan["quarters"]) == 4

    # Story generation & zero-leak check
    story_res = client.post("/api/story/generate", json={"tone": "warm", "audience": "public"})
    assert story_res.status_code == 200
    story = story_res.json()["story"]
    audit = story["privacy_audit"]
    assert audit["verified_clean"] is True
    assert audit["residual_leaks"] == []
    assert audit["excluded_entries_count"] >= 2

    pub_text = client.get(f"/api/stories/{story['id']}").text
    for forbidden in ("Dr. Patel", "Apex Studio", "$92,000", "$105,000", "therapy session"):
        assert forbidden.lower() not in pub_text.lower(), f"Leaked private string: {forbidden}"

    html_res = client.get(f"/api/stories/{story['id']}/export-html")
    assert html_res.status_code == 200
    assert "Privacy-verified Yearlens Story" in html_res.text


def test_qa_multiple_intents_and_thin_admission(client: TestClient):
    client.post("/api/sample", json={"mode": "personal"})
    for q, expected in [
        ("Compare Q1 vs Q4", "Q1"),
        ("Where did my spending go?", "Takeout"),
        ("Did I hit my stated goals?", "goals"),
        ("Where is my evidence thinnest?", "thin"),
    ]:
        r = client.post("/api/chat", json={"question": q})
        assert r.status_code == 200
        assert expected.lower() in r.json()["reply"]["content"].lower()

    # Unknown topic honestly admits empty search instead of hallucinating
    empty_r = client.post("/api/chat", json={"question": "zzqxj submarine expedition"})
    assert empty_r.status_code == 200
    assert empty_r.json()["reply"]["confidence"] == "thin"


def test_plan_item_crud_and_source_lifecycle(client: TestClient):
    client.post("/api/sample", json={"mode": "personal"})

    # Add -> Patch -> Delete plan item
    add_r = client.post("/api/plan/items", json={"bucket": "start", "title": "Weekly review ritual", "quarter": "Q1"})
    assert add_r.status_code == 200
    item_id = add_r.json()["plan"]["items"][-1]["id"]

    patch_r = client.patch(f"/api/plan/items/{item_id}", json={"done": True, "title": "Friday review ritual"})
    assert patch_r.status_code == 200
    updated = next(i for i in patch_r.json()["plan"]["items"] if i["id"] == item_id)
    assert updated["done"] is True and updated["title"] == "Friday review ritual"

    del_r = client.delete(f"/api/plan/items/{item_id}")
    assert del_r.status_code == 200
    assert all(i["id"] != item_id for i in del_r.json()["plan"]["items"])

    # Paste -> Privacy toggle -> Delete source
    paste_r = client.post("/api/sources/paste", json={"name": "Temp.md", "kind": "journal", "content": "## 2026-12-10\nCalm test note."})
    assert paste_r.status_code == 200
    src_id = paste_r.json()["source"]["id"]

    priv_r = client.patch(f"/api/sources/{src_id}/privacy", json={"is_private": True})
    assert priv_r.status_code == 200
    assert next(s for s in priv_r.json()["sources"] if s["id"] == src_id)["is_private"] is True

    rm_r = client.delete(f"/api/sources/{src_id}")
    assert rm_r.status_code == 200
    assert all(s["id"] != src_id for s in rm_r.json()["sources"])


def test_api_error_handling_and_security_headers(client: TestClient):
    # Security headers present on responses
    hr = client.get("/api/health")
    assert hr.status_code == 200
    assert hr.headers.get("x-content-type-options") == "nosniff"
    assert hr.headers.get("x-frame-options") == "DENY"
    assert "strict-origin-when-cross-origin" in (hr.headers.get("referrer-policy") or "")

    # GZip compression on /api/state
    sr = client.get("/api/state", headers={"Accept-Encoding": "gzip"})
    assert sr.status_code == 200
    assert sr.headers.get("content-encoding") == "gzip"

    # Proper 400 / 404 responses
    assert client.post("/api/chat", json={"question": "   "}).status_code == 400
    assert client.post("/api/sources/paste", json={"name": "x", "content": "  "}).status_code == 400
    assert client.post("/api/insights/does_not_exist/challenge", json={"user_challenge": "nope"}).status_code == 404
    assert client.get("/api/stories/missing_story").status_code == 404


def test_team_sample_and_reset_to_personal(client: TestClient):
    res = client.post("/api/sample", json={"mode": "team"})
    assert res.status_code == 200
    st = res.json()
    assert st["mode"] == "team"
    assert st["story"]["privacy_audit"]["verified_clean"] is True
    assert "jordan" not in client.get(f"/api/stories/{st['story']['id']}").text.lower()

    # Reset workspace back to personal demo
    client.post("/api/sample", json={"mode": "personal"})
