"""Octa admin centre: shown inside every Octa app to users whose Octa role is admin.

Nothing to add to an app: `sidebar(APP)` shows the "🛡️ Octa admin" button to admins, and `require_login(APP)` opens
this page when it is pressed (it then stops the app's own script, like the login page does).

Four tabs:
  📥 Needs action      every open request from every Octa app (User_admin_actions in the Octa_projects database):
                       app access requests and new accounts are handled here; requests that belong to one app
                       (MOOC teachers, IgneoSuite datasets, …) have a button that opens that app.
  👥 Users and access  every Octa account, which apps it can use, and its account status; admins change them here.
  🤝 CloudEARTHi Alliance  Partnership Agreements signed online on cloudearthi.com/partnership_agreement
                       (CE_alliance_applications); approving makes the organisation an Alliance Partner in CE_partners,
                       which updates every alliance map, list and counter on the CloudEARTHi websites.
  🎖️ CloudEARTHi Fellows  who accepted on the hidden invitation pages (Fellow, Founder Fellow; accepted at once, no
                       approval), every Fellow's status and profile card, and switching an invitation page off or on.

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
    apps_ = _alliance_call("list") or {}
    waiting = sum(1 for a in apps_.get("items", []) if a.get("status") == "pending")
    fel = _fellows_call("list") or {}
    week = _recent(fel.get("recent", []), 7)
    t1, t2, t3, t4 = st.tabs([f"📥 Needs action ({len(items)})", "👥 Users and access",
                              f"🤝 CloudEARTHi Alliance ({waiting})" if waiting else "🤝 CloudEARTHi Alliance",
                              f"🎖️ CloudEARTHi Fellows ({week} new)" if week else "🎖️ CloudEARTHi Fellows"])
    with t1:
        _needs_action(items)
    with t2:
        _users_and_access()
    with t3:
        _alliance(apps_)
    with t4:
        _fellows(fel)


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
                elif it["kind"] == "alliance_application":
                    b[0].markdown("Review it in the **🤝 CloudEARTHi Alliance** tab.")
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
        changes = access_changes(edited, acc, pick)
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


def _cell(v):
    """A table-editor cell as text, or None when empty (the editor gives empty cells as NaN, not None)."""
    if v is None:
        return None
    if isinstance(v, float) and v != v:          # NaN
        return None
    v = str(v).strip()
    return v or None


def access_changes(edited, acc: dict, pick: str) -> list[tuple[str, str | None]]:
    """(app_id, new status) for each row of the access table whose value really changed."""
    return [(row["app_id"], _cell(row["Access"])) for _, row in edited.iterrows()
            if _cell(row["Access"]) != _cell(acc.get((pick, row["app_id"])))]


# ------------------------------------------------------------------------------------------------ CloudEARTHi Alliance
FREE_MAIL = {"gmail.com", "googlemail.com", "hotmail.com", "outlook.com", "live.com", "msn.com", "yahoo.com", "ymail.com",
             "icloud.com", "me.com", "aol.com", "gmx.de", "gmx.net", "web.de", "proton.me", "protonmail.com", "yandex.com",
             "mail.com", "zoho.com", "qq.com", "163.com"}
STATUS_TXT = {"pending": "⏳ Waiting", "approved": "✅ Approved", "rejected": "✖️ Declined", "withdrawn": "↩️ Withdrawn"}
SIGN_PAGE = "https://cloudearthi.com/partnership_agreement/"


def _alliance_call(action: str, **payload) -> dict | None:
    try:
        r = client.alliance(_token(), action=action, **payload)
    except client.OctaError as e:
        st.error(str(e))
        return None
    except Exception:  # noqa: BLE001 - the alliance tab must never break the admin centre
        st.error("The CloudEARTHi Alliance applications could not be loaded.")
        return None
    if not r or not r.get("ok"):
        st.error((r or {}).get("error") or "The Octa database did not answer.")
        return None
    return r


def _domain(s: str | None) -> str:
    s = (s or "").strip().lower()
    if "@" in s:
        s = s.rsplit("@", 1)[1]
    s = s.split("://", 1)[-1].split("/", 1)[0].split(":", 1)[0]
    return s[4:] if s.startswith("www.") else s


def _same_org(email_dom: str, web_dom: str) -> bool:
    if not (email_dom and web_dom):
        return False
    return email_dom == web_dom or email_dom.endswith("." + web_dom) or web_dom.endswith("." + email_dom) \
        or email_dom.split(".")[-2:] == web_dom.split(".")[-2:]


def _alliance(data: dict):
    items = data.get("items", [])
    st.caption("Partnership Agreements signed online on cloudearthi.com. **Approve** makes the organisation an Alliance "
               "Partner: every alliance map, list and counter on the CloudEARTHi websites updates by itself. "
               "Check the signer first (the email is the one they log in with).")
    counts = {k: sum(1 for a in items if a["status"] == k) for k in STATUS_TXT}
    show = st.radio("Show", ["Waiting", "Approved", "Declined", "All"], horizontal=True, key="oa_al_show",
                    format_func=lambda x: {"Waiting": f"Waiting ({counts['pending']})", "Approved": f"Approved ({counts['approved']})",
                                           "Declined": f"Declined ({counts['rejected'] + counts['withdrawn']})",
                                           "All": f"All ({len(items)})"}[x], label_visibility="collapsed")
    want = {"Waiting": {"pending"}, "Approved": {"approved"}, "Declined": {"rejected", "withdrawn"}, "All": set(STATUS_TXT)}[show]
    rows = [a for a in items if a["status"] in want]
    if not rows:
        st.info("No applications here." if items else
                f"No one has signed the Partnership Agreement online yet. The signing form is at {SIGN_PAGE}#join")
        return
    for a in rows:
        org = html.escape(a["org_name"])
        head = f"{STATUS_TXT.get(a['status'], a['status'])} · {a['org_name']} · {a.get('country') or ''} · signed {_when(a['signed_at'])}"
        with st.expander(head, expanded=a["status"] == "pending"):
            c1, c2 = st.columns([1, 3])
            with c1:
                if a.get("logo_url"):
                    st.image(a["logo_url"], use_container_width=True)
                    if a.get("current_logo") and a["current_logo"] != a["logo_url"]:
                        st.caption("New logo. Current one:")
                        st.image(a["current_logo"], use_container_width=True)
                else:
                    st.caption("No logo")
            with c2:
                if a.get("is_new_org"):
                    kind = "🆕 New organisation (not a project partner yet)"
                else:
                    kind = (f"Project partner in {', '.join(a.get('projects') or [])}" if a.get("projects") else "Known organisation") \
                        + (f" · now: {a['current_tier']}" if a.get("current_tier") else "")
                web = a.get("website") or ""
                addr = ", ".join(x for x in (a.get("address"), a.get("postcode"), a.get("city"), a.get("country")) if x)
                lines = [f"### {org}", html.escape(kind),
                         f"**Legal name:** {html.escape(a.get('legal_name') or '—')} · **Type:** {html.escape(a.get('org_type') or '—')}",
                         f"**Website:** {html.escape(web) or '—'}",
                         f"**Address:** {html.escape(addr) or '—'}",
                         f"**Registration / PIC:** {html.escape(a.get('reg_number') or '—')}",
                         f"**Partners Forum contact:** {html.escape(a.get('contact_name') or '—')}"
                         + (f", {html.escape(a['contact_position'])}" if a.get("contact_position") else "")
                         + (f" · {html.escape(a['contact_email'])}" if a.get("contact_email") else "")]
                st.markdown("  \n".join(lines), unsafe_allow_html=True)
            ed, wd = _domain(a.get("signer_email")), _domain(web)
            with st.container(border=True):
                st.markdown(f"**Signed by** {html.escape(a['signer_name'])}"
                            + (f", {html.escape(a['signer_position'])}" if a.get("signer_position") else "")
                            + f" · **login email** {html.escape(a.get('signer_email') or '')}  \n"
                            f"Octa account: {html.escape(a.get('account_name') or '—')}"
                            + (f" ({html.escape(a['account_affiliation'])})" if a.get("account_affiliation") else "")
                            + f", created {_when(a.get('account_created'))} · signed {html.escape(str(a['signed_at'])[:19].replace('T', ' '))} UTC  \n"
                            f"{'✅' if a.get('agree_terms') else '❌'} agrees to the terms · "
                            f"{'✅' if a.get('read_agreement') else '❌'} has read the agreement · "
                            f"{'✅' if a.get('legal_rep') else '❌'} legal representative · version {html.escape(a.get('agreement_version') or '')}")
                if ed in FREE_MAIL:
                    st.warning(f"The signer uses a personal email address ({ed}). Confirm with the organisation that "
                               f"{a['signer_name']} may sign for it before approving.")
                elif wd and not _same_org(ed, wd):
                    st.warning(f"The email domain ({ed}) is not the website's domain ({wd}). Check that the signer belongs "
                               "to this organisation.")
                elif wd:
                    st.success(f"The login email ({ed}) matches the organisation's website ({wd}).")
            if a["status"] != "pending":
                st.caption(f"{STATUS_TXT.get(a['status'])} {_when(a.get('decided_at'))}"
                           + (f" by {a['decided_by']}" if a.get("decided_by") else "")
                           + (f" · note: {a['decision_note']}" if a.get("decision_note") else ""))
            k = f"oa_al_{a['id']}"
            if a["status"] == "pending":
                note = st.text_input("Note (optional, sent to the signer)", key=k + "_n")
                tell = st.checkbox("Email the signer about the decision", value=True, key=k + "_m")
                try:
                    row = st.container(horizontal=True)
                    b = [row, row]
                except TypeError:
                    b = st.columns([1.6, 1, 3])
                if b[0].button("✅ Approve as Alliance Partner", key=k + "_ok", type="primary"):
                    r = _alliance_call("approve", id=a["id"], note=note)
                    if r:
                        if tell:
                            _alliance_mail(a, True, note)
                        _done(f"{a['org_name']} is now an Alliance Partner. The maps and counters on the websites are updated.")
                if b[1].button("Decline", key=k + "_no"):
                    r = _alliance_call("reject", id=a["id"], note=note)
                    if r:
                        if tell:
                            _alliance_mail(a, False, note)
                        _done(f"The application of {a['org_name']} was declined.")
            elif st.button("↩️ Undo the decision", key=k + "_undo",
                           help="Back to waiting. An approved organisation stops being an Alliance Partner."):
                if _alliance_call("undo", id=a["id"]):
                    _done(f"The application of {a['org_name']} is waiting again.")


def _alliance_mail(a: dict, approved: bool, note: str = ""):
    """Tell the signer about the decision (best effort; the decision is already saved)."""
    try:
        from . import mail
        if not (mail.enabled() and a.get("signer_email")):
            return
        org, name = html.escape(a["org_name"]), html.escape(a["signer_name"])
        extra = [f"Note from CloudEARTHi: {html.escape(note)}"] if note else []
        if approved:
            mail.send(a["signer_email"], f"Welcome to the CloudEARTHi Alliance: {a['org_name']}",
                      [f"Dear {name},", f"the Founder Fellows of the CloudEARTHi Steering Council have approved the "
                       f"application of <b>{org}</b>. Your organisation is now an <b>Alliance Partner</b> and a member of the "
                       "Partners Forum.", *extra, "Thank you for joining the CloudEARTHi Alliance."],
                      button=("See the Partners Forum", "https://cloudearthi.com/partners_forum/"))
        else:
            mail.send(a["signer_email"], f"Your CloudEARTHi Alliance application: {a['org_name']}",
                      [f"Dear {name},", f"thank you for your interest in the CloudEARTHi Alliance. We could not approve the "
                       f"application of <b>{org}</b> at this time.", *extra,
                       "If you have questions, please contact us."],
                      button=("Contact CloudEARTHi", "https://cloudearthi.com/contact/"))
    except Exception:  # noqa: BLE001
        pass


# ------------------------------------------------------------------------------------------------ CloudEARTHi Fellows
FELLOW_TYPES = ["Founder", "Honorary", "Fellow", "None"]
FELLOW_TXT = {"Founder": "Founder Fellow", "Honorary": "Honorary Fellow", "Fellow": "Fellow", "None": "Not a Fellow"}
FELLOWS_PAGE = "https://cloudearthi.com/cloudearthi_fellows/"
ORG_TYPES = {"HEI": "Higher education / research", "Business": "Business", "NGO": "NGO",
             "Governmental": "Governmental / public", "Individual": "Individual (not affiliated)"}


def _fellows_call(action: str, **payload) -> dict | None:
    try:
        r = client.fellows(_token(), action=action, **payload)
    except client.OctaError as e:
        st.error(str(e))
        return None
    except Exception:  # noqa: BLE001 - the fellows tab must never break the admin centre
        st.error("The CloudEARTHi Fellows could not be loaded.")
        return None
    if not r or not r.get("ok"):
        st.error((r or {}).get("error") or "The Octa database did not answer.")
        return None
    return r


def _recent(rows: list[dict], days: int) -> int:
    since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
    n = 0
    for r in rows:
        try:
            if dt.datetime.fromisoformat(str(r["at"]).replace("Z", "+00:00")) >= since:
                n += 1
        except (KeyError, ValueError):
            pass
    return n


def _fellows(data: dict):
    if not data:
        return
    fellows, recent, invites = data.get("fellows", []), data.get("recent", []), data.get("invites", [])
    st.caption("People accept their fellowship on the hidden invitation pages of cloudearthi.com. Everything happens at "
               "once, with no approval: their CloudEARTHi MOOC account, the fellowship, the certificate and badge (emailed by "
               f"MOOC Studio), the CloudEARTHi newsletter (part of their consent), and their card on the [Fellows page]({FELLOWS_PAGE}) "
               "if they chose to show it. Here you see who accepted, and can change or withdraw a fellowship.")

    st.markdown("##### Invitation pages")
    st.caption("Send these links by email or LinkedIn. Each link gives only its own level. Switch a page off to stop "
               "new acceptances (the page then says the link is no longer valid).")
    for i in invites:
        c = st.columns([2.2, 4, 1.2, 1.4], vertical_alignment="center")
        c[0].markdown(f"**{html.escape(i['label'])}**  \n{'🟢 open' if i['active'] else '⚪ switched off'} · "
                      f"{i['accepted']} accepted")
        c[1].code(i.get("url") or "", language=None)
        c[2].link_button("Open", i.get("url") or FELLOWS_PAGE, use_container_width=True)
        if c[3].button("Switch off" if i["active"] else "Switch on", key=f"fi_{i['level']}", use_container_width=True):
            if _fellows_call("invite", level=i["level"], label=i["label"], active=not i["active"]):
                _done(f"{i['label']} switched {'off' if i['active'] else 'on'}.")

    st.markdown(f"##### Accepted on the invitation pages ({len(recent)})")
    if recent:
        df = pd.DataFrame([{
            "When": _when(r["at"]), "Name": r.get("name") or "", "Email": r["email"],
            "Level": FELLOW_TXT.get(r["level"], r["level"]),
            "Card": "🌐 public" if r["visibility"] == "public" else "🔒 private",
            "Organisation type": ORG_TYPES.get(r.get("org_type") or "", r.get("org_type") or ""),
            "Account": "new" if r["new_account"] else "existing", "Newsletter": "✅" if r["newsletter"] else "",
            "Awards issued": r["awards"]} for r in recent])
        st.dataframe(df, hide_index=True, use_container_width=True)
    else:
        st.info("Nobody has accepted on the invitation pages yet.")

    st.markdown(f"##### All Fellows ({len(fellows)})")
    if fellows:
        df = pd.DataFrame([{
            "Name": f["name"] or f["username"], "Fellowship": FELLOW_TXT.get(f["fellowship"], f["fellowship"]),
            "Card": "🌐 public" if f["public"] else "🔒 private", "Photo": "✅" if f["photo"] else "",
            "Organisation": f.get("affiliation") or "", "Country": f.get("country") or "",
            "Certificate + badge": f["awards"], "Award email": f.get("email_state") or "",
            "Accepted online": _when(f["accepted_at"]) if f.get("accepted_at") else "",
            "Signed in": "✅" if f["signed_in"] else "", "Email": f["email"]} for f in fellows])
        st.dataframe(df, hide_index=True, use_container_width=True)
    st.caption("Award email: pending = MOOC Studio sends it within minutes · sent · failed (see People → Email in "
               "MOOC Studio).")

    with st.expander("✏️ Change or withdraw a fellowship"):
        if not fellows:
            st.caption("No Fellows yet. To make someone a Fellow, send them an invitation link.")
            return
        names = {f["id"]: f"{f['name'] or f['username']} · {f['email']}" for f in fellows}
        uid = st.selectbox("Person", list(names), format_func=names.get, key="fel_who")
        f = next(x for x in fellows if x["id"] == uid)
        a, b = st.columns(2)
        lvl = a.selectbox("Fellowship", FELLOW_TYPES, index=FELLOW_TYPES.index(f["fellowship"]),
                          format_func=FELLOW_TXT.get, key=f"fel_lvl_{uid}")
        pub = b.checkbox("Show the profile card on the Fellows page", value=bool(f["public"]),
                         disabled=lvl == "None", key=f"fel_pub_{uid}",
                         help="Only with the person's consent. They can change it themselves under 👤 My profile.")
        revoke = False
        if lvl == "None":
            revoke = st.checkbox("Also withdraw their Fellowship certificate and badge", key=f"fel_rev_{uid}",
                                 help="The award pages then say the award was withdrawn.")
            st.warning("Withdrawing removes the card from the Fellows page. The account itself stays.")
        if st.button("Save", type="primary", key=f"fel_save_{uid}"):
            r = _fellows_call("set", user_id=uid, fellowship=lvl, public=bool(pub) and lvl != "None",
                              revoke_awards=revoke)
            if r:
                extra = f" {r['revoked']} award(s) withdrawn." if r.get("revoked") else ""
                _done(f"Saved: {f['name'] or f['username']} is now {FELLOW_TXT[lvl].lower()}.{extra}")
