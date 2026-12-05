"""👤 My profile: every signed-in user edits their Octa profile here, in every Octa app.

Nothing to add to an app: `sidebar(APP)` shows the "👤 My profile" button, and `require_login(APP)` opens this page
when it is pressed (it then stops the app's own script, like the admin centre does).

The page edits the shared Octa account (User_accounts): name, affiliation, country, position, ORCID, web page,
short biography, LinkedIn and a photo. Everyone chooses here whether their profile may be shown online (for CloudEARTHi Fellows: in the public
Fellows directory on cloudearthi.com/cloudearthi_fellows. Both live on the user record: User_accounts.fellowship
(Founder, Honorary, Fellow or None; set by admins) and User_accounts.public_profile (set by the person here).

Photos are squared, resized to 400 × 400 pixels and compressed to at most about 60 KB before they are uploaded to the
public storage bucket `octa-photos` (a 30-minute upload ticket from `octa_user_photo_ticket`).
"""
from __future__ import annotations

import io
import re
import uuid

import streamlit as st

from . import client

FELLOWS_PAGE = "https://cloudearthi.com/cloudearthi_fellows/"
PHOTO_BUCKET = "octa-photos"
PHOTO_SIZE = 400
PHOTO_MAX_KB = 60


def _st() -> dict:
    return st.session_state.setdefault("_octa_profile", {})


def is_open() -> bool:
    return bool(_st().get("open")) or st.query_params.get("octa_profile") == "1"


def open_page():
    _st()["open"] = True
    st.query_params["octa_profile"] = "1"


def close_page():
    _st()["open"] = False
    if "octa_profile" in st.query_params:
        del st.query_params["octa_profile"]


def sidebar_button(app) -> None:
    if is_open():
        st.button(f"← Back to {app.name}", key="octa_profile_back_sb", on_click=close_page, use_container_width=True)
    else:
        st.button("👤 My profile", key="octa_profile_btn", on_click=open_page, use_container_width=True,
                  help="Your name, photo, biography, LinkedIn and, for CloudEARTHi Fellows, the Fellows directory.")


def _token():
    from .ui import token
    return token()


# ------------------------------------------------------------------------------------------------ photo
def make_photo(data: bytes) -> bytes:
    """Square crop from the centre, PHOTO_SIZE × PHOTO_SIZE, JPEG of at most about PHOTO_MAX_KB."""
    from PIL import Image, ImageOps
    im = Image.open(io.BytesIO(data))
    im = ImageOps.exif_transpose(im)
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, mask=im.split()[-1])
        im = bg
    else:
        im = im.convert("RGB")
    im = ImageOps.fit(im, (PHOTO_SIZE, PHOTO_SIZE), Image.LANCZOS, centering=(0.5, 0.4))
    out = b""
    for q in (88, 80, 72, 64, 56, 48):
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=q, optimize=True, progressive=True)
        out = buf.getvalue()
        if len(out) <= PHOTO_MAX_KB * 1024:
            break
    return out


def upload_photo(jpeg: bytes) -> str:
    """Upload to the public bucket with a one-time ticket; returns the public address."""
    r = client.rpc("octa_user_photo_ticket", p_token=_token())
    if not r or not r.get("ok"):
        raise client.OctaError((r or {}).get("error") or "The photo could not be uploaded.")
    url, key = client.setting("url").rstrip("/"), client.setting("key")
    path = f"{r['ticket']}/{uuid.uuid4().hex[:12]}.jpg"
    resp = client._http().post(f"{url}/storage/v1/object/{PHOTO_BUCKET}/{path}", data=jpeg, timeout=30,
                               headers={"apikey": key, "Authorization": f"Bearer {key}", "Content-Type": "image/jpeg"})
    if resp.status_code >= 400:
        raise client.OctaError(f"The photo could not be uploaded ({resp.status_code}).")
    return f"{url}/storage/v1/object/public/{PHOTO_BUCKET}/{path}"


# ------------------------------------------------------------------------------------------------ page
def render(app, user: dict) -> None:
    from .ui import sidebar
    with st.sidebar:
        sidebar(app)
    c1, c2 = st.columns([4, 1.4], vertical_alignment="center")
    c1.markdown("## 👤 My profile")
    c2.button(f"← Back to {app.name}", on_click=close_page, use_container_width=True, key="octa_profile_back")
    st.caption("Your Octa account is the same in every Octa and CloudEARTHi app, so changes here show everywhere.")
    render_body()


def render_body() -> None:
    flash = _st().pop("flash", None)
    if flash:
        getattr(st, flash[0])(flash[1])
    try:
        r = client.rpc("octa_user_my_profile", p_token=_token())
    except client.OctaError as e:
        st.error(str(e))
        return
    if not r or not r.get("ok"):
        st.error((r or {}).get("error") or "Your profile could not be loaded.")
        return
    p = r["profile"]

    fs = p.get("fellowship") or "None"
    with st.container(border=True):
        if fs != "None":
            label = {"Founder": "Founder Fellow", "Honorary": "Honorary Fellow"}.get(fs, "CloudEARTHi Fellow")
            st.markdown(f"🎖️ **You are a {label}** of CloudEARTHi.")
        shown = st.toggle("Share my profile online", value=bool(p.get("public_profile")), key="op_pub",
                          help="Your name, photo, position, affiliation, country, biography, LinkedIn, ORCID and web page "
                               "may be shown on public pages"
                               + (", such as the CloudEARTHi Fellows directory" if fs != "None" else "")
                               + ". Your email is never shown.")
        if shown != bool(p.get("public_profile")):
            _save({"public_profile": shown},
                  "Your profile is now shared online." if shown else "Your profile is no longer shared online.")
        if fs != "None":
            st.markdown(f"[See the Fellows directory ↗]({FELLOWS_PAGE})")

    left, right = st.columns([1, 2.4], gap="large")
    with left:
        st.markdown("**Photo**")
        if p.get("photo_url"):
            st.image(p["photo_url"], width=180)
        else:
            st.caption("No photo yet.")
        up = st.file_uploader("Upload a new photo", type=["jpg", "jpeg", "png", "webp"], key="op_photo",
                              help="A clear portrait. It is cropped to a square, made smaller and saved at once.")
        if up is not None and _st().get("photo_done") != up.file_id:
            try:
                jpeg = make_photo(up.getvalue())
            except Exception:  # noqa: BLE001
                st.error("This image could not be read. Please use a JPG or PNG photo.")
                jpeg = None
            if jpeg:
                try:
                    with st.spinner("Saving your photo…"):
                        url = upload_photo(jpeg)
                    _st()["photo_done"] = up.file_id
                    _save({"photo_url": url}, "Your photo is saved. It now shows on your public profile pages.")
                except client.OctaError as e:
                    st.error(str(e))
        if p.get("photo_url") and st.button("Remove photo", key="op_photo_rm"):
            _save({"photo_url": ""}, "Your photo was removed.")

    with right:
        with st.form("op_form"):
            a1, a2 = st.columns(2)
            f = dict(first_name=a1.text_input("First name", p.get("first_name") or ""),
                     last_name=a2.text_input("Last name", p.get("last_name") or ""),
                     job_title=a1.text_input("Position", p.get("job_title") or "", placeholder="e.g. Associate Professor"),
                     affiliation=a2.text_input("Affiliation", p.get("affiliation") or ""),
                     country=a1.text_input("Country", p.get("country") or ""),
                     orcid=a2.text_input("ORCID iD", p.get("orcid") or "", placeholder="0000-0000-0000-0000"),
                     linkedin_url=a1.text_input("LinkedIn", p.get("linkedin_url") or "",
                                                placeholder="https://www.linkedin.com/in/…"),
                     website=a2.text_input("Web page", p.get("website") or "", placeholder="https://"),
                     biography=st.text_area("Short biography", p.get("biography") or "", max_chars=1500, height=150,
                                            help="A few sentences about your work. Shown on public pages such as the "
                                                 "Fellows directory if you choose to appear there."))
            ok = st.form_submit_button("Save profile", type="primary")
        if ok:
            f = {k: v.strip() for k, v in f.items()}
            if f["linkedin_url"] and not f["linkedin_url"].startswith("http"):
                f["linkedin_url"] = "https://" + f["linkedin_url"]
            if f["website"] and not re.match(r"^https?://", f["website"]):
                f["website"] = "https://" + f["website"]
            if not f["first_name"] or not f["last_name"]:
                st.error("Please enter your first and last name.")
            else:
                _save(f, "Your profile is saved.")
        st.caption(f"Email: **{p.get('email')}** · Username: **{p.get('username')}** (these cannot be changed here)")


def _save(fields: dict, msg: str):
    try:
        r = client.update_profile(_token(), fields)
    except client.OctaError as e:
        st.error(str(e))
        return
    if not r or not r.get("ok"):
        st.error((r or {}).get("error") or "Your profile could not be saved.")
        return
    from .ui import _state
    if r.get("user"):
        _state()["user"] = r["user"]
    _st()["flash"] = ("success", msg)
    st.rerun()
