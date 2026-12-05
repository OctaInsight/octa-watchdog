# octa_auth — one Octa account for every Octa Insight app

Copy this folder, unchanged, into every Octa app. The same copy is in KPI Tracker, MOOC Studio, IgneoSuite and Octa
Watchdog; when you change it, copy it to all of them.

```python
from octa_auth import App, require_login, sidebar
APP = App(id="my_app", name="My app", family="cloudearthi", url="https://my-app.streamlit.app/", icon="🧩")
user = require_login(APP)          # login, sign-up, password reset, access check
with st.sidebar:
    sidebar(APP)                   # account box, Octa suite button, 🛡️ Octa admin for admins
```

Register the app once in the Octa_projects database, table `User_apps` (id, name, icon, url, status, access_mode).

## 👤 My profile (every app, nothing to add)

Every signed-in user gets a **👤 My profile** button in the sidebar. It opens a page (in any app, even without
access to that app) where they edit their Octa account: name, position, affiliation, country, ORCID, web page,
LinkedIn, a short biography and a photo. Photos are cropped to a square, resized to 400 × 400 px and compressed to
about 60 KB, then stored in the public Supabase bucket `octa-photos` (upload ticket: `octa_user_photo_ticket`).
Everyone switches **Share my profile online** on or off here (`User_accounts.public_profile`); CloudEARTHi Fellows
(`User_accounts.fellowship` = Founder, Honorary or Fellow, set by admins) then appear in the public Fellows directory. Data: `octa_user_my_profile(token)`, saved with `octa_user_update_profile`.

## 🛡️ Octa admin (every app, nothing to add)

Users whose role is `admin` in `User_accounts` get a **🛡️ Octa admin** button in the sidebar of every app that uses
`require_login` + `sidebar`. It shows the number of open requests and opens a page with:

- **📥 Needs action** — every open request from every Octa app: access requests (give / decline), new accounts
  (activate / suspend), and app-specific requests (MOOC teacher and course-role requests, IgneoSuite deletion
  requests and datasets to review, …) with a button that opens the app where they are handled.
- **👥 Users and access** — every account, which apps it can use, account status; change both.

## How requests reach the inbox

A third tab, **🤝 CloudEARTHi Alliance**, lists the Partnership Agreements signed online on
cloudearthi.com/partnership_agreement (`CE_alliance_applications`). An admin checks the signer (login email vs. the
organisation's website; personal addresses are flagged) and presses **Approve as Alliance Partner** or **Decline**
(optionally emailing the signer). Approving sets the organisation's `CE_partners.tier` to Alliance Partner (or adds a
new organisation), so the alliance maps, lists and counters on the CloudEARTHi websites update by themselves.
**Undo the decision** puts it back to waiting. Database function: `ce_alliance_admin(token, {action: list | approve |
reject | undo, id, note})`.

Everything is in `User_admin_actions` (Octa_projects); see `sql/admin_centre.sql`.

- Access requests, new accounts, MOOC and IgneoSuite requests arrive through database triggers.
- **A new app** that needs an admin's approval for something calls, when the user asks:

  ```python
  from octa_auth import admin
  admin.request(APP.id, "project", f"Approve the project “{title}”", details, ref=str(project_id))
  ```

  and, once an admin has handled it in the app, `admin.resolve(str(project_id), APP.id)` (or the admin presses
  "Mark as done" in the inbox). An app whose requests live in an Octa_projects table can instead add a trigger
  that calls `public.octa_admin_sync(...)`, like the ones in `sql/admin_centre.sql`.
