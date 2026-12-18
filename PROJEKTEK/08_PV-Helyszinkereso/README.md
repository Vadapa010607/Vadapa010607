# PV-helyszínkereső – parkolók, bányatavak, rekultivált területek, zajvédő falak

Belső TecLin-munkaeszköz. OpenStreetMap-adatokból kigyűjti a magyarországi PV-re
alkalmas „nem hagyományos” felületeket, és 0–100 pontos skálán rangsorolja őket.

## Mit csinál

| Lépés | Tartalom |
|---|---|
| 1. Kigyűjtés | Felszíni parkolók (mélygarázs, parkolóház és tetőparkoló nélkül), állóvizek (tó, tározó, bányató, halastó), hulladéklerakók, barnamezők, zajvédő falak. Egymást fedő duplikált poligonok kiszűrése. |
| 2. Méret | Terület/hossz EOV-ban (EPSG:23700), becsült kWp és MWh/év (fajlagos értékek: `FELTETELEZESEK`). |
| 3. Hálózat | Távolság a legközelebbi ≥ 100 kV-os alállomástól és bármely OSM-alállomástól/trafótól. |
| 4. Fogyasztó | Ipari, kereskedelmi és kiskereskedelmi terület, csarnokok, kórházak 300 m-en belül (helyben fogyasztás). |
| 5. Kockázat | OSM védett terület, strand/fürdőhely/kemping a tó mellett, lakóövezetbe ékelt barnamező. |
| 6. Pontozás | 30% fogyasztó + 25% hálózat + 20% szerkezeti költség + 15% méret + 10% engedélyezhetőség. |
| 7. Kimenet | Excel (TecLin-arculat), interaktív HTML-térkép (műholdkép-réteggel), GeoJSON rétegek QGIS-hez, CSV. |

## Futtatás

```bash
pip install geopandas shapely pyproj osmium folium xlsxwriter
```

```bash
curl -O https://download.geofabrik.de/europe/hungary-latest.osm.pbf
```

```bash
python pv_helyszinkereso.py hungary-latest.osm.pbf --out kimenet_hu --top 100 --regio "Magyarország"
```

A Budapest-környéki kivonaton 20 másodperc alatt fut le. A teljes országos fájlra
néhány perc és kb. 4–8 GB RAM kell (becslés).

## Minta: `minta_kozep-magyarorszag/`

BBBike „Budapest” kivonat (kb. 18,0–21,7° K, 46,8–48,4° É; a teljes befoglaló
téglalap nincs lefedve). 608 jelölt, kb. 1 130 MWp bruttó elméleti potenciál
(becslés, nem megvalósítható potenciál).

## Ismert korlátok

- **OSM-lefedettség:** a hiányos vagy hibás térképezés miatt jó helyszín kimaradhat, rossz bekerülhet.
- **Hálózati kapacitás:** a távolság nem azonos a szabad csatlakozási kapacitással. Ezt a területileg illetékes elosztótól, illetve a MAVIR-tól kell lekérdezni.
- **Védettség:** az OSM-ben jelölt védett terület csak közelítés. A hivatalos Natura 2000 és az országos védett területek rétegét (TIR) rá kell illeszteni QGIS-ben.
- **Belvárosi barnamező:** a lakóövezet-jelző csak ott működik, ahol az OSM-ben van `landuse=residential`. Budapesten ez gyakran hiányzik (például Nagyvásártelep, Óbudai gázgyár). Ezeknek magas az alternatív telekértékük, ezért kézzel kell kiszűrni őket.
- **Tavak:** rekreációs használat csak akkor szűrődik, ha az OSM-ben van strand/fürdőhely címke. A horgásztavakat (például Törökbálinti-tó) kézzel kell ellenőrizni.
- **Pontozás:** a barnamezők a sok fogyasztó és a közeli alállomás miatt gyakran 98 ponton telítődnek. A sorrendet a kategórián belül és a jelzőkkel együtt érdemes olvasni.

## Kötelező utóellenőrzés a toplistán

1. Műholdkép (Excelben és a térképen link) – valóban szabad-e a felület, aktív-e a bányászat.
2. Tulajdonos (e-ingatlan-nyilvántartás) – egy tulajdonos vagy sok.
3. Településrendezési terv (HÉSZ), övezeti besorolás.
4. DSO: szabad kapacitás, visszwatt-korlátozás, csatlakozási pont.
5. Árvízi, vízbázisvédelmi, régészeti övezetek.
6. Lerakónál: rekultivációs engedély, takaróréteg vastagsága, talajmechanika (ballasztos rendszer).
