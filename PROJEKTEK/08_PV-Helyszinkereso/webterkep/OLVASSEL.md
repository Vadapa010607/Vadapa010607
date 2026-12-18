# Webtérkép – kattintható helyszínböngésző

Élő változat: https://claude.ai/artifact/Tt3AdTPJ9vsZ7B82Tn7avQ

## Miért így készül

Az artifact-oldalak szabálya `img-src 'self' data: blob:`, vagyis külső csempeszerverről
(Esri, Google, OSM) **nem tölthető be kép**. Ezért az ortofotó-csempék letöltve, egyetlen
bináris fájlba fűzve utaznak az oldallal, és a böngészőben blob: URL-ként kerülnek a térképre.

Két további korlát, amibe belefutottunk:
- a `.geojson` és a `.bin` kiterjesztést a szolgáltatás nem szolgálja ki (415-ös hiba),
  ezért az adat `.json`, a csempecsomag pedig `.jpg` kiterjesztéssel megy fel;
- egy fájl legfeljebb 32 MB, egy feltöltés összesen 64 MB, ezért a csempék
  zoomszintenként külön csomagban vannak, és csak akkor töltődnek le, amikor odanagyít valaki.

Ahol egy csempe hiányzik, az oldal a legközelebbi meglévő felettes szintet nagyítja ki,
így nem marad üres folt.

## Újraépítés

```bash
python kontextus.py <hungary-latest.osm.pbf> <parkolo.geojson>
```

```bash
python csempe.py data/helyszinek.json
```

A `data/orto-*` fájlok nincsenek verziókövetve (kb. 52 MB), a fenti paranccsal újra előállnak.

## Csempeforrás

Esri World Imagery. Belső szűrésre használjuk. Mielőtt a linket cégen kívülre adnánk,
érdemes megnézni, hogy a csempék továbbadása belefér-e a szolgáltató feltételeibe.
