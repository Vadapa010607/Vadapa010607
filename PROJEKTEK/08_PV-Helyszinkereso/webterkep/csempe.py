"""Ortofotó-csempék letöltése és egyetlen bináris csomagba fűzése az artifact-oldalhoz."""
import concurrent.futures as cf
import json
import math
import struct
import sys
import time
import urllib.request

URL = ("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/"
       "MapServer/tile/{z}/{y}/{x}")


def tile(lon, lat, z):
    n = 2 ** z
    return (int((lon + 180) / 360 * n),
            int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n))


def letolt(zxy):
    z, x, y = zxy
    for probalkozas in range(3):
        try:
            r = urllib.request.urlopen(URL.format(z=z, x=x, y=y), timeout=30)
            b = r.read()
            if b[:2] == b"\xff\xd8":          # JPEG
                return zxy, b
            if b[:8] == b"\x89PNG\r\n\x1a\n":  # PNG
                return zxy, b
            return zxy, None
        except Exception:
            time.sleep(1 + probalkozas)
    return zxy, None


def gyujt(pontok, szintek_teljes, szintek_helyszin, puffer):
    kell = set()
    lons = [p[0] for p in pontok]
    lats = [p[1] for p in pontok]
    for z in szintek_teljes:
        x0, y0 = tile(min(lons), max(lats), z)
        x1, y1 = tile(max(lons), min(lats), z)
        for x in range(x0, x1 + 1):
            for y in range(y0, y1 + 1):
                kell.add((z, x, y))
    for z in szintek_helyszin:
        for lon, lat in pontok:
            x, y = tile(lon, lat, z)
            for dx in range(-puffer, puffer + 1):
                for dy in range(-puffer, puffer + 1):
                    kell.add((z, x + dx, y + dy))
    return sorted(kell)


def csomag(zxy_lista, bin_ki, idx_ki, szalak=16):
    adat = bytearray()
    index = {}
    hiba = 0
    with cf.ThreadPoolExecutor(max_workers=szalak) as ex:
        for n, (zxy, b) in enumerate(ex.map(letolt, zxy_lista), 1):
            if b is None:
                hiba += 1
                continue
            index["/".join(map(str, zxy))] = [len(adat), len(b)]
            adat += b
            if n % 400 == 0:
                print(f"  {n}/{len(zxy_lista)} ({len(adat)/1048576:.1f} MB)", flush=True)
    open(bin_ki, "wb").write(bytes(adat))
    json.dump(index, open(idx_ki, "w"), separators=(",", ":"))
    print(f"{bin_ki}: {len(index)} csempe, {len(adat)/1048576:.1f} MB, {hiba} sikertelen")


if __name__ == "__main__":
    d = json.load(open(sys.argv[1]))
    pontok = [(f["properties"]["ln"], f["properties"]["la"]) for f in d["features"]]
    alap = gyujt(pontok, [11, 12, 13, 14], [], 0)
    reszletes = gyujt(pontok, [], [15, 16], 1)
    reszletes = [t for t in reszletes if t not in set(alap)]
    print(f"alap: {len(alap)} csempe, részletes: {len(reszletes)} csempe")
    csomag(alap, "app/data/orto-alap.bin", "app/data/orto-alap.json")
    csomag(reszletes, "app/data/orto-reszletes.bin", "app/data/orto-reszletes.json")
