"""The sync server with one song in a temporary folder, for the Android app's own test of it (SyncWireTest.wholeSyncWithTheComputer):
python3 tests/serve_phone.py FILE   writes "port code" to FILE and serves for two minutes; run the test with PLAIN_SYNC_TEST=FILE."""
from pathlib import Path
import sys
import time

from test_core import TMP
from test_phone import tone

from plainmedia import lead, library, phonesync, store

root = Path(TMP.name) / "music"
tone(root / "Mine/Demo.ogg", 25, "Demo", "Me", "Tape")
phonesync.PORT = 0
lead.ask = lambda t: ("", "")
downloads = store.Downloads()
ps = phonesync.PhoneSync(library.Library(root, downloads), downloads, {}, lambda f, *a: f(*a), lambda: None)
ps.start()
ps.new_code()
Path(sys.argv[1]).write_text(f"{ps.port} {ps.code}")
time.sleep(120)
