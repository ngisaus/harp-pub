# HARP on Cloud Run

HARP runs in Google Cloud as a Cloud Run job. The code is in a container
image; the data is in a bucket. Each run copies the data down, runs one HARP
command, and copies back what changed (`harp/cloudrun.py`).

From 0.70.0 the same image also serves the admin console (`harp-console`,
behind IAP) and the client portal (`harp-portal`, TraceMark's sign-in). Both
read the bucket and start job executions; neither runs HARP itself.

## One folder

The `harp` folder holds the code and the data. It runs locally as it always
has; `cloud/` and `harp/cloudrun.py` are the only additions, and nothing
local uses them. The same code goes into the image.

## Harmac's TraceMark projects (Terraform)

The resources, job and access are Terraform (`cloud/terraform`); `setup.ps1`
builds, migrates and adds the key. DEV: `ngis-harmac-tms-dev-uswe1`; PRD:
`ngis-harmac-tms-prd-uswe1` (live, section below). TEST later with its own
`tfvars/tst.*`. Windows PowerShell 5.1: arguments
starting with `-` that contain a dot are quoted.

**Once per machine** - Terraform's own sign-in (separate from gcloud's; click
the consent screen yourself):

    gcloud auth application-default login
    gcloud auth application-default set-quota-project ngis-harmac-tms-dev-uswe1

**Once per project** - the bucket Terraform keeps its state in:

    gcloud storage buckets create gs://ngis-harmac-tms-dev-uswe1-harp-tfstate --location=us-west1 --uniform-bucket-level-access --project ngis-harmac-tms-dev-uswe1
    gcloud storage buckets update gs://ngis-harmac-tms-dev-uswe1-harp-tfstate --versioning

**1. Resources** - APIs, image store, bucket, service account, empty key
secret, access. No job yet (`image_tag` is empty).

    cd cloud\terraform
    terraform init "-backend-config=tfvars/dev.backend"
    terraform plan "-var-file=tfvars/dev.tfvars" "-out=dev.plan"
    terraform apply dev.plan
    cd ..\..

Read the plan summary before applying. First time: 13 to add, 0 to change,
0 to destroy. Commit `.terraform.lock.hcl` after the first init.

**2. The Fellwatch key** - typed, never pasted into a file or chat:

    powershell -ExecutionPolicy Bypass -File .\cloud\setup.ps1 -Project ngis-harmac-tms-dev-uswe1 -Step key

**3. Image** - every new HARP version. Rebuild the wheels first if any NGIS
library changed (from the Validator-X folder:
`python -m pip wheel --no-deps -w harp\cloud\wheels .\eudr_clean .\eudr_geojson .\bcparcel`).

    python pack_source.py --cloud
    powershell -ExecutionPolicy Bypass -File .\cloud\setup.ps1 -Project ngis-harmac-tms-dev-uswe1 -Step build

**Every new version after the first:** double-click `deploy\deploy.bat`
(tests, image, `image_tag`, plan, and apply only after you type `yes`).
Steps 3 and 4 below are what it does.

**4. The job, console and portal** - set `image_tag` in `tfvars/dev.tfvars`
to the version just built, then `terraform init "-backend-config=tfvars/dev.backend"`
(0.70.0 adds the google-beta provider; commit the updated lock file), plan,
read the summary, and apply as in step 1. The first time with the web
services: the job, two services, two service accounts, the portal's sign-in
key, IAP, and the grants (about 20 to add, 0 to change, 0 to destroy). A new
version afterwards: 3 to change (job, console, portal).

The outputs name the console and portal addresses. Console access comes from
the config's `cloud.console` lists: edit them and apply to change who gets in.

**4a. The portal's sign-in address** - once, after the portal first exists:

    powershell -ExecutionPolicy Bypass -File .\cloud\setup.ps1 -Project ngis-harmac-tms-dev-uswe1 -Step portaldomain

It prints the identity project's authorised domains before and after, and
adds only the portal's.

**5. The data** - the laptop's state into the bucket. Refused once the
portal has committed a drop (the bucket then holds work the laptop does not):

    powershell -ExecutionPolicy Bypass -File .\cloud\setup.ps1 -Project ngis-harmac-tms-dev-uswe1 -Step migrate

**6. Check it:**

    gcloud run jobs execute harp --region us-west1 --project ngis-harmac-tms-dev-uswe1 --wait --args=status

Notes:
- The migrate copies every ledger, but the cloud loads nothing until it is
  made DEV's loader (design step 3); until then the laptop alone loads DEV.
  The job cannot reach TEST or PRD.
- The dataset grant is one member added to TraceMark's `tracemark_integration`.
  If TraceMark's own Terraform manages that dataset's access, its next apply
  may remove it: tell James before the cloud starts loading.
- Species (Earth Engine) needs `harp-runner` registered for Earth Engine:
  ask James. Without it a month runs, minus species.

## TraceMark PRD (`ngis-harmac-tms-prd-uswe1`) - live from 7 Dec 2026

The same steps as DEV, with `tfvars/prd.*` and the config `harmac-tm-prd`
(its `cloud:` section: TraceMark PRD's sign-in, PRD the only load target).
What was done, and what differs from DEV:

    gcloud auth application-default set-quota-project ngis-harmac-tms-prd-uswe1
    gcloud storage buckets create gs://ngis-harmac-tms-prd-uswe1-harp-tfstate --location=us-west1 --uniform-bucket-level-access --project ngis-harmac-tms-prd-uswe1
    gcloud storage buckets update gs://ngis-harmac-tms-prd-uswe1-harp-tfstate --versioning
    cd cloud\terraform
    terraform init -reconfigure "-backend-config=tfvars/prd.backend"
    terraform plan "-var-file=tfvars/prd.tfvars" "-out=prd.plan"      # 24 to add, first time
    terraform apply prd.plan
    cd ..\..
    powershell -ExecutionPolicy Bypass -File .\cloud\setup.ps1 -Project ngis-harmac-tms-prd-uswe1 -Step key
    python pack_source.py --cloud
    powershell -ExecutionPolicy Bypass -File .\deploy\deploy.ps1 -Target prd -Project ngis-harmac-tms-prd-uswe1
    powershell -ExecutionPolicy Bypass -File .\cloud\setup.ps1 -Project ngis-harmac-tms-prd-uswe1 -Step portaldomain
    powershell -ExecutionPolicy Bypass -File .\cloud\setup.ps1 -Project ngis-harmac-tms-prd-uswe1 -Step migrate -Skip "RUN-FOLDER-1,RUN-FOLDER-2,2026-08"

- **`-reconfigure`** every time the folder switches between dev and prd
  state; `deploy.ps1` does it. Without it Terraform offers to copy one
  project's state into the other.
- **`-Skip`** on migrate: comma-separated run folder names (left out of
  `data\outbox`) and months (left out of `harp-library\pending`). Delete
  `%USERPROFILE%\harp-state` first if an earlier migrate filled it:
  robocopy keeps excluded folders already in the holding copy.
- **The console's IAP needs its own OAuth client** (Google's default only
  admits the project's organisation, and `ngis.ie` is outside TraceMark
  PRD's). Once, in the Cloud Console of the project: APIs & Services,
  Credentials, OAuth client ID, Web application, "HARP console IAP". Add the
  redirect URI `https://iap.googleapis.com/v1/oauth/clientIds/CLIENT-ID:handleRedirect`.
  Then set it with `gcloud iap settings set` from a temporary YAML holding
  `accessSettings.oauthSettings.clientId` and `clientSecret` (typed with
  `Read-Host -AsSecureString`, file deleted at once). Do not edit the
  project's OAuth consent screen: it is TraceMark's. Not in Terraform, so
  applies never undo it.
- **Species:** `harp-runner@ngis-harmac-tms-prd-uswe1` needs
  `roles/earthengine.viewer` and `roles/serviceusage.serviceUsageConsumer` on
  `eo-sandbox` (the config's species project). Granted 7 Dec.
- After a PRD deploy, set the quota project back to DEV before working on DEV.

From 7 Dec the PRD cloud is PRD's only loader; the laptop no longer loads
PRD. Current state of the deployment: `docs/HARP_Cloud_Deployment_Handover_v0_3.md`.

## The first prototype (`ngis-tracemark-eo-dev`)

Built with `setup.ps1` alone, before Terraform. To be retired; kept for
reference until then.

## Deploying to a project, start to finish

Run everything from the `harp` folder, in PowerShell, signed in to gcloud
(`gcloud auth login`). Each step can be re-run safely.

    cd "...\Validator-X\harp"

**1. Library wheels** - the NGIS libraries, which are not on PyPI. Again only
when one of them changes. From the Validator-X folder:

    python -m pip wheel --no-deps -w harp\cloud\wheels .\eudr_clean .\eudr_geojson .\bcparcel

**2. Project setup** - image store, bucket, service account. Once per project.

    powershell -ExecutionPolicy Bypass -File .\cloud\setup.ps1 -Project ngis-tracemark-eo-dev -Step setup

Send James the service account it prints.

**3. Build the image** - every new HARP version.

    python pack_source.py --cloud
    powershell -ExecutionPolicy Bypass -File .\cloud\setup.ps1 -Project ngis-tracemark-eo-dev -Step build

**4. Copy the data up** - first time, and before each comparison with the laptop.

    powershell -ExecutionPolicy Bypass -File .\cloud\setup.ps1 -Project ngis-tracemark-eo-dev -Step migrate

robocopy writes the parts of the data the cloud needs into
`%USERPROFILE%\harp-state` (outside OneDrive), then gcloud makes the bucket
match it. The harp folder is only read. The holding folder can be deleted afterwards.

**5. Create or update the job** - after every build.

    powershell -ExecutionPolicy Bypass -File .\cloud\setup.ps1 -Project ngis-tracemark-eo-dev -Step job

**6. Check it**

    gcloud run jobs execute harp --region us-west1 --project ngis-tracemark-eo-dev --wait --args=status
    gcloud logging read "resource.type=cloud_run_job AND resource.labels.job_name=harp" --project ngis-tracemark-eo-dev --limit 40 --format "value(textPayload)" --freshness 15m

## Running a step

    gcloud run jobs execute harp --region us-west1 --project ngis-tracemark-eo-dev --wait --args=harp,run,...
    gcloud run jobs execute harp --region us-west1 --project ngis-tracemark-eo-dev --wait --args=export,2026-10
    gcloud run jobs execute harp --region us-west1 --project ngis-tracemark-eo-dev --wait --args=tracemark,plan,--config,harmac-tst

Arguments are comma-separated.

## Production

Same steps against `ngis-tracemark-eo-prd`, except step 3: prd never builds.
It copies the image dev proved:

    powershell -ExecutionPolicy Bypass -File .\cloud\setup.ps1 -Project ngis-tracemark-eo-prd -Step promote -From ngis-tracemark-eo-dev

## Rules

- One loader per TraceMark target. While the laptop loads a target, the cloud
  does not, and the other way round. Two ledgers for one target is how rows
  duplicate or deletions go missing.
- A new HARP version: test locally, commit, then `pack_source.py --cloud`,
  `-Step build`, `-Step job` in dev; prd only after dev proves it.
