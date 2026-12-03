"""Octa admin centre: shown inside every Octa app to users whose Octa role is admin.

Nothing to add to an app: `sidebar(APP)` shows the "🛡️ Octa admin" button to admins, and `require_login(APP)` opens
this page when it is pressed (it then stops the app's own script, like the login page does).

Two tabs:
  📥 Needs action      every open request from every Octa app (User_admin_actions in the Octa_projects database):
                       app access requests and new accounts are handled here; requests that belong to one app
                       (MOOC teachers, IgneoSuite datasets, …) have a button that opens that app.
  👥 Users and access  every Octa account, which apps it can use, and its account status; admins change them here.

How requests reach the inbox (see sql/admin_centre.sql): database triggers on the apps' tables, or, for a new app,
`octa_auth.admin.request(APP.id, kind, title, details, ref)` called by the app when a user asks for something.
"""
from __future__ import annotations

import datetime as dt
import html
import time

import pandas as pd
import streamlit as st

from . import client

COUNT_SECONDS = 60
ACCESS_LABEL = {"granted": "✅ access", "requested": "⏳ asked", "revoked": "⛔ blocked", "open": "○ open to all", "": ""}
STATUS_HELP = ("**Access**: ✅ access · ⏳ asked, waiting for you · ⛔ blocked · ○ open to all (apps anyone with an "
               "Octa account may use) · empty = no access.")


def _st() -> dict:
    return st.session_state.setdefault("_octa_admin", {})


def is_admin(user: dict | None) -> bool:
    return bool(user) and user.get("role") == "admin"


def _token():
    from .ui import token
    return token()


def _call(action: str, **payload) -> dict | None:
    try:
        r = client.admin(_token(), action=action, **payload)
    except client.OctaError as e:
        st.error(str(e))
        return None
    if not r or not r.get("ok"):
        st.error((r or {}).get("error") or "The Octa user database did not answer.")
        return None
    return r


# ------------------------------------------------------------------------------------------------ for apps
def request(app: str, kind: str, title: str, details: str = "", ref: str | None = None) -> bool:
    """File a request for the Octa admins from any app (the signed-in user is the one asking), e.g.
        admin.request(APP.id, "project", "Approve the project “X”", "details…", ref=str(project_id))
    `ref` = the request's id in your app, so filing it again updates it instead of adding a second one."""
    try:
        r = client.rpc("octa_user_admin_request", p_token=_token(), p_app=app, p_kind=kind, p_title=title,
                       p_details=details or "", p_ref=ref or "")
        return bool(r and r.get("ok"))
    except client.OctaError:
        return False


def resolve(ref: str, app: str) -> None:
    """Close a request filed with `request` once the app has handled it (needs an admin's session)."""
    try:
        client.rpc("octa_user_admin_resolve", p_token=_token(), p_app=app, p_ref=ref)
    except client.OctaError:
        pass


# ------------------------------------------------------------------------------------------------ sidebar
def waiting_count(force: bool = False) -> int:
    s = _st()
    if force or time.time() - s.get("count_at", 0) > COUNT_SECONDS:
        try:
            r = client.admin(_token(), action="inbox")
            s["count"] = len(r.get("items", [])) if r and r.get("ok") else 0
        except client.OctaError:
            s.setdefault("count", 0)
        s["count_at"] = time.time()
    return s.get("count", 0)


def is_open() -> bool:
    return bool(_st().get("open")) or st.query_params.get("octa_admin") == "1"


def open_centre():
    _st()["open"] = True
    st.query_params["octa_admin"] = "1"


def close_centre():
    _st()["open"] = False
    if "octa_admin" in st.query_params:
        del st.query_params["octa_admin"]


def sidebar_button(app) -> None:
    n = waiting_count()
    label = f"🛡️ Octa admin · {n} to do" if n else "🛡️ Octa admin"
    if is_open():
        st.button(f"← Back to {app.name}", key="octa_admin_back_sb", on_click=close_centre, use_container_width=True)
    else:
        st.button(label, key="octa_admin_btn", on_click=open_centre, use_container_width=True,
                  type="primary" if n else "secondary",
                  help="Requests from all Octa apps, and every user's access (Octa admins only).")


# ------------------------------------------------------------------------------------------------ page
def render(app, user: dict) -> None:
    from .ui import sidebar
    with st.sidebar:
        sidebar(app)
    c1, c2 = st.columns([4, 1.4], vertical_alignment="center")
    c1.markdown("## 🛡️ Octa admin")
    c2.button(f"← Back to {app.name}", on_click=close_centre, use_container_width=True, key="octa_admin_back")
    st.caption("Requests from every Octa app, and every user's access. Shown only to Octa admins, in every Octa app.")
    render_body()


def render_body() -> None:
    """The admin centre's two tabs, for an app that has its own admin page (the Octa suite portal does this):
        if user["role"] == "admin": admin.render_body()"""
    flash = _st().pop("flash", None)
    if flash:
        getattr(st, flash[0])(flash[1])
    inbox = _call("inbox")
    items = (inbox or {}).get("items", [])
    _st()["count"], _st()["count_at"] = len(items), time.time()
    t1, t2 = st.tabs([f"📥 Needs action ({len(items)})", "👥 Users and access"])
    with t1:
        _needs_action(items)
    with t2:
        _users_and_access()


def _done(msg: str):
    _st()["flash"] = ("success", msg)
    _st()["count_at"] = 0
    st.rerun()


def _when(ts) -> str:
    try:
        d = dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        return d.strftime("%d %b %Y")
    except ValueError:
        return ""


def _needs_action(items: list[dict]):
    if not items:
        st.success("Nothing is waiting for an admin in any Octa app.")
        return
    from .ui import with_session
    apps = []
    for it in items:
        if it["app"] not in apps:
            apps.append(it["app"])
    for a in apps:
        group = [it for it in items if it["app"] == a]
        st.markdown(f"#### {group[0]['app_icon']} {html.escape(a)} ({len(group)})")
        for it in group:
            with st.container(border=True):
                who = " · ".join(html.escape(x) for x in (it.get("name") or it.get("username"), it.get("email"),
                                                          it.get("affiliation")) if x)
                st.markdown(f"**{html.escape(it['title'])}**<br><span style='color:#52514e;font-size:.9rem'>"
                            f"{who or 'unknown user'} · since {_when(it['since'])}</span>"
                            + (f"<br><span style='font-size:.9rem'>{html.escape(it['details'])}</span>"
                               if it.get("details") else ""), unsafe_allow_html=True)
                k = f"oa_{it['id']}"
                try:
                    row = st.container(horizontal=True)          # buttons side by side, as wide as their text
                    b = [row, row, row]
                except TypeError:                                # older Streamlit
                    b = st.columns([1.4, 1.2, 1.2, 2])
                if it["kind"] == "app_access" and it.get("user_id"):
                    if b[0].button("✅ Give access", key=k + "_g", type="primary"):
                        if _call("set_access", user_id=it["user_id"], app_id=it["app_id"], status="granted"):
                            _notify(it, granted=True)
                            _done(f"{it.get('email')} now has access to {a}.")
                    if b[1].button("Decline", key=k + "_d"):
                        if _call("set_access", user_id=it["user_id"], app_id=it["app_id"], status="revoked"):
                            _done(f"The request of {it.get('email')} for {a} was declined.")
                elif it["kind"] == "account" and it.get("user_id"):
                    if b[0].button("✅ Activate", key=k + "_a", type="primary"):
                        if _call("set_status", user_id=it["user_id"], status="active"):
                            _done(f"The account of {it.get('email')} is active.")
                    if b[1].button("Suspend", key=k + "_s"):
                        if _call("set_status", user_id=it["user_id"], status="suspended"):
                            _done(f"The account of {it.get('email')} is suspended.")
                else:
                    if it.get("app_url"):
                        b[0].link_button(f"Open {a}", with_session(it["app_url"]))
                    if b[1].button("Mark as done", key=k + "_x",
                                   help="Use this once you have handled it in the app (it usually closes by itself)."):
                        if _call("close_action", id=it["id"], status="done"):
                            _done("Marked as done.")
                if b[2].button("Dismiss", key=k + "_dm", help="Remove it from this list without changing anything."):
                    if _call("close_action", id=it["id"], status="dismissed"):
                        _done("Removed from the list.")


def _notify(it: dict, granted: bool):
    """Tell the person their access was given (best effort; the change is already saved)."""
    try:
        from . import mail
        from .ui import SUITE_URL
        if not (mail.enabled() and it.get("email")):
            return
        mail.send(it["email"], f"You now have access to {it['app']}",
                  ["Hello,", f"an Octa administrator gave you access to <b>{html.escape(it['app'])}</b>.",
                   "Log in with your Octa account (the same one for all Octa Insight apps)."],
                  button=(f"Open {it['app']}", it.get("app_url") or SUITE_URL))
    except Exception:  # noqa: BLE001
        pass


def _users_and_access():
    r = _call("access_table")
    if not r:
        return
    apps, users, access = r["apps"], r["users"], r["access"]
    acc = {(a["user_id"], a["app_id"]): a["status"] for a in access}
    used_apps = {a["app_id"] for a in access}
    shown_apps = [a for a in apps if a["status"] in ("live", "service") or a["id"] in used_apps]

    def cell(u, a):
        s = acc.get((u["user_id"], a["id"]), "")
        if not s and a["access_mode"] == "open" and a["status"] != "service":
            s = "open"
        return ACCESS_LABEL[s]

    c1, c2, c3 = st.columns([2, 1.2, 1.2])
    q = c1.text_input("Search users", placeholder="Name, email, username or organisation",
                      label_visibility="collapsed", key="oa_q").strip().lower()
    only_waiting = c2.toggle("Only people waiting", key="oa_wait")
    only_suspended = c3.toggle("Only suspended or pending", key="oa_susp")
    rows = []
    for u in users:
        hay = " ".join(str(u.get(k) or "") for k in ("name", "email", "username", "affiliation")).lower()
        if q and q not in hay:
            continue
        if only_waiting and not any(acc.get((u["user_id"], a["id"])) == "requested" for a in apps):
            continue
        if only_suspended and u["status"] == "active":
            continue
        row = {"Name": u.get("name") or u.get("username"), "Email": u["email"], "Organisation": u.get("affiliation") or "",
               "Account": u["status"], "Role": u["role"], "Last login": _when(u.get("last_login_at")) or "never"}
        for a in shown_apps:
            row[f"{a.get('icon') or ''} {a['name']}".strip()] = cell(u, a)
        rows.append(row)
    st.caption(f"{len(rows)} of {len(users)} accounts. " + STATUS_HELP)
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True,
                 column_config={"Name": st.column_config.TextColumn(pinned=True)})

    st.markdown("#### Change a user")
    labels = {u["user_id"]: f"{u.get('name') or u['username']} · {u['email']}" for u in users}
    pick = st.selectbox("User", [None] + [u["user_id"] for u in users], key="oa_pick",
                        format_func=lambda i: "Choose a user…" if i is None else labels[i])
    if not pick:
        return
    u = next(x for x in users if x["user_id"] == pick)
    with st.container(border=True):
        st.markdown(f"**{html.escape(labels[pick])}** · username `{html.escape(u['username'])}` · role {u['role']}"
                    + (f" · {html.escape(u['country'])}" if u.get("country") else ""))
        a1, a2 = st.columns([1.5, 3], vertical_alignment="bottom")
        new_status = a1.selectbox("Account status", ["active", "pending", "suspended"],
                                  index=["active", "pending", "suspended"].index(u["status"]), key=f"oa_st_{pick}",
                                  help="Suspended: cannot log in to any Octa app (signs them out at once).")
        if new_status != u["status"] and a2.button("Save account status", key=f"oa_sts_{pick}", type="primary"):
            if _call("set_status", user_id=pick, status=new_status):
                _done(f"Account status of {u['email']} set to {new_status}.")
        st.markdown("**Access per app**")
        st.caption("Choose granted, requested or revoked, then save. Apps that are open to all need no entry; "
                   "choose revoked to block someone from one.")
        table = pd.DataFrame([{"app_id": a["id"], "App": f"{a.get('icon') or ''} {a['name']}".strip(),
                               "Group": a.get("group") or "", "Who may use it": "everyone with an account"
                               if a["access_mode"] == "open" else "approved people",
                               "Access": acc.get((pick, a["id"])) or None} for a in apps])
        edited = st.data_editor(
            table, hide_index=True, use_container_width=True, key=f"oa_acc_{pick}_{_st().get('ver', 0)}",
            disabled=["App", "Group", "Who may use it"],
            column_config={"app_id": None,
                           "Access": st.column_config.SelectboxColumn(options=["granted", "requested", "revoked"])})
        changes = [(row["app_id"], row["Access"]) for _, row in edited.iterrows()
                   if (row["Access"] or None) != (acc.get((pick, row["app_id"])) or None)]
        if changes and st.button(f"Save {len(changes)} access change(s)", type="primary", key=f"oa_save_{pick}"):
            bad = [a for a, s in changes if not s]
            if bad:
                st.error("An existing access cannot be emptied; choose revoked instead.")
                return
            for app_id, s in changes:
                if not _call("set_access", user_id=pick, app_id=app_id, status=s):
                    return
            _st()["ver"] = _st().get("ver", 0) + 1
            _done(f"Saved {len(changes)} access change(s) for {u['email']}.")
