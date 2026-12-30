# Data shared by Plain Maps for Android and Linux

| File | What | Source and licence |
|---|---|---|
| `depth.bin` | Sea depth around Türkiye | [EMODnet Bathymetry](https://emodnet.ec.europa.eu/en/bathymetry), CC BY 4.0. Not for navigation |
| `fishing.json` | Fish, seas, spots and lakes | General knowledge; sizes, limits and closed seasons from the amateur fishing communiqué 6/2 ([Resmî Gazete 32629](https://www.resmigazete.gov.tr/eskiler/2024/08/20240811-4.htm)) as changed in 2026 ([33372](https://www.resmigazete.gov.tr/eskiler/2026/09/20260916-5.pdf)); months corrected with the fish markets of [İstanbul](https://tarim.ibb.istanbul/tr/istatistik/180/su-urunleri-istatistikleri.html) (İBB) and [İzmir](https://acikveri.bizizmir.com) (`tools/market.json`); how the fish live and what they eat (`tools/fish_notes.txt`, our own words) after [FishBase](https://www.fishbase.org) and English Wikipedia; how baits are hooked and the articles on baits, lures, rigs and skills (`tools/fish_hooks.txt`, `tools/fish_wiki.txt`, our own words) are anglers' general knowledge; lake outlines © OpenStreetMap contributors (ODbL) |
| `lakes.bin` | Depth of the guide's lakes and reservoirs | **Estimates** by `tools/build_lakes.py` from the outline, the greatest and mean depth (reference works, dam heights) and where the dam is; outlines © OpenStreetMap contributors (ODbL), terrain from [Terrain Tiles on AWS](https://registry.opendata.aws/terrain-tiles/) (SRTM and others). Only Dim and Beydağ are measured: SRTM saw their valleys before they were flooded. Not for navigation |
| `fish/` | A side view of every fish, and what to look at (`looks.json`) | Drawn by `tools/build_fish_art.py` from the species' proportions, colours and marks as solid shapes under one light (`tools/artkit.py`); no photo or other picture is used. `b_<id>.webp` and `baits.json`: how baits go on the hook, lures and rigs, by `tools/build_bait_art.py` |
| `dolmus_<city>.db` | Dolmuş and minibus lines | İstanbul: [İBB Open Data Portal](https://data.ibb.gov.tr) (İBB Açık Veri Lisansı); İzmir, Antalya: © OpenStreetMap contributors (ODbL) |
| `times_<city>.json` | When metro, tram, train, cable, ferry and dolmuş lines run (İstanbul, İzmir, Kocaeli); `date` in each says as of when | Metro İstanbul (its app's service, İBB), [Şehir Hatları](https://sehirhatlari.istanbul) timetables, [İBB Open Data Portal](https://data.ibb.gov.tr) (trains, boats, dolmuş; İBB Açık Veri Lisansı; some of it from 2024); [İzmir open data](https://acikveri.bizizmir.com) (İzmir Metro, Tram İzmir, İZBAN, İZDENİZ); [Kocaeli open data](https://kavisacikveri.kocaeli.bel.tr) (CC BY). `tools/fetch_times.py` gets them, `tools/build_times.py` builds the files. Lines marked `guess` have no published times |

The guide is a small wiki. `wiki` in `fishing.json` holds its articles, and a link in any text is written `[[id|words]]`, the id being a fish's or an
article's. `tools/fish_links.py` puts the links in when `tools/build_fishing.py` runs, by the words each article lists in `fish_wiki.txt`: write plain
text there, never links.

In `fishing.json` each fish has `months` (0–9 for January … December, how likely it is found; `months_at` where a sea or lake differs), `bottom` (stays near the
bottom) and `when` (feeds at **d**awn and dusk, **n**ight, daytime **g** or **a**ny time; `~` likes a moving sea, `-` a calm one). `when` is general knowledge. The months are too, but where a market has numbers whose
years agree, `tools/build_fishing.py` moves them towards those. Tried on years it had not seen (2020–2025, September–April), that raised the median rank
correlation over 29 fish from 0.35 to 0.67. `swing`: how many times the worst year's catch the best one's was.

The scripts in `tools/` rebuild them. Android packs the files as assets, the desktop app installs them next to its code.
