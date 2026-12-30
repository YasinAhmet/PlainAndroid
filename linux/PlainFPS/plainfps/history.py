"""The games measured before, one line of JSON each. No GTK in here."""
import json
import os
import time

FILE = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "plainfps", "history.jsonl")
SHORTEST = 30  # seconds of frames


def entry(source):
    """What to keep of a game that has ended (or None: too short)."""
    s = source.total.stats()
    if s["seconds"] < SHORTEST:
        return None
    end = time.time() - (time.monotonic() - source.last)
    return {"game": source.name, "end": round(end), **{k: round(v, 2) if isinstance(v, float) else v for k, v in s.items()}}


def add(e):
    os.makedirs(os.path.dirname(FILE), exist_ok=True)
    with open(FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(e, ensure_ascii=False) + "\n")


def load():
    """Newest first."""
    out = []
    try:
        with open(FILE, encoding="utf-8") as f:
            for line in f:
                try:
                    e = json.loads(line)
                    e["game"], e["end"], e["seconds"], e["avg"]
                    out.append(e)
                except (ValueError, KeyError, TypeError):
                    pass
    except OSError:
        pass
    return out[::-1]
