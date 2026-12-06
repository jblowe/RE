"""Why a form has no parse, in words, from the facts the parse kept
(parse_failures.Failure), for what shows it (REgtk's Failed Parses pane,
gtk_failures) to lay out: where the parse stopped, as the form's text in
three parts (form_parts); and what went wrong, what the segment there could
have been and why each may not be it, what was read before it, and the
syllables, when the canon is why (explain).

What explain says is pieces: text, or ('segment', text), the segment where
the parse stopped, or ('row', id, proto-form), a row of the table (a link
to it), or ('tt', text), letters of the table's own (slots, readings,
context items)."""

import dataclasses

from parse_failures import LEFT_CONTEXT, RIGHT_CONTEXT, SYLLABLES, CONSTITUENT, PANINI, CANON, \
    UNPLACED

MOST_IDS = 4        # of a chip of what was read, or of a row read before; the rest are '…'
MOST_READINGS = 3   # named of those alike; the rest are counted
ORDINALS = ['first', 'second', 'third', 'fourth', 'fifth', 'sixth', 'seventh', 'eighth',
            'ninth', 'tenth']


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


def form_parts(text, failure):
    """(before, segment, rest, reached) of text, a form as parsed, split
    where its parse stopped (marked): reached, whether the parse read the
    rest (the morph canon has no place for a reading of it all) or not
    (shown dimmed). None if failure says nothing of text."""
    span = marked(failure)
    if span is None or failure.text != text:
        return None
    start, end = span
    return text[:start], text[start:end], text[end:], failure.whys[0].kind == UNPLACED


@dataclasses.dataclass
class Explanation:
    """What is said of a failure, as pieces (see the module).
      head: the one sentence of what went wrong
      strip: ((text, slot)...) the syllables of the word, the last the segment
      caption: over items ([] if none)
      items: [(pieces, pieces)] a row or reading, and why it is no parse
      read: [(text, ids)] what was read before the segment"""
    head: list
    strip: tuple = ()
    caption: list = dataclasses.field(default_factory=list)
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


def before_segment(why, word_start):
    """(text, id) of each correspondence of why's path before its segment
    (the path begins at word_start)."""
    steps, place = [], word_start
    for text, id_ in why.path:
        if place >= why.start:
            break
        steps.append((text, id_))
        place += len(text)
    return steps


def read_so_far(failure, whys):
    """[(text, ids)]: the words before the word with no parse, then what
    each path read before the segment, alternatives of one text together
    (paths that took the text apart as most did)."""
    chips = [(failure.before.strip(), '')] if failure.before.strip() else []
    paths = [path for path in (before_segment(why, len(failure.before)) for why in whys) if path]
    if not paths:
        return chips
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
    """What is said of failure, a form of language with no parse."""
    whys, text = failure.whys, failure.text
    start, end = marked(failure)
    segment = text[start:end]
    x = ('segment', segment)
    first = whys[0]

    if first.kind == UNPLACED:
        morphs = {why.rows[:1] for why in whys}
        spans = {(why.start, why.end) for why in whys}
        if not any(why.rows for why in whys):
            head = ['Every reading has a morph boundary where the morph canon has no place for one.']
        elif len(morphs) == 1 and len(spans) == 1:
            morph = first.rows[0][0]
            head = (['Every reading has ', x, f' as {morph}, which the morph canon has no place '
                     'for.'] if segment else
                    [f'Every reading has {morph} (no text here), which the morph canon has no '
                     'place for.'])
        else:
            head = ['No reading has a place in the morph canon.']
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
        return Explanation(head, caption=['Readings'], items=items)

    strip = ()
    if first.at_end:
        if first.at_end == ' ':
            words_before = len(failure.before.split())
            nth = ORDINALS[words_before] if words_before < len(ORDINALS) else f'word {words_before + 1}'
            word_start = len(failure.before)
            word_end = text.find(' ', word_start)
            head = [f'The {nth} word, {text[word_start:start]}', x,
                    f'{text[end:word_end]}, can’t end before the space.']
        elif first.at_end == '#':
            head = ['The word can’t end after ', x, '.'] if segment else ['The word can’t end here.']
        else:
            head = ['The word can’t end after ', x, f', before ‘{first.at_end}’.']
        items = grouped(whys, end_alike, end_why)
        canon = next((why for why in whys if why.kind == SYLLABLES and why.syllables), None)
        strip = canon.syllables if canon else ()
    elif first.kind == CANON:
        head = ['The syllable canon stops the parse at ', x, '.']
        if first.canon:
            head += [' No word may begin ', ('tt', first.canon), '.']
        strip, items = first.syllables, []
    elif first.kind == CONSTITUENT:
        where = (f'After {first.last[2]}' if first.last and first.last[2]
                 else 'At the start of the word' if first.place == len(failure.before)
                 else 'Here')
        head = [f'{where}, no row of {language} reads ', x, ', or anything longer from there.']
        items = []
    else:
        head = ['The parse stopped at ', x, ': no row may read it here.']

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
    caption = ([x, ' could be'] if items and segment else ['It could be'] if items else [])
    return Explanation(head, strip=strip, caption=caption, items=items,
                       read=[] if strip else read_so_far(failure, whys))
