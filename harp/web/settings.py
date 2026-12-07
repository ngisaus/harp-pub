"""What the pages need to know, from the `cloud:` section of a HARP config.

Access lists, branding words, targets and the portal's sign-in all live in
config, never in code, so a new client is a new config (Landing's rule).
Environment variables set by the deployment override a few values:

    HARP_CONFIG        config name                      (default harmac-dev)
    HARP_STORE         gs://bucket or a folder           (required)
    HARP_JOB           projects/<p>/locations/<r>/jobs/harp  (to start runs)
    HARP_IAP_AUDIENCE  /projects/<number>/locations/<region>/services/<name>
    FIREBASE_API_KEY   the identity project's public web API key
    HARP_WEB_LOCAL_USER  local development only: who you are; ignored on
                       Cloud Run
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass
class Target:
    config: str
    label: str
    app: str = ""
    access: bool = True


@dataclass
class WebConfig:
    config_name: str = "harmac-dev"
    client: str = "Harmac Pacific"
    environment: str = "DEV project"
    timezone: str = "America/Vancouver"
    state_prefix: str = "state"
    admins: list = field(default_factory=list)
    viewer_domains: list = field(default_factory=list)
    viewers: list = field(default_factory=list)
    portal_domains: list = field(default_factory=list)
    portal_allowed: list = field(default_factory=list)
    support_email: str = ""
    identity_project: str = ""
    firebase_api_key: str = ""
    firebase_auth_domain: str = ""
    providers: list = field(default_factory=lambda: ["google.com"])
    microsoft_tenant: str = ""
    # Button names for providers that are not microsoft.com, google.com or
    # password: an OIDC or SAML provider TraceMark set up (oidc.x, saml.x).
    provider_labels: dict = field(default_factory=dict)
    # An Identity Platform tenant, if the identity project uses tenants.
    auth_tenant: str = ""
    identity: str = ""
    recent_days: int = 30
    max_upload_mb: int = 200
    tracemark_url: str = ""
    targets: list = field(default_factory=list)
    export_from: str = "2026-01"
    store: str = ""
    job: str = ""
    iap_audience: str = ""
    local_user: str = ""
    on_cloud_run: bool = False

    def target(self, config: str):
        return next((t for t in self.targets if t.config == config), None)


def _lower(xs) -> list:
    return [str(x).strip().lower() for x in (xs or []) if str(x).strip()]


def from_dict(raw: dict, name: str = "harmac-dev", env=None) -> WebConfig:
    env = os.environ if env is None else env
    c = (raw or {}).get("cloud") or {}
    con, por = c.get("console") or {}, dict(c.get("portal") or {})
    # The portal signs in against one TraceMark identity project, chosen by
    # `identity` (or HARP_PORTAL_IDENTITY) from `identities`; its settings
    # override the portal's own. DEV for testing, PRD for Harmac's people.
    ids = por.get("identities") or {}
    chosen = env.get("HARP_PORTAL_IDENTITY") or por.get("identity") or ""
    if chosen:
        if chosen not in ids:
            raise ValueError("cloud.portal.identity '{}' is not one of {}".format(
                chosen, ", ".join(ids) or "(none)"))
        por.update(ids[chosen])
    targets = [Target(k, str(v.get("label", k)), str(v.get("app", "")),
                      bool(v.get("access", True)))
               for k, v in (c.get("targets") or {}).items()]
    on_run = bool(env.get("K_SERVICE"))
    return WebConfig(
        config_name=name,
        client=str(c.get("client", "Harmac Pacific")),
        environment=str(c.get("environment", "")),
        timezone=str(c.get("timezone", "America/Vancouver")),
        state_prefix=str(c.get("state_prefix", "state")).strip("/"),
        admins=_lower(con.get("admins")),
        viewer_domains=_lower(con.get("viewer_domains")),
        viewers=_lower(con.get("viewers")),
        portal_domains=_lower(por.get("allowed_domains")),
        portal_allowed=_lower(por.get("allowed")),
        support_email=str(por.get("support_email", "")),
        identity_project=str(por.get("identity_project", "")),
        firebase_api_key=env.get("FIREBASE_API_KEY",
                                 str(por.get("firebase_api_key", ""))),
        firebase_auth_domain=str(por.get("firebase_auth_domain", "")),
        providers=list(por.get("providers") or ["google.com"]),
        microsoft_tenant=str(por.get("microsoft_tenant", "")),
        provider_labels={str(k): str(v) for k, v in
                         (por.get("provider_labels") or {}).items()},
        auth_tenant=str(por.get("auth_tenant", "") or ""),
        identity=chosen,
        recent_days=int(por.get("recent_days", 30)),
        max_upload_mb=int(por.get("max_upload_mb", 200)),
        tracemark_url=str(por.get("tracemark_url", "")),
        targets=targets,
        export_from=str(c.get("export_from", "2026-01")),
        store=env.get("HARP_STORE", ""),
        job=env.get("HARP_JOB", ""),
        iap_audience=env.get("HARP_IAP_AUDIENCE", ""),
        # Never on Cloud Run: there, identity comes only from IAP or Firebase.
        local_user="" if on_run else env.get("HARP_WEB_LOCAL_USER", ""),
        on_cloud_run=on_run,
    )


def load(name: str = "") -> WebConfig:
    from harp import config as harp_config
    name = name or os.environ.get("HARP_CONFIG", "harmac-dev")
    cfg = harp_config.load(name)
    return from_dict(cfg.raw, name)
