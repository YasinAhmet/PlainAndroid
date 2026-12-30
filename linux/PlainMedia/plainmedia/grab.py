"""Keeps a window clickable after a menu that GNOME refused to show."""
from gi.repository import Gdk, GLib, Gtk

BUTTONS = int(Gdk.ModifierType.BUTTON1_MASK | Gdk.ModifierType.BUTTON2_MASK | Gdk.ModifierType.BUTTON3_MASK)


def popovers(w):
    """The open popovers inside [w]."""
    c = w.get_first_child()
    while c:
        if isinstance(c, Gtk.Popover) and c.get_visible():
            yield c
        yield from popovers(c)
        c = c.get_next_sibling()


def unstick(win):
    """After a right and a left click that overlap, GNOME may refuse to show a menu. GTK still sends every click to it, even when
    the menu is gone, so nothing in [win] can be clicked any more. Only the next menu that does open ends that: when a click finds
    the pointer held by a menu that isn't there, an invisible one opens and closes."""
    display = win.get_display()
    pointer = display.get_default_seat().get_pointer()

    def check():
        if not display.device_is_grabbed(pointer):
            return GLib.SOURCE_REMOVE
        pops = list(popovers(win))
        if not any(p.get_mapped() for p in pops):
            for p in pops:
                p.set_visible(False)
            p = Gtk.Popover(has_arrow=False, opacity=0, can_focus=False)
            p.set_parent(win)
            p.popup()
            p.set_visible(False)
            p.unparent()
        return GLib.SOURCE_REMOVE

    def event(c, _):
        e = c.get_current_event()  # the signal's own argument is None in Python
        if e.get_event_type() == Gdk.EventType.BUTTON_RELEASE:  # the presses don't arrive then
            own = int(Gdk.ModifierType.BUTTON1_MASK) << (e.get_button() - 1)
            if not int(e.get_modifier_state()) & BUTTONS & ~own:  # the last button that was down
                GLib.idle_add(check)
        return False
    c = Gtk.EventControllerLegacy(propagation_phase=Gtk.PropagationPhase.CAPTURE)
    c.connect("event", event)
    win.add_controller(c)
