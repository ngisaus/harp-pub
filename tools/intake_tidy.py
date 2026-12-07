#!/usr/bin/env python3
"""Put every month of the intake in the same shape: YYYY-MM/YYYY-MM-00N.

    python tools/intake_tidy.py                 # say what it would do
    python tools/intake_tidy.py --go            # do it

Months sent through the portal are already in submission folders. A month
filed by hand before the portal (October 2026) has its files loose in the
month folder. HARP reads both, but one shape is easier to reason about.

The rule, and what it leaves alone:
  - A month with loose files and NO submission folders: the files move into
    YYYY-MM-001. Nothing is renamed or rewritten; files are moved, not copied.
  - A month with loose files AND submission folders: left as it is and
    reported. Making the loose files 001 would renumber the sends the portal
    has on record, so that is a decision for a person.
  - Anything else: already tidy.

Run it where the state lives (the laptop, before migrating), never during a
run. Nothing is deleted.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import sys

MONTH = re.compile(r"^\d{4}-\d{2}$")
SUB = re.compile(r"^(\d{4}-\d{2})-\d{3}$")


def plan(intake: str) -> list:
    """[(month, action, files)] - action is move, leave or tidy."""
    out = []
    if not os.path.isdir(intake):
        return out
    for month in sorted(os.listdir(intake)):
        base = os.path.join(intake, month)
        if not (MONTH.match(month) and os.path.isdir(base)):
            continue
        loose = sorted(f for f in os.listdir(base)
                       if os.path.isfile(os.path.join(base, f)))
        subs = [d for d in os.listdir(base)
                if os.path.isdir(os.path.join(base, d))]
        if not loose:
            out.append((month, "tidy", []))
        elif subs:
            out.append((month, "leave", loose))
        else:
            out.append((month, "move", loose))
    return out


def apply(intake: str, steps: list, log=print) -> int:
    n = 0
    for month, action, files in steps:
        if action != "move":
            continue
        dest = os.path.join(intake, month, "{}-001".format(month))
        os.makedirs(dest, exist_ok=False)
        for f in files:
            shutil.move(os.path.join(intake, month, f), os.path.join(dest, f))
            n += 1
        log("  {}: {} file(s) moved into {}-001".format(month, len(files),
                                                        month))
    return n


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--intake", default="./data/intake/monthly")
    p.add_argument("--go", action="store_true", help="move the files")
    a = p.parse_args(argv)
    steps = plan(a.intake)
    if not steps:
        print("no intake at " + a.intake)
        return 1
    for month, action, files in steps:
        if action == "move":
            print("{}  {} loose file(s) -> {}-001".format(month, len(files),
                                                          month))
        elif action == "leave":
            print("{}  {} loose file(s) beside submission folders - left; "
                  "decide by hand".format(month, len(files)))
    if not any(s[1] == "move" for s in steps):
        print("nothing to move")
        return 0
    if not a.go:
        print("\nnothing changed - add --go to move them")
        return 0
    apply(a.intake, steps)
    return 0


if __name__ == "__main__":
    sys.exit(main())
