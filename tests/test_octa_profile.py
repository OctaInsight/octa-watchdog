"""👤 My profile (octa_auth/profile.py), clicked through with a fake Octa user database."""
import io
import sys
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from octa_auth import client, profile  # noqa: E402

USER = {"id": "u1", "email": "ana@uni.eu", "username": "ana", "first_name": "Ana", "last_name": "Berg", "role": "user",
        "status": "active", "apps": ["octa_kpi_tracker"], "force_password_change": False}
STATE = {}


@pytest.fixture
def db(monkeypatch):
    STATE.clear()
    STATE.update(saved=[], pub=False)

    def rpc(fn, timeout=20, **a):
        if fn == "octa_user_my_profile":
            return {"ok": True, "profile": {**USER, "affiliation": "Uni", "biography": "", "photo_url": None,
                                            "linkedin_url": None, "fellowship": "Founder", "public_profile": STATE["pub"]}}
        return {"ok": False, "error": "unknown"}

    def update(tok, fields):
        STATE["saved"].append(fields)
        if "public_profile" in fields:
            STATE["pub"] = fields["public_profile"]
        return {"ok": True, "user": USER}
    monkeypatch.setattr(client, "enabled", lambda: True)
    monkeypatch.setattr(client, "rpc", rpc)
    monkeypatch.setattr(client, "update_profile", update)
    monkeypatch.setattr(client, "session", lambda tok, app: {"ok": True, "user": USER})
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


def test_profile_opens_saves_and_sets_fellow_directory(db):
    at = run()
    at.button(key="octa_profile_btn").click()
    at = run(at)
    assert any("My profile" in m.value for m in at.markdown)
    assert not any("THE APP ITSELF" in t.value for t in at.title)
    at.toggle(key="op_pub").set_value(True)
    at = run(at)
    assert {"public_profile": True} in db["saved"]
    assert any("Founder Fellow" in m.value for m in at.markdown)
    at.text_area[0].set_value("I study rocks.")
    next(b for b in at.button if b.label == "Save profile").click()
    at = run(at)
    assert any(f.get("biography") == "I study rocks." and f.get("first_name") == "Ana" for f in db["saved"])


def test_make_photo_is_square_and_small():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (1600, 900), (200, 60, 60)).save(buf, "PNG")
    out = profile.make_photo(buf.getvalue())
    im = Image.open(io.BytesIO(out))
    assert im.size == (400, 400) and len(out) <= 60 * 1024


def test_photo_upload_saves_at_once(db, monkeypatch):
    from PIL import Image
    monkeypatch.setattr(profile, "upload_photo", lambda jpeg: "https://x.supabase.co/storage/v1/object/public/octa-photos/t/p.jpg")
    at = run()
    at.button(key="octa_profile_btn").click()
    at = run(at)
    buf = io.BytesIO(); Image.new("RGB", (800, 600), (10, 120, 200)).save(buf, "JPEG")
    if not hasattr(at, "file_uploader"):
        pytest.skip("this Streamlit version cannot test file uploads")
    at.file_uploader(key="op_photo").upload("me.jpg", buf.getvalue(), "image/jpeg")
    at = run(at)
    assert {"photo_url": "https://x.supabase.co/storage/v1/object/public/octa-photos/t/p.jpg"} in db["saved"]
