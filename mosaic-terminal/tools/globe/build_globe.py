"""Build the worldwide globe seed from the hand-curated sources in this folder (no network).

  cities.txt   key|Display, CC|lat|lon|region
  co_*.txt     sym|name|sector|city key|approx market cap $B|us (1 = US-listed, quotes and 13F apply)

Writes mt/app/data/globe_companies.csv (source of truth for tests and the API) and
mt/app/static/globe-world.js (compact copy the browser imports). Fails loudly on a bad city key, duplicate symbol or
name, out-of-bounds coordinate, or a city outside its country's bounding box. Caps are rounded approximations
from the author's knowledge (as_of 'seed'), NOT live data.

Run: python tools/globe/build_globe.py   (from mosaic-terminal/)"""
import csv, glob, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
OUT_CSV = os.path.join(ROOT, "mt", "app", "data", "globe_companies.csv")
OUT_JS = os.path.join(ROOT, "mt", "app", "static", "globe-world.js")
REGIONS = {"US", "CA", "LATAM", "EU", "UK", "ME", "AF", "IN", "CN", "JP", "KR", "TW", "SEA", "AU"}
# country code -> (lat_min, lat_max, lon_min, lon_max): loose boxes, catches sign errors and swapped lat/lon
CC = {"US": (24, 50, -125, -66), "CA": (41, 62, -141, -52), "BR": (-34, 6, -74, -34), "MX": (14, 33, -118, -86), "AR": (-55, -21, -74, -53),
      "CL": (-56, -17, -76, -66), "CO": (-5, 13, -80, -66), "PE": (-19, 0, -82, -68), "PA": (7, 10, -84, -77), "UY": (-35, -30, -59, -53),
      "UK": (49, 61, -9, 2), "IE": (51, 56, -11, -5), "FR": (41, 51.5, -5.5, 9.6), "DE": (47, 55.5, 5.5, 15.5), "NL": (50.7, 53.7, 3.2, 7.3),
      "BE": (49.4, 51.6, 2.5, 6.5), "LU": (49.3, 50.2, 5.7, 6.6), "CH": (45.7, 47.9, 5.9, 10.6), "IT": (36, 47.2, 6.5, 18.6), "ES": (35.9, 43.9, -9.5, 4.5),
      "PT": (36.9, 42.2, -9.6, -6.1), "GR": (34.7, 41.8, 19, 28.3), "AT": (46.3, 49.1, 9.5, 17.2), "SE": (55, 69, 10.5, 24.5), "DK": (54.5, 57.8, 8, 15.2),
      "NO": (57.9, 71.2, 4.5, 31), "FI": (59.7, 70.1, 20.5, 31.6), "PL": (49, 54.9, 14, 24.2), "CZ": (48.5, 51.1, 12, 18.9), "HU": (45.7, 48.6, 16, 22.9),
      "RO": (43.6, 48.3, 20.2, 29.7), "UA": (44, 52.4, 22, 40.3), "RU": (41, 70, 27, 180), "TR": (36, 42.2, 26, 45), "IL": (29.4, 33.4, 34.2, 35.9),
      "SA": (16, 32.2, 34.5, 55.7), "AE": (22.6, 26.1, 51.5, 56.4), "QA": (24.4, 26.2, 50.7, 51.7), "KW": (28.5, 30.1, 46.5, 48.5), "OM": (16.6, 26.4, 52, 59.9),
      "BH": (25.5, 26.4, 50.3, 50.8), "JO": (29.1, 33.4, 34.9, 39.3), "EG": (22, 31.7, 24.7, 36.9), "ZA": (-35, -22, 16.4, 33), "NG": (4.2, 13.9, 2.6, 14.7),
      "KE": (-4.8, 5, 33.9, 41.9), "MA": (27.6, 36, -13.2, -1), "GH": (4.7, 11.2, -3.3, 1.3), "TN": (30.2, 37.5, 7.5, 11.6), "IN": (6.5, 35.7, 68, 97.5),
      "PK": (23.6, 37.1, 60.8, 77.9), "BD": (20.5, 26.7, 88, 92.7), "LK": (5.8, 9.9, 79.5, 82), "CN": (18, 53.6, 73.5, 135), "HK": (22.1, 22.6, 113.8, 114.5),
      "MO": (22.1, 22.25, 113.5, 113.6), "JP": (24, 45.6, 122.9, 146), "KR": (33, 38.7, 124.5, 131), "TW": (21.8, 25.4, 119.9, 122.1), "SG": (1.15, 1.5, 103.6, 104.1),
      "MY": (0.8, 7.4, 99.6, 119.3), "ID": (-11, 6, 95, 141), "TH": (5.6, 20.5, 97.3, 105.7), "PH": (4.5, 21.2, 116.9, 126.6), "VN": (8.4, 23.4, 102, 109.5),
      "AU": (-44, -10, 112, 154), "NZ": (-47.5, -34, 166, 179), "KZ": (40.5, 55.5, 46.5, 87.4)}
SECTOR_FIX = {}


def load():
    cities = {}
    for ln in open(os.path.join(HERE, "cities.txt"), encoding="utf-8"):
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        k, name, la, lo, reg = ln.split("|")
        if k in cities:
            raise SystemExit(f"duplicate city key {k}")
        cities[k] = (name, float(la), float(lo), reg)
    rows, seen_s, seen_n, problems = [], {}, {}, []
    for fn in sorted(glob.glob(os.path.join(HERE, "co_*.txt"))):
        for i, ln in enumerate(open(fn, encoding="utf-8"), 1):
            ln = ln.strip()
            if not ln or ln.startswith("#"):
                continue
            p = ln.split("|")
            where = f"{os.path.basename(fn)}:{i}"
            if len(p) != 6:
                problems.append(f"{where}: need 6 fields: {ln}"); continue
            sym, name, sector, ck, cap, us = p
            if ck not in cities:
                problems.append(f"{where}: unknown city {ck} ({sym})"); continue
            try:
                cap = float(cap)
            except ValueError:
                problems.append(f"{where}: bad cap {sym}"); continue
            if cap <= 0:
                problems.append(f"{where}: cap <= 0 {sym}")
            nm = name.lower()
            if sym in seen_s or nm in seen_n:
                problems.append(f"{where}: duplicate {sym}/{name}"); continue
            seen_s[sym] = seen_n[nm] = where
            city, la, lo, reg = cities[ck]
            rows.append([sym, name, SECTOR_FIX.get(sector, sector), city, round(la, 2), round(lo, 2), cap, reg, int(us)])
    for k, (name, la, lo, reg) in cities.items():
        cc = name.rsplit(", ", 1)[-1]
        if reg not in REGIONS:
            problems.append(f"city {k}: bad region {reg}")
        if not (-90 <= la <= 90 and -180 <= lo <= 180):
            problems.append(f"city {k}: out of range")
        b = CC.get(cc)
        if not b:
            problems.append(f"city {k}: no bbox for {cc}")
        elif not (b[0] <= la <= b[1] and b[2] <= lo <= b[3]):
            problems.append(f"city {k} ({name}) {la},{lo} outside {cc} box")
    return rows, problems


def main():
    rows, problems = load()
    if problems:
        print("\n".join(problems)); sys.exit(1)
    # skip symbols/names already in the hand-built seed (globe-data.js) so nothing is drawn twice
    seed = open(os.path.join(ROOT, "mt", "app", "static", "globe-data.js"), encoding="utf-8").read()
    import re
    seed_syms = set(re.findall(r"^\s*\['([^']+)', '", seed, re.M))
    rows = [r for r in rows if r[0] not in seed_syms]
    rows.sort(key=lambda r: -r[6])
    os.makedirs(os.path.dirname(OUT_CSV), exist_ok=True)
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["sym", "name", "sector", "city", "lat", "lon", "cap_b", "region", "us"]); w.writerows(rows)
    cities, sectors, out = [], [], []
    ci, si = {}, {}
    for sym, name, sec, city, la, lo, cap, reg, us in rows:
        if city not in ci: ci[city] = len(cities); cities.append([city, la, lo, reg])
        if sec not in si: si[sec] = len(sectors); sectors.append(sec)
        out.append([sym, name, si[sec], ci[city], cap, us])
    js = ("// GENERATED by tools/globe/build_globe.py from hand-curated sources. Do not edit by hand.\n"
          "// Approximate market caps in $B (author's rounded estimates, NOT live); HQ = principal executive office city (city-level coordinates).\n"
          f"export const W_CITIES = {json.dumps(cities, ensure_ascii=False, separators=(',', ':'))};\n"
          f"export const W_SECTORS = {json.dumps(sectors, ensure_ascii=False)};\n"
          f"export const W_ROWS = {json.dumps(out, ensure_ascii=False, separators=(',', ':'))};\n")
    open(OUT_JS, "w", encoding="utf-8").write(js)
    print(f"{len(rows)} companies, {len(cities)} cities, {len(sectors)} sectors -> {os.path.relpath(OUT_CSV, ROOT)}, {os.path.relpath(OUT_JS, ROOT)}")


if __name__ == "__main__":
    main()
