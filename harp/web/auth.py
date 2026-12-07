"""Who is asking, and what they may do. Fail closed throughout.

Console: IAP. The signed `X-Goog-IAP-JWT-Assertion` header is verified
against IAP's public keys and the service's audience. The plain email header
is never trusted (Landing's rule).

Portal: TraceMark's own sign-in, used as it is. The page signs in with the
Firebase web SDK; the server verifies the Firebase ID token (kept in a
cookie) for the configured identity project, then checks its own list.

Local development only: `HARP_WEB_LOCAL_USER` stands in for a signed-in
person. It is ignored on Cloud Run.
"""

from __future__ import annotations

from dataclasses import dataclass

IAP_CERTS = "https://www.gstatic.com/iap/verify/public_key"   # PEM: needs only cryptography, not pyjwt
IAP_ISSUER = "https://cloud.google.com/iap"
SESSION_COOKIE = "harp_session"


class Refused(Exception):
    """Not signed in, or not allowed. Always ends in 401 or 403."""


class Unverified(Refused):
    """No sign-in, or one that did not verify - most often an ID token past
    its hour. The sign-in page can renew it without a click; a person who is
    signed in but not on the list is a plain Refused instead."""


@dataclass
class Person:
    email: str
    role: str                   # admin | viewer | client | ngis
    provider: str = ""

    @property
    def can_change(self) -> bool:
        return self.role in ("admin",)

    @property
    def is_ngis(self) -> bool:
        return self.role in ("admin", "viewer", "ngis")


def _domain(email: str) -> str:
    return email.rsplit("@", 1)[-1] if "@" in email else ""


# ───────────────────────────── console ─────────────────────────────────────

def console_role(email: str, cfg) -> str:
    email = (email or "").strip().lower()
    if not email:
        return ""
    if email in cfg.admins:
        return "admin"
    if email in cfg.viewers or _domain(email) in cfg.viewer_domains:
        return "viewer"
    return ""


def verify_iap(token: str, audience: str, verifier=None) -> str:
    """The email in a verified IAP assertion, or Refused."""
    if not token or not audience:
        raise Refused("no IAP identity")
    if verifier is None:
        from google.auth.transport import requests as ga_requests
        from google.oauth2 import id_token

        def verifier(tok, aud):
            return id_token.verify_token(tok, ga_requests.Request(),
                                         audience=aud, certs_url=IAP_CERTS)
    try:
        claims = verifier(token, audience)
    except Exception as exc:
        raise Refused("IAP assertion did not verify: {}".format(exc))
    if claims.get("iss") != IAP_ISSUER or not claims.get("email"):
        raise Refused("IAP assertion is not from IAP")
    return str(claims["email"]).lower()


def console_person(headers, cfg, verifier=None) -> Person:
    if cfg.local_user and not cfg.on_cloud_run:
        email = cfg.local_user.lower()
    else:
        email = verify_iap(headers.get("x-goog-iap-jwt-assertion", ""),
                           cfg.iap_audience, verifier)
    role = console_role(email, cfg)
    if not role:
        raise Refused("{} is not on the console's lists".format(email))
    return Person(email, role, "iap")


# ───────────────────────────── portal ──────────────────────────────────────

def portal_role(email: str, cfg) -> str:
    email = (email or "").strip().lower()
    if not email:
        return ""
    if email in cfg.admins or email in cfg.viewers or \
            _domain(email) in cfg.viewer_domains:
        return "ngis"                       # NGIS, for support
    if email in cfg.portal_allowed or _domain(email) in cfg.portal_domains:
        return "client"
    return ""


def verify_firebase(token: str, project: str, verifier=None) -> dict:
    if not token or not project:
        raise Unverified("not signed in")
    if verifier is None:
        from google.auth.transport import requests as ga_requests
        from google.oauth2 import id_token

        def verifier(tok, aud):
            return id_token.verify_firebase_token(tok, ga_requests.Request(),
                                                  audience=aud)
    try:
        claims = verifier(token, project)
    except Exception as exc:
        raise Unverified("sign-in did not verify: {}".format(exc))
    if not claims or claims.get("aud") != project:
        raise Unverified("sign-in is for another project")
    return claims


def portal_person(cookies, cfg, verifier=None) -> Person:
    if cfg.local_user and not cfg.on_cloud_run:
        email, provider = cfg.local_user.lower(), "local"
    else:
        claims = verify_firebase(cookies.get(SESSION_COOKIE, ""),
                                 cfg.identity_project, verifier)
        email = str(claims.get("email") or "").lower()
        provider = str((claims.get("firebase") or {}).get(
            "sign_in_provider", ""))
        tenant = str((claims.get("firebase") or {}).get("tenant", "") or "")
        if (getattr(cfg, "auth_tenant", "") or "") != tenant:
            raise Refused("sign-in is for another tenant")
        if cfg.providers and provider not in cfg.providers:
            raise Refused("sign in with {}".format(" or ".join(cfg.providers)))
    role = portal_role(email, cfg)
    if not role:
        raise Refused("{} does not have access to this portal".format(
            email or "This account"))
    return Person(email, role, provider)
