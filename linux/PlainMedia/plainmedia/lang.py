"""English / Turkish string pairs, like shared/PlainLang.kt: tr("Settings", "Ayarlar")."""
import locale
import os

_turkish = False


def _system_turkish():
    langs = (os.environ.get("LANGUAGE") or "").split(":") + [os.environ.get(k) or "" for k in ("LC_ALL", "LC_MESSAGES", "LANG")]
    return any(x.lower().startswith("tr") for x in langs)


def init(choice="system"):
    """choice: "system", "en" or "tr"."""
    global _turkish
    _turkish = choice == "tr" or (choice != "en" and _system_turkish())


def turkish():
    return _turkish


def tr(en, tr_):
    return tr_ if _turkish else en


init()
