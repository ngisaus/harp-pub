# HARP cloud deployment - handover

v0.3 · 7 December 2026. Where HARP runs and how, for picking up in a new
session. Supersedes v0.2 (2 November). The operating procedure is
`cloud/README.md`; what changed in the code is `VERSION.md`.

---

## Where things are

| Deployment | Where | State |
|---|---|---|
| **PRD (live)** | `ngis-harmac-tms-prd-uswe1` (TraceMark PRD's project) | HARP 0.72.0: job, console, portal. State migrated from the laptop 7 Dec. **PRD's loader.** Harmac sends through this portal. |
| DEV | `ngis-harmac-tms-dev-uswe1` | 0.71.2 prototype. Behind the laptop; not used by Harmac from 7 Dec. |
| Laptop | Michael's `Validator-X\harp` | Source of the PRD migration. No longer loads TraceMark PRD. Still loads DEV and TEST until those move. |
| eo-dev / eo-prd | `ngis-tracemark-eo-dev`, `-prd` | First prototype (Nov). To be retired. |

**Addresses (PRD)**

- Portal (Harmac): https://harp-portal-77996289175.us-west1.run.app
- Console (NGIS): https://harp-console-xgqmibal4q-uw.a.run.app
- Bucket: `gs://ngis-harmac-tms-prd-uswe1-harp/state` (versioning on)
- Image: `us-west1-docker.pkg.dev/ngis-harmac-tms-prd-uswe1/harp/harp:0.72.0`
- Terraform state: `gs://ngis-harmac-tms-prd-uswe1-harp-tfstate`, prefix `harp`
- Config: `harp/configs/harmac-tm-prd.yaml` (its `cloud:` section)

## Sign-in

- **Portal:** TraceMark PRD's own sign-in (Identity Platform in the PRD
  project): Microsoft (`microsoft.com`, Harmac's Entra tenant
  `972b3a26-cf6b-4b57-ab13-5561a68ece9e`) and Google. No custom OIDC/SAML
  providers, no tenants (checked 7 Dec). The portal's address was added to
  PRD's authorised domains (now four: the two Firebase ones,
  `harmac.tracemark.com`, the portal). HARP's own browser key
  `harp-portal-signin`, limited to the sign-in APIs and the portal's address.
  Access: any `@harmacpacific.com` account; NGIS staff by the console lists.
  **Not yet tried by a Harmac account.**
- **Console:** IAP with its own OAuth client "HARP console IAP" in the PRD
  project (Google's default client only admits the project's organisation;
  `ngis.ie` is outside it). Admins: Michael, Zafer. Viewers: `ngis.ie`,
  `apps.ngis.com.au`. The IAP client is not in Terraform.

## Access HARP was given

All additive. In PRD: `harp-runner` has `bigquery.dataEditor` on
`tracemark_integration` and `bigquery.jobUser`. In `eo-sandbox` (species):
`harp-runner@ngis-harmac-tms-prd-uswe1` has `earthengine.viewer` and
`serviceusage.serviceUsageConsumer` (7 Dec). Fellwatch key: secret
`fellwatch-key`, version 1.

Michael's own: PRD admin until 27 Jan 2027; DEV admin until 31 Dec 2026.

## How a month goes through

1. Harmac adds files to a draft in the portal (checked on arrival, readiness
   lights) and commits once the month is complete.
2. The commit starts `pipeline <month> <submission>`: `harp run` on Fellwatch
   (months up to `legacy_until: 2026-10` use the legacy service).
3. The month stops at **Waiting for approval**. Auto-approve and auto-load are
   **off** (`config/settings.json`, console Settings).
4. An admin approves, then plans and loads PRD from the console. Changed
   shipments are held, as always.
5. A second send for a month that already has files is **held**: red banner
   in the console, nothing runs, an admin decides (rerun on every file sent,
   rebuild packages, or nothing).

Lot packages are self-serve in the portal.

## Deployed 7 Dec, in order

1. Read PRD's sign-in providers and authorised domains (read only).
2. State bucket; `terraform apply` with `image_tag = ""`: 24 added.
3. `setup.ps1 -Step key` (Fellwatch key).
4. `deploy.ps1 -Target prd`: tests, image, 10 added (job, console, portal,
   IAP grants).
5. `setup.ps1 -Step portaldomain` (one entry added to PRD's authorised domains).
6. `setup.ps1 -Step migrate -Skip ...`: left behind superseded runs (the
   25-26 Nov October runs, the 2 Dec August/September reruns, the 26 Nov
   comparison run) and the unapproved August/September pendings. 670 MiB.
7. Console IAP OAuth client, set with `gcloud iap settings set`.
8. `eo-sandbox` grants for species.

Checked: job `status` succeeded; console and portal sign-in with Google;
portal shows January-October In TraceMark (PRD), 17 shipments; a draft is
checked and refused correctly (wrong month, already sent).

## Lessons (7 Dec)

- A saved plan (`terraform apply prd.plan`) applies without asking again.
- `terraform init` against another project's state: use `-reconfigure`
  (now in `deploy.ps1`).
- robocopy `/MIR` with `/XD` does not delete excluded folders already in the
  destination: delete the holding copy before a migrate with `-Skip`.
- IAP on Cloud Run needs its own OAuth client for users outside the project's
  organisation.
- Two files with the same name sent at different times confused the
  delivery: name each zip for what it holds.

## Open

- Admin notifications by Cloud Monitoring alerts (agreed; next update).
- Emails to Harmac: needs a sender from NGIS IT.
- Name an emergency contact before 11 Dec (Zafer is the other admin).
- Ask James to make PRD and DEV admin ongoing.
- Script the IAP client (as Landing's `iap_setup.ps1`); `migrate -Skip` to
  clear its holding copy.
- Retire the eo-dev/eo-prd prototype and the DEV deployment once PRD has
  carried November.
