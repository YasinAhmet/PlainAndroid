# Data shared by Plain Maps for Android and Linux

| File | What | Source and licence |
|---|---|---|
| `depth.bin` | Sea depth around Türkiye | [EMODnet Bathymetry](https://emodnet.ec.europa.eu/en/bathymetry), CC BY 4.0. Not for navigation |
| `fishing.json` | Fish, seas, spots and lakes | General knowledge; sizes, limits and closed seasons from the amateur fishing communiqué 6/2 ([Resmî Gazete 32629](https://www.resmigazete.gov.tr/eskiler/2024/08/20240811-4.htm)); lake outlines © OpenStreetMap contributors (ODbL) |
| `dolmus_<city>.db` | Dolmuş and minibus lines | İstanbul: [İBB Open Data Portal](https://data.ibb.gov.tr) (İBB Açık Veri Lisansı); İzmir, Antalya: © OpenStreetMap contributors (ODbL) |

The scripts in `tools/` rebuild them. Android packs the files as assets, the desktop app installs them next to its code.
