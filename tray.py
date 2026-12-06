"""System tray icon via the StatusNotifierItem D-Bus protocol (KDE Plasma,
and GNOME with the AppIndicator extension), with a DBusMenu context menu.

GTK4 has no tray API, so this speaks the protocol directly with Gio.
"""
import os

from gi.repository import Gio, GLib

SNI_XML = """
<node>
  <interface name="org.kde.StatusNotifierItem">
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="WindowId" type="i" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="IconThemePath" type="s" access="read"/>
    <property name="OverlayIconName" type="s" access="read"/>
    <property name="AttentionIconName" type="s" access="read"/>
    <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
    <property name="ItemIsMenu" type="b" access="read"/>
    <property name="Menu" type="o" access="read"/>
    <method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
    <method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
    <method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
    <method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
    <signal name="NewTitle"/>
    <signal name="NewIcon"/>
    <signal name="NewToolTip"/>
    <signal name="NewStatus"><arg type="s"/></signal>
  </interface>
</node>
"""

MENU_XML = """
<node>
  <interface name="com.canonical.dbusmenu">
    <property name="Version" type="u" access="read"/>
    <property name="TextDirection" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconThemePath" type="as" access="read"/>
    <method name="GetLayout">
      <arg type="i" direction="in"/><arg type="i" direction="in"/>
      <arg type="as" direction="in"/>
      <arg type="u" direction="out"/><arg type="(ia{sv}av)" direction="out"/>
    </method>
    <method name="GetGroupProperties">
      <arg type="ai" direction="in"/><arg type="as" direction="in"/>
      <arg type="a(ia{sv})" direction="out"/>
    </method>
    <method name="GetProperty">
      <arg type="i" direction="in"/><arg type="s" direction="in"/>
      <arg type="v" direction="out"/>
    </method>
    <method name="Event">
      <arg type="i" direction="in"/><arg type="s" direction="in"/>
      <arg type="v" direction="in"/><arg type="u" direction="in"/>
    </method>
    <method name="EventGroup">
      <arg type="a(isvu)" direction="in"/><arg type="ai" direction="out"/>
    </method>
    <method name="AboutToShow">
      <arg type="i" direction="in"/><arg type="b" direction="out"/>
    </method>
    <method name="AboutToShowGroup">
      <arg type="ai" direction="in"/>
      <arg type="ai" direction="out"/><arg type="ai" direction="out"/>
    </method>
    <signal name="ItemsPropertiesUpdated">
      <arg type="a(ia{sv})"/><arg type="a(ias)"/>
    </signal>
    <signal name="LayoutUpdated"><arg type="u"/><arg type="i"/></signal>
    <signal name="ItemActivationRequested"><arg type="i"/><arg type="u"/></signal>
  </interface>
</node>
"""

ITEM_PATH = "/StatusNotifierItem"
MENU_PATH = "/MenuBar"
WATCHER = "org.kde.StatusNotifierWatcher"


class TrayIcon:
    """items: callable returning a list of menu entries, each either None
    (separator) or a dict with keys label, action (callable), and optionally
    checked (bool) and enabled (bool)."""

    def __init__(self, app_id, title, icon_name, icon_theme_path, items,
                 on_activate, on_scroll=None):
        self.app_id = app_id
        self.title = title
        self.icon_name = icon_name
        self.icon_theme_path = icon_theme_path
        self.items = items
        self.on_activate = on_activate
        self.on_scroll = on_scroll
        self.tooltip = title
        self.revision = 1
        self._entries = []
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.name = f"org.kde.StatusNotifierItem-{os.getpid()}-1"
        self._reg = []
        self._owner = 0
        self._watch = 0

    # ---------- lifecycle ----------

    def show(self):
        if self._reg:
            return
        sni = Gio.DBusNodeInfo.new_for_xml(SNI_XML).interfaces[0]
        menu = Gio.DBusNodeInfo.new_for_xml(MENU_XML).interfaces[0]
        self._reg.append(self.bus.register_object(
            ITEM_PATH, sni, self._sni_call, self._sni_get, None))
        self._reg.append(self.bus.register_object(
            MENU_PATH, menu, self._menu_call, self._menu_get, None))
        self._owner = Gio.bus_own_name_on_connection(
            self.bus, self.name, Gio.BusNameOwnerFlags.NONE, None, None)
        # (re-)register whenever the tray host appears, e.g. after a
        # plasmashell restart
        self._watch = Gio.bus_watch_name_on_connection(
            self.bus, WATCHER, Gio.BusNameWatcherFlags.NONE,
            lambda *_: self._register(), None)

    def hide(self):
        if self._watch:
            Gio.bus_unwatch_name(self._watch)
            self._watch = 0
        if self._owner:
            Gio.bus_unown_name(self._owner)
            self._owner = 0
        for r in self._reg:
            self.bus.unregister_object(r)
        self._reg.clear()

    def _register(self):
        self.bus.call(WATCHER, "/StatusNotifierWatcher", WATCHER,
                      "RegisterStatusNotifierItem",
                      GLib.Variant("(s)", (self.name,)), None,
                      Gio.DBusCallFlags.NONE, -1, None, None)

    # ---------- updates ----------

    def set_tooltip(self, text):
        if text != self.tooltip:
            self.tooltip = text
            self._emit(ITEM_PATH, "org.kde.StatusNotifierItem",
                       "NewToolTip", None)

    def refresh_menu(self):
        """Call when labels or check states change."""
        self.revision += 1
        self._emit(MENU_PATH, "com.canonical.dbusmenu", "LayoutUpdated",
                   GLib.Variant("(ui)", (self.revision, 0)))

    def _emit(self, path, iface, name, params):
        if self._reg:
            self.bus.emit_signal(None, path, iface, name, params)

    # ---------- StatusNotifierItem ----------

    def _sni_get(self, _c, _s, _p, _i, prop):
        v = {
            "Category": GLib.Variant("s", "Hardware"),
            "Id": GLib.Variant("s", self.app_id),
            "Title": GLib.Variant("s", self.title),
            "Status": GLib.Variant("s", "Active"),
            "WindowId": GLib.Variant("i", 0),
            "IconName": GLib.Variant("s", self.icon_name),
            "IconThemePath": GLib.Variant("s", self.icon_theme_path),
            "OverlayIconName": GLib.Variant("s", ""),
            "AttentionIconName": GLib.Variant("s", ""),
            "ToolTip": GLib.Variant("(sa(iiay)ss)", (
                self.icon_name, [], self.title, self.tooltip)),
            "ItemIsMenu": GLib.Variant("b", False),
            "Menu": GLib.Variant("o", MENU_PATH),
        }
        return v.get(prop)

    def _sni_call(self, _c, _s, _p, _i, method, params, inv):
        if method == "Activate":
            GLib.idle_add(self.on_activate)
        elif method == "Scroll" and self.on_scroll:
            delta, orientation = params.unpack()
            if orientation == "vertical":
                GLib.idle_add(self.on_scroll, delta)
        inv.return_value(None)

    # ---------- DBusMenu ----------

    def _props(self, i, e):
        if e is None:
            return {"type": GLib.Variant("s", "separator")}
        p = {"label": GLib.Variant("s", e["label"]),
             "enabled": GLib.Variant("b", e.get("enabled", True)),
             "visible": GLib.Variant("b", True)}
        if "checked" in e:
            p["toggle-type"] = GLib.Variant("s", "checkmark")
            p["toggle-state"] = GLib.Variant("i", 1 if e["checked"] else 0)
        return p

    def _layout(self):
        self._entries = self.items()
        children = [GLib.Variant("(ia{sv}av)", (i + 1, self._props(i, e), []))
                    for i, e in enumerate(self._entries)]
        return (0, {"children-display": GLib.Variant("s", "submenu")},
                children)

    def _menu_get(self, _c, _s, _p, _i, prop):
        return {
            "Version": GLib.Variant("u", 3),
            "TextDirection": GLib.Variant("s", "ltr"),
            "Status": GLib.Variant("s", "normal"),
            "IconThemePath": GLib.Variant("as", [self.icon_theme_path]),
        }.get(prop)

    def _menu_call(self, _c, _s, _p, _i, method, params, inv):
        if method == "GetLayout":
            inv.return_value(GLib.Variant("(u(ia{sv}av))",
                                          (self.revision, self._layout())))
        elif method == "GetGroupProperties":
            ids = params.unpack()[0]
            if not self._entries:
                self._entries = self.items()
            out = [(i, self._props(i - 1, self._entries[i - 1]))
                   for i in ids if 0 < i <= len(self._entries)]
            inv.return_value(GLib.Variant("(a(ia{sv}))", (out,)))
        elif method == "GetProperty":
            i, name = params.unpack()
            props = (self._props(i - 1, self._entries[i - 1])
                     if 0 < i <= len(self._entries) else {})
            inv.return_value(GLib.Variant("(v)", (
                props.get(name, GLib.Variant("s", "")),)))
        elif method == "Event":
            i, event, _data, _ts = params.unpack()
            self._clicked(i, event)
            inv.return_value(None)
        elif method == "EventGroup":
            for i, event, _d, _t in params.unpack()[0]:
                self._clicked(i, event)
            inv.return_value(GLib.Variant("(ai)", ([],)))
        elif method == "AboutToShow":
            inv.return_value(GLib.Variant("(b)", (True,)))
        elif method == "AboutToShowGroup":
            inv.return_value(GLib.Variant("(aiai)", ([], [])))
        else:
            inv.return_value(None)

    def _clicked(self, i, event):
        if event != "clicked" or not 0 < i <= len(self._entries):
            return
        e = self._entries[i - 1]
        if e and e.get("action"):
            GLib.idle_add(lambda: e["action"]() and False)
