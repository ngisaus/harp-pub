# HARP: test, build and deploy the current version to a Harmac project.
#
#   Double-click deploy\deploy.bat, or:
#   powershell -ExecutionPolicy Bypass -File .\deploy\deploy.ps1
#   powershell -ExecutionPolicy Bypass -File .\deploy\deploy.ps1 -Target tst -Project ngis-harmac-tms-tst-uswe1
#
# Steps, stopping at the first that fails:
#   0. both Google sign-ins checked (gcloud's, which builds the image, and
#      the application default one, which Terraform uses); an expired one
#      opens the browser to sign in again rather than failing at the build
#   1. the tests
#   2. pack_source.py --cloud, then cloud\setup.ps1 -Step build (the image is
#      tagged with the version in pyproject.toml)
#   3. image_tag in cloud\terraform\tfvars\<env>.tfvars set to that version
#   4. terraform plan, and its summary shown - in red if anything would be
#      destroyed
#   5. terraform apply, only after you type yes
#
# Nothing here is secret and nothing secret is printed. Windows PowerShell 5.1.

param(
    [string] $Target = "dev",
    [string] $Project = "ngis-harmac-tms-dev-uswe1",
    # Rebuilding an image that already exists is harmless but slow; -NoBuild
    # skips steps 1 and 2 when only the Terraform changed.
    [switch] $NoBuild
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function Step($n, $text) { Write-Host ""; Write-Host ("== {0}. {1}" -f $n, $text) -ForegroundColor Cyan }
function Stop-Here($text) { Write-Host ""; Write-Host $text -ForegroundColor Red; Write-Host "Nothing was deployed."; exit 1 }

$Version = (Select-String -Path pyproject.toml -Pattern '^version = "(.+)"').Matches[0].Groups[1].Value
$Vars = "cloud\terraform\tfvars\$Target.tfvars"
$Backend = "tfvars/$Target.backend"
if (-not (Test-Path $Vars)) { Stop-Here "No $Vars - is -Target right?" }
Write-Host "HARP $Version -> $Project ($Target)" -ForegroundColor Green

# Asks a gcloud command quietly whether it works. Windows PowerShell 5.1
# treats a native program's stderr as an error under "Stop", so not here.
function Works([string[]] $cmd) {
    $ErrorActionPreference = "Continue"
    & gcloud @cmd 2>&1 | Out-Null
    return ($LASTEXITCODE -eq 0)
}

Step 0 "Google sign-in"
if (-not (Works @("auth", "print-access-token"))) {
    Write-Host "  gcloud's sign-in has expired. A browser window opens: sign in as your NGIS Google account." -ForegroundColor Yellow
    gcloud auth login
    if (-not (Works @("auth", "print-access-token"))) { Stop-Here "Still not signed in to gcloud." }
}
Write-Host ("  gcloud: " + (gcloud config get-value account 2>$null))
if (-not (Works @("auth", "application-default", "print-access-token"))) {
    Write-Host "  The sign-in Terraform uses has expired. A browser window opens: sign in with the same account." -ForegroundColor Yellow
    gcloud auth application-default login
    if (-not (Works @("auth", "application-default", "print-access-token"))) { Stop-Here "Still not signed in for Terraform." }
}
Write-Host "  Terraform: signed in"

if (-not $NoBuild) {
    Step 1 "tests"
    py -m pytest -q tests
    if ($LASTEXITCODE -ne 0) { Stop-Here "Tests failed." }

    Step 2 "image harp:$Version"
    py pack_source.py --cloud
    if ($LASTEXITCODE -ne 0) { Stop-Here "pack_source failed." }
    powershell -ExecutionPolicy Bypass -File .\cloud\setup.ps1 -Project $Project -Step build
    if ($LASTEXITCODE -ne 0) { Stop-Here "The build failed." }
} else {
    Write-Host "(-NoBuild: tests and image skipped; harp:$Version must already exist)" -ForegroundColor Yellow
}

Step 3 "image_tag = `"$Version`" in $Vars"
$text = Get-Content $Vars -Raw
if ($text -notmatch '(?m)^image_tag\s*=') { Stop-Here "$Vars has no image_tag line." }
$new = [regex]::Replace($text, '(?m)^image_tag\s*=.*$', "image_tag = `"$Version`"")
if ($new -ne $text) { [IO.File]::WriteAllText((Resolve-Path $Vars).Path, $new) }
Write-Host "  set"

Step 4 "terraform plan"
Push-Location cloud\terraform
try {
    # -reconfigure: the folder may last have been pointed at another
    # project's state (dev, then prd). It points at this one's and never
    # copies state from one to the other.
    terraform init -reconfigure "-backend-config=$Backend" -input=false | Out-Null
    if ($LASTEXITCODE -ne 0) { Stop-Here "terraform init failed - run it by hand to see why." }
    # Windows PowerShell treats a native program's stderr as an error when
    # "Stop" is set and stderr is redirected; terraform writes warnings there.
    $ErrorActionPreference = "Continue"
    $plan = terraform plan "-var-file=tfvars/$Target.tfvars" "-out=$Target.plan" -input=false -no-color 2>&1
    $code = $LASTEXITCODE
    $ErrorActionPreference = "Stop"
    $plan | ForEach-Object { if ($_ -match '^\s+# ') { Write-Host $_ } }
    if ($code -ne 0) { $plan | Select-Object -Last 30 | ForEach-Object { Write-Host $_ }; Stop-Here "terraform plan failed." }
    $summary = ($plan | Where-Object { $_ -match '^Plan: |^No changes' } | Select-Object -First 1)
    Write-Host ""
    if (-not $summary) { Stop-Here "Could not read the plan's summary." }
    if ($summary -match '^No changes') { Write-Host $summary -ForegroundColor Green; Write-Host "Nothing to apply."; exit 0 }
    $destroy = [int]([regex]::Match($summary, '(\d+) to destroy').Groups[1].Value)
    if ($destroy -gt 0) {
        Write-Host $summary -ForegroundColor Red
        Write-Host "This plan DESTROYS something. Read the list above before going on." -ForegroundColor Red
    } else {
        Write-Host $summary -ForegroundColor Green
    }

    Step 5 "apply"
    $answer = Read-Host "Type yes to apply this plan"
    if ($answer -ne "yes") { Write-Host "Not applied. The plan is saved as cloud\terraform\$Target.plan."; exit 0 }
    terraform apply -input=false "$Target.plan"
    if ($LASTEXITCODE -ne 0) { Stop-Here "terraform apply failed - see above." }
    Write-Host ""
    Write-Host ("Console: " + (terraform output -raw console_url)) -ForegroundColor Green
    Write-Host ("Portal:  " + (terraform output -raw portal_url)) -ForegroundColor Green
} finally {
    Pop-Location
}
Write-Host ""
Write-Host "HARP $Version is deployed to $Project." -ForegroundColor Green
