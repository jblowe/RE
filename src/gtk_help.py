"""REgtk's help: Help > Reconstruction Engine Help (F1) opens a window with
a topic per page, and CONTEXT_TOOLTIP explains the notation of contexts on
the Context column of the correspondences and rules.

The pages are help_pages.PAGES, blocks laid out here as widgets: a heading,
a paragraph, bullets with a hanging indent, a notation list (code beside
what it means), preformatted text, a note, and an example as a card (its
little table, then what RE makes of its forms)."""
import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gdk, Gtk

import help_pages as hp
from help_pages import escape, form_markup

CONTEXT_TOOLTIP = (
    '<b>left_right</b>: where this row applies (blank: anywhere)\n'
    '<tt>$_     word-initial\n'
    '_#     word-final only\n'
    '_V,#   before a vowel, or word-final\n'
    'V_     after a V (a sound class)\n'
    'V_V    between Vs\n'
    '_i,e   before i or e</tt>\n'
    'A right context without # keeps the row from ending a word.\n'
    'Help ▸ Contexts and Markers explains more.')

# the help as help_pages has it, for what opens it by topic (gtk_common.help_button)
HELP_TOPICS = [(name, title) for name, title, _heading, _blocks in hp.PAGES]

MAX_WIDTH = 88      # characters a line of text runs to

CSS = b"""
.help-card { background-color: alpha(@theme_fg_color, 0.05); border-radius: 6px;
             padding: 10px 14px; }
.help-pre { background-color: alpha(@theme_fg_color, 0.05); border-radius: 4px;
            padding: 6px 10px; }
"""

_css_installed = False


def _install_css():
    global _css_installed
    if _css_installed or Gdk.Screen.get_default() is None:
        return
    provider = Gtk.CssProvider()
    provider.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    _css_installed = True


def _dim(markup):
    return f'<span alpha="65%">{markup}</span>'


def label(markup, wrap=True, selectable=True):
    text = Gtk.Label(xalign=0, yalign=0)
    text.set_markup(markup)
    if wrap:
        text.set_line_wrap(True)
        text.set_max_width_chars(MAX_WIDTH)
    text.set_selectable(selectable)
    text.set_can_focus(False)       # selectable, but not where the window's focus goes
    return text


def _grid(column_spacing=8, row_spacing=3):
    return Gtk.Grid(column_spacing=column_spacing, row_spacing=row_spacing)


def _card(css_class):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    box.get_style_context().add_class(css_class)
    return box


# ── blocks ──────────────────────────────────────────────────────────────────────

def heading_widget(block):
    widget = label(f'<span size="large" weight="bold">{escape(block.text)}</span>')
    widget.set_margin_top(10)
    return widget


def bullets_widget(block):
    grid = _grid(column_spacing=6, row_spacing=5)
    grid.set_margin_start(6)
    for row, markup in enumerate(block.items):
        grid.attach(label('•', wrap=False, selectable=False), 0, row, 1, 1)
        text = label(markup)
        text.set_hexpand(True)
        grid.attach(text, 1, row, 1, 1)
    return grid


def notation_widget(block):
    grid = _grid(column_spacing=16, row_spacing=5)
    grid.set_margin_start(6)
    for row, (code, markup) in enumerate(block.rows):
        grid.attach(label(f'<tt>{escape(code)}</tt>', wrap=False), 0, row, 1, 1)
        text = label(markup)
        text.set_hexpand(True)
        grid.attach(text, 1, row, 1, 1)
    return grid


def pre_widget(block):
    box = _card('help-pre')
    box.pack_start(label(f'<tt>{escape(block.text)}</tt>', wrap=False), False, False, 0)
    box.set_halign(Gtk.Align.START)
    return box


def table_widget(header, rows):
    """A little table: a header in the quieter voice, then rows, in monospace."""
    grid = _grid(column_spacing=18, row_spacing=2)
    for column, title in enumerate(header):
        grid.attach(label(_dim(f'<small>{escape(title)}</small>'), wrap=False, selectable=False),
                    column, 0, 1, 1)
    for row, cells in enumerate(rows, 1):
        for column, cell in enumerate(cells):
            grid.attach(label(f'<tt>{escape(cell)}</tt>', wrap=False), column, row, 1, 1)
    return grid


def _forms_markup(example, forms):
    return ', '.join(form_markup(f) + (f' ‘{escape(example.glosses[f])}’'
                                       if f in example.glosses else '')
                     for f in forms)


def line_cells(example, line):
    """(the forms, a sign, what RE makes of them) of a line of an example."""
    if isinstance(line, hp.Gives):
        result = f'<tt>{escape(line.recon)}</tt>'
        if line.ids:
            result += '  ' + _dim(f'<tt>{escape(line.ids)}</tt>')
        if line.note:
            result += '  ' + _dim('— ' + escape(line.note))
        return _forms_markup(example, [line.form]), '→', result
    if isinstance(line, hp.Fails):
        return _forms_markup(example, [line.form]), '✗', _dim(escape(line.why))
    if isinstance(line, hp.Not):
        return (_forms_markup(example, [line.form]), '✗',
                f'<tt><s>{escape(line.recon)}</s></tt>  ' + _dim(escape(line.why)))
    if isinstance(line, hp.InSet):
        result = f'one set, <tt>{escape(line.recon)}</tt>'
        if line.note:
            result += '  ' + _dim('— ' + escape(line.note))
        return _forms_markup(example, line.forms), '→', result
    if isinstance(line, hp.NoSet):
        return _forms_markup(example, line.forms), '✗', 'no set  ' + _dim(escape(line.why))
    if isinstance(line, hp.InFamily):
        return (_forms_markup(example, line.forms), '→',
                f'<tt>{escape(line.key)}</tt>  ' + _dim(f'{escape(line.level)} family'))
    raise ValueError(f'a line of no known kind: {line!r}')


def example_widget(example):
    card = _card('help-card')
    card.pack_start(label(f'<b>Example: {escape(example.title)}</b>'), False, False, 0)
    if example.rows:
        header = ['ID', 'Context'] + (['Slot'] if example.show_slot else []) + ['*']
        rows = [[r[0], r[1]] + ([r[2]] if example.show_slot else []) + [r[3]] + list(r[4:])
                for r in example.rows]
        card.pack_start(table_widget(header + list(example.languages), rows), False, False, 0)
    facts = []
    if example.same:
        facts.append('Other letters stand for themselves: <tt>'
                     + escape(' '.join(example.same)) + '</tt>')
    unusual = {name: members for name, members in (example.classes or {}).items()
               if name not in ('V', 'C')}      # V and C are the vowels and the rest
    if unusual:
        facts.append('Sound classes: ' + '; '.join(
            f'<tt>{escape(name)}</tt> = <tt>{escape(", ".join(members))}</tt>'
            for name, members in unusual.items()))
    if example.show_slot or example.canon != hp.Example.canon:
        facts.append(f'Syllable canon: <tt>{escape(example.canon)}</tt>')
    if example.morph_canon:
        facts.append(f'Morph canon: <tt>{escape(example.morph_canon)}</tt>')
    if example.root_shape != hp.Example.root_shape:
        facts.append(f'ROOT’s shape: <tt>{escape(example.root_shape)}</tt>')
    for slot, bound in example.bounds.items():
        facts.append(f'How bound {escape(slot)} is: <tt>{escape(" · ".join(bound.split()))}</tt>')
    for mel_id, glosses in example.mels:
        facts.append(f'MEL <tt>{escape(mel_id)}</tt>: ' + escape(', '.join(glosses)))
    for fact in facts:
        card.pack_start(label(_dim(fact)), False, False, 0)
    if example.rules:
        card.pack_start(label(_dim('<small>Rules</small>')), False, False, 0)
        card.pack_start(table_widget(['Context', 'Input', 'Outcome', 'Languages', 'Stage'],
                                     example.rules), False, False, 0)
    if example.exceptions:
        card.pack_start(label(_dim('<small>Exceptions</small>')), False, False, 0)
        card.pack_start(table_widget(['Language', 'Form', 'Alternative'],
                                     [f.split(' ', 1) + [alt] for f, alt in example.exceptions]),
                        False, False, 0)
    if example.morphs:
        card.pack_start(label(_dim('<small>Morphs</small>')), False, False, 0)
        card.pack_start(table_widget(
            ['ID', 'Slot', 'Function', '*', 'Listed', 'Opaque'],
            [[m_id, slot, function, proto or '(none)',
              '; '.join(f'{lg} {", ".join(r)}' for lg, r in reflexes.items()),
              'yes' if opaque else '']
             for m_id, slot, function, proto, reflexes, opaque in example.morphs]),
            False, False, 0)
    lines = _grid(column_spacing=10, row_spacing=3)
    lines.set_margin_top(4)
    for row, line in enumerate(example.lines):
        forms, sign, result = line_cells(example, line)
        lines.attach(label(forms), 0, row, 1, 1)
        lines.attach(label(sign, wrap=False, selectable=False), 1, row, 1, 1)
        text = label(result)
        text.set_hexpand(True)
        lines.attach(text, 2, row, 1, 1)
    card.pack_start(lines, False, False, 0)
    if example.note:
        card.pack_start(label(_dim(example.note)), False, False, 0)
    return card


def block_widget(block):
    if isinstance(block, hp.Heading):
        return heading_widget(block)
    if isinstance(block, hp.Para):
        return label(block.markup)
    if isinstance(block, hp.Bullets):
        return bullets_widget(block)
    if isinstance(block, hp.Notation):
        return notation_widget(block)
    if isinstance(block, hp.Pre):
        return pre_widget(block)
    if isinstance(block, hp.Note):
        return label(_dim(block.markup))
    if isinstance(block, hp.Example):
        return example_widget(block)
    raise ValueError(f'a block of no known kind: {block!r}')


def page_widget(heading, blocks):
    """A page: its heading, then its blocks, one under the other."""
    _install_css()
    page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    page.set_halign(Gtk.Align.START)    # as wide as its text (MAX_WIDTH), not the window
    for side in ('top', 'bottom', 'start', 'end'):
        getattr(page, f'set_margin_{side}')(18)
    page.pack_start(label(f'<span size="x-large" weight="bold">{escape(heading)}</span>'),
                    False, False, 0)
    for block in blocks:
        page.pack_start(block_widget(block), False, False, 0)
    return page


class HelpWindow(Gtk.Window):
    """The help: a page per topic, chosen in a sidebar."""
    def __init__(self, parent):
        super().__init__(title='Reconstruction Engine Help', transient_for=parent)
        self.set_default_size(860, 640)
        self.stack = Gtk.Stack()
        for name, title, heading, blocks in hp.PAGES:
            scroller = Gtk.ScrolledWindow()
            scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            scroller.add(page_widget(heading, blocks))
            self.stack.add_titled(scroller, name, title)
        sidebar = Gtk.StackSidebar()
        sidebar.set_stack(self.stack)
        box = Gtk.Box()
        box.pack_start(sidebar, False, False, 0)
        box.pack_start(self.stack, True, True, 0)
        self.add(box)
        # closing hides it, so it opens again where it was
        self.connect('delete-event', lambda window, event: window.hide_on_delete())

    def show_topic(self, name=None):
        self.show_all()
        if name and self.stack.get_child_by_name(name) is not None:
            self.stack.set_visible_child_name(name)
        self.present()
