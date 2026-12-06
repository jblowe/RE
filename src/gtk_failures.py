"""Why a form has no parse, as REgtk's Failed Parses pane shows it, from the
facts the parse kept (parse_failures.Failure): the form with the segment
where the parse stopped marked in red, and the rest, which it did not
reach, dimmed (form_markup); and, for a row clicked, a popover that says
what went wrong, what the segment could have been and why each may not
be it, what was read before it, and the syllables, when the canon is why
(failure_popover). explain says it all as text, for the popover to lay
out."""

import dataclasses

import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, Gdk, GLib

from parse_failures import LEFT_CONTEXT, RIGHT_CONTEXT, SYLLABLES, CONSTITUENT, PANINI, CANON, \
    UNPLACED

RED = '#c01c28'
MOST_IDS = 4        # of a chip of what was read, or of a row read before; the rest are '…'
MOST_READINGS = 3   # named of those alike; the rest are counted
ORDINALS = ['first', 'second', 'third', 'fourth', 'fifth', 'sixth', 'seventh', 'eighth',
            'ninth', 'tenth']
esc = GLib.markup_escape_text


def marked(failure):
    """(start, end) of the segment of failure.text where the parse stopped
    (none if start == end: the place itself): what the rows refused there
    would read (the shortest), or the letter no row reads, or the last
    segment of a word that cannot end, or the first listed morph of a
    reading the morph canon has no place for, or the segment the canon
    stopped at. None if nothing is known."""
    if failure is None or not failure.whys:
        return None
    first = failure.whys[0]
    if first.kind in (UNPLACED, CANON) or first.at_end:
        return first.start, first.end
    ends = [why.end for why in failure.whys if why.end > why.start]
    return first.place, min(ends, default=first.place)


def red(text, bold=False):
    """text marked as the segment where the parse stopped (a caret if none)."""
    if not text:
        return f'<span foreground="{RED}">‸</span>'
    inner = f'<b>{esc(text)}</b>' if bold else esc(text)
    return f'<span foreground="{RED}" underline="error" underline_color="{RED}">{inner}</span>'


def form_markup(text, failure, prefix=''):
    """text (a form as parsed) with the segment where its parse stopped
    marked, and the rest, which the parse did not reach, dimmed; text
    alone if failure says nothing of it."""
    span = marked(failure)
    if span is None or failure.text != text:
        return esc(prefix + text)
    start, end = span
    rest = text[end:]
    if failure.whys[0].kind == UNPLACED:
        return esc(prefix + text[:start]) + red(text[start:end]) + esc(rest)
    return (esc(prefix + text[:start]) + red(text[start:end])
            + (f'<span alpha="50%">{esc(rest)}</span>' if rest else ''))


@dataclasses.dataclass
class Explanation:
    """What the popover says. Its pieces are text, ('row', id, proto-form)
    (a link to that row) or ('tt', text).
      head: markup, the one sentence of what went wrong
      strip: ((text, slot)...) the syllables of the word, the last red
      caption: markup over items ('' if none)
      items: [(pieces, pieces)] a row or reading, and why it is no parse
      read: [(text, ids)] what was read before the segment"""
    head: str
    strip: tuple = ()
    caption: str = ''
    items: list = dataclasses.field(default_factory=list)
    read: list = dataclasses.field(default_factory=list)


def row_label(id_, proto):
    """A row as a link says it: '151 *b' (a listed morph with no proto-form
    of its own, its id alone)."""
    return id_ if proto == f'‹{id_}›' else f'{id_} *{proto}'


def plain(pieces):
    """pieces as plain text (for tests, and searching)."""
    return ''.join(piece if isinstance(piece, str)
                   else row_label(piece[1], piece[2]) if piece[0] == 'row' else piece[1]
                   for piece in pieces)


def unique(values):
    return list(dict.fromkeys(values))


def any_of(needs):
    """The items of a context, as pieces: 'i' or 'e'."""
    pieces = []
    for n, need in enumerate(needs):
        pieces += ([' or '] if n else []) + ['a word boundary' if need == '#' else ('tt', need)]
    return pieces


def follows(reads):
    """Correspondences read alike (id, proto-form, text), as 'n (161 · 163)'."""
    ids = unique(read[0] for read in reads)
    more = ' · …' if ids[MOST_IDS:] else ''
    return f'{reads[0][2] or "∅"} ({" · ".join(ids[:MOST_IDS])}{more})'


def joined_rows(rows):
    pieces = []
    for n, (id_, proto) in enumerate(rows):
        pieces += ([', '] if n else []) + [('row', id_, proto)]
    return pieces


def grouped(whys, alike, say):
    """[(rows, why)]: of each kind of why alike(why), the rows together, and
    say(those whys)."""
    groups = {}
    for why in whys:
        rows, members = groups.setdefault(alike(why), ([], []))
        rows += [r for r in why.rows if r not in rows]
        members.append(why)
    return [(joined_rows(rows), say(members)) for rows, members in groups.values()]


def read_so_far(failure, whys):
    """[(text, ids)]: the words before the word with no parse, then what
    each path read before the segment, alternatives of one text together
    (paths that took the text apart alike as the first did)."""
    chips = [(failure.before.strip(), '')] if failure.before.strip() else []
    paths = [why.path for why in whys if why.path]
    if not paths:
        return chips
    # the texts as most paths took them apart
    ways = [tuple(text for text, _ in path) for path in paths]
    texts = max(unique(ways), key=ways.count)
    ids = [[] for _ in texts]
    for path in paths:
        if tuple(text for text, _ in path) == texts:
            for found, (_, id_) in zip(ids, path):
                if id_ not in found:
                    found.append(id_)
    return chips + [(text, ' · '.join(found[:MOST_IDS]) + (' · …' if found[MOST_IDS:] else ''))
                    for text, found in zip(texts, ids)]


def end_alike(why):
    return why.kind, why.needs, why.canon[-1:] if why.kind == SYLLABLES else ''


def end_why(whys):
    """Why a word may not end on the rows of whys (alike: end_alike)."""
    why = whys[0]
    if why.kind == SYLLABLES:
        pieces = [f'as {why.canon[-1:]}: ']
        for n, slots in enumerate(unique(why.canon for why in whys)):
            pieces += ([' or '] if n else []) + [('tt', slots)]
        return pieces + [' doesn’t fit the syllable canon']
    if why.kind == RIGHT_CONTEXT:
        return ['needs '] + any_of(why.needs) + [' after it']
    if why.kind == PANINI:
        return ['blocked at the end of the word by a more specific row (Pāṇini)']
    return ['may not end the word here']


def explain(language, failure):
    """What the popover says of failure, a form of language with no parse."""
    whys, text = failure.whys, failure.text
    start, end = marked(failure)
    segment = text[start:end]
    x = red(segment, bold=True)
    first = whys[0]

    if first.kind == UNPLACED:
        morphs = {why.rows[:1] for why in whys}
        spans = {(why.start, why.end) for why in whys}
        if not any(why.rows for why in whys):
            head = 'Every reading has a morph boundary where the morph canon has no place for one.'
        elif len(morphs) == 1 and len(spans) == 1:
            morph = esc(first.rows[0][0])
            head = (f'Every reading has {x} as {morph}, which the morph canon has no place for.'
                    if segment else
                    f'Every reading has {morph} (no text here), which the morph canon has no '
                    f'place for.')
        else:
            head = 'No reading has a place in the morph canon.'
        alike = {}                      # the listed morphs of a reading -> its readings
        for why in whys:
            readings = alike.setdefault(why.rows, [])
            if why.reading not in readings:
                readings.append(why.reading)
        items = []
        for rows, readings in alike.items():
            named = []
            for n, reading in enumerate(readings[:MOST_READINGS]):
                named += ([', '] if n else []) + [('tt', f'*{reading}')]
            if readings[MOST_READINGS:]:
                named.append(f' and {len(readings) - MOST_READINGS} more')
            has = 'has' if len(readings) == 1 else 'each has'
            items.append((named, [f'{has} '] + joined_rows(rows)
                          + [' where the morph canon has no place for it'] if rows else
                          [f'{has} a morph boundary where the morph canon has no place for one']))
        return Explanation(head, caption='Readings', items=items)

    strip = ()
    if first.at_end:
        if first.at_end == ' ':
            words_before = len(failure.before.split())
            nth = ORDINALS[words_before] if words_before < len(ORDINALS) else f'word {words_before + 1}'
            word_start = len(failure.before)
            word_end = text.find(' ', word_start)
            word = (esc(text[word_start:start]) + red(segment, bold=True)
                    + esc(text[end:word_end]))
            head = f'The {nth} word, {word}, can’t end before the space.'
        elif first.at_end == '#':
            head = f'The word can’t end after {x}.' if segment else 'The word can’t end here.'
        else:
            head = f'The word can’t end after {x}, before ‘{esc(first.at_end)}’.'
        items = grouped(whys, end_alike, end_why)
        canon = next((why for why in whys if why.kind == SYLLABLES and why.syllables), None)
        strip = canon.syllables if canon else ()
    elif first.kind == CANON:
        head = f'The syllable canon stops the parse at {x}.'
        if first.canon:
            head += f' No word may begin <tt>{esc(first.canon)}</tt>.'
        strip, items = first.syllables, []
    elif first.kind == CONSTITUENT:
        where = (f'After {esc(first.last[2])}' if first.last and first.last[2]
                 else 'At the start of the word' if first.place == len(failure.before)
                 else 'Here')
        head = f'{where}, no row of {esc(language)} reads {x}, or anything longer from there.'
        items = []
    else:
        head = f'The parse stopped at {x}: no row may read it here.'

        def alike(why):
            return (why.kind, why.start, why.end, why.needs, why.last and why.last[2],
                    why.kind == PANINI and why.lastlast and why.lastlast[2])

        def refused(whys):
            why = whys[0]
            reads = text[why.start:why.end]
            also = [f'reading ‘{reads}’, '] if reads != segment else []
            last = follows([why.last for why in whys]) if why.last else ''
            if why.kind == LEFT_CONTEXT:
                return (also + ['needs '] + any_of(why.needs) + [' just before it, but ']
                        + [f'here it follows {last}' if last else 'here it begins the word'])
            if why.kind == RIGHT_CONTEXT:
                return also + [f'can’t follow {last}, which needs '] + any_of(why.needs) + [' after it']
            if why.kind == PANINI:
                given = ([f' given {follows([why.lastlast for why in whys if why.lastlast])}']
                         if why.lastlast else [])
                return also + [f'blocked here by a more specific row (Pāṇini), after {last}'] + given
            return also + ['its context isn’t met here']
        items = grouped(whys, alike, refused)
    caption = f'{x} could be' if items and segment else 'It could be' if items else ''
    return Explanation(head, strip=strip, caption=caption, items=items,
                       read=[] if strip else read_so_far(failure, whys))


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
    no parse (explain). A row clicked is shown by show_row(id); the button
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

    def markup(pieces):
        out = ''
        for piece in pieces:
            if isinstance(piece, str):
                out += esc(piece)
            elif piece[0] == 'row':
                ids.append(piece[1])
                out += f'<a href="{len(ids) - 1}"><tt>{esc(row_label(piece[1], piece[2]))}</tt></a>'
            else:
                out += f'<tt>{esc(piece[1])}</tt>'
        return out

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

    box.pack_start(label(explanation.head, 40), False, False, 0)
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
        box.pack_start(caption(explanation.caption), False, False, 0)
        grid = Gtk.Grid(column_spacing=12, row_spacing=6)
        for n, (what, why) in enumerate(explanation.items):
            grid.attach(label(markup(what), 10, 28), 0, n, 1, 1)
            grid.attach(label(markup(why), 30, 44), 1, n, 1, 1)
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
