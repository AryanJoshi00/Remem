"""The demo address: a session with no password, for one demo-role account only, rebuilt at every visit."""
import pytest

from backend import auth, config, db
from tests.test_api import answer, client, login, NOTE  # noqa: F401  (client is a fixture)


@pytest.fixture(autouse=True)
def demo_on(monkeypatch):
    monkeypatch.setattr(config, "DEMO_LINK", True)
    monkeypatch.setattr(config, "DEMO_LINK_USER", "visitor")
    auth._demo_visits.clear()


def enter(c):
    r = c.post("/api/auth/demo")
    assert r.status_code == 200, r.text
    assert r.json()["role"] == "demo" and r.json()["username"] == "visitor"
    return {"Authorization": "Bearer " + r.json()["token"]}


def rows(where_user_is: str):
    """Every row belonging to users matching the condition."""
    ids = f"(SELECT user_id FROM users WHERE {where_user_is})"
    with db.session() as conn:
        return {t: [tuple(r) for r in conn.execute(f"SELECT * FROM {t} WHERE user_id IN {ids} ORDER BY 1,2")]
                for t in ("users", "profiles", "notes", "concepts", "state", "responses", "sessions")}


def summary(c, h):
    d = c.get("/api/due", headers=h).json()
    return d["test"]["questions"], len(c.get("/api/concepts", headers=h).json()["concepts"])


def test_visitor_lands_consented_with_history(client):
    h = enter(client)
    f = client.get("/api/auth/profile", headers=h).json()
    assert f["done"] and f["consent_ok"] and not f["pilot_over"]
    due, concepts = summary(client, h)
    assert due > 0 and concepts > 0


def test_each_visit_starts_the_same_and_leaves_others_alone(client):
    student = login(client, "p01", "pw-for-p01!")
    client.post("/api/notes", json={"title": "Bio", "text": NOTE}, headers=student)
    others = rows("username<>'visitor'")
    h = enter(client)
    start = summary(client, h)
    q = client.get("/api/test/next", headers=h).json()
    assert client.post("/api/respond", json={"question_id": q["question_id"], "chosen_index": 0, "rt_ms": 4000, "idem_key": "visit-one-answer"}, headers=h).status_code == 200
    client.post("/api/auth/profile", json={"full_name": "Someone", "contact": "a@b.co", "age": 30, "known_topics": []}, headers=h)
    again = enter(client)
    assert summary(client, again) == start
    assert client.get("/api/auth/profile", headers=again).json()["name"] == "Demo"
    with db.session() as conn:
        assert not conn.execute("SELECT 1 FROM responses WHERE idem_key LIKE '%:visit-one-answer'").fetchone()
    assert rows("username<>'visitor'") == others


@pytest.mark.parametrize("username", ["p01", "boss"])
def test_never_a_student_or_admin(client, monkeypatch, username):
    with db.session() as conn:
        auth.create_user(conn, "boss", "pw-for-boss!", "admin")
    monkeypatch.setattr(config, "DEMO_LINK_USER", username)
    before = rows("1")
    assert client.post("/api/auth/demo").status_code == 404
    assert rows("1") == before


def test_switched_off(client, monkeypatch):
    monkeypatch.setattr(config, "DEMO_LINK", False)
    assert client.post("/api/auth/demo").status_code == 404
    assert not rows("username='visitor'")["users"]


def test_rate_limited(client):
    for _ in range(config.DEMO_LINK_MAX_PER_IP):
        enter(client)
    assert client.post("/api/auth/demo").status_code == 429


def test_shared_account_cannot_change_password_or_paste_notes(client):
    h = enter(client)
    assert client.post("/api/auth/password", json={"old_password": "x" * 8, "new_password": "y" * 10}, headers=h).status_code == 403
    assert client.post("/api/notes", json={"title": "x", "text": NOTE}, headers=h).status_code == 403


def test_works_when_the_pilot_is_over(client, monkeypatch):
    monkeypatch.setattr(config, "PILOT_OVER", True)
    assert client.get("/api/due", headers=enter(client)).status_code == 200
