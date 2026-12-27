"""Play queue with shuffle and repeat: a port of music/PlayQueue.kt (pure logic).

items is the natural order, order maps play positions to indices in items. Without shuffle order is the identity.
"""
import random

OFF, ALL, ONE = "off", "all", "one"
REPEATS = (OFF, ALL, ONE)


class PlayQueue:
    def __init__(self, rnd=None):
        self.rnd = rnd or random.Random()
        self.items, self.order = [], []
        self.pos = -1
        self.shuffle = False
        self.repeat = OFF

    def __len__(self):
        return len(self.order)

    def current(self):
        return self.items[self.order[self.pos]] if 0 <= self.pos < len(self.order) else None

    def at(self, p):
        return self.items[self.order[p]]

    def play_order(self):
        return [self.items[i] for i in self.order]

    def set(self, items, start=0, shuffle=False):
        """Replace the queue. With shuffle, [start] plays first and the rest is shuffled."""
        self.items = list(items)
        self.order = list(range(len(self.items)))
        self.shuffle = shuffle
        if not self.items:
            self.pos = -1
            return
        self.pos = min(max(start, 0), len(self.items) - 1)
        if shuffle:
            self._shuffle_around(self.pos)

    def _shuffle_around(self, item):
        rest = [i for i in range(len(self.items)) if i != item]
        self.rnd.shuffle(rest)
        self.order = [item] + rest
        self.pos = 0

    def set_shuffle(self, on):
        if on == self.shuffle:
            return
        self.shuffle = on
        if not self.order:
            return
        cur = self.order[self.pos]
        if on:
            self._shuffle_around(cur)
        else:
            self.order = list(range(len(self.items)))
            self.pos = cur

    def peek_next(self, auto):
        """Position after the current one. [auto]: the song ended by itself (repeat-one replays it)."""
        if self.pos < 0:
            return None
        if auto and self.repeat == ONE:
            return self.pos
        if self.pos + 1 < len(self.order):
            return self.pos + 1
        return 0 if self.repeat != OFF else None

    def peek_prev(self):
        if self.pos < 0:
            return None
        if self.pos > 0:
            return self.pos - 1
        return len(self.order) - 1 if self.repeat != OFF else 0

    def jump(self, p):
        if 0 <= p < len(self.order):
            self.pos = p

    def move(self, a, b):
        n = len(self.order)
        if a == b or not (0 <= a < n and 0 <= b < n):
            return
        seq = self.order if self.shuffle else self.items
        seq.insert(b, seq.pop(a))
        if self.pos == a:
            self.pos = b
        elif a < self.pos <= b:
            self.pos -= 1
        elif b <= self.pos < a:
            self.pos += 1

    def remove_at(self, p):
        """If the current entry is removed, the following one becomes current."""
        if not 0 <= p < len(self.order):
            return
        item = self.order.pop(p)
        self.items.pop(item)
        self.order = [i - 1 if i > item else i for i in self.order]
        if p < self.pos:
            self.pos -= 1
        if not self.order:
            self.pos = -1
        elif self.pos >= len(self.order):
            self.pos = 0 if self.repeat == ALL else len(self.order) - 1

    def clear_after_current(self):
        if self.pos < 0:
            return
        keep = set(self.order[:self.pos + 1])
        index, items = {}, []
        for i, t in enumerate(self.items):
            if i in keep:
                index[i] = len(items)
                items.append(t)
        self.items, self.order = items, [index[i] for i in self.order[:self.pos + 1]]

    def play_next(self, tracks):
        tracks = list(tracks)
        if not tracks:
            return
        if self.pos < 0:
            self.set(tracks, 0, self.shuffle)
        elif self.shuffle:
            first = len(self.items)
            self.items += tracks
            self.order[self.pos + 1:self.pos + 1] = range(first, first + len(tracks))
        else:
            self.items[self.pos + 1:self.pos + 1] = tracks
            self.order = list(range(len(self.items)))

    def add_to_end(self, tracks):
        if self.pos < 0:
            self.set(tracks, 0, self.shuffle)
            return
        for t in tracks:
            self.items.append(t)
            self.order.append(len(self.items) - 1)

    def save(self):
        return {"items": [t.to_dict() for t in self.items], "order": self.order, "pos": self.pos,
                "shuffle": self.shuffle, "repeat": self.repeat}

    def restore(self, d, from_dict):
        items = [from_dict(x) for x in d.get("items") or []]
        self.items = [t for t in items if t]
        self.repeat = d.get("repeat") if d.get("repeat") in REPEATS else OFF
        order = d.get("order") or []
        self.shuffle = bool(d.get("shuffle"))
        if sorted(order) == list(range(len(self.items))):
            self.order = list(order)
        else:
            self.order, self.shuffle = list(range(len(self.items))), False
        self.pos = min(max(int(d.get("pos") or 0), 0), len(self.items) - 1)
