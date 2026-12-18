"""Remove redundant glosses inside each MEL.

    python clean_mel.py [--apply] [--add-lang] [--french-verbs] [--log changes.tsv] FILE.mel.xml ...

Without --apply nothing is written; the counts show what would change.  The file is edited line by line (one <gl> per
line), so everything that does not change stays byte for byte as it was.

Rules, in this order, one MEL at a time.  Glosses are read with the engine's own parser (mel.parse_gloss).

 1. A 'to' cue is written as the POS code: 'bark (to_)', 'to bark', 'bark, to' -> 'bark (v.)', and
    'add (rice etc, to_)' -> 'add (v.) (rice etc)'.  A leading or trailing 'to' is rewritten only in a gloss of one
    segment, and not before a word that shows 'to' is a preposition ('to a fault', 'to where').
 2. A list ('burn/blaze', 'hit; to trample', 'smile, laugh') is removed when every one of its parts is also a gloss of
    its own in the same MEL.  A '/' list shares its POS: 'hurt/ache/pain (v.)' says all three are verbs.  A list is kept
    when a part is missing, when the part is there only with a conflicting POS or language, or when the list has a
    qualifier '(...)' that none of the single glosses has.
 3. The POS of a removed list goes to the single glosses of its parts ('hurt' -> 'hurt (v.)').  A part that two lists
    give unrelated codes (noun and verb) stays unmarked.
 (--french-verbs, between rules 3 and 4.)  A French infinitive has no cue, so '(v.)' is written on a French gloss that
    is a reflexive ('se laver'), or has the shape of an infinitive and either the MEL's coded English glosses are all
    verbs or the French WordNet knows the word only as a verb.  A word it knows only as a noun or adjective ('loisir')
    and the support verbs are never marked.
 4. 'spit' beside 'spit (v.)': the unmarked one is removed.  Verbs only; an unmarked gloss beside only a 'v.t.' or
    only a 'v.i.' one stays, because it covers the other too.
 5. Glosses that one of the rules above made identical are collapsed.

Where two glosses become one, the better-sourced element survives (a hand 'core' gloss, or a WordNet MEL's pivot="key",
keeps its attributes and takes the marked spelling).  Every gloss keeps its xml:lang; with --add-lang a <gl> without one
is given one (the tag the same string has in an already tagged MEL, else docs/tgtm-proposals/gloss_lang.py).
"""
import argparse
import collections
import functools
import html
import os
import re
import sys

import mel as _mel
import pos as _pos

VERB_CODES = ('v', 'vt', 'vi')
# 'to X' is not an infinitive before these
NOT_AN_INFINITIVE = frozenset('the a an and be this that these those where about around'.split())
UNDETERMINED = (None, '', 'und', 'xx')
_PAREN = re.compile(r'\s*\(([^()]*)\)')
_LEAD_TO = re.compile(r'^(\*?)to\s+(\S.*)$')
_TRAIL_TO = re.compile(r',\s*to\s*$')


class Gloss:
    """What clean() needs of a gloss; the MEL builder's own gloss objects have the same attributes."""

    def __init__(self, t, lang=None, source=None, pivot=None):
        self.t, self.lang, self.source, self.pivot = t, lang, source, pivot


def _norm(base):
    return ' '.join(base.replace('*', '').lower().split())


def _segments(t):
    """The parsed segments of a gloss; none for a gloss with a Lexware '|', which is left alone."""
    return [] if '|' in t else _mel.parse_gloss(t)


def _rank(g):
    return ({'core': 0, 'wordnet': 2}.get(getattr(g, 'source', None), 1), 0 if getattr(g, 'pivot', None) == 'key' else 1)


def _same_lang(a, b):
    return a in UNDETERMINED or b in UNDETERMINED or a == b


def _with_code(t, code):
    """'whip beer' + v -> 'whip beer (v.)'; the code goes before any qualifier: 'cry (baby)' -> 'cry (v.) (baby)'."""
    mark = f' ({_pos.canonical(code)})'
    at = t.find('(')
    return t.rstrip() + mark if at < 0 else t[:at].rstrip() + mark + ' ' + t[at:]


def _to_in_parens(m):
    """'(to_)' -> '(v.)'; '(rice etc, to_)' -> '(v.) (rice etc)'.  A stative '(be, to_)' is an adjective cue: left alone."""
    pieces = [x.strip() for x in re.split(r'[,;]', m.group(1))]
    marks = [x for x in pieces if re.fullmatch(r'to_+' if len(pieces) > 1 else r'to_*', x)]
    if not marks or any(x in ('be', 'to be') for x in pieces):
        return m.group(0)
    rest = ', '.join(x for x in pieces if x and x not in marks)
    return ' (v.)' + (f' ({rest})' if rest else '')


def mark_to(t):
    """Rule 1: the gloss with its 'to' cue written as a code, or the gloss unchanged."""
    if '|' in t:
        return t
    new = _PAREN.sub(_to_in_parens, t)
    if new != t:
        new = ' '.join(new.split())
    new = re.sub(r'(?<=[^\s(])(?=\(v\.\))', ' ', new).lstrip()             # 'clear(v.)' -> 'clear (v.)'
    segs = _segments(new)
    if len(segs) != 1 or segs[0].code not in VERB_CODES:
        return new
    lead = _LEAD_TO.match(new)
    if lead and lead.group(2).split()[0].strip('*?').lower() not in NOT_AN_INFINITIVE:
        rest = lead.group(1) + lead.group(2)
    elif _TRAIL_TO.search(new):
        rest = _TRAIL_TO.sub('', new)
    else:
        return new
    if segs[0].explicit and any(_pos.code_for(q) for q in re.findall(r'[(\[]([^)\]]*)[)\]]', rest)):
        return rest                                      # 'to split (v.t.)' -> 'split (v.t.)'
    return _with_code(rest, segs[0].code)


# ── French verbs ─────────────────────────────────────────────────────────────

_FR_INF = re.compile(r'(er|ir|oir|re)$')
_FR_REFLEXIVE = re.compile(r"^(se\s|s['\u2019])", re.IGNORECASE)
_FR_NOT_VERBS = frozenset({'être', 'avoir', 'faire', 'devenir', 'rendre'})   # support verbs ('avoir froid')
_FR_COMPLEX = re.compile(r'[,;/:\[\]<>|?!]')     # a parenthesis is a qualifier: 'manger (hon.)' -> 'manger (v.) (hon.)'


@functools.lru_cache(maxsize=None)
def _french_wordnet_pos(word):
    from nltk.corpus import wordnet
    return frozenset(s.pos().replace('s', 'a') for s in wordnet.synsets(word.replace(' ', '_'), lang='fra'))


def french_verbs(glosses):
    """Write '(v.)' on the French glosses of one MEL that are verbs.  Returns [(gloss object, before, evidence)]."""
    english = {s.code for g in glosses if g.lang == 'en' for s in _segments(g.t) if s.code}
    context = bool(english) and english <= set(VERB_CODES)
    have = {g.t.lower() for g in glosses}
    marked = []
    for g in glosses:
        if g.lang != 'fr' or _FR_COMPLEX.search(g.t):
            continue
        segs = _segments(g.t)
        if len(segs) != 1 or (segs[0].code and segs[0].explicit):
            continue
        words = re.sub(r'\s*\(.*$', '', g.t.replace('*', '')).split()        # without qualifiers and keyterm '*'
        if not words:
            continue
        head = words[0].lower()
        if _FR_REFLEXIVE.match(g.t.lstrip('*')) and segs[0].code == 'v':
            why = 'reflexive'
        else:
            if segs[0].code or len(head) <= 3 or not _FR_INF.search(head) or head in _FR_NOT_VERBS:
                continue
            pos = _french_wordnet_pos(head)
            if pos and 'v' not in pos:
                continue
            if pos == {'v'}:
                why = 'dictionary+context' if context else 'dictionary'
            elif context and (len(words) == 1 or 'v' in pos):
                why = 'context'
            else:
                continue
        new = _with_code(g.t, 'v')
        if new.lower() in have:
            continue
        marked.append((g, g.t, why))
        g.t = new
        have.add(new.lower())
    return marked


def _list_parts(segs):
    """[(base, code, qualifiers)] of a list, a '/' group sharing the codes found in it."""
    codes = [s.code for s in segs]
    start = 0
    for i, s in enumerate(segs):
        if s.delim != '/':
            found = [c for c in codes[start:i + 1] if c]
            shared = _pos.resolve(found) if found else None
            codes[start:i + 1] = [c or shared for c in codes[start:i + 1]]
            start = i + 1
    return [(_norm(s.base), c, [q.lower() for q in s.quals]) for s, c in zip(segs, codes)]


def _is_plain(g, segs):
    """One segment, no code, no qualifier, nothing but the words themselves."""
    return len(segs) == 1 and not segs[0].code and not segs[0].quals and _norm(g.t) == _norm(segs[0].base)


def clean(glosses, lists=True, french=False):
    """Apply the rules to the glosses of one MEL.  Returns (the glosses that stay, in order; log rows
    [kind, gloss before, gloss after]).  Gloss objects are changed in place."""
    log = []
    changed = set()
    for g in glosses:
        new = mark_to(g.t)
        if new != g.t:
            log.append(['to-cue', g.t, new])
            g.t = new
            changed.add(id(g))

    parsed = {id(g): _segments(g.t) for g in glosses}
    singles = collections.defaultdict(list)                  # base -> [(gloss, segment)]
    for g in glosses:
        if len(parsed[id(g)]) == 1:
            singles[_norm(parsed[id(g)][0].base)].append((g, parsed[id(g)][0]))

    removed = set()
    wanted = collections.defaultdict(list)                   # (base, lang) -> codes a removed list gave it
    for g in glosses if lists else []:
        segs = parsed[id(g)]
        if len(segs) < 2:
            continue
        parts = _list_parts(segs)
        ok = True
        for base, code, quals in parts:
            there = [(h, s) for h, s in singles.get(base, ())
                     if _same_lang(g.lang, h.lang) and _pos.compatible(code, s.code)]
            have = {q.lower() for _, s in there for q in s.quals}
            if not there or not set(quals) <= have:
                ok = False
                break
        if not ok:
            continue
        removed.add(id(g))
        sep = {s.delim for s in segs[:-1]}
        kind = 'list-slash' if '/' in sep else 'list-semicolon' if ';' in sep else 'list-comma'
        log.append([kind, g.t, ' | '.join(base for base, _, _ in parts)])
        for base, code, _ in parts:
            if code:
                wanted[(base, g.lang)].append(code)

    for (base, lang), codes in wanted.items():
        there = [(h, s) for h, s in singles[base] if _same_lang(lang, h.lang)]
        if any(s.code for _, s in there):
            continue
        code = _pos.resolve(codes)
        bare = sorted((h for h, s in there if _norm(re.sub(r'\([^)]*\)', '', h.t)) == base), key=_rank)
        if code and bare:
            g = bare[0]
            new = _with_code(g.t, code)
            log.append(['pos-from-list', g.t, new])
            g.t = new
            changed.add(id(g))
            parsed[id(g)] = _segments(new)
            singles[base] = [(h, parsed[id(h)][0]) for h, _ in singles[base]]

    if french:
        for g, before, why in french_verbs([g for g in glosses if id(g) not in removed]):
            log.append(['french-' + why, before, g.t])
            changed.add(id(g))
            parsed[id(g)] = _segments(g.t)
        singles = collections.defaultdict(list)
        for g in glosses:
            if len(parsed[id(g)]) == 1:
                singles[_norm(parsed[id(g)][0].base)].append((g, parsed[id(g)][0]))

    for g in glosses:                                        # rule 4
        if id(g) in removed or not _is_plain(g, parsed[id(g)]):
            continue
        base = _norm(g.t)
        twins = [(h, s) for h, s in singles[base]
                 if h is not g and id(h) not in removed and s.code in VERB_CODES and not s.quals
                 and _same_lang(g.lang, h.lang)]
        codes = {s.code for _, s in twins}
        if not (codes & {'v'} or codes >= {'vt', 'vi'}):     # 'heat' beside only 'heat (v.i.)' also covers 'heat (v.t.)'
            continue
        twins = [(h, s) for h, s in twins if s.code == 'v'] or twins
        h, s = min(twins, key=lambda x: _rank(x[0]))
        if _rank(g) < _rank(h):                              # the plain element is the better one: it takes the spelling
            log.append(['unmarked-twin', g.t, h.t])
            g.t = h.t
            parsed[id(g)] = parsed[id(h)]
            singles[base] = [(x, parsed[id(x)][0]) for x, _ in singles[base]]
            removed.add(id(h))
            changed.add(id(g))
        else:
            log.append(['unmarked-twin', g.t, h.t])
            removed.add(id(g))
            if h.lang in UNDETERMINED and g.lang not in UNDETERMINED:
                h.lang = g.lang

    rewritten = {g.t.lower() for g in glosses if id(g) in changed and id(g) not in removed}
    kept = collections.defaultdict(list)                     # rule 5
    for g in sorted((g for g in glosses if id(g) not in removed and g.t.lower() in rewritten), key=_rank):
        if any(_same_lang(g.lang, h.lang) for h in kept[g.t.lower()]):
            removed.add(id(g))
            log.append(['duplicate', g.t, g.t])
        else:
            kept[g.t.lower()].append(g)

    return [g for g in glosses if id(g) not in removed], log


# ── files ────────────────────────────────────────────────────────────────────

_GL = re.compile(r'^(?P<indent>\s*)<gl(?P<attrs>(?:\s[^>]*)?)>(?P<text>[^<]*)</gl>(?P<end>\s*)$')
_MEL = re.compile(r'<mel\s[^>]*\bid="([^"]*)"')
_LANG = re.compile(r'\sxml:lang="([^"]*)"')


def _attr(attrs, name):
    m = re.search(r'\s%s="([^"]*)"' % name, attrs)
    return m.group(1) if m else None


def clean_lines(lines, tagger=None, lists=True, french=False):
    """Clean a MEL file given as its lines (with line ends).  tagger(gloss) -> a code, for glosses without xml:lang.
    Returns (new lines, log rows [mel, kind, before, after], counter of xml:lang added)."""
    out, log, added = [], [], collections.Counter()
    block, mel_id = None, None

    def flush():
        glosses = []
        for i, line in enumerate(block):
            m = _GL.match(line)
            if not (m and m.group('text').strip()):
                continue
            attrs = m.group('attrs')
            g = Gloss(html.unescape(m.group('text')), _attr(attrs, 'xml:lang'), _attr(attrs, 'source'),
                      _attr(attrs, 'pivot'))
            g.line, g.match, g.was = i, m, g.t
            if g.lang is None and tagger:
                g.lang = tagger(g.t)
                added[g.lang] += 1
            glosses.append(g)
        stay, rows = clean(glosses, lists=lists, french=french)
        log.extend([mel_id] + r for r in rows)
        new = list(block)
        for g in glosses:
            new[g.line] = None
        for g in stay:
            m = g.match
            attrs = m.group('attrs')
            if g.lang is not None:
                attrs = (_LANG.sub(f' xml:lang="{g.lang}"', attrs) if _LANG.search(attrs)
                         else f' xml:lang="{g.lang}"' + attrs)
            text = m.group('text') if g.t == g.was else html.escape(g.t, quote=False)
            new[g.line] = f'{m.group("indent")}<gl{attrs}>{text}</gl>{m.group("end")}'
        out.extend(x for x in new if x is not None)

    for line in lines:
        start = _MEL.search(line)
        if block is None and start:
            block, mel_id = [line], start.group(1)
        elif block is None:
            out.append(line)
            continue
        else:
            block.append(line)
        if '</mel>' in line:
            flush()
            block = None
    if block is not None:
        out.extend(block)
    return out, log, added


def _tagger(tagged_files):
    """The xml:lang a string already has in *tagged_files*, else gloss_lang's decision."""
    votes = collections.defaultdict(collections.Counter)
    for path in tagged_files:
        with open(path, encoding='utf-8') as f:
            for line in f:
                m = _GL.match(line)
                if m and _attr(m.group('attrs'), 'xml:lang') in ('en', 'fr', 'und'):
                    votes[html.unescape(m.group('text')).lower()][_attr(m.group('attrs'), 'xml:lang')] += 1
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'docs', 'tgtm-proposals'))
    import gloss_lang

    def tag(t):
        known = votes.get(t.lower())
        return known.most_common(1)[0][0] if known else gloss_lang.lang_of(t)[0]
    return tag


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('files', nargs='+')
    ap.add_argument('--apply', action='store_true', help='write the files (default: only report)')
    ap.add_argument('--add-lang', action='store_true', help='give every <gl> without xml:lang one')
    ap.add_argument('--tags-from', nargs='*', default=[], help='tagged MELs whose xml:lang is trusted')
    ap.add_argument('--no-lists', action='store_true', help='keep the lists (rules 2 and 3)')
    ap.add_argument('--french-verbs', action='store_true', help="write '(v.)' on French glosses that are verbs")
    ap.add_argument('--log', help='write every change to this TSV')
    args = ap.parse_args(argv)
    tagger = _tagger(args.tags_from) if args.add_lang else None
    rows = []
    for path in args.files:
        with open(path, encoding='utf-8', newline='') as f:
            lines = f.readlines()
        new, log, added = clean_lines(lines, tagger, lists=not args.no_lists, french=args.french_verbs)
        before = sum(bool(_GL.match(x)) for x in lines)
        after = sum(bool(_GL.match(x)) for x in new)
        mels = len({r[0] for r in log})
        kinds = collections.Counter(r[1] for r in log)
        print(f'{path}\tglosses {before} -> {after}\tMELs changed {mels}\t{dict(sorted(kinds.items()))}'
              f'\txml:lang added {dict(sorted(added.items()))}')
        rows.extend([path] + r for r in log)
        if args.apply and new != lines:
            with open(path, 'w', encoding='utf-8', newline='') as f:
                f.writelines(new)
    if args.log:
        with open(args.log, 'w', encoding='utf-8') as f:
            f.write('file\tmel\tkind\tbefore\tafter\n')
            f.writelines('\t'.join(c.replace('\t', ' ') for c in r) + '\n' for r in rows)


if __name__ == '__main__':
    main()
