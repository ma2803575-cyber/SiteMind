"""
Download the public sample site photos used by the demo seed.

The photos are already in sample_photos/, so you do not need to run this unless
you deleted them. All of them are Wikimedia Commons files under CC licences or
public domain; attribution is written to sample_photos/ATTRIBUTION.md.

Usage:  python scripts/fetch_sample_photos.py
"""

from __future__ import annotations

import io
import json
import os
import sys
import urllib.parse
import urllib.request

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "sample_photos")
UA = {"User-Agent": "SiteMindAI-demo/1.0 (course project; ma2803575@gmail.com)"}

# (file name in sample_photos/, Commons file title)
WANTED = [
    ("01_road_crew_paving_mp33.jpg", "File:Going-to-the-Sun Road, construction crew paving around milepost 33.jpg"),
    ("02_road_crew_knife_river.jpg", "File:A1, Going-to-the-Sun Road, construction crew, Knife River, paving below East Tunnel, 2011.jpg"),
    ("03_subgrade_crew_tea_estate.jpg", "File:Road construction in tea plantation JEG9545.jpg"),
    ("04_subgrade_crew_tea_estate_2.jpg", "File:Road construction in tea plantation JEG9547.jpg"),
    ("05_crew_and_machine.jpg", "File:Road construction in tea plantation JEG9546.jpg"),
    ("06_crew_survey.jpg", "File:Road construction in tea plantation JEG9551.jpg"),
    ("08_workers_seychelles.jpg", "File:Construction site workers Seychelles.jpg"),
    ("09_third_street_site.jpg", "File:HK SYP 西環 Sai Ying Pun 第三街 Third Street construction site January 2021 SS2 02.jpg"),
    ("10_site_and_crane.jpg", "File:Building construction crane Moira Close Broadwater Farm Haringey 2025 72.jpg"),
    ("11_crew_and_crane.jpg", "File:Construction workers and a crane in Andhra Pradesh.png"),
    ("12_excavator_and_truck.jpg", "File:Construction site excavator and truck.jpg"),
]


def api(params: dict) -> dict:
    params.update({"format": "json", "formatversion": "2"})
    url = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=UA)
    return json.load(urllib.request.urlopen(req, timeout=40))


def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    rows = []
    for name, title in WANTED:
        data = api({
            "action": "query", "titles": title, "prop": "imageinfo",
            "iiprop": "url|extmetadata", "iiurlwidth": "1400",
        })
        pages = data.get("query", {}).get("pages", [])
        if not pages or "imageinfo" not in pages[0]:
            print(f"  skip (not found): {title}")
            continue
        ii = pages[0]["imageinfo"][0]
        url = ii.get("thumburl") or ii.get("url")
        raw = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60).read()
        img = Image.open(io.BytesIO(raw)).convert("RGB")
        img.thumbnail((1400, 1400), Image.LANCZOS)
        path = os.path.join(OUT, name)
        img.save(path, "JPEG", quality=86, optimize=True)
        em = ii.get("extmetadata", {})
        rows.append({
            "file": name,
            "source": pages[0]["title"],
            "license": em.get("LicenseShortName", {}).get("value", "see source"),
            "artist": em.get("Artist", {}).get("value", "").replace("<", "&lt;"),
            "page": ii.get("descriptionurl", ""),
        })
        print(f"  saved {name}  ({img.width}x{img.height})  {rows[-1]['license']}")

    with open(os.path.join(OUT, "ATTRIBUTION.md"), "w", encoding="utf-8") as f:
        f.write("# Sample photo attribution\n\n")
        f.write("Demo photos from Wikimedia Commons. Licences as listed; each file keeps its original title.\n\n")
        for r in rows:
            artist = r["artist"].replace("&lt;", "<")
            f.write(f"- `{r['file']}` - {r['source']} - {r['license']} - {artist} - {r['page']}\n")
    with open(os.path.join(OUT, "attribution.json"), "w", encoding="utf-8") as f:
        json.dump(rows, f, indent=1, ensure_ascii=False)
    print(f"\n{len(rows)} photos in {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
