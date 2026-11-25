#!/usr/bin/env python3
"""Zip up the HARP code base, for review or for dropping into the NGIS repo.

    python pack_source.py            harp_source.zip, for review or the repo
    python pack_source.py --cloud    harp_cloud_build/, for building the image

Writes next to itself. Run it from the working folder - the
one holding harp/, tools/ and tests/. Unzip it over the repo and commit, or
send it as it is.

WHAT GOES IN
    the harp package with its configs and reference data, tools, tests, docs,
    cloud, and the files at the root - pyproject, README, VERSION, .gitignore.

WHAT DOES NOT
    .git, caches and build output; the data folders, the library and the
    quarantine, which hold the client's own material and the months in
    progress; the spreadsheets, zips and tree maps that sit in the tree but
    are not source; the 2,191 generated files under tools/data.

--cloud
    The same files, written to a fresh harp_cloud_build/ folder, plus the
    library wheels in cloud/wheels and the Dockerfile at the folder's root -
    which is what `gcloud builds submit` expects. The wheels are binary and
    built per machine, so they go into the build and never into the repo.

Named explicitly rather than by exclusion. A packer that decides what to
carry by listing what to skip carries whatever it forgot.

VERSION
    2.5  Carries the Terraform in cloud/terraform (.tf, .tfvars, .backend and
         the provider lock file); never the .terraform folder Terraform keeps
         beside it.
    2.4  No longer carries functions/ and terraform/, removed in HARP 0.67.0:
         an August Cloud Function shim and placeholder notes, both superseded
         by the Cloud Run job in cloud/ and used by nothing.
    2.3  The build folder gets its own .gcloudignore. Without it Cloud Build
         applied .gitignore and left out the reference data and the wheels.
    2.2  --cloud: the build folder for the Cloud Run image. Carries cloud/
         (the Dockerfile, setup script and notes) in both modes.
    2.1  Carries the built-up areas layer. Without it a fresh checkout
         declares a cleared building site as a harvest and nothing says so.
    2.0  Carries what it is told to rather than skipping what it is told to.
         Adds the reference tables and the pulp group crosswalk, the docs,
         functions and terraform; stops carrying stray README files from the
         data folders, the spreadsheets in tools, the tree maps and the zips.
         Absorbs pack_repo.py, which existed briefly and is gone.
    1.0  Everything source-shaped in the tree, minus a list of folders to
         skip.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "harp_source.zip")
BUILD = os.path.join(HERE, "harp_cloud_build")

# Folders carried whole, subject to the rules below.
CARRY_DIRS = ("harp", "tools", "tests", "docs", "cloud")

# Files at the root worth carrying.
CARRY_ROOT = ("pyproject.toml", "README.md", "VERSION.md", ".gitignore",
              "pack_source.py")

# What a file has to look like to be source.
CARRY_EXT = {".py", ".yaml", ".yml", ".toml", ".md", ".txt", ".cfg", ".ini",
             ".json", ".pdf", ".ps1", ".tf", ".tfvars", ".backend", ".hcl"}

# Data files that are part of the code base rather than the client's work:
# the supplier tables the pipeline reads on every run, the pulp group
# crosswalk, which is methodology, and the built-up areas a detection is
# tested against. Named one by one, because .csv and .geojson are the
# client's own formats everywhere else in the tree.
CARRY_NAMES = {"supplier_aliases.csv", "supplier_areas.csv",
               "supplier_locations.csv", "supplier_register.csv",
               "supplier_register_template.csv", "species_groups.csv",
               "built_up_areas.geojson", "Dockerfile"}

# Never, wherever they appear.
SKIP_DIRS = {".git", ".terraform", "__pycache__", ".pytest_cache", ".venv", "venv",
             "node_modules", "harp.egg-info", ".idea", ".vscode",
             # the working data and the months themselves
             "data", "harp-library", "harp-quarantine", "_replaced",
             "inbox", "outbox", "rejects", "staging", "manifest", "intake",
             "downloads", "cache", "quarantine",
             # generated output that lives inside tools/
             "c2_probe_output", "fpars_out", "mill_out", "catchment_out",
             "candidate_out", "fpa_probe_out", "dmp_output", "split_out",
             "ptm_output", "vri_cache", "name_out", "dating",
             # somebody else's repository, checked out inside this one
             "tracemark-eo"}

SKIP_PATTERN = re.compile(r"^\d{4}-\d{2}_run-\d+$")      # 2026-07_run-114328

# Looks like source by its extension, is not.
SKIP_FILES = re.compile(r"^(tree_map_.*\.txt|harp_source\.zip|harp_repo\.zip"
                        r"|~\$.*)$")

__version__ = "2.5"

MAX_BYTES = 5 * 1024 * 1024


def wanted(root: str, name: str) -> bool:
    if SKIP_FILES.match(name):
        return False
    if name in CARRY_NAMES:
        return True
    if os.path.splitext(name)[1].lower() not in CARRY_EXT:
        return False
    try:
        return os.path.getsize(os.path.join(root, name)) <= MAX_BYTES
    except OSError:
        return False


def files():
    """(path, relative name) for everything that is source."""
    for name in CARRY_ROOT:
        path = os.path.join(HERE, name)
        if os.path.isfile(path):
            yield path, name
    for top in CARRY_DIRS:
        base = os.path.join(HERE, top)
        if not os.path.isdir(base):
            continue
        for root, dirs, fs in os.walk(base):
            dirs[:] = [d for d in dirs
                       if d not in SKIP_DIRS and not SKIP_PATTERN.match(d)]
            for f in sorted(fs):
                if wanted(root, f):
                    path = os.path.join(root, f)
                    yield path, os.path.relpath(path, HERE).replace(os.sep, "/")


def pack_zip():
    kept, total = 0, 0
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for path, rel in files():
            z.write(path, rel)
            kept += 1
            total += os.path.getsize(path)
            print("  " + rel)

    print("\npack_source {}".format(__version__))
    print("{} file(s), {:.1f} KB of code base".format(kept, total / 1024))
    print("  {}  ({:.1f} KB zipped)".format(OUT, os.path.getsize(OUT) / 1024))
    print("\nUnzip it over the repo, then read `git status` before "
          "committing.")


def pack_cloud():
    wheels = os.path.join(HERE, "cloud", "wheels")
    found = sorted(f for f in os.listdir(wheels) if f.endswith(".whl")) \
        if os.path.isdir(wheels) else []
    if not found:
        raise SystemExit("No wheels in cloud/wheels - build them first:\n"
                         "  python -m pip wheel --no-deps -w harp\\cloud\\wheels "
                         ".\\eudr_clean .\\eudr_geojson .\\bcparcel\n"
                         "(from the Validator-X folder)")
    if os.path.isdir(BUILD):
        shutil.rmtree(BUILD)
    kept = 0
    for path, rel in files():
        dest = os.path.join(BUILD, *rel.split("/"))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy2(path, dest)
        kept += 1
    os.makedirs(os.path.join(BUILD, "cloud", "wheels"), exist_ok=True)
    for f in found:
        shutil.copy2(os.path.join(wheels, f),
                     os.path.join(BUILD, "cloud", "wheels", f))
        print("  wheel  " + f)
    shutil.copy2(os.path.join(HERE, "cloud", "Dockerfile"),
                 os.path.join(BUILD, "Dockerfile"))
    # Without its own .gcloudignore, `gcloud builds submit` applies
    # .gitignore - which drops the reference CSVs, built_up_areas.geojson,
    # the schema JSON and the wheels. Everything here is meant to go.
    with open(os.path.join(BUILD, ".gcloudignore"), "w") as fh:
        fh.write("# Everything in this folder is the build. Upload all of it.\n"
                 ".gcloudignore\n")

    print("\npack_source {} --cloud".format(__version__))
    print("{} file(s) and {} wheel(s) in {}".format(kept, len(found), BUILD))


def main():
    if "--cloud" in sys.argv[1:]:
        pack_cloud()
    else:
        pack_zip()


if __name__ == "__main__":
    main()
