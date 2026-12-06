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

Each reason is also kept as the facts it tells (Why), for REgtk's Failed
Parses pane to mark the segment where the parse stopped and say why in
words of its own (gtk_failures); a failed form's are its failure_whys
(Failure)."""

import dataclasses
import operator
import unicodedata

import RE

MAX_REASONS = 10        # shown at a place; the rest are counted ('… and 3 more')
MAX_WHYS = 40           # kept at a place: as many paths may end alike

# the kinds of reason, in the order a place shows them
LEFT_CONTEXT, RIGHT_CONTEXT, SYLLABLES, CONSTITUENT, WORD_FINAL, PANINI, CANON, OTHER = range(8)
UNPLACED = 8            # (a Why's only) the morph canon has no place for a listed morph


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
      path: (text, id) of each correspondence read in the word before
        place that takes text
      reading: the reconstruction (UNPLACED)"""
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


@dataclasses.dataclass(frozen=True)
class Failure:
    """Why a form has no parse: the text parsed (its rules applied and its
    spaces tidied), the words before the word that has none (text begins
    with them: none if one word), and the deepest place's reasons."""
    text: str
    before: str
    whys: tuple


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


def unplaced(parses, listed):
    """The reasons for a form whose every parse has a listed morph (or a
    morph boundary) where the morph canon has no place for it."""
    reasons = sorted({
        f'*{RE.correspondences_as_proto_form_string(p)}: the morph canon has no place for '
        + (', '.join(dict.fromkeys(c.id for c in p if c in listed))
           or 'a morph boundary where the form or a context puts one')
        for p in parses})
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
                        reading=RE.correspondences_as_proto_form_string(p)))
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
        self.why_at = {}            # place -> [Why], each once, MAX_WHYS at most
        # the canon's deepest end of a path: place, syllables, path
        self.deepest_pruned = (-1, '', ())
        self._reader = None

    def note(self, place, kind, reason, why=None):
        """Keep reason (if any) and why (if any) at place."""
        if reason is not None:
            bucket = self.at.setdefault(place, [])
            if (kind, reason) not in bucket:
                self.counts[place] = self.counts.get(place, 0) + 1
                if len(bucket) < MAX_REASONS:
                    bucket.append((kind, reason))
        if why is not None:
            whys = self.why_at.setdefault(place, [])
            if len(whys) < MAX_WHYS and why not in whys:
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
            span=None, last=None, lastlast=None, needs=()):
        """A Why of the path parse, ended at place. The segment it is about
        is span, if given, else the text of the last correspondence read
        (the place itself if none took text)."""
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
                   path=tuple((text, c.id) for text, c, start in steps
                              if text and start < span[0]))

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
        why = self.why(PANINI, place, parse, rows=(last,), at_end=True)
        if self.end is not None:
            return self.no_end_before(place, parse, self.end, why)
        self.note(place, WORD_FINAL,
                  f"{self.left(parse)} : {last.id} blocked by Panini's principle at word-final",
                  why)

    def canon_unmet(self, place, syllables, parse=()):
        why = self.why(SYLLABLES, place, parse, rows=(self.last_of(parse),), at_end=True,
                       syllables=syllables)
        if self.end is not None:
            return self.no_end_before(place, parse, self.end, why)
        self.note(place, SYLLABLES, f'Syllable structure not satisfied: {syllables}', why)

    def no_end(self, place, parse, last):
        """last's right context does not let the word end here."""
        why = self.why(RIGHT_CONTEXT, place, parse, rows=(last,), at_end=True,
                       needs=last.context[1])
        if self.end is not None:
            return self.no_end_before(place, parse, self.end, why)
        last_label = last.id if last.id else 'word-initial'
        ctx_vals = ', '.join(last.context[1]) if last.context[1] else ''
        self.note(place, WORD_FINAL,
                  f"{self.left(parse)} + '' : right context {last_label} '{ctx_vals}' "
                  f"fails at word-final", why)

    def no_end_before(self, place, parse, boundary, why=None):
        if why is None:
            why = self.why(OTHER, place, parse, rows=(self.last_of(parse),), at_end=True,
                           boundary=boundary)
        self.note(place, OTHER,
                  f"{self.left(parse)} : the word cannot end "
                  f"before {boundary.kind} boundary '{boundary.proto_form}'", why)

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
            self.note(place, CONSTITUENT,
                      f'Constituent “{form[place:] + self.after}” not found'
                      + (f' after {consumed_text}' if consumed_text else ''),
                      self.why(CONSTITUENT, place, parse, span=(place, segment_at(form, place)),
                               last=last))
            return
        refused = {}                # (kind, left, text, right, why) -> [id]
        panini = {}                 # why -> [id]
        left = self.left(parse)
        for c, end in matched:
            kind, why = self.refusal(c, last, lastlast)
            if kind == PANINI:
                ids = panini.setdefault(why, [])
            else:
                rest = form[end:] + self.after
                right = f"'{rest}'" if rest else "''"
                ids = refused.setdefault((kind, left, form[place:end], right, why), [])
            if c.id not in ids:
                ids.append(c.id)
            needs = (c.context[0] if kind == LEFT_CONTEXT
                     else last.context[1] if kind == RIGHT_CONTEXT else ())
            self.note(place, kind, None, self.why(kind, place, parse, rows=(c,), span=(place, end),
                                                  last=last, lastlast=lastlast, needs=needs))
        for (kind, left, text, right, why), ids in refused.items():
            self.note(place, kind, f"{left} + {', '.join(ids)} '{text}' + {right} : {why}")
        for why, ids in panini.items():
            self.note(place, PANINI, f"{', '.join(ids)} {why}")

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
            pos, syll, _ = self.deepest_pruned
            pos = max(pos, 0)
            left, right = self.before + self.form[:pos], self.form[pos:] + self.after
            left_q = f"'{left}'" if left else "''"
            right_q = f"'{right}'" if right else "''"
            syll_s = f" (syllable '{syll}')" if syll else ''
            self.note(0, CANON, f"Syllable canon: all paths pruned: {left_q} + {right_q}{syll_s}")
        every = {}
        for place in sorted(self.at, reverse=True):
            found = [reason for _, reason in sorted(self.at[place], key=operator.itemgetter(0))]
            more = self.counts[place] - len(found)
            if more > 0:
                found.append(f'… and {more} more')
            every[len(self.before) + place] = found
        return list(every[max(every)]), every

    def whys(self):
        """The deepest place's reasons, as reasons() tells them, as Whys,
        by kind, at their places in the phrase (if form is a word of one)."""
        if self.why_at:
            found = sorted(self.why_at[max(self.why_at)], key=operator.attrgetter('kind'))
        else:
            place, syllables, parse = self.deepest_pruned
            found = [self.why(CANON, max(place, 0), parse, syllables=syllables)]
        shift = len(self.before)
        if shift:
            found = [dataclasses.replace(why, place=why.place + shift, start=why.start + shift,
                                         end=why.end + shift)
                     for why in found]
        return tuple(found)
