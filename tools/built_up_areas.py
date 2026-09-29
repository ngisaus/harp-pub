#!/usr/bin/env python3
"""Clip the built-up area layers to the Pacific Northwest and merge them.

    python built_up_areas.py

A window: give it the two zipped shapefiles, say where the result goes, and
press Build.

WHAT IT TAKES
    Canada   StatCan 2021 Population Centres, lpc_000b21a_e.zip
             https://www12.statcan.gc.ca/census-recensement/2021/geo/
             sip-pis/boundary-limites/index2021-eng.cfm?year=21
    the US   Census Bureau 2020 Urban Areas, tl_2020_us_uac20.zip
             https://www2.census.gov/geo/tiger/TIGER2020/UAC/
             tl_2020_us_uac20.zip

Both are national and neither is small. What comes out is the built-up land
of British Columbia, Alberta, Yukon, Washington, Oregon, Idaho, Montana and
Alaska, in one layer, in WGS 84 - which is what a detection is tested
against.

WHAT IT IS FOR
    A change detection inside a broad search area finds any disturbance, and
    a subdivision being cleared reads much like a cut block. Thirty of one
    lot's plots landed in metro Vancouver that way, five of them in Richmond
    and Surrey. A detection whose ground is built-up land is not a harvest.

WHAT IT KEEPS
    Canada   population centres covering ten square kilometres or more.
             The small ones are forestry towns with cut blocks in sight of
             the main street, and dropping a detection there would be wrong.
    the US   every urban area. Their threshold is already 5,000 people or
             2,000 dwellings, which sits close to StatCan's medium line.

Nothing is dissolved or simplified beyond a light tolerance: the test is
whether a point falls inside, and a boundary good to twenty metres answers
that as well as one good to one metre, in a fraction of the space.
"""

from __future__ import annotations

import os
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

# The bounds the two layers are cut to. Generous on purpose - a search area
# reaches well beyond where the fibre came from, and a boundary that clips a
# city in half is worse than one that carries a few extra.
NORTHWEST = (-179.0, 41.0, -108.0, 72.0)

# Kept by name, because the two files number their provinces and states
# differently and a name is checkable by eye.
PROVINCES = {"British Columbia", "Colombie-Britannique", "Alberta",
             "Yukon", "Northwest Territories",
             "Territoires du Nord-Ouest"}
STATES = {"Washington", "Oregon", "Idaho", "Montana", "Alaska",
          "California", "Nevada", "Wyoming"}

# How much ground a population centre has to cover to be kept, in square
# kilometres.
#
# Not PCTYPE. That field was read as StatCan's small/medium/large classing
# and it is not: filtering on it kept Aldergrove, Chemainus and Sooke and
# threw away Vancouver, Victoria and Calgary. The code is printed below so
# it can be seen rather than assumed.
#
# Extent says the same thing without needing the code to mean anything. A
# centre of thirty thousand people covers well over ten square kilometres; a
# forestry town of four thousand covers two or three, and keeps its cut
# blocks.
MIN_KM2 = 10.0

SIMPLIFY_M = 20.0


def _log(widget, text: str) -> None:
    widget.configure(state="normal")
    widget.insert("end", text + "\n")
    widget.see("end")
    widget.configure(state="disabled")
    widget.update_idletasks()


def build(canada_zip: str, us_zip: str, out_path: str, log) -> str:
    import geopandas as gpd
    import pandas as pd
    from shapely.geometry import box

    window = box(*NORTHWEST)
    frames = []

    if canada_zip:
        log("reading the Canadian population centres…")
        ca = gpd.read_file(_zip_path(canada_zip))
        log("  {:,} population centre(s), {}".format(len(ca), ca.crs))
        name = _first_column(ca, ("PCNAME", "pcname"))
        kind = _first_column(ca, ("PCTYPE", "pctype"))
        if kind:
            # Reported rather than trusted. Whatever this code means, the
            # filter below does not depend on it.
            counts = ca[kind].astype(str).str.strip().value_counts()
            for code, n in counts.items():
                example = ca[ca[kind].astype(str).str.strip() == code]
                example = (str(example.iloc[0][name]) if name is not None
                           else "")
                log("    PCTYPE {}: {:,} centre(s), e.g. {}".format(
                    code, n, example))

        ca = ca.to_crs(4326)
        ca = ca[ca.intersects(window)]
        log("  {:,} in the northwest window".format(len(ca)))
        before = len(ca)
        km2 = ca.to_crs(3005).geometry.area / 1e6
        ca = ca[km2 >= MIN_KM2]
        log("  {:,} cover {:.0f} km2 or more; {:,} smaller one(s) left out - "
            "a forestry town has cut blocks in sight of the main "
            "street".format(len(ca), MIN_KM2, before - len(ca)))
        ca = gpd.GeoDataFrame(
            {"name": ca[name] if name else "", "country": "CA",
             "source": "StatCan 2021 population centres"},
            geometry=ca.geometry, crs=4326)
        frames.append(ca)

    if us_zip:
        log("reading the United States urban areas…")
        us = gpd.read_file(_zip_path(us_zip))
        log("  {:,} urban area(s), {}".format(len(us), us.crs))
        us = us.to_crs(4326)
        us = us[us.intersects(window)]
        name = _first_column(us, ("NAME20", "NAMELSAD20", "NAME"))
        us = gpd.GeoDataFrame(
            {"name": us[name] if name else "", "country": "US",
             "source": "US Census Bureau 2020 urban areas"},
            geometry=us.geometry, crs=4326)
        log("  {:,} in the northwest window".format(len(us)))
        frames.append(us)

    if not frames:
        raise ValueError("neither file was given")

    both = gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), crs=4326)

    # Simplified in metres rather than degrees, so the tolerance means the
    # same thing at every latitude.
    log("simplifying to {:.0f} m…".format(SIMPLIFY_M))
    metres = both.to_crs(3005 if (both.country == "CA").all() else 3857)
    metres["geometry"] = metres.geometry.simplify(SIMPLIFY_M,
                                                  preserve_topology=True)
    both = metres.to_crs(4326)
    both = both[~both.geometry.is_empty & both.geometry.notna()]

    log("writing {:,} area(s)…".format(len(both)))
    if out_path.lower().endswith(".zip"):
        out_path = out_path[:-4]
    both.to_file(out_path, driver=_driver_for(out_path))
    size = os.path.getsize(out_path) / (1024 * 1024) \
        if os.path.isfile(out_path) else 0
    log("\n{:,} built-up area(s): {:,} Canadian, {:,} American".format(
        len(both), int((both.country == "CA").sum()),
        int((both.country == "US").sum())))
    if size:
        log("{}  ({:.1f} MB)".format(out_path, size))
    else:
        log(out_path)
    return out_path


def _driver_for(path: str) -> str:
    return {"geojson": "GeoJSON", "json": "GeoJSON",
            "gpkg": "GPKG"}.get(path.rsplit(".", 1)[-1].lower(), "ESRI "
                                                                 "Shapefile")


def _zip_path(path: str) -> str:
    """A zipped shapefile, as the reader wants it named."""
    return "zip://" + path if path.lower().endswith(".zip") else path


def _first_column(frame, names):
    for name in names:
        if name in frame.columns:
            return name
    return None


class Window(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Built-up areas - clip and merge")
        self.geometry("760x520")
        self.columnconfigure(1, weight=1)

        self.canada = tk.StringVar()
        self.us = tk.StringVar()
        self.out = tk.StringVar(
            value=os.path.join(os.getcwd(), "built_up_areas.geojson"))

        self._row(0, "Canada - population centres",
                  self.canada, self._pick_canada)
        self._row(1, "United States - urban areas", self.us, self._pick_us)
        self._row(2, "Write to", self.out, self._pick_out)

        self.go = ttk.Button(self, text="Build", command=self._start)
        self.go.grid(row=3, column=2, sticky="e", padx=8, pady=(4, 8))

        self.log = tk.Text(self, height=20, wrap="word", state="disabled")
        self.log.grid(row=4, column=0, columnspan=3, sticky="nsew",
                      padx=8, pady=(0, 8))
        self.rowconfigure(4, weight=1)

        _log(self.log, __doc__.split("WHAT IT TAKES")[0].strip())
        _log(self.log, "")

    def _row(self, row, label, var, command):
        ttk.Label(self, text=label).grid(row=row, column=0, sticky="w",
                                         padx=8, pady=4)
        ttk.Entry(self, textvariable=var).grid(row=row, column=1, sticky="ew",
                                               padx=4)
        ttk.Button(self, text="…", width=3, command=command).grid(
            row=row, column=2, padx=8)

    def _pick_canada(self):
        got = filedialog.askopenfilename(
            title="StatCan population centres",
            filetypes=[("Zipped shapefile", "*.zip"), ("All files", "*.*")])
        if got:
            self.canada.set(got)

    def _pick_us(self):
        got = filedialog.askopenfilename(
            title="Census Bureau urban areas",
            filetypes=[("Zipped shapefile", "*.zip"), ("All files", "*.*")])
        if got:
            self.us.set(got)

    def _pick_out(self):
        got = filedialog.asksaveasfilename(
            title="Write to", defaultextension=".geojson",
            filetypes=[("GeoJSON", "*.geojson"), ("GeoPackage", "*.gpkg"),
                       ("Shapefile", "*.shp")])
        if got:
            self.out.set(got)

    def _start(self):
        if not self.canada.get() and not self.us.get():
            messagebox.showwarning("Nothing to do",
                                   "Give it at least one of the two files.")
            return
        self.go.configure(state="disabled")
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            build(self.canada.get(), self.us.get(), self.out.get(),
                  lambda text: _log(self.log, text))
        except Exception as exc:
            _log(self.log, "\nstopped: {}".format(exc))
            messagebox.showerror("Stopped", str(exc)[:400])
        finally:
            self.go.configure(state="normal")


if __name__ == "__main__":
    Window().mainloop()
