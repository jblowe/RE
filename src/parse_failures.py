"""Why a form has no parse: the dead ends of the tokenizer's search
(RE.make_tokenizer).

Telling why each path of the search ends costs far more than the search,
and most forms parse, so a form is searched again, with a ParseFailures for
the search to tell each end to, only when it has no parse; the search takes
the same paths, and finds the same parses (none). A reason is kept at the
place in the form where its path ended: the deepest place's are the
Failures table's (sets.xml), and every place's, deepest first, are the
Interactive pane's parse tree.

A phrase is parsed a word at a time, and only its first word with no
parse is searched again, as it would be in the phrase: its reasons begin
with the words before it, as the text they take ("'kuŋ po ' + 150 'b' +
'o' : left context ᴬ fails"), go on to the words after it, and are kept
at their places in the phrase; and if a word after it is, that it cannot
end before the word boundary. Those of the words before it, which do
parse, are not told.

Each reason is also kept as the facts it tells (Why), for what shows it to
say in its own way: the web's Interactive pane draws each place's as a
tree of the paths, sets.xml gives each reason its kind (kind_name), and
REgtk's Failed Parses pane marks the segment where the parse stopped and
says why in words (explain_failures). A failed form's are its
failure_whys (Failure)."""

import dataclasses
import operator
import unicodedata

import RE

MAX_REASONS = 10        # shown at a place; the rest are counted ('… and 3 more')
MAX_WHYS = 100          # kept at a place, past each shown reason's first

# the kinds of reason, in the order a place shows them
LEFT_CONTEXT, RIGHT_CONTEXT, SYLLABLES, CONSTITUENT, WORD_FINAL, PANINI, CANON, OTHER = range(8)
UNPLACED = 8            # (a Why's only) the morph canon has no place for a listed morph
KIND_NAMES = {LEFT_CONTEXT: 'left-context', RIGHT_CONTEXT: 'right-context',
              SYLLABLES: 'syllable-final', CONSTITUENT: 'constituent',
              WORD_FINAL: 'word-final', PANINI: 'panini', CANON: 'syllable-canon',
              OTHER: 'other', UNPLACED: 'morph-canon'}


@dataclasses.dataclass(frozen=True)
class Why:
    """A reason as the facts it tells, of the text parsed (Failure.text):
    the place its path ended, and the segment it is about, text[start:end]
    (none if start == end: the place itself).
      rows: (id, proto-form) of the correspondences it is about: those
        refused there, or the one that cannot end the word, or a reading's
        listed morphs (UNPLACED)
      last, lastlast: (id, proto-form, text) of the correspondence read
        just before, and of the one before that (None at the start of a
        word)
      needs: the items of the context not met (the rows' left context, or
        last's right context)
      at_end: '' if the path did not end at the end of a word; else what
        follows it there: '#' (the end of the form), or the boundary
      canon: the slots of the word read, if the syllable canon is the
        reason; syllables: the same as (text, slot) of each correspondence
        read, if each has one slot (a listed morph may have more)
      path: (text, id) of each correspondence of the path, in the word,
        that takes text (those before the segment, and of a word that
        cannot end, of a parse the canon stops, the segment's too)
      reading: the reconstruction (UNPLACED)
      reason: the reason it is told in (one of the place's)
      says: what that reason says of the text the path took, if it says
        it after ' : ' (the reason's tree row, in the web's Interactive
        pane), else ''"""
    kind: int
    place: int
    start: int
    end: int
    rows: tuple = ()
    last: tuple = None
    lastlast: tuple = None
    needs: tuple = ()
    at_end: str = ''
    canon: str = ''
    syllables: tuple = ()
    path: tuple = ()
    reading: str = ''
    reason: str = ''
    says: str = ''


def kind_name(why):
    """The kind of the reason why is told in, as sets.xml and the web name
    it ('left-context', …): why's own, but a word that cannot end is
    'word-final' (its last row's context, or Panini's principle),
    'syllable-final' (the canon), or 'other' (before a boundary)."""
    if why.at_end and why.at_end != '#':
        return KIND_NAMES[OTHER]
    if why.at_end and why.kind in (RIGHT_CONTEXT, PANINI):
        return KIND_NAMES[WORD_FINAL]
    return KIND_NAMES[why.kind]


@dataclasses.dataclass(frozen=True)
class Failure:
    """Why a form has no parse: the text parsed (its rules applied and its
    spaces tidied), the words before the word that has none (text begins
    with them: none if one word), the deepest place's reasons (whys), and
    every place's ({place: whys}, as reasons()'s every)."""
    text: str
    before: str
    whys: tuple
    every: dict = dataclasses.field(default_factory=dict)

    def kinds(self, reasons):
        """{reason: its kind_name} of reasons (the deepest place's)."""
        found = {why.reason: kind_name(why) for why in self.whys}
        return {reason: found.get(reason, 'more' if reason.startswith('…') else None)
                for reason in reasons}


def consumed(form, parse, accessor, supra_segmentals):
    """The text each correspondence of parse takes from form, as 'char'
    c.id, e.g. "'⁴' c4 + 't' c146"; epenthesis and suprasegmentals take
    none and are left out. '' if nothing is taken yet."""
    parts = []
    pos = 0
    for c in parse:
        if not c.id:
            continue   # initial_marker
        if c.proto_form in supra_segmentals:
            continue   # supra-segmentals don't consume text
        try:
            forms = accessor(c)
            non_empty = [f for f in forms if f and f not in ('∅', '')]
        except Exception:
            non_empty = []
        matched = None
        for f in sorted(non_empty, key=len, reverse=True):
            end = pos + len(f)
            if end <= len(form) and form[pos:end] == f:
                matched = f
                break
        if matched:
            parts.append(f"'{matched}' {c.id}")
            pos += len(matched)
        # epenthesis (matched is None): no text — skip
    return ' + '.join(parts)


class Reader:
    """Where each correspondence of a path is in form: the text it takes,
    one of the tokenizer's (rule_map's) for it ('' for one that takes
    none), a boundary its symbol."""

    def __init__(self, form, rule_map):
        self.form = form
        self.texts = {}             # correspondence -> its texts, longest first
        for text, cs in rule_map.items():
            if text != '∅':
                for c in cs:
                    self.texts.setdefault(c, []).append(text)
        for texts in self.texts.values():
            texts.sort(key=len, reverse=True)

    def steps(self, parse):
        """[(text, c, start)] of each correspondence of parse."""
        found, pos = [], 0
        for c in parse:
            if not c.id:
                continue            # initial_marker
            if isinstance(c, RE.Boundary):
                text = c.proto_form if self.form.startswith(c.proto_form, pos) else ''
            else:
                text = next((t for t in self.texts.get(c, ()) if self.form.startswith(t, pos)), '')
            found.append((text, c, pos))
            pos += len(text)
        return found


def row(c):
    return (c.id, c.proto_form)


def segment_at(text, place):
    """The end of the letter of text at place, with the marks on it."""
    end = min(place + 1, len(text))
    while end < len(text) and unicodedata.combining(text[end]):
        end += 1
    return end


def unplaced_reason(parse, listed):
    return (f'*{RE.correspondences_as_proto_form_string(parse)}: the morph canon has no place for '
            + (', '.join(dict.fromkeys(c.id for c in parse if c in listed))
               or 'a morph boundary where the form or a context puts one'))


def unplaced(parses, listed):
    """The reasons for a form whose every parse has a listed morph (or a
    morph boundary) where the morph canon has no place for it."""
    reasons = sorted({unplaced_reason(p, listed) for p in parses})
    extra = len(reasons) - MAX_REASONS
    return reasons[:MAX_REASONS] + ([f'… and {extra} more'] if extra > 0 else [])


def unplaced_whys(form, parses, listed, rule_map):
    """unplaced's reasons as Whys: each reading's listed morphs, and the
    text of the first (of a morph boundary only, none)."""
    reader = Reader(form, rule_map)
    whys = []
    for p in sorted(parses, key=RE.correspondences_as_proto_form_string)[:MAX_WHYS]:
        steps = reader.steps(p)
        morphs = [(text, c, start) for text, c, start in steps if c in listed]
        start, end = ((morphs[0][2], morphs[0][2] + len(morphs[0][0])) if morphs else (0, 0))
        whys.append(Why(UNPLACED, start, start, end,
                        rows=tuple(dict.fromkeys(row(c) for _, c, _ in morphs)),
                        reading=RE.correspondences_as_proto_form_string(p),
                        reason=unplaced_reason(p, listed)))
    return tuple(whys)


class ParseFailures:
    """The ends of the paths of one form's search, which the search tells
    as it meets them (place: a position in the form); reasons() then says
    why there is no parse, and whys() the same as Whys. The tokenizer's
    tables are those the search reads. Of a word of a phrase (form),
    before: the words before it, which parse, each with the space after
    it; after: the words after it, each with the space before it."""

    def __init__(self, form, accessor, supra_segmentals, next_map, context_match_type,
                 rule_map, token_lengths, before='', after=''):
        self.form = form
        self.before = before
        self.after = after
        # the end of form is, in the phrase, a word boundary
        self.end = RE.BOUNDARIES[after[0]] if after else None
        self.accessor = accessor
        self.supra_segmentals = supra_segmentals
        self.next_map = next_map
        self.context_match_type = context_match_type
        self.rule_map = rule_map
        self.token_lengths = token_lengths
        self.at = {}                # place -> [(kind, reason)], each once, MAX_REASONS at most
        self.counts = {}            # place -> reasons met there (past MAX_REASONS, each time)
        self.why_at = {}            # place -> [Why] of its reasons shown (see note)
        # the canon's deepest end of a path: place, syllables, path
        self.deepest_pruned = (-1, '', ())
        self._reader = None

    def note(self, place, kind, reason, why=None):
        """Keep reason (if any) and why (if any) at place: a why only if its
        reason is one shown (of the first MAX_REASONS), each once, and past
        MAX_WHYS only a reason's first."""
        if reason is not None:
            bucket = self.at.setdefault(place, [])
            if (kind, reason) not in bucket:
                self.counts[place] = self.counts.get(place, 0) + 1
                if len(bucket) < MAX_REASONS:
                    bucket.append((kind, reason))
        if why is not None and (kind, why.reason) in self.at.get(place, ()):
            whys = self.why_at.setdefault(place, [])
            if why not in whys and (len(whys) < MAX_WHYS
                                    or all(w.reason != why.reason for w in whys)):
                whys.append(why)

    def taken(self, parse):
        """The text the path has taken: the words before, then each
        correspondence's ('' if none)."""
        text = consumed(self.form, parse, self.accessor, self.supra_segmentals)
        if self.before:
            return f"'{self.before}'" + (f' + {text}' if text else '')
        return text

    def left(self, parse):
        return self.taken(parse) or "''"

    # ── the facts of a reason (Why) ──────────────────────────────────────────

    def steps(self, parse):
        if self._reader is None:
            self._reader = Reader(self.form, self.rule_map)
        return self._reader.steps(parse)

    def why(self, kind, place, parse, rows=(), at_end=False, boundary=None, syllables='',
            span=None, last=None, lastlast=None, needs=(), reason='', says=''):
        """A Why of the path parse, ended at place, told in reason. The
        segment it is about is span, if given, else the text of the last
        correspondence read (the place itself if none took text)."""
        steps = self.steps(parse)
        if span is None:
            span = next(((start, start + len(text)) for text, c, start in reversed(steps)
                         if text and not isinstance(c, RE.Boundary)), (place, place))

        def read(c):
            if c is None or not c.id:
                return None
            text = next((t for t, s, _ in reversed(steps) if s is c), '')
            return (c.id, c.proto_form, text)
        sounds = [(text, c) for text, c, _ in steps if not isinstance(c, RE.Boundary)]
        slots = (tuple((text, slot) for (text, _), slot in zip(sounds, syllables))
                 if syllables and len(syllables) == len(sounds) else ())
        if at_end:
            at_end = (boundary or self.end).proto_form if (boundary or self.end) else '#'
        return Why(kind, place, span[0], span[1],
                   rows=tuple(row(c) for c in rows if c is not None and c.id),
                   last=read(last), lastlast=read(lastlast), needs=tuple(needs or ()),
                   at_end=at_end or '', canon=syllables or '', syllables=slots,
                   path=tuple((text, c.id) for text, c, _ in steps if text),
                   reason=reason, says=says)

    @staticmethod
    def last_of(parse):
        """The last correspondence of parse (not a boundary), or None."""
        return next((c for c in reversed(parse) if not isinstance(c, RE.Boundary)), None)

    # ── the ends of paths, as the search tells them ─────────────────────────

    def pruned(self, place, syllables, parse=()):
        """The syllable canon ends a path here: what is told if nothing
        else is (reasons)."""
        if place > self.deepest_pruned[0]:
            self.deepest_pruned = (place, syllables, tuple(parse))

    def blocked_at_end(self, place, parse, last):
        if self.end is not None:
            return self.no_end_before(place, parse, self.end, PANINI, last)
        says = f"{last.id} blocked by Panini's principle at word-final"
        reason = f"{self.left(parse)} : {says}"
        self.note(place, WORD_FINAL, reason,
                  self.why(PANINI, place, parse, rows=(last,), at_end=True, reason=reason,
                           says=says))

    def canon_unmet(self, place, syllables, parse=()):
        if self.end is not None:
            return self.no_end_before(place, parse, self.end, SYLLABLES, syllables=syllables)
        reason = f'Syllable structure not satisfied: {syllables}'
        self.note(place, SYLLABLES, reason,
                  self.why(SYLLABLES, place, parse, rows=(self.last_of(parse),), at_end=True,
                           syllables=syllables, reason=reason))

    def no_end(self, place, parse, last):
        """last's right context does not let the word end here."""
        if self.end is not None:
            return self.no_end_before(place, parse, self.end, RIGHT_CONTEXT, last,
                                      needs=last.context[1])
        last_label = last.id if last.id else 'word-initial'
        ctx_vals = ', '.join(last.context[1]) if last.context[1] else ''
        says = f"right context {last_label} '{ctx_vals}' fails at word-final"
        reason = f"{self.left(parse)} + '' : {says}"
        self.note(place, WORD_FINAL, reason,
                  self.why(RIGHT_CONTEXT, place, parse, rows=(last,), at_end=True,
                           needs=last.context[1], reason=reason, says=says))

    def no_end_before(self, place, parse, boundary, kind=OTHER, last=None, needs=(),
                      syllables=''):
        """The word cannot end before boundary; kind: why (blocked_at_end,
        canon_unmet and no_end tell their ends of a word of a phrase so,
        with what they would have)."""
        says = f"the word cannot end before {boundary.kind} boundary '{boundary.proto_form}'"
        reason = f"{self.left(parse)} : {says}"
        self.note(place, OTHER, reason,
                  self.why(kind, place, parse, rows=(last or self.last_of(parse),), at_end=True,
                           boundary=boundary, needs=needs, syllables=syllables, reason=reason,
                           says=says))

    def no_step(self, place, parse, last, lastlast):
        """No correspondence takes the text from here on after last: none
        spells it, or the contexts or Panini's principle refuse each that
        does. Those refused alike are told together, e.g.
          '³k' + c5, c6, c21 'i' + 'oʱ' : right context c106 'w' fails"""
        form = self.form
        matched = []                # (c, where its text ends)
        for token_length in self.token_lengths:
            end = place + token_length
            if end > len(form):
                break
            matched += [(c, end) for c in self.rule_map.get(form[place:end], ())]
        if not matched:
            consumed_text = self.taken(parse)
            reason = (f'Constituent “{form[place:] + self.after}” not found'
                      + (f' after {consumed_text}' if consumed_text else ''))
            self.note(place, CONSTITUENT, reason,
                      self.why(CONSTITUENT, place, parse, span=(place, segment_at(form, place)),
                               last=last, reason=reason))
            return
        refused = {}                # (kind, where its text ends, why) -> [(c, end)]
        panini = {}                 # why -> [(c, end)]
        for c, end in matched:
            kind, why = self.refusal(c, last, lastlast)
            group = (panini.setdefault(why, []) if kind == PANINI
                     else refused.setdefault((kind, end, why), []))
            group.append((c, end))
        left = self.left(parse)
        told = []                   # (kind, reason, says, [(c, end)])
        for (kind, end, why), group in refused.items():
            rest = form[end:] + self.after
            right = f"'{rest}'" if rest else "''"
            ids = ', '.join(dict.fromkeys(c.id for c, _ in group))
            told.append((kind, f"{left} + {ids} '{form[place:end]}' + {right} : {why}", why, group))
        for why, group in panini.items():
            told.append((PANINI, f"{', '.join(dict.fromkeys(c.id for c, _ in group))} {why}", '',
                         group))
        for kind, reason, says, group in told:
            self.note(place, kind, reason)
            for c, end in group:
                needs = (c.context[0] if kind == LEFT_CONTEXT
                         else last.context[1] if kind == RIGHT_CONTEXT else ())
                self.note(place, kind, None,
                          self.why(kind, place, parse, rows=(c,), span=(place, end), last=last,
                                   lastlast=lastlast, needs=needs, reason=reason, says=says))

    def refusal(self, c, last, lastlast):
        """(kind, why) c may not follow last: a context of either, or
        Panini's principle."""
        last_label = last.id if last.id else 'word-initial'
        if c in self.next_map[last]:
            if lastlast is not None:
                ll_label = lastlast.id if lastlast.id else 'word-initial'
                return PANINI, (f"blocked by Panini's principle "
                                f"after {last_label} given {ll_label}")
            return PANINI, f"blocked by Panini's principle after {last_label}"
        if self.context_match_type == 'glyphs':
            left_ok = (c.context[0] is None or
                       any(RE.glyphs_context_matches(last, ctx, -1)
                           for ctx in c.expanded_context[0]))
            right_ok = (last.context[1] is None or
                        any(RE.glyphs_context_matches(c, ctx, 0)
                            for ctx in last.expanded_context[1]))
        else:
            left_ok = (c.context[0] is None or
                       RE.seen_by_context(last, -1) in c.expanded_context[0])
            right_ok = (last.context[1] is None or
                        RE.seen_by_context(c, 0) in last.expanded_context[1])
        if not left_ok and c.context[0] is not None:
            return LEFT_CONTEXT, f"left context {', '.join(c.context[0])} fails"
        if not right_ok and last.context[1] is not None:
            return RIGHT_CONTEXT, f"right context {last_label} '{', '.join(last.context[1])}' fails"
        return OTHER, 'context unmet'

    # ── what is told ────────────────────────────────────────────────────────

    def reasons(self):
        """(the deepest place's reasons, {place: its reasons}, deepest
        first): a place's by kind, then '… and N more' if more were met."""
        if not self.at:
            # every path was ended by the syllable canon before any other
            # check: tell where the deepest was
            self.note(0, CANON, self.canon_reason())
        every = {}
        for place in sorted(self.at, reverse=True):
            found = [reason for _, reason in sorted(self.at[place], key=operator.itemgetter(0))]
            more = self.counts[place] - len(found)
            if more > 0:
                found.append(f'… and {more} more')
            every[len(self.before) + place] = found
        return list(every[max(every)]), every

    def canon_reason(self):
        pos, syll, _ = self.deepest_pruned
        pos = max(pos, 0)
        left, right = self.before + self.form[:pos], self.form[pos:] + self.after
        left_q = f"'{left}'" if left else "''"
        right_q = f"'{right}'" if right else "''"
        syll_s = f" (syllable '{syll}')" if syll else ''
        return f"Syllable canon: all paths pruned: {left_q} + {right_q}{syll_s}"

    def failure(self, text):
        """Failure of text (the whole phrase, if form is a word of one): the
        reasons of reasons() as Whys, at their places in the phrase, by
        kind (each place's)."""
        shift = len(self.before)
        if self.why_at:
            places = self.why_at
        else:
            # (see reasons)
            place, syllables, parse = self.deepest_pruned
            places = {0: [self.why(CANON, max(place, 0), parse, syllables=syllables,
                                   reason=self.canon_reason())]}
        every = {}
        for place in sorted(places, reverse=True):
            whys = sorted(places[place], key=operator.attrgetter('kind'))
            every[place + shift] = tuple(
                dataclasses.replace(why, place=why.place + shift, start=why.start + shift,
                                    end=why.end + shift) if shift else why
                for why in whys)
        return Failure(text, self.before, every[max(every)], every)
