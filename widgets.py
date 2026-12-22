"""GTK controls shared by the Cadence editor and settings."""
import math
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, Graphene, Gsk, Gtk


def box(*items, vertical=False, space=8, css=None, **kwargs):
    widget = Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL,
                     spacing=space, **kwargs)
    if css:
        widget.add_css_class(css)
    for item in items:
        widget.append(item)
    return widget


def label(text, css=None, **kwargs):
    widget = Gtk.Label(label=text, **kwargs)
    if css:
        widget.add_css_class(css)
    return widget


def button(tip, callback, icon=None, title=None, css=None):
    widget = Gtk.Button(tooltip_text=tip)
    contents = box(space=7, halign=Gtk.Align.CENTER)
    if icon:
        contents.append(Gtk.Image.new_from_icon_name(icon + "-symbolic"))
    if title:
        contents.append(label(title))
    widget.set_child(contents)
    widget.connect("clicked", lambda *_: callback())
    if css:
        widget.add_css_class(css)
    return widget


class Wave(Gtk.Widget):
    def __init__(self):
        super().__init__(height_request=90, hexpand=True)
        self.levels = []
        self.colors = []
        for i in range(101):
            t = i / 100
            color = Gdk.RGBA()
            color.red, color.green, color.blue = .22 + .40*t, .86 + .13*t, .45 + .32*t
            color.alpha = min(1, .22 + 5 * t)
            self.colors.append(color)

    def do_snapshot(self, snapshot):
        w, h = self.get_width(), self.get_height()
        for i, color in enumerate(self.colors):
            x = i / 100
            if self.levels:
                level = self.levels[max(-len(self.levels), i-101)]
                bar = 4 + level * (h - 8)
            else:
                envelope = sum(a * math.exp(-((x-b)/c)**2) for a, b, c in
                               [(.42,.22,.064), (.96,.40,.082), (.66,.59,.075), (.36,.76,.056)])
                bar = 4 + (h-12) * envelope * (.64 + .27*math.sin(i*1.87) + .1*math.cos(i*3.15))
            width = min(4, w/160)
            rect = Graphene.Rect().init((w-width)*x, (h-bar)/2, width, bar)
            clip = Gsk.RoundedRect()
            clip.init_from_rect(rect, width/2)
            snapshot.push_rounded_clip(clip)
            snapshot.append_color(color, rect)
            snapshot.pop()
