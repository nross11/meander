"""Build Brooklyn's walkable street graph from an OpenStreetMap .pbf file.

Usage: python3 build_graph.py <input.osm.pbf> <out_dir>

Outputs in <out_dir>:
  segments.csv      one row per block (edge) for loading into Postgres/pgRouting
  map_segments.json compact geometry for the browser map
  stats.json        counts used for sanity checks
"""
import csv
import json
import math
import sys
from collections import Counter, defaultdict

import osmium
from shapely import wkb
from shapely.geometry import Point
from shapely.prepared import prep

WALK_HIGHWAYS = {
    "primary", "primary_link", "secondary", "secondary_link", "tertiary", "tertiary_link",
    "residential", "unclassified", "living_street", "pedestrian", "footway", "path",
    "steps", "service", "track", "cycleway", "corridor", "trunk", "trunk_link",
}
# Service roads that are mostly not places people walk on purpose.
SKIP_SERVICE = {"parking_aisle", "drive-through"}
WALK_SPEED_MS = 1.35   # about 4.9 km/h, a common planning assumption
BIKE_SPEED_MS = 4.2    # about 15 km/h


def haversine(lon1, lat1, lon2, lat2):
    r = 6371008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def find_brooklyn(path):
    factory = osmium.geom.WKBFactory()
    fp = (osmium.FileProcessor(path)
          .with_areas(osmium.filter.KeyFilter("boundary"))
          .with_filter(osmium.filter.EntityFilter(osmium.osm.AREA)))
    for area in fp:
        t = area.tags
        if (t.get("boundary") == "administrative" and t.get("admin_level") == "7"
                and t.get("name") == "Brooklyn"):
            return wkb.loads(factory.create_multipolygon(area), hex=True)
    raise SystemExit("Brooklyn boundary (admin_level=7) not found in the file")


def walkable(tags):
    hw = tags.get("highway")
    if hw not in WALK_HIGHWAYS:
        return False
    if tags.get("foot") in ("no", "private") or tags.get("access") in ("no", "private"):
        return False
    if hw == "service" and tags.get("service") in SKIP_SERVICE:
        return False
    if hw in ("trunk", "trunk_link") and tags.get("foot") not in ("yes", "designated"):
        return False
    if tags.get("area") == "yes":
        return False
    return True


def bikeable(tags):
    hw = tags.get("highway")
    if tags.get("bicycle") in ("no", "dismount"):
        return False
    if hw in ("steps", "corridor"):
        return False
    if hw in ("footway", "pedestrian") and tags.get("bicycle") not in ("yes", "designated"):
        return False
    return True


def merge_blocks(map_segs):
    """Join pieces of the same street into whole blocks.

    OSM splits a street wherever any way touches it, including the crossings and sidewalks
    the map leaves out, so a block can arrive as a long piece with short slivers at each corner.
    Among the map's own pieces, a node used by exactly two pieces of the same street (same name
    and highway type) is only a joint, not an intersection, so the two pieces are merged there.
    """
    ends = defaultdict(list)
    for i, s in enumerate(map_segs):
        ends[s["source"]].append(i)
        ends[s["target"]].append(i)
    alive = [True] * len(map_segs)
    segs = [dict(s, coords=list(s["coords"])) for s in map_segs]
    for node, users in ends.items():
        users = [u for u in users if alive[u]]
        if len(users) != 2 or users[0] == users[1]:
            continue
        i, j = users
        a, b = segs[i], segs[j]
        if a["name"] != b["name"] or a["highway"] != b["highway"] or a["sub"] != b["sub"]:
            continue
        if {a["source"], a["target"]} == {b["source"], b["target"]}:
            continue  # two pieces closing a loop; keep them apart
        # Orient a to end at the node and b to start at it, then join.
        if a["source"] == node:
            a["coords"].reverse(); a["source"], a["target"] = a["target"], a["source"]
        if b["target"] == node:
            b["coords"].reverse(); b["source"], b["target"] = b["target"], b["source"]
        a["coords"] = a["coords"] + b["coords"][1:]
        a["target"] = b["target"]
        a["length_m"] += b["length_m"]
        a["oneway_bike"] = a["oneway_bike"] and b["oneway_bike"]
        a["bike_ok"] = a["bike_ok"] and b["bike_ok"]
        alive[j] = False
        # b's far end now belongs to a.
        far = ends[b["target"]]
        ends[b["target"]] = [i if u == j else u for u in far]
    return [s for s, ok in zip(segs, alive) if ok]


def main(src, out_dir):
    boundary = find_brooklyn(src)
    inside = prep(boundary)
    minx, miny, maxx, maxy = boundary.bounds
    print("boundary found", boundary.bounds, flush=True)

    ways = []  # (way_id, tags dict, [(node_id, lon, lat)])
    fp = (osmium.FileProcessor(src)
          .with_locations()
          .with_filter(osmium.filter.KeyFilter("highway")))
    for obj in fp:
        if not obj.is_way() or not walkable(obj.tags):
            continue
        try:
            nodes = [(n.ref, n.lon, n.lat) for n in obj.nodes]
        except osmium.InvalidLocationError:
            continue
        if len(nodes) < 2:
            continue
        hit = any(minx <= lon <= maxx and miny <= lat <= maxy and inside.contains(Point(lon, lat))
                  for _, lon, lat in nodes)
        if hit:
            ways.append((obj.id, dict(obj.tags), nodes))
    print("walkable ways", len(ways), flush=True)

    use = Counter()
    for _, _, nodes in ways:
        for i, (nid, _, _) in enumerate(nodes):
            use[nid] += 2 if i in (0, len(nodes) - 1) else 1

    segs = []
    for way_id, tags, nodes in ways:
        start = 0
        for i in range(1, len(nodes)):
            if i == len(nodes) - 1 or use[nodes[i][0]] > 1:
                part = nodes[start:i + 1]
                length = sum(haversine(a[1], a[2], b[1], b[2]) for a, b in zip(part, part[1:]))
                if length > 0:
                    segs.append({
                        "way_id": way_id, "source": part[0][0], "target": part[-1][0],
                        "coords": [(lon, lat) for _, lon, lat in part], "length_m": length,
                        "name": tags.get("name", ""), "highway": tags["highway"],
                        "oneway_bike": tags.get("oneway") in ("yes", "1") and tags.get("oneway:bicycle") != "no",
                        "bike_ok": bikeable(tags),
                        "sub": tags.get("footway", "") if tags["highway"] == "footway" else "",
                    })
                start = i

    with open(f"{out_dir}/segments.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "osm_way_id", "source_node", "target_node", "length_m", "walk_s", "bike_s",
                    "bike_oneway", "name", "highway", "footway_type", "geom_wkt"])
        for i, s in enumerate(segs):
            wkt = "LINESTRING(" + ",".join(f"{x:.7f} {y:.7f}" for x, y in s["coords"]) + ")"
            bike_s = round(s["length_m"] / BIKE_SPEED_MS, 1) if s["bike_ok"] else ""
            w.writerow([i, s["way_id"], s["source"], s["target"], round(s["length_m"], 1),
                        round(s["length_m"] / WALK_SPEED_MS, 1), bike_s, int(s["oneway_bike"]),
                        s["name"], s["highway"], s["sub"], wkt])

    # The map shows streets and paths, not the separately drawn sidewalks and crossings,
    # which run alongside streets and would double every block.
    map_segs = [s for s in segs if s["sub"] not in ("sidewalk", "crossing", "traffic_island")]
    map_segs = merge_blocks(map_segs)
    names = sorted({s["name"] for s in map_segs})
    name_idx = {n: i for i, n in enumerate(names)}
    kinds = sorted({s["highway"] for s in map_segs})
    kind_idx = {k: i for i, k in enumerate(kinds)}
    compact = {
        "names": names, "kinds": kinds,
        # each segment: [name index, kind index, length m, flat lon/lat list at 5 decimals]
        "segments": [[name_idx[s["name"]], kind_idx[s["highway"]], round(s["length_m"]),
                      [round(v, 5) for xy in s["coords"] for v in xy]] for s in map_segs],
    }
    with open(f"{out_dir}/map_segments.json", "w") as f:
        json.dump(compact, f, separators=(",", ":"))

    # Connectivity: share of walkable length in the largest connected piece.
    parent = {}
    def find(x):
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for s in segs:
        a, b = find(s["source"]), find(s["target"])
        if a != b:
            parent[a] = b
    comp_len = defaultdict(float)
    for s in segs:
        comp_len[find(s["source"])] += s["length_m"]
    largest_share = max(comp_len.values()) / sum(comp_len.values())

    by_kind = defaultdict(float)
    for s in segs:
        by_kind[s["highway"]] += s["length_m"] / 1000
    sub_km = defaultdict(float)
    for s in segs:
        if s["sub"]:
            sub_km[s["sub"]] += s["length_m"] / 1000
    stats = {"ways": len(ways), "segments": len(segs), "map_segments": len(map_segs),
             "largest_connected_share": round(largest_share, 4),
             "footway_km_by_type": {k: round(v, 1) for k, v in sorted(sub_km.items(), key=lambda kv: -kv[1])},
             "km_total": round(sum(by_kind.values()), 1),
             "km_by_kind": {k: round(v, 1) for k, v in sorted(by_kind.items(), key=lambda kv: -kv[1])}}
    with open(f"{out_dir}/stats.json", "w") as f:
        json.dump(stats, f, indent=1)
    print(json.dumps(stats, indent=1))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
