# HARP on Cloud Run - build, migrate and the Fellwatch key.
#
# In Harmac's TraceMark projects the resources, job and access come from
# Terraform (cloud/terraform, README). This script does what Terraform should
# not: build the image, copy the laptop's data up, add the key.
#
#   .\cloud\setup.ps1 -Project ngis-harmac-tms-dev-uswe1 -Step key
#   .\cloud\setup.ps1 -Project ngis-harmac-tms-dev-uswe1 -Step build
#   .\cloud\setup.ps1 -Project ngis-harmac-tms-dev-uswe1 -Step migrate
#   .\cloud\setup.ps1 -Project ngis-harmac-tms-dev-uswe1 -Step portaldomain
#
# `setup` and `job` built the first prototype in ngis-tracemark-eo-dev,
# before Terraform; they go when that prototype is retired.
#
#   .\cloud\setup.ps1 -Project ngis-tracemark-eo-dev -Step setup
#   .\cloud\setup.ps1 -Project ngis-tracemark-eo-dev -Step build
#   .\cloud\setup.ps1 -Project ngis-tracemark-eo-dev -Step job
#   .\cloud\setup.ps1 -Project ngis-tracemark-eo-dev -Step migrate
#
# Run from the harp folder. Its data is only ever read. The same script sets
# up ngis-tracemark-eo-prd; for prd, skip `build` and use `promote` to copy
# the image proven in dev.
#
#   .\cloud\setup.ps1 -Project ngis-tracemark-eo-prd -Step promote -From ngis-tracemark-eo-dev
#
# Each command is printed before it runs. A command that fails stops the
# script; "already exists" from a re-run is reported and skipped.

param(
    [Parameter(Mandatory = $true)] [string] $Project,
    [Parameter(Mandatory = $true)]
    [ValidateSet("setup", "build", "job", "migrate", "promote", "key", "portaldomain")] [string] $Step,
    [string] $Region = "us-west1",
    [string] $Tag = "",
    [string] $From = "",
    # migrate: the folder holding the data (data, harp-library,
    # harp-quarantine) - the harp folder itself unless told otherwise.
    # Read only.
    [string] $Source = ".",
    # migrate: run folders in data\outbox to leave behind (superseded runs),
    # and months whose pending (unapproved) copy in harp-library\pending is
    # not to go up. Read only, like everything else here.
    [string[]] $Skip = @(),
    # migrate: replace the bucket's state even though the portal has already
    # committed drops into it.
    [switch] $Force
)

$ErrorActionPreference = "Stop"

$Bucket = "$Project-harp"
$Sa     = "harp-runner@$Project.iam.gserviceaccount.com"
$Repo   = "$Region-docker.pkg.dev/$Project/harp"

if (-not $Tag) {
    $Tag = (Select-String -Path pyproject.toml -Pattern '^version = "(.+)"').Matches[0].Groups[1].Value
}
$Image = "$Repo/harp:$Tag"

function Run([string] $cmd, [switch] $NoSkip, [switch] $Live) {
    # gcloud reports progress on stderr; that is not a failure.
    $ErrorActionPreference = "Continue"
    Write-Host ""
    Write-Host "> $cmd" -ForegroundColor Cyan
    if ($Live) {
        # Long copies: show progress as it happens rather than at the end.
        Invoke-Expression $cmd
        if ($LASTEXITCODE -ne 0) { throw "Failed: $cmd  (re-run the step - only what is missing is sent)" }
        return
    }
    $out = Invoke-Expression "$cmd 2>&1"
    $out | ForEach-Object { Write-Host $_ }
    if ($LASTEXITCODE -ne 0) {
        # Only for creating things. Build output says "Already exists" about
        # cached image layers, which is not a resource that exists.
        if (-not $NoSkip -and (($out | Out-String) -cmatch "already exists|ALREADY_EXISTS|already own it")) {
            Write-Host "  (already exists - skipped)" -ForegroundColor Yellow
            $global:LASTEXITCODE = 0
        } else {
            throw "Failed: $cmd"
        }
    }
}

switch ($Step) {

    "setup" {
        # APIs. Cloud Run is already on in eo-dev; enabling twice is harmless.
        Run "gcloud services enable artifactregistry.googleapis.com cloudbuild.googleapis.com run.googleapis.com --project $Project"

        # Where images live.
        Run "gcloud artifacts repositories create harp --repository-format=docker --location=$Region --project $Project"

        # Where HARP's state lives. Versioning on: an overwritten or deleted
        # file can be recovered, which matters for the ledger above all.
        Run "gcloud storage buckets create gs://$Bucket --location=$Region --uniform-bucket-level-access --project $Project"
        Run "gcloud storage buckets update gs://$Bucket --versioning"

        # The identity the job runs as.
        Run "gcloud iam service-accounts create harp-runner --display-name=`"HARP job`" --project $Project"
        Run "gcloud storage buckets add-iam-policy-binding gs://$Bucket --member=serviceAccount:$Sa --role=roles/storage.objectAdmin"

        Write-Host ""
        Write-Host "Done. Send James the service account: $Sa" -ForegroundColor Green
        Write-Host "It needs, on the TraceMark project it loads: bigquery.dataEditor on"
        Write-Host "tracemark_integration and bigquery.jobUser. And Earth Engine access."
    }

    "key" {
        # The Fellwatch key into Secret Manager, as a new version of
        # fellwatch-key (Terraform makes the secret, never its value). Typed,
        # not pasted from the clipboard: a clipboard once stored a copied
        # command instead of a key. The temporary file is deleted at once.
        $sec = Read-Host "Fellwatch key for HARP" -AsSecureString
        $plain = [Runtime.InteropServices.Marshal]::PtrToStringAuto(
            [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
        if (-not $plain.StartsWith("fw_")) { throw "That does not look like a Fellwatch key (they start fw_). Nothing stored." }
        $tmp = New-TemporaryFile
        try {
            [IO.File]::WriteAllText($tmp.FullName, $plain)
            Run "gcloud secrets versions add fellwatch-key --data-file=`"$($tmp.FullName)`" --project $Project" -NoSkip
        } finally {
            Remove-Item $tmp.FullName -Force
            $plain = $null
        }
        Write-Host ""
        Write-Host "Stored. The job reads the latest version as FELLWATCH_KEY." -ForegroundColor Green
    }

    "build" {
        if (-not (Test-Path harp_cloud_build\.gcloudignore)) {
            throw "No harp_cloud_build folder, or one made by pack_source older than 2.3 - run: python pack_source.py --cloud"
        }
        Run "gcloud builds submit harp_cloud_build --tag $Image --region=$Region --project $Project" -NoSkip
    }

    "promote" {
        # prd runs the image dev proved - copied, never rebuilt. Unverified
        # until first used: check the copy landed before deploying the job.
        if (-not $From) { throw "-From <dev project> is required" }
        $SourceImage = "$Region-docker.pkg.dev/$From/harp/harp:$Tag"
        Run "gcloud container images add-tag $SourceImage $Image --quiet"
        Run "gcloud artifacts docker images list $Repo --include-tags --project $Project"
    }

    "migrate" {
        # Copy the laptop's HARP data into the bucket, in two moves:
        #
        #   1. robocopy reads the harp folder and writes the parts HARP needs
        #      into a holding folder outside OneDrive. It writes only to the
        #      holding folder; the harp folder is never changed.
        #   2. gcloud makes the bucket an exact copy of the holding folder.
        #
        # Skipping is done by robocopy, by folder name. Not by gcloud: its
        # skip patterns do not survive the Windows command wrapper.
        #
        # Left behind: the outbox Archive, the hand-kept "Library Monthly -
        # Pending Validation" folder, tracemark_v1, archived lots, superseded
        # library months (_replaced) and old quarantine runs. HARP's runs read
        # none of them.
        #
        # Safe to re-run: both moves copy only what changed.
        $Src  = (Resolve-Path $Source).Path
        $Hold = Join-Path $env:USERPROFILE "harp-state"

        # Once the portal is in use the bucket holds drops the laptop never
        # saw, and this step makes the bucket match the laptop - deleting
        # them. Refused unless asked for with -Force.
        $ErrorActionPreference = "Continue"
        $commits = gcloud storage ls "gs://$Bucket/portal/commits/**" --project $Project 2>$null
        $ErrorActionPreference = "Stop"
        if ($commits -and -not $Force) {
            throw "The portal has committed drops into this bucket; migrate would delete them. Nothing done. (-Force to replace the bucket's state anyway.)"
        }

        foreach ($d in "data", "harp-library", "harp-quarantine") {
            if (-not (Test-Path (Join-Path $Src $d))) { throw "$Src has no $d folder - is -Source the harp folder?" }
        }

        Write-Host ""
        Write-Host "> 1/2  holding copy: $Src -> $Hold" -ForegroundColor Cyan
        $robo = "/MIR", "/NFL", "/NDL", "/NP", "/NJH"
        # `-File` hands a comma list over as one string; split it here.
        $Skip = @($Skip | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
        $SkipRuns = @($Skip | Where-Object { $_ -match '_run-' } | ForEach-Object { "$Src\data\outbox\$_" })
        $SkipPending = @($Skip | Where-Object { $_ -match '^\d{4}-\d{2}$' } | ForEach-Object { "$Src\harp-library\pending\$_" })
        if ($Skip) { Write-Host "  leaving behind: $($Skip -join ', ')" -ForegroundColor Yellow }
        robocopy "$Src\data" "$Hold\data" @robo /XD "$Src\data\outbox\Archive" "$Src\data\outbox\Library Monthly - Pending Validation" "$Src\data\outbox\tracemark_v1" "$Src\data\outbox\lots\Archive" __pycache__ @SkipRuns
        if ($LASTEXITCODE -ge 8) { throw "robocopy failed on data" }
        robocopy "$Src\harp-library" "$Hold\harp-library" @robo /XD "$Src\harp-library\_replaced" __pycache__ @SkipPending
        if ($LASTEXITCODE -ge 8) { throw "robocopy failed on harp-library" }
        robocopy "$Src\harp-quarantine" "$Hold\harp-quarantine" @robo /XD "????-??_run-*" __pycache__
        if ($LASTEXITCODE -ge 8) { throw "robocopy failed on harp-quarantine" }
        $global:LASTEXITCODE = 0

        $mb = (Get-ChildItem $Hold -Recurse -File | Measure-Object Length -Sum).Sum / 1MB
        Write-Host ("  holding copy: {0:N0} MB" -f $mb) -ForegroundColor Green
        if ($mb -gt 1500) { throw "Holding copy is over 1.5 GB - something that should be skipped was not. Nothing uploaded." }

        # Fewer uploads at once: a home connection drops parallel uploads of
        # large files. Slower, but it finishes.
        $env:CLOUDSDK_STORAGE_PROCESS_COUNT = "1"
        $env:CLOUDSDK_STORAGE_THREAD_COUNT = "4"
        Write-Host ""
        Write-Host "> 2/2  upload: $Hold -> gs://$Bucket/state" -ForegroundColor Cyan
        Run "gcloud storage rsync `"$Hold`" gs://$Bucket/state --recursive --delete-unmatched-destination-objects --project $Project" -Live
        Write-Host ""
        Write-Host "Done. The bucket now matches $Hold, which can be deleted." -ForegroundColor Green
    }

    "job" {
        Run "gcloud run jobs deploy harp --image=$Image --region=$Region --project $Project --service-account=$Sa --memory=4Gi --cpu=2 --task-timeout=6h --max-retries=0 --set-env-vars=HARP_BUCKET=$Bucket" -NoSkip
        Write-Host ""
        Write-Host "Check it with:" -ForegroundColor Green
        Write-Host "  gcloud run jobs execute harp --region $Region --project $Project --wait --args=status"
    }

    "portaldomain" {
        # Adds the portal's address to the identity project's authorised
        # domains, so TraceMark's sign-in works on the portal page. Reads the
        # list, adds one entry, writes the list back; nothing else in the
        # sign-in settings is touched, and only the domain list is printed.
        $Number = (gcloud projects describe $Project --format="value(projectNumber)")
        $Domain = "harp-portal-$Number.$Region.run.app"
        $Token  = (gcloud auth print-access-token)
        $Url    = "https://identitytoolkit.googleapis.com/admin/v2/projects/$Project/config"
        $Head   = @{ Authorization = "Bearer $Token"; "X-Goog-User-Project" = $Project }
        $Config = Invoke-RestMethod -Uri $Url -Headers $Head -Method Get
        $List   = @($Config.authorizedDomains)
        Write-Host ""
        Write-Host "Authorised domains now:" -ForegroundColor Cyan
        $List | ForEach-Object { Write-Host "  $_" }
        if ($List -contains $Domain) {
            Write-Host "$Domain is already there - nothing to do." -ForegroundColor Green
            return
        }
        $Body = @{ authorizedDomains = @($List + $Domain) } | ConvertTo-Json
        $null = Invoke-RestMethod -Uri "$($Url)?updateMask=authorizedDomains" -Headers $Head -Method Patch -ContentType "application/json" -Body $Body
        $After = (Invoke-RestMethod -Uri $Url -Headers $Head -Method Get).authorizedDomains
        Write-Host ""
        Write-Host "Authorised domains after:" -ForegroundColor Cyan
        $After | ForEach-Object { Write-Host "  $_" }
        Write-Host ""
        Write-Host "Added $Domain." -ForegroundColor Green
    }
}
