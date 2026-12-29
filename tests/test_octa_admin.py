"""The Octa admin centre (octa_auth/admin.py), clicked through with a fake Octa user database."""
import sys
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from octa_auth import client  # noqa: E402

ADMIN = {"id": "a1", "email": "octainsight@gmail.com", "username": "octa", "first_name": "Octa", "role": "admin",
         "status": "active", "apps": ["octa_kpi_tracker"], "force_password_change": False}
USER = {**ADMIN, "id": "u9", "email": "zed@uni.eu", "username": "zed", "role": "user"}
STATE = {}


def fake_db():
    STATE.clear()
    STATE.update(calls=[], me=ADMIN, items=[
        {"id": 1, "app_id": "octa_kpi_tracker", "app": "KPI Tracker", "app_icon": "🎯", "app_url": "https://octakpi.streamlit.app/",
         "kind": "app_access", "title": "Access to KPI Tracker", "details": "", "since": "2026-12-03T10:00:00Z",
         "user_id": "u9", "email": "zed@uni.eu", "username": "zed", "name": "Zed Test", "affiliation": "Uni"},
        {"id": 2, "app_id": "octa_mooc", "app": "MOOC Studio", "app_icon": "🎓", "app_url": "https://cloudearthi-mooc.streamlit.app/",
         "kind": "mooc_teacher", "title": "Registered as MOOC teacher, waiting for approval", "details": "",
         "since": "2026-12-02T10:00:00Z", "user_id": "u8", "email": "t@uni.eu", "username": "t", "name": "Tea Cher",
         "affiliation": ""},
    ])

    def admin(token, **p):
        STATE["calls"].append(p)
        a = p["action"]
        if STATE["me"]["role"] != "admin":
            return {"ok": False, "error": "Admins only."}
        if a == "inbox":
            return {"ok": True, "items": STATE["items"]}
        if a == "access_table":
            return {"ok": True,
                    "apps": [{"id": "octa_kpi_tracker", "name": "KPI Tracker", "icon": "🎯", "access_mode": "approval",
                              "status": "live", "group": "Project Management"},
                             {"id": "igneosuite", "name": "IgneoSuite", "icon": "🪨", "access_mode": "open",
                              "status": "live", "group": "Geoscience"}],
                    "users": [{"user_id": "a1", "email": ADMIN["email"], "username": "octa", "name": "Octa", "status": "active",
                               "role": "admin", "affiliation": "Octa Insight"},
                              {"user_id": "u9", "email": "zed@uni.eu", "username": "zed", "name": "Zed Test",
                               "status": "active", "role": "user", "affiliation": "Uni"}],
                    "access": [{"user_id": "a1", "app_id": "octa_kpi_tracker", "status": "granted"},
                               {"user_id": "u9", "app_id": "octa_kpi_tracker", "status": "requested"}]}
        if a in ("set_access", "set_status", "close_action"):
            STATE["items"] = [i for i in STATE["items"] if i["user_id"] != p.get("user_id") and i["id"] != p.get("id")]
            return {"ok": True}
        return {"ok": False, "error": "unknown"}
    return admin


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setattr(client, "enabled", lambda: True)
    monkeypatch.setattr(client, "admin", fake_db())
    monkeypatch.setattr(client, "session", lambda tok, app: {"ok": True, "user": STATE["me"]})
    monkeypatch.setattr(client, "catalogue", lambda tok: {"apps": [{"id": "octa_kpi_tracker"}]})
    return STATE


def script():
    import streamlit as st
    from octa_auth import App, require_login, sidebar
    APP = App(id="octa_kpi_tracker", name="KPI Tracker", url="https://octakpi.streamlit.app/")
    require_login(APP)
    with st.sidebar:
        sidebar(APP)
    st.title("THE APP ITSELF")


def run(at=None):
    if at is None:
        at = AppTest.from_function(script, default_timeout=30)
    at.query_params["session"] = "tok"
    at.run()
    assert not at.exception, at.exception
    return at


def test_admin_sees_button_opens_inbox_and_handles_requests(db):
    at = run()
    btn = at.sidebar.button(key="octa_admin_btn")
    assert btn.label == "🛡️ Octa admin · 2 to do"
    btn.click().run()
    assert not at.exception, at.exception
    assert "THE APP ITSELF" not in [t.value for t in at.title]
    assert any("Needs action (2)" in t.label for t in at.tabs)
    md = " ".join(m.value for m in at.markdown)
    assert "Access to KPI Tracker" in md and "Registered as MOOC teacher" in md and "zed@uni.eu" in md
    at.button(key="oa_1_g").click().run()                       # give access
    assert {"action": "set_access", "user_id": "u9", "app_id": "octa_kpi_tracker", "status": "granted"} in db["calls"]
    assert any("now has access" in s.value for s in at.success)
    at.button(key="oa_2_x").click().run()                       # MOOC item: mark as done
    assert {"action": "close_action", "id": 2, "status": "done"} in db["calls"]
    assert any("Nothing is waiting" in s.value for s in at.success)
    at.button(key="octa_admin_back").click().run()              # back to the app
    assert "THE APP ITSELF" in [t.value for t in at.title]


def test_users_and_access_table_and_changes(db):
    at = run()
    at.sidebar.button(key="octa_admin_btn").click().run()
    df = at.dataframe[0].value
    assert list(df["Email"]) == ["octainsight@gmail.com", "zed@uni.eu"]
    assert df.loc[df["Email"] == "zed@uni.eu", "🎯 KPI Tracker"].item() == "⏳ asked"
    assert df.loc[df["Email"] == "zed@uni.eu", "🪨 IgneoSuite"].item() == "○ open to all"
    at.selectbox(key="oa_pick").set_value("u9").run()
    at.selectbox(key="oa_st_u9").set_value("suspended").run()
    at.button(key="oa_sts_u9").click().run()
    assert {"action": "set_status", "user_id": "u9", "status": "suspended"} in db["calls"]


def test_normal_user_sees_no_admin_button(db):
    db["me"] = USER
    at = run()
    assert not [b for b in at.sidebar.button if b.key == "octa_admin_btn"]
    at2 = AppTest.from_function(script, default_timeout=30)
    at2.query_params["octa_admin"] = "1"                        # even when asked through the address
    run(at2)
    assert "THE APP ITSELF" in [t.value for t in at2.title]
    assert not [c for c in db["calls"] if c["action"] != "inbox"]


ALLIANCE = [{"id": "ap1", "status": "pending", "signed_at": "2026-12-04T19:00:00+00:00", "is_new_org": False,
             "org_name": "Hochschule Burgenland", "country": "Austria", "org_type": "HEI",
             "website": "https://www.hochschule-burgenland.at", "logo_url": "", "projects": ["Mind the Gap"],
             "current_tier": "Invited to Join the Alliance", "signer_name": "Anna Berg", "signer_position": "Rector",
             "signer_email": "anna@gmail.com", "agree_terms": True, "read_agreement": True, "legal_rep": True,
             "agreement_version": "2026-12"}]


@pytest.fixture
def alliance(db, monkeypatch):
    calls = []

    def fake(token, **p):
        calls.append(p)
        if p["action"] == "list":
            return {"ok": True, "items": ALLIANCE}
        if p["action"] == "approve":
            ALLIANCE[0]["status"] = "approved"
            return {"ok": True}
        return {"ok": False, "error": "unknown"}
    monkeypatch.setattr(client, "alliance", fake)
    return calls


def test_alliance_tab_lists_and_approves(alliance):
    ALLIANCE[0]["status"] = "pending"
    at = run()
    at.button(key="octa_admin_btn").click()
    at = run(at)
    assert any("CloudEARTHi Alliance (1)" in t.label for t in at.tabs)
    assert any("personal email address" in w.value for w in at.warning)
    at.button(key="oa_al_ap1_ok").click()
    at = run(at)
    assert {"action": "approve", "id": "ap1", "note": ""} in alliance
    assert any("now an Alliance Partner" in s.value for s in at.success)


def test_access_table_ignores_empty_cells_and_sends_valid_json():
    """Dec 2026 bug: empty cells come back from the table editor as NaN, so every empty app counted as a change
    and NaN was sent to the database ("Empty or invalid json", PGRST102)."""
    import json
    import math
    import pandas as pd
    from octa_auth import admin as oa
    from octa_auth.client import _json_safe
    acc = {("u9", "octa_mooc"): "granted"}
    edited = pd.DataFrame({"app_id": ["octa_mooc", "igneosuite", "octa_kpi_tracker", "octa_watchdog"],
                           "Access": ["granted", math.nan, "granted", None]})
    assert oa.access_changes(edited, acc, "u9") == [("octa_kpi_tracker", "granted")]
    edited.loc[0, "Access"] = "revoked"
    assert oa.access_changes(edited, acc, "u9") == [("octa_mooc", "revoked"), ("octa_kpi_tracker", "granted")]
    body = json.dumps(_json_safe({"p": {"status": math.nan, "n": pd.Series([3]).iloc[0], "when": pd.NaT}}),
                      allow_nan=False)
    assert json.loads(body) == {"p": {"status": None, "n": 3, "when": None}}
