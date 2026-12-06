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
parse, are not told."""

import operator

import RE

MAX_REASONS = 10        # shown at a place; the rest are counted ('… and 3 more')

# the kinds of reason, in the order a place shows them
LEFT_CONTEXT, RIGHT_CONTEXT, SYLLABLES, CONSTITUENT, WORD_FINAL, PANINI, CANON, OTHER = range(8)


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


class ParseFailures:
    """The ends of the paths of one form's search, which the search tells
    as it meets them (place: a position in the form); reasons() then says
    why there is no parse. The tokenizer's tables are those the search
    reads. Of a word of a phrase (form), before: the words before it,
    which parse, each with the space after it; after: the words after it,
    each with the space before it."""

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
        self.deepest_pruned = (-1, '')  # the canon's deepest end of a path: place, syllables

    def note(self, place, kind, reason):
        bucket = self.at.setdefault(place, [])
        if (kind, reason) not in bucket:
            self.counts[place] = self.counts.get(place, 0) + 1
            if len(bucket) < MAX_REASONS:
                bucket.append((kind, reason))

    def taken(self, parse):
        """The text the path has taken: the words before, then each
        correspondence's ('' if none)."""
        text = consumed(self.form, parse, self.accessor, self.supra_segmentals)
        if self.before:
            return f"'{self.before}'" + (f' + {text}' if text else '')
        return text

    def left(self, parse):
        return self.taken(parse) or "''"

    def pruned(self, place, syllables):
        """The syllable canon ends a path here: what is told if nothing
        else is (reasons)."""
        if place > self.deepest_pruned[0]:
            self.deepest_pruned = (place, syllables)

    def blocked_at_end(self, place, parse, last):
        if self.end is not None:
            return self.no_end_before(place, parse, self.end)
        self.note(place, WORD_FINAL,
                  f"{self.left(parse)} : {last.id} blocked by Panini's principle at word-final")

    def canon_unmet(self, place, syllables, parse=()):
        if self.end is not None:
            return self.no_end_before(place, parse, self.end)
        self.note(place, SYLLABLES, f'Syllable structure not satisfied: {syllables}')

    def no_end(self, place, parse, last):
        """last's right context does not let the word end here."""
        if self.end is not None:
            return self.no_end_before(place, parse, self.end)
        last_label = last.id if last.id else 'word-initial'
        ctx_vals = ', '.join(last.context[1]) if last.context[1] else ''
        self.note(place, WORD_FINAL,
                  f"{self.left(parse)} + '' : right context {last_label} '{ctx_vals}' "
                  f"fails at word-final")

    def no_end_before(self, place, parse, boundary):
        self.note(place, OTHER,
                  f"{self.left(parse)} : the word cannot end "
                  f"before {boundary.kind} boundary '{boundary.proto_form}'")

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
                      + (f' after {consumed_text}' if consumed_text else ''))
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

    def reasons(self):
        """(the deepest place's reasons, {place: its reasons}, deepest
        first): a place's by kind, then '… and N more' if more were met."""
        if not self.at:
            # every path was ended by the syllable canon before any other
            # check: tell where the deepest was
            pos, syll = self.deepest_pruned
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
