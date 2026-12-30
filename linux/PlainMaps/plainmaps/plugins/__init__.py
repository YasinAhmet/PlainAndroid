"""Plugins: extras that are switched on and off in the settings. A plugin is a module here with a class Plugin(win): TITLE and
SUBTITLE for the settings, stop(), mode_changed(), escape() → used, and for the map draw(snapshot, w, h), tap(x, y) → taken, hover(x, y) or hover(None, None).
Its button goes into win.details, next to those of the map's own details."""
from importlib import import_module

ALL = ("cameras",)


def cls(id):
    return import_module(f"{__name__}.{id}").Plugin


class Plugins:
    def __init__(self, win):
        self.win, self.on = win, {}
        for id in ALL:
            if id in win.settings["plugins"]:
                self._start(id)

    def _start(self, id):
        self.on[id] = p = cls(id)(self.win)
        self.win.view.extras.append(p)
        self.win.view.queue_draw()

    def set(self, id, on):
        if on == (id in self.on):
            return
        if on:
            self._start(id)
        else:
            p = self.on.pop(id)
            self.win.view.extras.remove(p)
            p.stop()
            self.win.view.queue_draw()
        self.win.settings["plugins"] = [i for i in ALL if i in self.on]

    def mode_changed(self):
        for p in self.on.values():
            p.mode_changed()

    def stop(self):
        for p in self.on.values():
            p.stop()
