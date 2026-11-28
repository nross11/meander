"""Tag each map block with its Brooklyn neighborhood, for the completion counts.

Usage: python3 build_neighborhoods.py <NTA.geo.json> <public/map_segments.json> <public/neighborhoods.json>

Boundaries: NYC Department of City Planning's 2010 Neighborhood Tabulation Areas (NTAs),
simplified copy from https://raw.githubusercontent.com/nycehs/NYC_geography/master/NTA.geo.json
NTAs are planning areas, so some join several neighborhoods into one name.
Each block goes to the area containing its midpoint, or the nearest area within 150 m.
"""
import json
import sys

from shapely.geometry import Point, shape
from shapely.strtree import STRtree

nta_path, segs_path, out_path = sys.argv[1:4]
feats = [f for f in json.load(open(nta_path))["features"] if f["properties"]["BoroName"] == "Brooklyn"]
feats.sort(key=lambda f: f["properties"]["NTAName"])
names = [f["properties"]["NTAName"].replace("park-cemetery-etc-Brooklyn", "Parks and cemeteries") for f in feats]
geoms = [shape(f["geometry"]) for f in feats]
tree = STRtree(geoms)

def rings(g):
    polys = [g] if g.geom_type == "Polygon" else list(g.geoms)
    return [[round(v, 5) for xy in p.exterior.coords for v in xy] for p in polys]

segs = json.load(open(segs_path))["segments"]
codes, missing = [], 0
for _, _, _, flat in segs:
    m = (len(flat) // 4) * 2
    pt = Point(flat[m], flat[m + 1])
    hit = [i for i in tree.query(pt) if geoms[i].covers(pt)]
    if not hit:
        i = tree.nearest(pt)
        hit = [i] if geoms[i].distance(pt) * 85000 < 150 else []
    if hit:
        codes.append(chr(48 + int(hit[0])))
    else:
        codes.append("~"); missing += 1

json.dump({"source": "NYC DCP 2010 Neighborhood Tabulation Areas (simplified by nycehs/NYC_geography)",
           "names": names, "rings": [rings(g) for g in geoms], "seg": "".join(codes)},
          open(out_path, "w"), separators=(",", ":"))
print(len(names), "areas;", len(segs), "blocks;", missing, "outside any area")
