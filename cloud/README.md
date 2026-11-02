# HARP on Cloud Run

HARP runs in Google Cloud as a Cloud Run job. The code is in a container
image; the data is in a bucket. Each run copies the data down, runs one HARP
command, and copies back what changed (`harp/cloudrun.py`).

## One folder

The `harp` folder holds the code and the data. It runs locally as it always
has; `cloud/` and `harp/cloudrun.py` are the only additions, and nothing
local uses them. The same code goes into the image.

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
