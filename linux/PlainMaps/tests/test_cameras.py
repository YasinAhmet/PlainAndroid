"""The camera plugin without a network or a display."""
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from plainmaps import lang  # noqa: E402

lang.init("en")
from plainmaps.plugins import cameras  # noqa: E402


def cam(id, name="X", la="41.02", lo="28.81", url="https://a/x.m3u8", group=()):
    return {"ID": id, "Name": name, "XCoord": lo, "YCoord": la, "VideoURL": url, "VideoURL_SSL": url, "Images": ["https://a/0", "https://a/1"], "Group": list(group)}


class Cameras(unittest.TestCase):
    def test_names(self):
        self.assertEqual(cameras.clean("02010 FİRUZKÖY BULVARI "), "Firuzköy Bulvarı")
        self.assertEqual(cameras.clean("15063  YILDIZ BAKKAL"), "Yıldız Bakkal")
        self.assertEqual(cameras.clean("TEM KURTKÖY"), "TEM Kurtköy")

    def test_list(self):
        l = cameras.parse([cam(1, group=[cam(2, "Y")]), cam(2, "Y"), cam(3, la="0"), cam(4, la=None), {"ID": 5}, "x", cam(6, url="file:///etc/passwd")])
        self.assertEqual([i for i, *_ in l], [1, 2, 6])
        self.assertEqual(l[2][3].streams, ())
        self.assertEqual(cameras.parse(None), [])
        s = [s for s in cameras.spots(l) if not s.scenic]
        self.assertEqual([[c.name for c in x.cams] for x in s], [["X", "Y", "X"]])

    def test_streams(self):
        hls = "https://hls.ibb.gov.tr/tkm2/hls/33.stream/playlist.m3u8"
        self.assertEqual(cameras.streams(hls + ";"), ["http://ibb-media2.ibb.gov.tr:1935/live/33.stream/playlist.m3u8", hls])
        self.assertEqual(cameras.streams("https://a/x.m3u8"), ["https://a/x.m3u8"])
        self.assertEqual([cameras.streams(u) for u in ("", None, 5, "file:///x")], [[]] * 4)

    def test_tries(self):
        def all_(count):
            l, at = [], (0, 1)
            while at:
                l.append(at)
                at = cameras.following(*at, count)
            return l
        self.assertEqual(all_(1), [(0, 1), (0, 2), (0, 3)])
        self.assertEqual(all_(2), [(0, 1), (1, 1), (0, 2), (1, 2), (0, 3), (1, 3)])
        self.assertIsNone(cameras.following(0, 1, 0))

    def test_views(self):
        s = cameras.spots([])
        self.assertEqual(sum(len(x.cams) for x in s), len(cameras.VIEWS))
        self.assertTrue(all(cameras.geo.inside(cameras.AREA, x.lat, x.lon) for x in s))

    def test_saved_list(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(cameras.store, "CACHE", Path(d)):
            with mock.patch.object(cameras.net, "request", return_value=json.dumps([cam(1)]).encode()) as r:
                self.assertEqual(cameras.load(True), [])
                self.assertEqual((len(cameras.load(False)), len(cameras.load(False)), r.call_count), (1, 1, 1))
            f = Path(d) / "cameras.json"
            f.write_text(json.dumps({"at": time.time() - 90_000, "list": [cam(1)]}))
            for answer in ({"side_effect": OSError}, {"return_value": b"<html>"}, {"return_value": b"[]"}):
                with mock.patch.object(cameras.net, "request", **answer):
                    self.assertEqual(len(cameras.load(False)), 1)

    def test_no_picture_sign(self):
        with mock.patch.object(cameras.net, "request", return_value=b"same"):
            self.assertEqual(cameras.stills(cameras.Camera("", [], ["https://a/0", "https://a/1"])), [])

    def test_sending(self):
        cams = [cameras.Camera(str(i), [f"https://a/{i}.m3u8"], ["https://a/0", "https://a/1"]) for i in range(20)]

        def dead(url, **_):
            if url.endswith("m3u8"):
                raise OSError("reset")
            return b"no picture"
        with mock.patch.object(cameras.net, "request", side_effect=dead) as r:
            self.assertFalse(cameras.sending(cams))
            self.assertEqual(r.call_count, 6 * 3)
        with mock.patch.object(cameras.net, "request", return_value=b"#EXTM3U\n"):
            self.assertTrue(cameras.sending(cams))
        with mock.patch.object(cameras.net, "request", return_value=b"<html>"):
            self.assertFalse(cameras.sending(cams))


if __name__ == "__main__":
    unittest.main()
