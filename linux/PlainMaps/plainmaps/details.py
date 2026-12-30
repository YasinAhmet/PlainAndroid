"""The kinds of things on the city map that can be switched off one by one, with buttons above the map."""
from .lang import tr

# in the order of the bits core.c knows (HIDE_…): id, name, what it is
ALL = (
    ("bus", ("Buses", "Otobüs"), ("Bus lines", "Otobüs hatları")),
    ("rail", ("Rail", "Raylı"), ("Metro, metrobus, tram, cable car and train lines with their stations", "Metro, metrobüs, tramvay, teleferik ve tren hatları, istasyonlarıyla")),
    ("ferry", ("Ferries", "Vapur"), ("Ferry lines and piers", "Vapur hatları ve iskeleler")),
    ("stops", ("Bus stops", "Duraklar"), ("Bus stops, seen when zoomed in", "Otobüs durakları, yakınlaşınca görünür")),
    ("places", ("Places", "Mekânlar"), ("Shops, restaurants, schools, services and other places, seen when zoomed in closely", "Dükkân, lokanta, okul, kurum ve diğer mekânlar, iyice yakınlaşınca görünür")),
    ("streets", ("Street names", "Sokak adları"), ("Street names, seen when zoomed in", "Cadde ve sokak adları, yakınlaşınca görünür")),
    ("towns", ("District names", "Semt adları"), ("Names of towns, districts and neighbourhoods", "İl, ilçe, semt ve mahalle adları")),
    ("paths", ("Footpaths", "Yaya yolları"), ("Footpaths, steps and cycle paths, seen when zoomed in", "Yaya yolları, merdivenler ve bisiklet yolları, yakınlaşınca görünür")),
    ("dolmus", ("Dolmuş", "Dolmuş"), ("Dolmuş and minibus lines with their stops", "Dolmuş ve minibüs hatları, duraklarıyla")),
)


def mask(hidden):
    """The hidden kinds as the bits for core.c."""
    return sum(1 << i for i, (id, *_) in enumerate(ALL) if id in hidden)


def buttons():
    """(id, name, what it is) in the chosen language."""
    return [(id, tr(*name), tr(*tip)) for id, name, tip in ALL]
