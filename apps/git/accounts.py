"""git — the ACCOUNT plane: every git account is an instance in the credential plane.

The design is the platform's, not this app's (context/dgo/platform-service-contract.md §1): a
connection is an account, and the vault — `platform-base/connections` — is the ONE copy of it. This
module is the only place that talks to that vault, so "where does a token live" has exactly one
answer in this app: not here.

A PROTOCOL IS capability + auth method (§0), and nowhere is that truer than git: "GitHub" is not one
credential, it is four, and they differ in what they can do, how long they live and who can grant
them. So each one is its own protocol, which is also what makes the account bar truthful:

    git_github_pat             classic PAT                  long-lived, user-scoped
    git_github_fine_grained    fine-grained PAT             per-repo permissions
    git_github_app             GitHub App installation      minted hourly, no user, org-grantable
    git_github_oauth           OAuth (refreshable)          expires, refreshed from the vault
    git_gitlab_pat             personal access token        scope `api`
    git_gitlab_group_token     group access token           one group + its subgroups
    git_gitlab_project_token   project access token         one project, a bot user
    git_gitlab_oauth           OAuth (refreshable)          expires, refreshed from the vault
    git_gitlab_deploy_token    deploy token                 CODE ONLY — no API at all
    git_generic_token          any other HTTPS git host     CODE ONLY — Gitea, Bitbucket, Azure…

What the vault stores per instance is the DURABLE half of each: a token, or an App's `app_id` +
`private_key` + `installation_id`, or an OAuth pair with its refresh token. What it never stores is a
minted token that will be dead in an hour — `credentials.py` holds those in memory and re-mints them.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path

import httpx

log = logging.getLogger("git.accounts")

CONNECTIONS_URL = os.environ.get("CONNECTIONS_URL", "http://connections:8990").rstrip("/")
STATE_DIR = Path(os.environ.get("GIT_STATE_DIR", "/data"))
PROBE_TTL = float(os.environ.get("GIT_PROBE_TTL", "60"))
_VT = 10.0          # the vault is in-network; a slow reply is a broken reply

# protocol → (provider, kind). The auth METHOD is the protocol, exactly as `drive_google_oauth` and
# `drive_local` are two protocols for one capability.
PROTOCOLS: dict[str, tuple[str, str]] = {
    "git_github_pat": ("github", "pat"),
    "git_github_fine_grained": ("github", "fine_grained"),
    "git_github_app": ("github", "app"),
    "git_github_oauth": ("github", "oauth"),
    "git_gitlab_pat": ("gitlab", "pat"),
    "git_gitlab_group_token": ("gitlab", "group_token"),
    "git_gitlab_project_token": ("gitlab", "project_token"),
    "git_gitlab_oauth": ("gitlab", "oauth"),
    "git_gitlab_deploy_token": ("gitlab", "deploy_token"),
    "git_generic_token": ("generic", "generic_token"),
    # The office's OWN forge — a provider like any other, deliberately: local repositories and the
    # mirrors of external ones are driven through the same op surface, so `createRepo` on this
    # account creates a real repository in the local forge and every other op (issues, PR, releases,
    # files) acts on it too. See adapters/forge.py and mirrors.py.
    "git_forge_local": ("forgejo", "pat"),
    # The first spelling this app used was provider-level, not method-level. Kept resolvable so an
    # account created before the split keeps working; new accounts always carry the auth method.
    "git_github_token": ("github", "pat"),
    "git_gitlab_token": ("gitlab", "pat"),
}
# What this service ADVERTISES and OWNS — the legacy aliases are accepted, never offered.
OWNED_PROTOCOLS = [p for p, (_prov, kind) in PROTOCOLS.items()
                   if p not in ("git_github_token", "git_gitlab_token")]


def provider_kind(protocol: str) -> tuple[str, str]:
    return PROTOCOLS.get(protocol or "", ("", ""))


def protocol_of(provider: str, kind: str) -> str:
    """The canonical protocol for a (provider, method) pair — the modern spelling, always."""
    for proto, (prov, k) in PROTOCOLS.items():
        if prov == provider and k == kind and proto not in ("git_github_token", "git_gitlab_token"):
            return proto
    return ""


# ── the provider catalogue: the owner picks a PROVIDER, the method follows (§4b) ─────────────────
# Every word a person reads here has its English twin beside it (`name_en`, `description_en`, `label_en`,
# `can_en`, `explain_en`) for the screen shown in an English office (DGO-3313); ids and kinds are data.
def _pat_fields(host_label: str, host_placeholder: str, host_label_en: str) -> list[dict]:
    return [
        {"name": "token", "label": "טוקן", "label_en": "Token", "type": "password", "required": True, "dir": "ltr"},
        {"name": "host", "label": f"מארח ({host_label})", "label_en": f"Host ({host_label_en})", "type": "text",
         "placeholder": host_placeholder, "dir": "ltr"},
        {"name": "namespace", "label": "ארגון/משתמש כברירת מחדל", "label_en": "Default organization/user",
         "type": "text", "dir": "ltr"},
    ]


PROVIDERS = [
    {
        # First in the catalogue because it is the office's own: no wizard, no token typed by a
        # person, no external account. apps/git/hooks/prepare mints its credential on enable (an
        # admin user + an access token in the local forge → the vault), which is why `explain` below
        # reads as a RECOVERY procedure rather than a shopping list.
        "id": "forgejo",
        "name": "הפורג' המקומי (Forgejo)", "name_en": "The local forge (Forgejo)",
        "icon": "git-branch",
        "description": "ספריית הקוד של הלשכה — מאגרים מקומיים, ומראות של מאגרים מספקים חיצוניים.",
        "description_en": "The office's code library — local repositories, and mirrors of repositories "
                          "from outside providers.",
        "auth_methods": [
            {
                "id": "pat", "kind": "pat", "protocol": protocol_of("forgejo", "pat"),
                "label": "טוקן של הפורג'", "label_en": "Forge token", "recommended": True,
                "needs": ["token"], "optional": ["base_url", "username"],
                "can": "מאגרים מקומיים, issues, PR, releases, קבצים ודחיפת קוד — בפורג' של הלשכה.",
                "can_en": "Local repositories, issues, PRs, releases, files and pushing code — in the office's forge.",
                "explain": "החשבון הזה נוצר על ידי הלשכה עצמה בזמן ההרמה (apps/git/hooks/prepare): "
                           "משתמש admin בפורג' וטוקן גישה שנשמר בוולט, ואין מה להקליד כאן. אם הטוקן "
                           "אבד — הנפק טוקן בפורג' (Settings → Applications → Generate New Token "
                           "עם הרשאות repository ו-admin) והדבק אותו כאן, או הרץ שוב את ה-hook.",
                "explain_en": "The office made this account itself when it was set up (apps/git/hooks/prepare): an "
                              "admin user in the forge and an access token kept in the vault, so there is nothing "
                              "to type here. If the token is lost, issue one in the forge (Settings → Applications "
                              "→ Generate New Token with repository and admin permissions) and paste it here, or "
                              "run the hook again.",
                "fields": [
                    {"name": "token", "label": "טוקן", "label_en": "Token", "type": "password", "required": True,
                     "dir": "ltr"},
                    {"name": "base_url", "label": "כתובת הפורג' (ריק = הפורג' של הלשכה)",
                     "label_en": "Forge address (empty = the office's forge)",
                     "type": "text", "placeholder": "http://forge:3000", "dir": "ltr"},
                    {"name": "username", "label": "שם המשתמש בפורג'", "label_en": "Username in the forge",
                     "type": "text", "placeholder": "office", "dir": "ltr"},
                ],
            },
        ],
    },
    {
        "id": "github",
        "name": "GitHub",
        "icon": "git-branch",
        "description": "github.com או GitHub Enterprise Server (self-managed).",
        "description_en": "github.com or GitHub Enterprise Server (self-managed).",
        "auth_methods": [
            {
                "id": "pat", "kind": "pat", "protocol": protocol_of("github", "pat"),
                "label": "טוקן אישי קלאסי (PAT)", "label_en": "Classic personal token (PAT)", "recommended": True,
                "needs": ["token"],
                "fields": _pat_fields("GitHub Enterprise בלבד", "github.example.com", "GitHub Enterprise only"),
                "can": "מאגרים, issues, PR, releases, קבצים ודחיפת קוד — בשם החשבון.",
                "can_en": "Repositories, issues, PRs, releases, files and pushing code — as the account.",
                "explain": "GitHub → Settings → Developer settings → Tokens (classic). סמן repo "
                           "(ו-delete_repo רק אם תרצה למחוק מאגרים, ו-workflow אם תדחוף שינויי "
                           "GitHub Actions).",
                "explain_en": "GitHub → Settings → Developer settings → Tokens (classic). Tick repo "
                              "(and delete_repo only to delete repositories, and workflow to push GitHub "
                              "Actions changes).",
                "help_url": "https://github.com/settings/tokens",
            },
            {
                "id": "fine_grained", "kind": "fine_grained",
                "protocol": protocol_of("github", "fine_grained"),
                "label": "טוקן fine-grained", "label_en": "Fine-grained token",
                "needs": ["token"],
                "fields": _pat_fields("GitHub Enterprise בלבד", "github.example.com", "GitHub Enterprise only"),
                "can": "אותן פעולות, בהרשאה מצומצמת לכל מאגר בנפרד.",
                "can_en": "The same actions, with narrow permissions for each repository.",
                "explain": "בחר את המאגרים ואת ההרשאות: Contents (קבצים/ענפים/releases), Issues, "
                           "Pull requests, ו-Administration אם תרצה ליצור מאגר. חלק מה-endpoints "
                           "אינם נתמכים בטוקן כזה, והארגון יכול לחסום אותו.",
                "explain_en": "Choose the repositories and the permissions: Contents (files/branches/releases), "
                              "Issues, Pull requests, and Administration to create a repository. Some endpoints "
                              "do not accept such a token, and an organization can block it.",
                "help_url": "https://github.com/settings/personal-access-tokens",
            },
            {
                "id": "app", "kind": "app", "protocol": protocol_of("github", "app"),
                "label": "GitHub App (התקנה)", "label_en": "GitHub App (installation)",
                "needs": ["app_id", "private_key"], "optional": ["installation_id"],
                "can": "כל פעולת API שההתקנה הורשתה לה; טוקן ההתקנה מונפק ומתחדש אוטומטית.",
                "can_en": "Any API action the installation permits; its token is issued and renewed automatically.",
                "explain": "הדרך הנקייה: ה-App מותקן על מאגרים נבחרים ומנפיק לעצמו טוקן בן שעה, בלי "
                           "טוקן אישי שיכול לדלוף. GitHub → Settings → Developer settings → GitHub "
                           "Apps → New, ואז Generate a private key. הרשאות מומלצות: Contents, "
                           "Issues, Pull requests, ו-Administration אם תרצה יצירת מאגרים. המפתח "
                           "נשמר בוולט ואינו יוצא ממנו.",
                "explain_en": "The clean way: the App is installed on chosen repositories and issues itself a "
                              "one-hour token, with no personal token that could leak. GitHub → Settings → "
                              "Developer settings → GitHub Apps → New, then Generate a private key. Suggested "
                              "permissions: Contents, Issues, Pull requests, and Administration to create "
                              "repositories. The key is kept in the vault and never leaves it.",
                "help_url": "https://github.com/settings/apps",
                "fields": [
                    {"name": "app_id", "label": "App ID", "type": "text", "required": True,
                     "dir": "ltr"},
                    {"name": "private_key", "label": "Private key (PEM)", "type": "textarea",
                     "required": True, "dir": "ltr",
                     "placeholder": "-----BEGIN RSA PRIVATE KEY-----"},
                    {"name": "installation_id", "label": "Installation ID (ריק = ההתקנה הראשונה)",
                     "label_en": "Installation ID (empty = the first installation)",
                     "type": "text", "dir": "ltr"},
                    {"name": "host", "label": "מארח (GitHub Enterprise בלבד)", "label_en": "Host (GitHub Enterprise only)",
                     "type": "text", "placeholder": "github.example.com", "dir": "ltr"},
                    {"name": "namespace", "label": "ארגון כברירת מחדל", "label_en": "Default organization",
                     "type": "text", "dir": "ltr"},
                ],
            },
            {
                "id": "oauth", "kind": "oauth", "protocol": protocol_of("github", "oauth"),
                "label": "OAuth (יישום OAuth)", "label_en": "OAuth (an OAuth app)",
                "needs": ["token"], "optional": ["refresh_token", "client_id", "client_secret"],
                "can": "כמו טוקן אישי, בזהות יישום ה-OAuth והמשתמש שאישר אותו.",
                "can_en": "Like a personal token, as the OAuth app and the user who approved it.",
                "explain": "טוקן של OAuth App. אם הפעלת תפוגת טוקנים ב-GitHub — הדבק גם "
                           "refresh_token, client_id ו-client_secret, והטוקן יחודש אוטומטית "
                           "והחידוש יישמר חזרה בוולט.",
                "explain_en": "An OAuth App's token. If token expiry is on in GitHub, also paste refresh_token, "
                              "client_id and client_secret: the token is then renewed automatically and the "
                              "renewal is saved back in the vault.",
                "help_url": "https://github.com/settings/developers",
                "fields": [
                    {"name": "token", "label": "Access token", "type": "password", "required": True,
                     "dir": "ltr"},
                    {"name": "refresh_token", "label": "Refresh token", "type": "password",
                     "dir": "ltr"},
                    {"name": "client_id", "label": "Client ID", "type": "text", "dir": "ltr"},
                    {"name": "client_secret", "label": "Client secret", "type": "password",
                     "dir": "ltr"},
                    {"name": "host", "label": "מארח (Enterprise בלבד)", "label_en": "Host (Enterprise only)",
                     "type": "text", "dir": "ltr"},
                ],
            },
        ],
    },
    {
        "id": "gitlab",
        "name": "GitLab",
        "icon": "git-branch",
        "description": "gitlab.com או GitLab self-managed.",
        "description_en": "gitlab.com or self-managed GitLab.",
        "auth_methods": [
            {
                "id": "pat", "kind": "pat", "protocol": protocol_of("gitlab", "pat"),
                "label": "טוקן אישי (PAT)", "label_en": "Personal token (PAT)", "recommended": True,
                "needs": ["token"],
                "fields": _pat_fields("self-managed בלבד", "gitlab.example.com", "self-managed only"),
                "can": "מאגרים, issues, MR, releases, קבצים ודחיפת קוד.",
                "can_en": "Repositories, issues, MRs, releases, files and pushing code.",
                "explain": "GitLab → Preferences → Access tokens עם scope api (read_api לבדו אינו "
                           "מספיק לכתיבה, ו-write_repository אינו מאמת את ה-API).",
                "explain_en": "GitLab → Preferences → Access tokens with the api scope (read_api alone cannot "
                              "write, and write_repository does not authenticate the API).",
                "help_url": "https://gitlab.com/-/user_settings/personal_access_tokens",
            },
            {
                "id": "group_token", "kind": "group_token",
                "protocol": protocol_of("gitlab", "group_token"),
                "label": "טוקן קבוצה (group access token)", "label_en": "Group access token",
                "needs": ["token"],
                "fields": _pat_fields("self-managed בלבד", "gitlab.example.com", "self-managed only"),
                "can": "כל הפרויקטים בקבוצה ובקבוצות המשנה שלה.",
                "can_en": "Every project in the group and its subgroups.",
                "explain": "נוצר בהגדרות הקבוצה (Settings → Access tokens), גם הוא עם scope api. "
                           "החשבון יוצג כ-bot של הקבוצה.",
                "explain_en": "Made in the group's settings (Settings → Access tokens), also with the api scope. "
                              "The account shows as the group's bot.",
                "help_url": "https://docs.gitlab.com/user/group/settings/group_access_tokens/",
            },
            {
                "id": "project_token", "kind": "project_token",
                "protocol": protocol_of("gitlab", "project_token"),
                "label": "טוקן פרויקט (project access token)", "label_en": "Project access token",
                "needs": ["token"],
                "fields": _pat_fields("self-managed בלבד", "gitlab.example.com", "self-managed only"),
                "can": "הפרויקט הזה בלבד — קוד, issues, MR ו-releases בו.",
                "can_en": "This project only — its code, issues, MRs and releases.",
                "explain": "מוגבל לפרויקט אחד מעצם הגדרתו: אינו יכול ליצור פרויקטים ואינו רואה "
                           "אחרים, ומופיע כ-bot. אם צריך יצירת מאגרים — זה לא הכלי.",
                "explain_en": "Limited to one project by design: it cannot create projects or see others, and it "
                              "shows as a bot. If repositories must be created, this is not the tool.",
                "help_url": "https://docs.gitlab.com/user/project/settings/project_access_tokens/",
            },
            {
                "id": "oauth", "kind": "oauth", "protocol": protocol_of("gitlab", "oauth"),
                "label": "OAuth (יישום GitLab)", "label_en": "OAuth (a GitLab application)",
                "needs": ["token"], "optional": ["refresh_token", "client_id", "client_secret"],
                "can": "כמו טוקן אישי, בזהות היישום והמשתמש.",
                "can_en": "Like a personal token, as the application and the user.",
                "explain": "טוקן OAuth עם refresh_token, client_id ו-client_secret — הטוקן יחודש "
                           "אוטומטית לפני שיפוג, והחידוש נשמר חזרה בוולט.",
                "explain_en": "An OAuth token with refresh_token, client_id and client_secret — the token is "
                              "renewed automatically before it expires, and the renewal is saved back in the vault.",
                "help_url": "https://gitlab.com/-/user_settings/applications",
                "fields": [
                    {"name": "token", "label": "Access token", "type": "password", "required": True,
                     "dir": "ltr"},
                    {"name": "refresh_token", "label": "Refresh token", "type": "password",
                     "dir": "ltr"},
                    {"name": "client_id", "label": "Application ID", "type": "text", "dir": "ltr"},
                    {"name": "client_secret", "label": "Secret", "type": "password", "dir": "ltr"},
                    {"name": "host", "label": "מארח (self-managed בלבד)", "label_en": "Host (self-managed only)",
                     "type": "text", "dir": "ltr"},
                ],
            },
            {
                "id": "deploy_token", "kind": "deploy_token",
                "protocol": protocol_of("gitlab", "deploy_token"),
                "label": "Deploy token (קוד בלבד)", "label_en": "Deploy token (code only)",
                "needs": ["username", "token"], "optional": ["namespace"],
                "can": "clone ו-push לפי הרשאת ה-token — בלי API.",
                "can_en": "Clone and push as the token allows — no API.",
                "explain": "נוצר בפרויקט/קבוצה (Settings → Repository → Deploy tokens) ונועד ל-clone "
                           "ו-push בלבד. החשבון הזה לא יציע issues או MR. שים את נתיב הפרויקט "
                           "בשדה ה-namespace (למשל group/project).",
                "explain_en": "Made in a project or group (Settings → Repository → Deploy tokens), for clone and "
                              "push only. This account offers no issues or MRs. Put the project's path in the "
                              "namespace field (for example group/project).",
                "help_url": "https://docs.gitlab.com/user/project/deploy_tokens/",
                "fields": [
                    {"name": "username", "label": "Deploy token username", "type": "text",
                     "required": True, "dir": "ltr"},
                    {"name": "token", "label": "Deploy token", "type": "password", "required": True,
                     "dir": "ltr"},
                    {"name": "namespace", "label": "נתיב הפרויקט", "label_en": "Project path", "type": "text",
                     "dir": "ltr", "placeholder": "group/project"},
                    {"name": "host", "label": "מארח (self-managed בלבד)", "label_en": "Host (self-managed only)",
                     "type": "text", "dir": "ltr"},
                ],
            },
        ],
    },
    {
        "id": "generic",
        "name": "מארח Git אחר", "name_en": "Another Git host",
        "icon": "git-branch",
        "description": "Gitea/Forgejo, Bitbucket, Azure DevOps — כל מארח Git ב-HTTPS.",
        "description_en": "Gitea/Forgejo, Bitbucket, Azure DevOps — any Git host over HTTPS.",
        "auth_methods": [
            {
                "id": "generic_token", "kind": "generic_token",
                "protocol": protocol_of("generic", "generic_token"),
                "label": "טוקן / סיסמת יישום (קוד בלבד)", "label_en": "Token / app password (code only)",
                "needs": ["host", "token"], "optional": ["username"],
                "can": "clone ו-push בלבד.",
                "can_en": "Clone and push only.",
                "explain": "המארח, שם המשתמש (או oauth2 / x-token לפי המארח) והטוקן. clone ו-push "
                           "עובדים במלואם; פעולות API (issues/PR/releases) אינן נתמכות למארח כללי, "
                           "כי לכל אחד יש API אחר.",
                "explain_en": "The host, the username (or oauth2 / x-token, as the host wants) and the token. "
                              "clone and push work fully; API actions (issues/PRs/releases) are not supported for "
                              "a general host, since each has its own API.",
                "fields": [
                    {"name": "host", "label": "מארח", "label_en": "Host", "type": "text", "required": True,
                     "placeholder": "git.example.com", "dir": "ltr"},
                    {"name": "username", "label": "שם משתמש (לפי המארח)", "label_en": "Username (as the host wants)",
                     "type": "text", "placeholder": "oauth2", "dir": "ltr"},
                    {"name": "token", "label": "טוקן / סיסמה", "label_en": "Token / password", "type": "password",
                     "required": True, "dir": "ltr"},
                ],
            },
        ],
    },
]


def provider_entry(provider: str) -> dict | None:
    return next((p for p in PROVIDERS if p["id"] == provider), None)


def auth_method(provider: str, method: str) -> dict | None:
    p = provider_entry(provider) or {}
    return next((m for m in (p.get("auth_methods") or []) if m["id"] == method), None)


def method_for_kind(provider: str, kind: str) -> dict | None:
    p = provider_entry(provider) or {}
    return next((m for m in (p.get("auth_methods") or []) if m.get("kind") == kind), None)


OT = httpx.Timeout(_VT)


# ── the vault ────────────────────────────────────────────────────────────────────────────────────
def _vault_error(e: Exception) -> str:
    return "שירות החיבורים אינו זמין"


def vault_list() -> tuple[list[dict], str | None]:
    """(instances of OUR protocols, error).

    The error is returned rather than folded into an empty list on purpose: "the vault is down" and
    "no git account is connected" look identical in a list, and only one of them is a reason to tell
    the owner to connect an account. Same lesson as computers' vault_list.
    """
    try:
        with httpx.Client(timeout=OT) as c:
            r = c.get(f"{CONNECTIONS_URL}/api/instances")
        r.raise_for_status()
        insts = list((r.json() or {}).get("instances", []))
        return [i for i in insts if i.get("protocol") in PROTOCOLS], None
    except (httpx.HTTPError, ValueError) as e:
        return [], _vault_error(e)


# Every git request through the proxy resolves its account, and every resolve asked the vault: one push or fetch
# is two to four requests, so the vault answered this app 105 times in an hour on the HP for ONE token that never
# changed (2026-12-16, DGO-3520; stbl-306: the vault ≤ 1 read a minute at rest). The last answer per instance is
# kept GIT_SECRET_TTL seconds, in memory only. It is dropped on every write this service makes to that instance (a
# refreshed token, a learned installation), when the provider refuses it (proxy.py: a 401/403 upstream), when a
# credential cannot be minted from it (proxy.py), and on «check again» (app.py) — so a token replaced on the Secrets
# page is read on the next git request that fails with the old one. A push reads it no older than a minute (its
# read-only flag), and the webhook drain reads fresh. A vault that did not answer is never kept.
_secret_lock = threading.Lock()
_secret_cache: dict[str, tuple[float, dict]] = {}
_SECRET_TTL = max(0.0, float(os.environ.get("GIT_SECRET_TTL", "3600") or 3600))
_secret_gen = [0]                                         # moved by every forget: an answer it overtook is not kept


def vault_secret(cid: str, max_age: float | None = None) -> dict | None:
    """The instance's secret, the kept answer when it is younger than `max_age` (default GIT_SECRET_TTL; 0: asked
    now). A caller whose answer must follow an edit made OUTSIDE this service sooner says so (a push's read-only
    flag, the webhook drain's secrets)."""
    now = time.time()
    with _secret_lock:
        hit = _secret_cache.get(cid)
        gen = _secret_gen[0]
    if hit and now - hit[0] < (_SECRET_TTL if max_age is None else max_age):
        return dict(hit[1])
    try:
        with httpx.Client(timeout=OT) as c:
            r = c.get(f"{CONNECTIONS_URL}/api/instances/{cid}/secret")
        r.raise_for_status()
        sec = (r.json() or {}).get("secret") or {}
    except (httpx.HTTPError, ValueError) as e:
        log.warning("vault secret for %s unavailable: %s", cid, type(e).__name__)
        return None
    with _secret_lock:
        if _secret_gen[0] == gen:
            _secret_cache[cid] = (now, dict(sec))
    return sec


def forget_secret(cid: str | None = None) -> None:
    """One instance's kept secret (or all of them) is dropped: the next read asks the vault."""
    with _secret_lock:
        _secret_gen[0] += 1
        _secret_cache.pop(cid, None) if cid else _secret_cache.clear()


def vault_add(protocol: str, label: str, secret: dict, account_hint: str | None) -> tuple[dict, int]:
    body: dict = {"protocol": protocol, "label": label, "secret": secret}
    if account_hint:
        body["account_hint"] = account_hint
    try:
        with httpx.Client(timeout=OT) as c:
            r = c.post(f"{CONNECTIONS_URL}/api/instances", json=body)
        return (r.json() if r.content else {}), r.status_code
    except ValueError:
        return {"error": "הוולט החזיר תשובה שאינה JSON"}, 502
    except httpx.HTTPError as e:
        return {"error": _vault_error(e)}, 502


def vault_update_secret(cid: str, secret: dict) -> tuple[dict, int]:
    """Merge-write a secret back (rotated refresh token, learned installation id).

    The vault merges by default, so a refresh that returns only `access_token` cannot drop the
    `refresh_token` it did not mention.
    """
    forget_secret(cid)
    try:
        with httpx.Client(timeout=OT) as c:
            r = c.put(f"{CONNECTIONS_URL}/api/instances/{cid}/secret", json={"secret": secret})
        return (r.json() if r.content else {}), r.status_code
    except ValueError:
        return {"error": "הוולט החזיר תשובה שאינה JSON"}, 502
    except httpx.HTTPError as e:
        return {"error": _vault_error(e)}, 502
    finally:
        forget_secret(cid)            # a read that raced the write is not kept either — a write that timed out may have landed


def vault_delete(cid: str) -> tuple[dict, int]:
    forget_secret(cid)
    try:
        with httpx.Client(timeout=OT) as c:
            r = c.delete(f"{CONNECTIONS_URL}/api/instances/{cid}")
        return (r.json() if r.content else {"ok": r.is_success}), r.status_code
    except ValueError:
        return {"error": "הוולט החזיר תשובה שאינה JSON"}, 502
    except httpx.HTTPError as e:
        return {"error": _vault_error(e)}, 502


# ── the active pointer (the service's own state, and the only thing it keeps) ────────────────────
_active_lock = threading.Lock()
ACTIVE_PATH = STATE_DIR / "active.json"


def active_id() -> str | None:
    try:
        return (json.loads(ACTIVE_PATH.read_text(encoding="utf-8")) or {}).get("active")
    except (OSError, ValueError):
        return None


def set_active(cid: str | None) -> None:
    with _active_lock:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = ACTIVE_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps({"active": cid}, ensure_ascii=False), encoding="utf-8")
        tmp.replace(ACTIVE_PATH)


def resolve(cid: str | None = None, max_age: float | None = None) -> tuple[dict | None, dict | None, str | None]:
    """(instance, secret-with-kind, error) for one account — the named one, or the active one. `max_age`: as
    vault_secret's.

    An explicitly named id that does not exist is an ERROR, never a silent fall-back to the active
    account: acting on the wrong account is the failure mode a fallback produces, and it produces it
    on a write. The `kind` is derived from the PROTOCOL — one source of truth — and injected into the
    secret, so `credentials.py` and the adapters never consult the protocol table themselves.
    """
    insts, err = vault_list()
    if err:
        return None, None, err
    if not insts:
        return None, None, "לא מחובר אף חשבון Git — חבר חשבון במסך „ניהול גרסאות”."
    want = cid or active_id()
    if not want:
        return None, None, "לא נבחר חשבון פעיל — בחר חשבון במסך „ניהול גרסאות”."
    inst = next((i for i in insts if i.get("id") == want), None)
    if not inst:
        return None, None, f"החשבון {want} אינו קיים בוולט."
    sec = vault_secret(want, max_age)
    if sec is None:
        return inst, None, "לא ניתן לקרוא את סוד החשבון מהוולט."
    _provider, kind = provider_kind(inst.get("protocol") or "")
    if kind:
        sec = {**sec, "kind": kind}
    return inst, sec, None


def adapter_for_instance(inst: dict, sec: dict):
    """The adapter for a RESOLVED instance: provider from the protocol, credential from the secret."""
    from adapters import adapter_for
    provider, _kind = provider_kind(inst.get("protocol") or "")
    return adapter_for(provider, sec or {}, inst.get("id"))


# ── probes: a connection is VERIFIED, never merely "added" (§4b) ─────────────────────────────────
_probe_lock = threading.Lock()
_probe_cache: dict[str, tuple[float, dict]] = {}


def probe_instance(inst: dict, secret: dict, max_age: float | None = None) -> dict:
    """{state, reason, login, …} for one account, cached briefly.

    The adapter's `whoami` is the probe: the cheapest call that proves the credential is real, names
    who it belongs to, and reveals what it may do. A 401 is a STATE — "דורש טיפול" — not an exception.

    A code-only credential (a GitLab deploy token, any generic host) has no API to be probed with, and
    saying so is the truth: it is verified by the first clone or push, and the UI says exactly that
    rather than showing a green chip it has not earned.
    """
    from credentials import KINDS, CredentialError
    cid = inst.get("id") or "?"
    provider, kind = provider_kind(inst.get("protocol") or "")
    ttl = PROBE_TTL if max_age is None else max_age
    now = time.time()
    with _probe_lock:
        hit = _probe_cache.get(cid)
    if hit and now - hit[0] < ttl:
        return hit[1]

    if not KINDS.get(kind, {}).get("api"):
        out = {"ok": True, "state": "git_only", "git_only": True, "api_usable": False,
               "reason": None,
               "note": "קוד בלבד (clone/push) — אין API לאימות; יאומת בפעולת ה-git הראשונה.",
               "note_en": "Code only (clone/push) — no API to check it with; it is verified by the first git action."}
        with _probe_lock:
            _probe_cache[cid] = (now, out)
        return out

    out: dict
    try:
        a = adapter_for_instance(inst, secret)
        who = a.whoami()
        out = {"ok": True, "state": "ok", "login": who.get("login"),
               "name": who.get("name"), "scopes": who.get("scopes"),
               "capabilities": who.get("capabilities") or {},
               "auth_kind": who.get("auth_kind"), "expires_in": who.get("expires_in"),
               "api_usable": True, "note": who.get("note"), "note_en": who.get("note_en"),
               "base_url": a.base_url}
    except CredentialError as e:
        out = {"ok": False, "state": "needs_action", "reason": e.he_message,
               "status": e.status, "api_usable": True}
    except Exception as e:                    # a probe NEVER raises: it reports
        status = getattr(e, "status", None)
        out = {"ok": False, "state": "needs_action" if status in (401, 403) else "error",
               "reason": getattr(e, "he_message", None) or str(e), "status": status,
               "api_usable": True}
    with _probe_lock:
        _probe_cache[cid] = (now, out)
    return out


def forget_probe(cid: str | None = None) -> None:
    with _probe_lock:
        _probe_cache.pop(cid, None) if cid else _probe_cache.clear()


def english_label(label: str) -> str:
    """An account's name in English. The office's OWN default name for its forge account (bootstrap.py:
    «פורג' מקומי: <login>») is said in English; a name a person gave is theirs, and stays as they wrote it."""
    own = "פורג' מקומי: "
    if label.startswith(own):
        return "Local forge: " + label[len(own):]
    return label or "Account"


def account_row(inst: dict) -> dict:
    """The console's account-bar row for one instance. State is probed, never assumed."""
    protocol = inst.get("protocol") or ""
    provider, kind = provider_kind(protocol)
    sec = vault_secret(inst.get("id")) or {}
    method = method_for_kind(provider, kind) or {}
    row = {
        "id": inst.get("id"),
        "provider": provider,
        "protocol": protocol,
        "kind": kind,
        "kind_label": method.get("label") or kind,
        "label": inst.get("label") or provider or "חשבון",
        "label_en": english_label(inst.get("label") or provider or ""),
        "account_hint": inst.get("account_hint") or "",
        "host": sec.get("host") or ("github.com" if provider == "github"
                                    else "gitlab.com" if provider == "gitlab" else ""),
        "namespace": sec.get("namespace") or "",
        "readonly": bool(sec.get("readonly")),
        "created_at": inst.get("created_at"),
    }
    row.update(probe_instance(inst, sec))
    return row
