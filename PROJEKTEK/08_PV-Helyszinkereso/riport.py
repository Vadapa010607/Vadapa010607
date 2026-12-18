"""TecLin arculatú Excel-riport és HTML-térkép a PV-helyszínkereső eredményéből."""
from __future__ import annotations

from datetime import date

import folium
from folium.plugins import MarkerCluster
import pandas as pd

ERDO, ZOLD, LIME, TAVASZ = "#285039", "#41b93c", "#81cc29", "#a7e66e"
SZOVEG, HALVANY, VONAL, TINT, ZOLD_SZ = "#1f2a24", "#5c6660", "#d9e3dc", "#f2f9ec", "#2b7d28"

KAT_NEV = {
    "parkolo": "Parkoló (carport)",
    "viz": "Állóvíz (úszó PV)",
    "hulladeklerako": "Rekultivált lerakó",
    "barnamezo": "Barnamezős terület",
    "zajvedo_fal": "Zajvédő fal",
}
KAT_SZIN = {"parkolo": ZOLD, "viz": "#2f7fb8", "hulladeklerako": "#8a6d3b",
            "barnamezo": "#5c6660", "zajvedo_fal": "#e8a317"}

OSZLOPOK = [
    ("hely", "#", 5), ("pontszam", "Pontszám (0–100)", 11), ("nev", "Név (OSM)", 30),
    ("alcimke", "OSM altípus", 13), ("terulet_ha", "Terület (ha)", 10), ("hossz_m", "Hossz (m)", 10),
    ("becsult_kwp", "Becsült teljesítmény (kWp)", 14), ("becsult_mwh_ev", "Becsült termelés (MWh/év)", 14),
    ("tav_nagyfesz_alallomas_m", "Táv. ≥100 kV alállomás (m)", 14),
    ("tav_barmely_alallomas_m", "Táv. bármely alállomás (m)", 14),
    ("fogyaszto_m2_300m", "Fogyasztói terület 300 m-en belül (m²)", 16),
    ("vedett_atfedes_pct", "Védett átfedés (%)", 10), ("jelzok", "Jelzők", 18),
    ("lat", "Szélesség", 10), ("lon", "Hosszúság", 10), ("google_maps", "Műholdkép", 12), ("osm_link", "OSM", 12),
]


def _elokeszit(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    d["terulet_ha"] = d.terulet_m2 / 10_000
    if "hossz_m" not in d:
        d["hossz_m"] = float("nan")
    j = []
    for _, r in d.iterrows():
        x = []
        if r.get("banyato_gyanu"):
            x.append("bányató")
        if r.get("rekreacios_hasznalat"):
            x.append("strand/üdülő/horgász – konfliktus!")
        if r.get("tipus") in ("barnamezo", "hulladeklerako") and r.get("lakoovezet_arany_500m", 0) > 35:
            x.append("lakóövezetbe ékelt – alternatív hasznosítás")
        if r.get("autopalya_piheno"):
            x.append("autópálya-pihenő")
        if r.get("hozzaferes") in ("private", "customers"):
            x.append(f"hozzáférés: {r.hozzaferes}")
        if r.vedett_atfedes_pct > 5:
            x.append("védett terület!")
        j.append(", ".join(x))
    d["jelzok"] = j
    return d


def excel_riport(df, path, top_n, regio, feltetelezesek, sulyok):
    d = _elokeszit(df)
    with pd.ExcelWriter(path, engine="xlsxwriter") as xw:
        wb = xw.book
        F = dict(font_name="Calibri", font_size=10, font_color=SZOVEG)
        cim = wb.add_format(dict(F, font_name="Arial", font_size=18, bold=True, font_color=ERDO))
        alcim = wb.add_format(dict(F, font_size=10, font_color=HALVANY, italic=True))
        h2 = wb.add_format(dict(F, font_name="Arial", font_size=12, bold=True, font_color=ERDO))
        fej = wb.add_format(dict(F, bold=True, font_color="#ffffff", bg_color=ERDO, text_wrap=True,
                                 valign="vcenter", border=1, border_color=VONAL))
        def cell(num=None, zebra=False, **kw):
            fm = dict(F, border=1, border_color=VONAL, valign="top", **kw)
            if num:
                fm["num_format"] = num
            if zebra:
                fm["bg_color"] = TINT
            return wb.add_format(fm)
        fmt = {}
        for z in (False, True):
            fmt[("txt", z)] = cell(zebra=z, text_wrap=True)
            fmt[("int", z)] = cell("#,##0", z)
            fmt[("dec", z)] = cell("#,##0.0", z)
            fmt[("dec2", z)] = cell("0.00", z)
            fmt[("geo", z)] = cell("0.0000", z)
            fmt[("pont", z)] = cell("0.0", z, bold=True, font_color=ZOLD_SZ)
            fmt[("link", z)] = cell(zebra=z, font_color=ZOLD_SZ, underline=1)
        kpi_ertek = wb.add_format(dict(F, font_name="Arial", font_size=20, bold=True, font_color=ZOLD, align="left"))
        kpi_cimke = wb.add_format(dict(F, font_color=HALVANY))
        jegyzet = wb.add_format(dict(F, font_size=9, font_color=HALVANY, text_wrap=True, valign="top"))

        tipus_fmt = {"pontszam": "pont", "terulet_ha": "dec2", "hossz_m": "int", "becsult_kwp": "int",
                     "becsult_mwh_ev": "int", "tav_nagyfesz_alallomas_m": "int", "tav_barmely_alallomas_m": "int",
                     "fogyaszto_m2_300m": "int", "vedett_atfedes_pct": "dec", "lat": "geo", "lon": "geo", "hely": "int"}

        def tabla(ws, sor, adat, oszlopok):
            for c, (_, nev, sz) in enumerate(oszlopok):
                ws.write(sor, c, nev, fej)
                ws.set_column(c, c, sz)
            ws.set_row(sor, 42)
            for i, (_, r) in enumerate(adat.iterrows()):
                z = i % 2 == 1
                for c, (k, _, _) in enumerate(oszlopok):
                    v = r.get(k)
                    if k in ("google_maps", "osm_link"):
                        ws.write_url(sor + 1 + i, c, v, fmt[("link", z)], string="megnyit")
                    elif v is None or (isinstance(v, float) and pd.isna(v)):
                        ws.write_blank(sor + 1 + i, c, None, fmt[("txt", z)])
                    elif k in tipus_fmt:
                        ws.write_number(sor + 1 + i, c, float(v), fmt[(tipus_fmt[k], z)])
                    else:
                        ws.write(sor + 1 + i, c, v, fmt[("txt", z)])
            return sor + 1 + len(adat)

        # --- Összefoglaló ---
        ws = wb.add_worksheet("Összefoglaló")
        ws.hide_gridlines(2)
        ws.set_column(0, 0, 3)
        ws.write(1, 1, "PV-helyszínkereső – rangsor" + (f" ({regio})" if regio else ""), cim)
        ws.write(2, 1, f"TecLin Kft. | belső munkaanyag | {date.today():%Y.%m.%d.} | Forrás: OpenStreetMap (ODbL). "
                       "Minden teljesítmény- és termelési adat becslés.", alcim)
        kpis = [(f"{len(d):,}".replace(",", " "), "jelölt helyszín"),
                (f"{d.becsult_kwp.sum() / 1000:,.0f}".replace(",", " "), "MWp becsült bruttó potenciál"),
                (f"{(d.pontszam >= 80).sum()}", "helyszín ≥ 80 ponttal"),
                (f"{d.head(top_n).becsult_kwp.sum() / 1000:,.0f}".replace(",", " "), f"MWp a top {top_n}-ban")]
        for i, (v, l) in enumerate(kpis):
            ws.write(4, 1 + i * 3, v, kpi_ertek)
            ws.write(5, 1 + i * 3, l, kpi_cimke)

        ws.write(7, 1, "Kategóriánként", h2)
        osz = d.groupby("tipus").agg(db=("pontszam", "size"), kwp=("becsult_kwp", "sum"), mwh=("becsult_mwh_ev", "sum"),
                                     atl=("pontszam", "mean"), max_=("pontszam", "max"), p60=("pontszam", lambda s: (s >= 80).sum()))
        osz = osz.reset_index()
        osz["kategoria"] = osz.tipus.map(KAT_NEV)
        osz["mwp"] = osz.kwp / 1000
        osz["gwh"] = osz.mwh / 1000
        k_osz = [("kategoria", "Kategória", 24), ("db", "Jelöltek (db)", 12), ("p60", "≥ 80 pont (db)", 12),
                 ("mwp", "Becsült potenciál (MWp)", 14), ("gwh", "Becsült termelés (GWh/év)", 14),
                 ("atl", "Átlagpont", 10), ("max_", "Legjobb pont", 10)]
        for k in ("db", "p60"):
            tipus_fmt[k] = "int"
        for k in ("mwp", "gwh", "atl", "max_"):
            tipus_fmt[k] = "dec"
        osz["_"] = ""
        s = tabla(ws, 8, osz, [("_", "", 3)] + k_osz)
        ws.write(s + 1, 1, "Pontszám = 30% helyi fogyasztó + 25% hálózati közelség + 20% szerkezeti költség + "
                           "15% méret + 10% engedélyezhetőség. Részletek: Módszertan lap.", jegyzet)
        ws.set_column(1, 1, 24)
        for c in (4, 7, 10):
            ws.set_column(c, c, 14)

        ws = wb.add_worksheet("Top 25")
        ws.write(0, 0, "Top 25 helyszín összesítve", cim)
        ws.write(1, 0, "Utóellenőrzés nélkül nem ajánlható ügyfélnek: műholdkép, tulajdonos, HÉSZ, DSO-kapacitás.", alcim)
        top = d.head(25).copy()
        top["hely"] = range(1, len(top) + 1)
        top["kategoria"] = top.tipus.map(KAT_NEV)
        t_osz = [("hely", "#", 5), ("pontszam", "Pont", 8), ("kategoria", "Kategória", 22), ("nev", "Név", 30),
                 ("becsult_kwp", "kWp (becsl.)", 11), ("tav_nagyfesz_alallomas_m", "Táv. ≥100 kV (m)", 12),
                 ("fogyaszto_m2_300m", "Fogyasztói ter. 300 m (m²)", 14), ("jelzok", "Jelzők", 22),
                 ("google_maps", "Műholdkép", 10)]
        tabla(ws, 3, top, t_osz)
        ws.freeze_panes(4, 0)

        # --- kategórialapok ---
        for kat, nev in KAT_NEV.items():
            r = d[d.tipus == kat].head(top_n).copy()
            if r.empty:
                continue
            r["hely"] = range(1, len(r) + 1)
            ws = wb.add_worksheet(nev[:31])
            ws.write(0, 0, f"Top {len(r)} – {nev}", cim)
            ws.write(1, 0, feltetelezesek[kat]["leiras"], alcim)
            oszl = [o for o in OSZLOPOK if not (kat == "zajvedo_fal" and o[0] == "terulet_ha")
                    and not (kat != "zajvedo_fal" and o[0] == "hossz_m")]
            tabla(ws, 3, r, oszl)
            ws.freeze_panes(4, 3)
            ws.autofilter(3, 0, 3 + len(r), len(oszl) - 1)

        # --- Feltételezések ---
        ws = wb.add_worksheet("Feltételezések")
        ws.write(0, 0, "Bemenő feltételezések (becslések)", cim)
        ws.write(1, 0, "Nem mért adatok: helyszínenként PVGIS-szel, statikai vizsgálattal és DSO-egyeztetéssel pontosítandók.", alcim)
        f_rows = []
        for k, f in feltetelezesek.items():
            f_rows.append(dict(kategoria=KAT_NEV[k], minm=f.get("min_m2", f.get("min_m")),
                               mert="m²" if "min_m2" in f else "m (hossz)",
                               fajl=f.get("kwp_per_m2", f.get("kwp_per_m")),
                               fajl_m="kWp/m²" if "kwp_per_m2" in f else "kWp/folyóméter",
                               hozam=f["kwh_per_kwp"], szerk=f["szerkezet"], leiras=f["leiras"]))
        f_osz = [("kategoria", "Kategória", 24), ("minm", "Minimális méret", 12), ("mert", "Mértékegység", 12),
                 ("fajl", "Fajlagos teljesítmény", 12), ("fajl_m", "Egység", 14),
                 ("hozam", "Fajlagos hozam (kWh/kWp/év)", 14), ("szerk", "Szerkezeti költségpont (0–1, 1 = olcsó)", 16),
                 ("leiras", "Megjegyzés", 50)]
        tipus_fmt.update(minm="int", fajl="dec2", hozam="int", szerk="dec2")
        s = tabla(ws, 3, pd.DataFrame(f_rows), f_osz)
        ws.write(s + 2, 0, "Súlyok", h2)
        s = tabla(ws, s + 3, pd.DataFrame([dict(sz=k, w=v) for k, v in sulyok.items()]),
                  [("sz", "Szempont", 24), ("w", "Súly (%)", 12)])
        tipus_fmt["w"] = "int"

        # --- Módszertan ---
        ws = wb.add_worksheet("Módszertan")
        ws.set_column(0, 0, 120)
        sorok = [
            ("Módszertan és korlátok", cim),
            ("Adatforrás: OpenStreetMap (© OSM-közreműködők, ODbL). Az OSM lefedettsége egyenetlen: hiányzó vagy "
             "pontatlan térképezés miatt jó helyszín kimaradhat, illetve rossz bekerülhet.", None),
            ("Helyi fogyasztó (30%): a jelölt 300 m-es környezetébe eső ipari, kereskedelmi, kiskereskedelmi terület és "
             "nagy csarnok/áruház/kórház alapterülete. 50 000 m² felett maximális pont. Közelítés, nem mért fogyasztás.", None),
            ("Hálózati közelség (25%): 60% a legközelebbi ≥100 kV-os alállomás távolsága (1 km-en belül 1 pont, 10 km-nél 0), "
             "40% a legközelebbi bármely OSM-alállomás/trafó (200 m → 1, 3 km → 0). A szabad csatlakozási kapacitást "
             "ez NEM mutatja: azt a területileg illetékes elosztótól (DSO) kell lekérdezni.", None),
            ("Szerkezeti költség (20%): típusonkénti fix becslés (barnamező 0,90; lerakó 0,75; parkoló 0,55; úszó 0,50; "
             "zajvédő fal 0,35). 1 = legolcsóbb tartószerkezet.", None),
            ("Konfliktusjelzők: állóvíz 100 m-en belüli strand/fürdőhely/kemping/kikötő → engedélyezési pont ×0,2 és "
             "szerkezeti pont ×0,5. Barnamező/lerakó, amelynek 500 m-es gyűrűjében >35% a lakóövezet → szerkezeti pont ×0,6 "
             "(magas telekérték, ingatlanfejlesztési alternatíva).", None),
            ("Méret (15%): logaritmikus skála, 100 kWp → 0, 5 000 kWp → 1.", None),
            ("Engedélyezhetőség (10%): OSM védett terület (protected_area, nature_reserve, national_park) átfedése; "
             "≥50% átfedés = 0 pont. Természetes tó/horgásztó (nem bányató, nem tározó) pontja feleződik. "
             "A hivatalos Natura 2000 és országos védettségi réteget (TIR) külön kell ráilleszteni.", None),
            ("Kötelező utóellenőrzés a top-listán: műholdkép, tulajdonviszony (e-ingatlan-nyilvántartás), "
             "településrendezési terv/HÉSZ, DSO-kapacitás és visszwatt-korlát, árvízi és vízbázisvédelmi övezetek, "
             "bányatavaknál aktív bányászat és rekreációs használat, lerakóknál a rekultivációs engedély és a talajmechanika.", None),
        ]
        for i, (t, f) in enumerate(sorok):
            ws.write(i * 2, 0, t, f or jegyzet)
            if f is None:
                ws.set_row(i * 2, 42)
        _nyomtatas(wb)


def _nyomtatas(wb):
    for ws in wb.worksheets():
        ws.set_landscape()
        ws.set_paper(9)  # A4
        ws.fit_to_pages(1, 0)
        ws.set_footer("&L&8TecLin Kft. | teclin.hu&R&8&P / &N")


def terkep(df, alall, path, top_n):
    d = _elokeszit(df)
    m = folium.Map(location=[d.lat.mean(), d.lon.mean()], zoom_start=9, tiles=None)
    folium.TileLayer("OpenStreetMap", name="Térkép").add_to(m)
    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        attr="Esri World Imagery", name="Műholdkép").add_to(m)
    for kat, nev in KAT_NEV.items():
        r = d[d.tipus == kat].head(top_n)
        if r.empty:
            continue
        fg = folium.FeatureGroup(name=f"{nev} – top {len(r)}")
        cl = MarkerCluster(options=dict(maxClusterRadius=45, disableClusteringAtZoom=14,
                                        spiderfyOnMaxZoom=False)).add_to(fg)
        for i, (_, x) in enumerate(r.iterrows(), 1):
            popup = (f"<b>#{i} {nev}</b><br>{x.nev or '(névtelen)'}<br>Pontszám: <b>{x.pontszam:.1f}</b><br>"
                     f"Becsült: {x.becsult_kwp:,.0f} kWp".replace(",", " ") +
                     f"<br>≥100 kV alállomás: {x.tav_nagyfesz_alallomas_m:,.0f} m".replace(",", " ") +
                     (f"<br>{x.jelzok}" if x.jelzok else "") +
                     f"<br><a href='{x.google_maps}' target='_blank'>Google műholdkép</a>")
            folium.GeoJson(x.geometry.__geo_interface__,
                           style_function=lambda _, c=KAT_SZIN[kat]: dict(color=c, weight=3, fillOpacity=0.35)).add_to(fg)
            folium.CircleMarker([x.lat, x.lon], radius=4 + x.pontszam / 15, color=KAT_SZIN[kat], fill=True,
                                fill_opacity=0.9, popup=folium.Popup(popup, max_width=280)).add_to(cl)
        fg.add_to(m)
    hv = alall[alall.kv >= 100]
    if not hv.empty:
        fg = folium.FeatureGroup(name="≥100 kV alállomások", show=False)
        for _, a in hv.iterrows():
            folium.CircleMarker([a.geometry.y, a.geometry.x], radius=5, color=ERDO, fill=True,
                                popup=f"{a.nev or 'alállomás'} – {a.kv:.0f} kV").add_to(fg)
        fg.add_to(m)
    folium.LayerControl(collapsed=False).add_to(m)
    m.fit_bounds([[d.lat.min(), d.lon.min()], [d.lat.max(), d.lon.max()]])
    m.save(str(path))
