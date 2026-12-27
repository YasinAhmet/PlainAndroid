"""Colours of the window. A theme is a background and a text colour; every other shade is mixed from these two and the accent."""
import re

ACCENT = "#E8A447"
DEFAULT, CUSTOM = "dark", "custom"
THEMES = {  # key: (English, Turkish, background, text)
    "dark": ("Dark grey", "Koyu gri", "#242424", "#E4E4E4"),
    "slate": ("Slate", "Arduvaz", "#2E3440", "#E5E9F0"),
    "night": ("Night blue", "Gece mavisi", "#171D29", "#DDE3EE"),
    "coffee": ("Coffee", "Kahve", "#27211C", "#E9DFD3"),
    "black": ("Black", "Siyah", "#000000", "#E4E4E4"),
    "sepia": ("Sepia", "Sepya", "#F3E9D7", "#3B3127"),
    "light": ("Light", "Açık", "#FAFAFA", "#222222"),
}


def valid(c):
    return isinstance(c, str) and bool(re.fullmatch(r"#[0-9a-fA-F]{6}", c))


def _rgb(c):
    return [int(c[i:i + 2], 16) for i in (1, 3, 5)]


def mix(a, b, part):
    """[a] with [part] (0–1) of [b] in it."""
    return "#" + "".join(f"{round(x + (y - x) * part):02X}" for x, y in zip(_rgb(a), _rgb(b)))


def _light(c):
    r, g, b = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in (x / 255 for x in _rgb(c)))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    """1 (the same) to 21 (black on white), as WCAG counts it."""
    x, y = sorted((_light(a), _light(b)))
    return (y + 0.05) / (x + 0.05)


def best(back, *choices):
    return max(choices, key=lambda c: contrast(c, back))


def readable(c, back, text, least):
    """[c], moved towards [text] only as far as it takes to stand out from [back]."""
    return next((m for m in (mix(c, text, i / 20) for i in range(20)) if contrast(m, back) >= least), text)


def base(s):
    """(background, text) of the chosen theme."""
    if s["theme"] == CUSTOM and valid(s["background_color"]):
        back = s["background_color"]
        text = best(back, "#E4E4E4", "#222222")
        return back, text if contrast(text, back) >= 7 else best(back, "#FFFFFF", "#000000")
    return THEMES.get(s["theme"], THEMES[DEFAULT])[2:]


def accent(s):
    return s["accent"] if valid(s["accent"]) else ACCENT


def video_accent(s):
    """The accent for the video window, which stays black around the picture in every theme."""
    return readable(accent(s), "#000000", "#FFFFFF", 3)


def is_dark(s):
    back, text = base(s)
    return _light(back) < _light(text)


def css(s):
    """The :root block that the stylesheet in widgets.py takes its colours from."""
    (back, text), acc = base(s), accent(s)
    step = 1 if is_dark(s) else 0.5  # the same step looks stronger on a light background
    dialog, card, popover, line = (mix(back, text, x * step) for x in (0.08, 0.10, 0.12, 0.15))
    on_accent = best(acc, "#000000", "#FFFFFF")
    v = {"window-bg-color": back, "view-bg-color": back, "headerbar-bg-color": back, "headerbar-backdrop-color": back,
         "dialog-bg-color": dialog, "popover-bg-color": popover, "card-bg-color": mix(dialog, text, 0.06 * step),
         **{f"{x}-fg-color": text for x in ("window", "view", "headerbar", "dialog", "popover", "card")},
         "accent-bg-color": acc, "accent-fg-color": on_accent, "accent-color": readable(acc, back, text, 4.5),
         "plain-surface": card, "plain-line": line, "plain-faint": mix(back, text, 0.32),
         "plain-dim": readable(mix(back, text, 0.73), back, text, 5.5), "plain-label": readable(mix(back, text, 0.60), back, text, 4.5),
         "plain-mark": readable(acc, back, text, 3), "plain-accent-hover": mix(acc, "#FFFFFF", 0.18)}
    return ":root { " + " ".join(f"--{k}: {c};" for k, c in v.items()) + " }\n"
