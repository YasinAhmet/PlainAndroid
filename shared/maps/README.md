# Data shared by Plain Maps for Android and Linux

| File | What | Source and licence |
|---|---|---|
| `depth.bin` | Sea depth around Türkiye | [EMODnet Bathymetry](https://emodnet.ec.europa.eu/en/bathymetry), CC BY 4.0. Not for navigation |
| `fishing.json` | Fish, seas, spots and lakes | General knowledge; sizes, limits and closed seasons from the amateur fishing communiqué 6/2 ([Resmî Gazete 32629](https://www.resmigazete.gov.tr/eskiler/2024/08/20240811-4.htm)); lake outlines © OpenStreetMap contributors (ODbL) |
| `lakes.bin` | Depth of the guide's lakes and reservoirs | **Estimates** by `tools/build_lakes.py` from the outline, the greatest and mean depth (reference works, dam heights) and where the dam is; outlines © OpenStreetMap contributors (ODbL), terrain from [Terrain Tiles on AWS](https://registry.opendata.aws/terrain-tiles/) (SRTM and others). Only Dim and Beydağ are measured: SRTM saw their valleys before they were flooded. Not for navigation |
| `fish/` | A side view of every fish, and what to look at (`looks.json`) | Drawn by `tools/build_fish_art.py` from the species' proportions, colours and marks; no photo or other picture is used |
| `dolmus_<city>.db` | Dolmuş and minibus lines | İstanbul: [İBB Open Data Portal](https://data.ibb.gov.tr) (İBB Açık Veri Lisansı); İzmir, Antalya: © OpenStreetMap contributors (ODbL) |

In `fishing.json` each fish has `months` (0–9 for January … December, how likely it is found; `months_at` where a sea or lake differs), `bottom` (stays near the
bottom) and `when` (feeds at **d**awn and dusk, **n**ight, daytime **g** or **a**ny time; `~` likes a moving sea, `-` a calm one). These too are general knowledge, not counts.

The scripts in `tools/` rebuild them. Android packs the files as assets, the desktop app installs them next to its code.
