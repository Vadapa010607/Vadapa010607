"""Tájékozódási háttérrétegek kinyerése az OSM-fájlból (utak, vasút, vizek, beépítettség)."""
import json
import sys

import geopandas as gpd
import osmium
import shapely.wkb
from shapely.geometry import mapping

WGS, EOV = "EPSG:4326", "EPSG:23700"
UT = {"motorway": 3, "trunk": 3, "primary": 2, "secondary": 1}


class H(osmium.SimpleHandler):
    def __init__(self):
        super().__init__()
        self.w = osmium.geom.WKBFactory()
        self.ut, self.vasut, self.viz, self.varos = [], [], [], []

    def way(self, o):
        t = o.tags
        h, r = t.get("highway"), t.get("railway")
        if h in UT or r == "rail":
            try:
                g = shapely.wkb.loads(self.w.create_linestring(o), hex=True)
            except Exception:
                return
            if h in UT:
                self.ut.append(dict(r=UT[h], geometry=g))
            elif t.get("usage") == "main" or t.get("electrified"):
                self.vasut.append(dict(geometry=g))

    def area(self, a):
        t = a.tags
        viz = t.get("natural") == "water" or t.get("waterway") == "riverbank"
        var = t.get("landuse") in ("residential", "industrial", "commercial", "retail")
        if not (viz or var):
            return
        try:
            g = shapely.wkb.loads(self.w.create_multipolygon(a), hex=True)
        except Exception:
            return
        (self.viz if viz else self.varos).append(dict(geometry=g))


def ment(rows, nev, min_m2=0, tur=40, bbox=None, extra=()):
    if not rows:
        return
    g = gpd.GeoDataFrame(rows, geometry="geometry", crs=WGS).to_crs(EOV)
    if min_m2:
        g = g[g.area >= min_m2]
    if bbox is not None:
        g = g[g.intersects(bbox)]
    g["geometry"] = g.geometry.simplify(tur).buffer(0) if min_m2 else g.geometry.simplify(tur)
    g = g[~g.geometry.is_empty]
    g = g.to_crs(WGS)
    feats = []
    for _, r in g.iterrows():
        p = {k: r[k] for k in extra if k in r}
        feats.append(dict(type="Feature", properties=p, geometry=mapping(r.geometry)))
    out = json.dumps(dict(type="FeatureCollection", features=feats))
    # koordináták 5 tizedesre (kb. 1 m) a méret miatt
    import re
    out = re.sub(r"(\d+\.\d{5})\d+", r"\1", out)
    open(f"{nev}.geojson", "w").write(out)
    print(f"{nev}: {len(feats)} elem, {len(out)/1024:.0f} KB")


if __name__ == "__main__":
    pbf, jeloltek = sys.argv[1], sys.argv[2]
    j = gpd.read_file(jeloltek).to_crs(EOV)
    bbox = j.total_bounds
    from shapely.geometry import box
    teglalap = box(*bbox).buffer(3000)
    h = H()
    h.apply_file(pbf, locations=True, idx="flex_mem")
    ment(h.ut, "ut", tur=60, bbox=teglalap, extra=("r",))
    ment(h.vasut, "vasut", tur=60, bbox=teglalap)
    ment(h.viz, "viz_hatter", min_m2=40_000, tur=80, bbox=teglalap)
    ment(h.varos, "varos", min_m2=150_000, tur=120, bbox=teglalap)
