#!/usr/bin/env python3
"""
TecLin – PV-helyszínkereső (parkolók, bányatavak/víztározók, rekultivációs
és barnamezős területek, zajvédő falak) OpenStreetMap-adatokból.

Bemenet: egy .osm.pbf fájl (pl. Geofabrik hungary-latest.osm.pbf).
Kimenet: GeoJSON rétegek QGIS-hez, pontozott Excel-lista, HTML-térkép.

Futtatás:
    python pv_helyszinkereso.py hungary-latest.osm.pbf --out kimenet/

Minden fajlagos érték (kWp/m², kWh/kWp, súlyok) a FELTETELEZESEK és
SULYOK szótárban van, BECSLÉS – projektszinten PVGIS-szel, statikai és
DSO-egyeztetéssel pontosítandó.
"""
from __future__ import annotations

import argparse
import math
import re
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import osmium
import pandas as pd
import shapely.wkb
from shapely.geometry import Point

EOV = "EPSG:23700"  # magyar vetület, méterben számol
WGS = "EPSG:4326"

# ---------------------------------------------------------------------------
# FELTÉTELEZÉSEK (becslések, nem mért adatok)
# ---------------------------------------------------------------------------
FELTETELEZESEK = {
    # kategória: (min. méret, fajlagos teljesítmény, fajlagos hozam kWh/kWp/év, szerkezeti költségpont 0–1)
    "parkolo": dict(min_m2=5_000, kwp_per_m2=0.08, kwh_per_kwp=1_150, szerkezet=0.55,
                    leiras="Nyitott felszíni parkoló, carport (utakkal együtt számolt bruttó terület)"),
    "viz": dict(min_m2=20_000, kwp_per_m2=0.035, kwh_per_kwp=1_150, szerkezet=0.50,
                leiras="Úszó PV állóvízen, kb. 40% lefedéssel"),
    "hulladeklerako": dict(min_m2=10_000, kwp_per_m2=0.045, kwh_per_kwp=1_250, szerkezet=0.75,
                           leiras="Rekultivált lerakó, ballasztos/talpas földi rendszer"),
    "barnamezo": dict(min_m2=10_000, kwp_per_m2=0.05, kwh_per_kwp=1_250, szerkezet=0.90,
                      leiras="Barnamezős terület, hagyományos földi rendszer"),
    "zajvedo_fal": dict(min_m=200, kwp_per_m=0.30, kwh_per_kwp=900, szerkezet=0.35,
                        leiras="Zajvédő falba integrált/ráépített panelek (függőleges, kisebb hozam)"),
}

SULYOK = {  # összesen 100
    "fogyaszto": 30,
    "halozat": 25,
    "szerkezet": 20,
    "meret": 15,
    "engedely": 10,
}

FOGYASZTO_PUFFER_M = 300        # ennyin belül keresünk nappali fogyasztót
FOGYASZTO_TELITES_M2 = 50_000   # ekkora fogyasztói terület = maximális pont
VIZ_TIPUSOK = {"lake", "pond", "reservoir", "quarry", "basin", "fishpond", "lagoon"}
BANYA_REGEX = re.compile(r"bány|kavics|homok|agyag|kotr", re.I)
FOGYASZTO_EPULET = {"industrial", "warehouse", "retail", "commercial", "supermarket",
                    "factory", "hospital", "office", "manufacture"}


def _feszultseg(tags) -> int:
    v = tags.get("voltage", "")
    nums = [int(x) for x in re.findall(r"\d+", v)]
    return max(nums) if nums else 0


def _rekreacios(t) -> bool:
    return (t.get("leisure") in ("beach_resort", "bathing_place", "swimming_area", "marina", "water_park")
            or t.get("natural") == "beach" or t.get("tourism") == "camp_site" or t.get("sport") == "swimming")


class OsmGyujto(osmium.SimpleHandler):
    """Egy menetben kigyűjti a szükséges területeket, vonalakat, pontokat."""

    def __init__(self):
        super().__init__()
        self.wkb = osmium.geom.WKBFactory()
        self.jelolt, self.fogyaszto, self.vedett, self.banya = [], [], [], []
        self.pihenohely, self.alallomas, self.zajfal = [], [], []
        self.rekreacio, self.belvaros = [], []

    # --- segéd ---
    def _geom(self, a):
        try:
            return shapely.wkb.loads(self.wkb.create_multipolygon(a), hex=True)
        except Exception:
            return None

    def _osm_ref(self, a):
        return ("way/" if a.from_way() else "relation/") + str(a.orig_id())

    # --- pontok ---
    def node(self, n):
        if _rekreacios(n.tags) and n.location.valid():
            self.rekreacio.append(dict(geometry=Point(n.location.lon, n.location.lat)))
        if n.tags.get("power") == "substation" and n.location.valid():
            self.alallomas.append(dict(osm=f"node/{n.id}", nev=n.tags.get("name", ""),
                                       kv=_feszultseg(n.tags) / 1000,
                                       geometry=Point(n.location.lon, n.location.lat)))

    # --- vonalak (zajvédő falak) ---
    def way(self, w):
        t = w.tags
        if t.get("wall") == "noise_barrier" or t.get("barrier") == "noise_barrier":
            try:
                g = shapely.wkb.loads(self.wkb.create_linestring(w), hex=True)
            except Exception:
                return
            self.zajfal.append(dict(osm=f"way/{w.id}", nev=t.get("name", ""),
                                    tipus="zajvedo_fal", geometry=g))

    # --- területek ---
    def area(self, a):
        t = a.tags
        kat = None
        if t.get("amenity") == "parking":
            if t.get("parking") in ("underground", "multi-storey", "rooftop") or "building" in t:
                return
            kat = "parkolo"
        elif t.get("natural") == "water" and t.get("water", "lake") in VIZ_TIPUSOK:
            kat = "viz"
        elif t.get("landuse") in ("reservoir", "basin"):
            kat = "viz"
        elif t.get("landuse") == "landfill":
            kat = "hulladeklerako"
        elif t.get("landuse") == "brownfield":
            kat = "barnamezo"

        if kat:
            g = self._geom(a)
            if g is not None:
                self.jelolt.append(dict(osm=self._osm_ref(a), nev=t.get("name", ""), tipus=kat,
                                        alcimke=t.get("water", t.get("parking", t.get("landuse", ""))),
                                        hozzaferes=t.get("access", ""), geometry=g))
            return

        lu, b = t.get("landuse"), t.get("building")
        if lu in ("industrial", "commercial", "retail") or b in FOGYASZTO_EPULET \
                or t.get("shop") in ("mall", "supermarket") or t.get("amenity") == "hospital":
            g = self._geom(a)
            if g is not None:
                self.fogyaszto.append(dict(tipus=lu or b or t.get("shop") or "hospital", geometry=g))
        if t.get("boundary") in ("protected_area", "national_park") or t.get("leisure") == "nature_reserve":
            g = self._geom(a)
            if g is not None:
                self.vedett.append(dict(nev=t.get("name", ""), geometry=g))
        if lu == "quarry":
            g = self._geom(a)
            if g is not None:
                self.banya.append(dict(geometry=g))
        if _rekreacios(t):
            g = self._geom(a)
            if g is not None:
                self.rekreacio.append(dict(geometry=g))
        if lu == "residential":
            g = self._geom(a)
            if g is not None:
                self.belvaros.append(dict(geometry=g))
        if t.get("highway") in ("rest_area", "services"):
            g = self._geom(a)
            if g is not None:
                self.pihenohely.append(dict(geometry=g))
        if t.get("power") == "substation":
            g = self._geom(a)
            if g is not None:
                self.alallomas.append(dict(osm=self._osm_ref(a), nev=t.get("name", ""),
                                           kv=_feszultseg(t) / 1000, geometry=g.centroid))


def gdf(rows, cols=("geometry",)):
    if not rows:
        return gpd.GeoDataFrame(columns=list(cols), geometry="geometry", crs=WGS).to_crs(EOV)
    return gpd.GeoDataFrame(rows, geometry="geometry", crs=WGS).to_crs(EOV)


def lin(x, jo, rossz):
    """1 pont 'jo' értéknél, 0 pont 'rossz' értéknél, köztük lineáris."""
    if pd.isna(x):
        return 0.0
    return float(np.clip((rossz - x) / (rossz - jo), 0, 1))


def legkozelebbi(jeloltek, pontok):
    if pontok.empty:
        return pd.Series(np.nan, index=jeloltek.index)
    j = gpd.sjoin_nearest(jeloltek[["geometry"]], pontok[["geometry"]], distance_col="d")
    return j.groupby(level=0)["d"].min().reindex(jeloltek.index)


def elemzes(pbf: Path, out: Path, top_n: int):
    out.mkdir(parents=True, exist_ok=True)
    print(f"[1/5] OSM beolvasása: {pbf}")
    h = OsmGyujto()
    h.apply_file(str(pbf), locations=True, idx="flex_mem")

    jel = gdf(h.jelolt)
    fogy, ved = gdf(h.fogyaszto), gdf(h.vedett)
    banya, piheno = gdf(h.banya), gdf(h.pihenohely)
    alall = gdf(h.alallomas, ("osm", "nev", "kv", "geometry"))
    zaj = gdf(h.zajfal)
    print(f"      jelöltek: {len(jel)}, zajfal-szakasz: {len(zaj)}, alállomás: {len(alall)}, "
          f"fogyasztó: {len(fogy)}, védett: {len(ved)}")

    # ---- méret, szűrés ----
    print("[2/5] Méret és fajlagos teljesítmény")
    jel["geometry"] = jel.geometry.buffer(0)
    jel["terulet_m2"] = jel.area
    jel = jel[jel.apply(lambda r: r.terulet_m2 >= FELTETELEZESEK[r.tipus]["min_m2"], axis=1)].copy()
    # azonos felület többszörös térképezése (pl. parkoló a parkolóban): a kisebbet dobjuk
    jel = jel.sort_values("terulet_m2", ascending=False).reset_index(drop=True)
    # azonos típusú, egymást >=60%-ban fedő poligonokból csak a legnagyobb marad
    p = gpd.sjoin(jel[["tipus", "geometry"]], jel[["tipus", "geometry"]], predicate="intersects")
    p = p[(p.index < p.index_right) & (p.tipus_left == p.tipus_right)]
    dob = set()
    for i, j in zip(p.index, p.index_right):
        if i in dob:
            continue
        kisebb = jel.geometry[j]
        if kisebb.intersection(jel.geometry[i]).area >= 0.6 * kisebb.area:
            dob.add(j)
    jel = jel.drop(index=list(dob))

    if not zaj.empty:
        # egymáshoz 20 m-en belüli zajfal-szakaszok összevonása
        egy = zaj.buffer(20).union_all()
        darabok = list(getattr(egy, "geoms", [egy]))
        zrows = []
        for d in darabok:
            szakasz = zaj[zaj.intersects(d)]
            zrows.append(dict(osm=";".join(szakasz.osm.head(5)), nev=", ".join(sorted({n for n in szakasz.nev if n}))[:80],
                              tipus="zajvedo_fal", alcimke="noise_barrier", hozzaferes="",
                              hossz_m=szakasz.length.sum(), geometry=d))
        zaj = gpd.GeoDataFrame(zrows, geometry="geometry", crs=EOV)
        zaj = zaj[zaj.hossz_m >= FELTETELEZESEK["zajvedo_fal"]["min_m"]]
        zaj["terulet_m2"] = np.nan
        jel = pd.concat([jel, zaj], ignore_index=True)
    jel = jel.reset_index(drop=True)

    def kwp(r):
        f = FELTETELEZESEK[r.tipus]
        return r.hossz_m * f["kwp_per_m"] if r.tipus == "zajvedo_fal" else r.terulet_m2 * f["kwp_per_m2"]

    jel["becsult_kwp"] = jel.apply(kwp, axis=1)
    jel["becsult_mwh_ev"] = jel.apply(lambda r: r.becsult_kwp * FELTETELEZESEK[r.tipus]["kwh_per_kwp"] / 1000, axis=1)

    # ---- jellemzők ----
    print("[3/5] Hálózat, fogyasztók, védettség")
    hv = alall[alall.kv >= 100]
    kozep = alall[(alall.kv == 0) | ((alall.kv >= 10) & (alall.kv < 100))]
    jel["tav_nagyfesz_alallomas_m"] = legkozelebbi(jel, hv)
    jel["tav_barmely_alallomas_m"] = legkozelebbi(jel, alall)
    jel["tav_kozepfesz_trafo_m"] = legkozelebbi(jel, kozep)

    puffer = gpd.GeoDataFrame(geometry=jel.geometry.buffer(FOGYASZTO_PUFFER_M), crs=EOV)
    if not fogy.empty:
        fogy["geometry"] = fogy.geometry.buffer(0)
        fogy_u = fogy.union_all()
        jel["fogyaszto_m2_300m"] = [g.intersection(fogy_u).area for g in puffer.geometry]
        # parkolónál a saját telek is számít (bolt/ipari telek), de magát a parkolót levonjuk
        jel["fogyaszto_m2_300m"] = (jel.fogyaszto_m2_300m - jel.geometry.intersection(fogy_u).area * (jel.tipus != "parkolo")).clip(lower=0)
    else:
        jel["fogyaszto_m2_300m"] = 0.0

    if not ved.empty:
        ved_u = ved.geometry.buffer(0).union_all()
        jel["vedett_atfedes_pct"] = [
            (g.buffer(30).intersection(ved_u).area / g.buffer(30).area * 100) for g in jel.geometry]
    else:
        jel["vedett_atfedes_pct"] = 0.0

    banya_u = banya.geometry.buffer(50).union_all() if not banya.empty else None
    jel["banyato_gyanu"] = jel.apply(
        lambda r: r.tipus == "viz" and (r.alcimke == "quarry" or bool(BANYA_REGEX.search(r.nev or ""))
                                        or (banya_u is not None and r.geometry.intersects(banya_u))), axis=1)
    rek = gdf(h.rekreacio)
    rek_u = rek.geometry.buffer(100).union_all() if not rek.empty else None
    jel["rekreacios_hasznalat"] = jel.apply(
        lambda r: r.tipus == "viz" and rek_u is not None and r.geometry.intersects(rek_u), axis=1)
    # lakóövezettel (residential) körülvett barnamező/lerakó: magas alternatív telekérték, PV-re kevésbé reális
    lak = gdf(h.belvaros)
    if not lak.empty:
        lak_u = lak.geometry.buffer(0).union_all()
        jel["lakoovezet_arany_500m"] = [
            (g.buffer(500).difference(g).intersection(lak_u).area / g.buffer(500).difference(g).area * 100)
            if t != "zajvedo_fal" else np.nan for g, t in zip(jel.geometry, jel.tipus)]
    else:
        jel["lakoovezet_arany_500m"] = 0.0
    piheno_u = piheno.geometry.buffer(30).union_all() if not piheno.empty else None
    jel["autopalya_piheno"] = jel.apply(
        lambda r: r.tipus == "parkolo" and piheno_u is not None and r.geometry.intersects(piheno_u), axis=1)

    # ---- pontozás ----
    print("[4/5] Pontozás")
    jel["p_fogyaszto"] = (jel.fogyaszto_m2_300m / FOGYASZTO_TELITES_M2).clip(0, 1)
    jel["p_halozat"] = jel.apply(lambda r: 0.6 * lin(r.tav_nagyfesz_alallomas_m, 1_000, 10_000)
                                 + 0.4 * lin(r.tav_barmely_alallomas_m, 200, 3_000), axis=1)
    jel["p_szerkezet"] = jel.tipus.map(lambda t: FELTETELEZESEK[t]["szerkezet"])
    jel["p_meret"] = jel.becsult_kwp.apply(lambda k: float(np.clip(math.log10(max(k, 1) / 100) / math.log10(50), 0, 1)))
    jel["p_engedely"] = 1 - (jel.vedett_atfedes_pct / 50).clip(0, 1)
    # víz: nem bányató (természetes tó, horgásztó) -> engedélyezési kockázat
    jel.loc[(jel.tipus == "viz") & ~jel.banyato_gyanu & (jel.alcimke != "reservoir"), "p_engedely"] *= 0.5
    jel.loc[jel.rekreacios_hasznalat, "p_engedely"] *= 0.2
    jel.loc[jel.rekreacios_hasznalat, "p_szerkezet"] *= 0.5  # konfliktus: strand, horgászat, üdülés
    varosi = jel.tipus.isin(["barnamezo", "hulladeklerako"]) & (jel.lakoovezet_arany_500m > 35)
    jel.loc[varosi, "p_szerkezet"] *= 0.6  # alternatív (ingatlanfejlesztési) hasznosítás kockázata
    jel.loc[jel.hozzaferes.isin(["private", "customers"]) & (jel.tipus == "parkolo"), "p_engedely"] *= 0.9
    jel["pontszam"] = sum(jel[f"p_{k}"] * w for k, w in SULYOK.items()).round(1)
    jel = jel.sort_values("pontszam", ascending=False).reset_index(drop=True)

    # ---- mentés ----
    print("[5/5] Kimenetek mentése")
    jel_wgs = jel.to_crs(WGS)
    c = jel.geometry.centroid.to_crs(WGS)
    jel_wgs["lat"], jel_wgs["lon"] = c.y.round(6), c.x.round(6)
    jel_wgs["osm_link"] = "https://www.openstreetmap.org/" + jel_wgs.osm.str.split(";").str[0]
    jel_wgs["google_maps"] = "https://www.google.com/maps/@" + jel_wgs.lat.astype(str) + "," + jel_wgs.lon.astype(str) + ",400m/data=!3m1!1e3"
    for kat in FELTETELEZESEK:
        r = jel_wgs[jel_wgs.tipus == kat]
        if not r.empty:
            r.to_file(out / f"{kat}.geojson", driver="GeoJSON")
    alall.to_crs(WGS).to_file(out / "alallomasok.geojson", driver="GeoJSON") if not alall.empty else None
    jel_wgs.drop(columns="geometry").to_csv(out / "jeloltek_osszes.csv", index=False, encoding="utf-8-sig")
    return jel_wgs, alall.to_crs(WGS)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pbf", type=Path)
    ap.add_argument("--out", type=Path, default=Path("kimenet"))
    ap.add_argument("--top", type=int, default=50)
    ap.add_argument("--regio", default="", help="Régió neve a riport címében")
    a = ap.parse_args()
    jel, alall = elemzes(a.pbf, a.out, a.top)
    from riport import excel_riport, terkep
    excel_riport(jel, a.out / "PV_helyszinek_rangsor.xlsx", a.top, a.regio, FELTETELEZESEK, SULYOK)
    terkep(jel, alall, a.out / "PV_helyszinek_terkep.html", a.top)
    print(jel.groupby("tipus").agg(db=("pontszam", "size"), mwp=("becsult_kwp", lambda s: round(s.sum() / 1000, 1))))
