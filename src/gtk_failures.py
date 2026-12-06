"""Why a form has no parse, as REgtk's Failed Parses pane shows it: the
form with the segment where the parse stopped marked in red, and the rest,
which it did not reach, dimmed (form_markup); and, for a row clicked, a
popover that lays out what explain_failures says of it (failure_popover)."""

import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, Gdk, GLib

from explain_failures import explain, form_parts, row_label

RED = '#c01c28'
esc = GLib.markup_escape_text


def red(text, bold=False):
    """text marked as the segment where the parse stopped (a caret if none)."""
    if not text:
        return f'<span foreground="{RED}">‸</span>'
    inner = f'<b>{esc(text)}</b>' if bold else esc(text)
    return f'<span foreground="{RED}" underline="error" underline_color="{RED}">{inner}</span>'


def form_markup(text, failure, prefix=''):
    """text (a form as parsed) with the segment where its parse stopped
    marked, and the rest, which the parse did not reach, dimmed
    (form_parts); text alone if failure says nothing of it."""
    parts = form_parts(text, failure) if failure is not None else None
    if parts is None:
        return esc(prefix + text)
    before, segment, rest, reached = parts
    return (esc(prefix + before) + red(segment)
            + (esc(rest) if reached or not rest else f'<span alpha="50%">{esc(rest)}</span>'))


def markup(pieces, link=None):
    """pieces (see explain_failures) as Pango markup; a row as a link to
    link(id) (its href), or as text if link is None."""
    out = ''
    for piece in pieces:
        if isinstance(piece, str):
            out += esc(piece)
        elif piece[0] == 'segment':
            out += red(piece[1], bold=True)
        elif piece[0] == 'row':
            label = f'<tt>{esc(row_label(piece[1], piece[2]))}</tt>'
            out += f'<a href="{link(piece[1])}">{label}</a>' if link else label
        else:
            out += f'<tt>{esc(piece[1])}</tt>'
    return out


CSS = b"""
.failure-chip { border: 1px solid alpha(@theme_fg_color, 0.25); border-radius: 4px;
                padding: 1px 6px; }
.failure-slot { font-size: smaller; opacity: 0.6; }
"""
_css = None


def style(widget, name):
    global _css
    if _css is None:
        _css = Gtk.CssProvider()
        _css.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), _css,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    widget.get_style_context().add_class(name)
    return widget


def failure_popover(relative_to, language, failure, show_row, make_exception, parsed_as=''):
    """A popover of relative_to saying why failure, a form of language, has
    no parse (explain_failures.explain). A row clicked is shown by show_row(id); the button
    makes an exception of the form (make_exception()). parsed_as: the text
    parsed, if not the form's (marked, under the head)."""
    explanation = explain(language, failure)
    popover = Gtk.Popover.new(relative_to)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    box.set_border_width(12)
    ids = []                            # row ids, by link

    def on_link(_label, uri):
        popover.popdown()
        show_row(ids[int(uri)])
        return True

    def link(id_):
        ids.append(id_)
        return len(ids) - 1

    def label(text, least=0, most=56, xalign=0.0):
        """A label of text (markup) at least least and at most most
        characters wide, wrapped (if most)."""
        widget = Gtk.Label(xalign=xalign, wrap=bool(most), width_chars=least,
                           max_width_chars=most)
        widget.set_markup(text)
        widget.connect('activate-link', on_link)
        return widget

    def caption(text):
        return label(f'<span size="small" alpha="65%">{text}</span>')

    box.pack_start(label(markup(explanation.head), 40), False, False, 0)
    if parsed_as:
        box.pack_start(caption(f'Parsed as {parsed_as}, after the rules'), False, False, 0)
    if explanation.strip:
        box.pack_start(caption('Its syllables'), False, False, 0)
        grid = Gtk.Grid(column_spacing=8, halign=Gtk.Align.START)
        for n, (segment, slot) in enumerate(explanation.strip):
            last = n == len(explanation.strip) - 1
            grid.attach(label(red(segment, bold=True) if last else esc(segment), 0, 0, 0.5),
                        n, 0, 1, 1)
            slot_label = label(f'<span foreground="{RED}">{esc(slot)}</span>' if last
                               else esc(slot), 0, 0, 0.5)
            grid.attach(style(slot_label, 'failure-slot'), n, 1, 1, 1)
        box.pack_start(grid, False, False, 0)
    if explanation.items:
        box.pack_start(caption(markup(explanation.caption)), False, False, 0)
        grid = Gtk.Grid(column_spacing=12, row_spacing=6)
        for n, (what, why) in enumerate(explanation.items):
            grid.attach(label(markup(what, link), 10, 28), 0, n, 1, 1)
            grid.attach(label(markup(why, link), 30, 44), 1, n, 1, 1)
        box.pack_start(grid, False, False, 0)
    if explanation.read:
        box.pack_start(caption('Read so far'), False, False, 0)
        chips = Gtk.Box(spacing=6)
        for text, read_ids in explanation.read:
            chip = label(f'{esc(text)}  <span size="small" alpha="60%">{esc(read_ids)}</span>'
                         if read_ids else f'<span alpha="70%">{esc(text)}</span>', 0, 0)
            chips.pack_start(style(chip, 'failure-chip'), False, False, 0)
        box.pack_start(chips, False, False, 0)
    button = Gtk.Button(label='Make an exception', halign=Gtk.Align.END)
    button.connect('clicked', lambda _button: (popover.popdown(), make_exception()))
    box.pack_start(button, False, False, 0)
    popover.add(box)
    box.show_all()
    popover.explanation = explanation
    return popover
