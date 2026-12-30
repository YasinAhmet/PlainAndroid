"""Offline tests of the choice of the sound output."""
import unittest

from test_core import TMP  # noqa: F401  first: it points the data folder to a temporary one

from plainmedia.outputs import AUTO, SYSTEM, choose, parse  # noqa: E402


def sink(name, type_, there="availability unknown", **props):
    return {"name": name, "description": "d " + name, "active_port": "p", "ports": [{"name": "p", "type": type_, "availability": there}],
            "properties": {"device.api": "alsa", "device.name": "card " + name, **{k.replace("_", "."): v for k, v in props.items()}}}


HDMI = sink("hdmi", "HDMI", "available", device_bus="pci", alsa_name="CSPE23", priority_session="632")
MIC = sink("mic", "Analog", device_bus="usb", priority_session="1109")
DAC = sink("dac", "Analog", device_bus="usb")
BT = sink("bt", "Headset", "available", device_bus="bluetooth")
JACK = sink("jack", "Headphones", "available", device_bus="pci")
SPEAKER = sink("speaker", "Speaker", device_bus="pci")
SOURCES = [{"name": "in", "properties": {"device.name": "card mic", "device.class": "sound"}}, {"name": "mon", "properties": {"device.name": "card dac", "device.class": "monitor"}}]


class Outputs(unittest.TestCase):
    def pick(self, *sinks, mode=AUTO, use=None):
        return choose(parse(sinks, SOURCES), mode, use or {}, "default")

    def test_order(self):
        self.assertEqual(self.pick(HDMI, DAC, JACK, BT), "bt")
        self.assertEqual(self.pick(HDMI, DAC, JACK), "jack")
        self.assertEqual(self.pick(HDMI, DAC), "dac")
        self.assertEqual(self.pick(SPEAKER, HDMI), "hdmi")
        self.assertIsNone(self.pick(SPEAKER, {"name": "auto_null"}))
        self.assertIsNone(self.pick())

    def test_unplugged(self):
        self.assertIsNone(self.pick(sink("hdmi", "HDMI", "not available")))

    def test_microphone_only_when_switched_on(self):
        self.assertEqual(self.pick(MIC, HDMI), "hdmi")
        self.assertEqual(self.pick(MIC, HDMI, use={"mic": True}), "mic")
        self.assertEqual(self.pick(BT, HDMI, use={"bt": False}), "hdmi")

    def test_chosen(self):
        self.assertEqual(self.pick(BT, HDMI, mode="hdmi"), "hdmi")
        self.assertEqual(self.pick(BT, HDMI, mode="gone"), "bt")
        self.assertEqual(self.pick(BT, HDMI, mode=SYSTEM), "default")

    def test_name(self):
        self.assertEqual(parse([HDMI])[0].title, "CSPE23")


if __name__ == "__main__":
    unittest.main()
