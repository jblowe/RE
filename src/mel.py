import collections
import json
import os
import re
import time
import pos as _pos

# The NLTK data gloss normalization uses -- NLTK's English and French
# stopwords, and which "verb_particle" strings are WordNet entries -- comes
# from gloss_data.json, made by make_gloss_data.py, so a run needs neither
# NLTK nor its corpora (loading them took about a second, far longer than
# matching a project's glosses). Read the first time a gloss is normalized.
_GLOSS_DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'gloss_data.json')
_STOPWORDS_BY_LANG = None
_STOPWORDS_UNION = None
_PHRASAL_VERBS = None

def _load_gloss_data():
    global _STOPWORDS_BY_LANG, _STOPWORDS_UNION, _PHRASAL_VERBS
    with open(_GLOSS_DATA, encoding='utf-8') as f:
        data = json.load(f)
    if data['particles'] != sorted(_PHRASAL_PARTICLES['en']):
        raise RuntimeError(f'{_GLOSS_DATA} was made for other phrasal-verb particles '
                           'than mel._PHRASAL_PARTICLES: run make_gloss_data.py')
    english = frozenset(data['stopwords']['en'])
    french = frozenset(data['stopwords']['fr']) | frozenset(['avoir', 'être'])
    _STOPWORDS_BY_LANG = {'en': english, 'fr': french}
    _STOPWORDS_UNION = english | french
    _PHRASAL_VERBS = frozenset(data['phrasal_verbs'])

class Mel:
    def __init__(self, glosses, id, gloss_langs=None, gloss_sources=None):
        self.glosses = glosses
        self.id = id
        # Optional {gloss_text: source} from a source="..." attribute on <gl>
        # (e.g. "core", "extra"; later "wordnet", "concepticon", ...).
        self.gloss_sources = gloss_sources or {}
        # Optional {gloss_text: xml:lang value}, for glosses whose <gl> element
        # carried an xml:lang attribute in the MEL file. Not every gloss has
        # one, so this only covers the subset that do.
        self.gloss_langs = gloss_langs or {}

    def __repr__(self):
        return f'<Mel({self.id}, {self.glosses})>'

    def __str__(self):
        return f'mel {self.id}: [{self.glosses[0]}])>'

class DefaultMel(Mel):
    def __repr__(self):
        return '<DefaultMel>'

    def __str__(self):
        return 'No mel'

default_mel = DefaultMel([], '')

# Matches parenthetical or bracketed asides — e.g. "(of a person)", "[archaic]".
_PAREN_RE = re.compile(r'\([^)]*\)|\[[^\]]*\]|<[^>]*>')

# Grammar particles stripped from the *beginning* of a phrase when more words follow.
# "to give" → "give";  "be sick" → "sick";  "to be hungry" → "be hungry" → "hungry".
_PARTICLES = ('to', 'be')

# Trailing support-verb suffix, e.g. "numb, be" / "finished, to be" / "fatigué, être".
# Stripped before delimiter splitting so the main content word survives cleanly.
_TRAILING_SUPPORT_RE = re.compile(r',\s*(to\s+)?(be|avoir|être)\s*$', re.IGNORECASE)

def _strip_particles(phrase):
    for particle in _PARTICLES:
        words = phrase.split()
        if len(words) > 1 and words[0] == particle:
            phrase = ' '.join(words[1:])
    return phrase.strip()

# Stopwords (NLTK's lists), keyed by the same xml:lang codes MEL/reflex <gl>
# elements use. Union used whenever a gloss's language is unknown.
def _stopwords_for(lang):
    '''Stopword set for xml:lang code *lang*; the union of all known
    languages when *lang* is None/unrecognized (e.g. the "xx" placeholder
    code, or no xml:lang at all).'''
    if _STOPWORDS_BY_LANG is None:
        _load_gloss_data()
    return _STOPWORDS_BY_LANG.get(lang, _STOPWORDS_UNION)

# Particles that combine with a leading verb to form an English phrasal verb,
# e.g. "give" + "up" -> "give up". Not every combination is a real phrasal
# verb (that's confirmed via WordNet in _find_phrasal_verb) -- this list is
# just the set of candidate particles to try. After changing it, run
# make_gloss_data.py.
_PHRASAL_PARTICLES = {
    'en': frozenset('''about across after against along apart aside at away
        back behind by down for forth forward in into off on out over past
        round through to up upon with without'''.split()),
    # French particle list not yet available; add as {'fr': frozenset(...)}
    # once we have one -- _find_phrasal_verb already looks it up by lang.
}

def _find_phrasal_verb(phrase, lang):
    '''If *phrase* is <verb> <...> <particle> <...> and "verb_particle" is a
    real WordNet lemma (e.g. "give up" -> give_up), return (verb, particle),
    both lowercased. Otherwise None.

    Assumes the first word is the verb -- true for the dictionary-style,
    verb-first glosses used here ("give up the ship", not full sentences).
    WordNet is the actual arbiter of whether verb+particle is a genuine,
    distinct lexical entry (every "verb_particle" WordNet has, as its
    synsets() finds them, is in gloss_data.json); the particle list just
    supplies candidates fast enough not to look up every word pair in every
    gloss.
    '''
    particles = _PHRASAL_PARTICLES.get(lang or 'en')
    if not particles:
        return None
    words = phrase.split()
    if len(words) < 2:
        return None
    if _PHRASAL_VERBS is None:
        _load_gloss_data()
    verb = words[0].lower()
    for w in words[1:]:
        particle = w.strip('.,;:!?').lower()
        if particle in particles and f'{verb}_{particle}' in _PHRASAL_VERBS:
            return verb, particle
    return None

# ─────────────────────────────────────────────────────────────────────────────
# Previous pipeline, kept only for side-by-side comparison (see
# compare_normalize_gloss.py / GLOSS_NORMALIZATION.md) -- no longer called
# from normalize_gloss's callers (compile_associated_mels, filter_mel.py,
# etc; see normalize_gloss below for the pipeline actually in use).
#
# Pipeline:
#   1. Remove parenthetical / bracketed asides and their delimiters.
#   2. Remove proto-form marker (*).
#   3. Handle Lexware | delimiter *before* splitting so variants are correct:
#      "water|rain" → ["waterrain", "water"]   (pipe removed / truncated).
#   4. Split each variant on alternative-gloss separators: / , ; :
#      Spaces are *within-phrase* and must NOT split — MEL glosses are stored
#      as multi-word phrases ("clay pot") and splitting on spaces would prevent
#      them from ever matching.
#      The colon is included because lexicon glosses often use it as a
#      clarification separator, e.g. "boiled grain: ideally rice".
#   5. Strip leading grammar particles ('to', 'be') from each phrase.
#   6. Also yield every individual *word* from each phrase as an additional
#      candidate.  This handles descriptive glosses such as
#      "boiled grain: ideally rice, but more frequently maize or"
#      where content words ("grain", "rice") appear as single-word MEL glosses
#      but the phrase itself never matches.  Function words ("but", "more",
#      "or", "ideally") are harmless because they will simply never appear in
#      any MEL gloss set.
#   7. Drop empty strings and deduplicate (preserving order: phrases first,
#      individual words after).
#
# Returns a tuple of normalized candidate strings.
def normalize_gloss_current(gloss):
    # 1. Strip parentheticals / brackets.
    gloss = _PAREN_RE.sub('', gloss)
    # 2. Strip lexware keyterm marker
    gloss = gloss.replace('*', '')

    # 3. Lexware | handling — produce variants before splitting on /,;:.
    if '|' in gloss:
        variants = [gloss.replace('|', ''), re.sub(r'\|.*', '', gloss)]
    else:
        variants = [gloss]

    # 4 & 5. Split on delimiter characters, strip trailing punctuation,
    #         and strip leading particles.
    seen = set()
    phrases = []
    for v in variants:
        for part in re.split(r'[/,;:]', v):
            part = part.strip().strip('?').rstrip('!.')
            part = _strip_particles(part.strip())
            if part and part not in seen:
                seen.add(part)
                phrases.append(part)

    # 6. Also add individual words from every phrase as additional candidates.
    for phrase in list(phrases):
        for word in phrase.split():
            word = word.strip()
            if word and word not in seen:
                seen.add(word)
                phrases.append(word)

    return tuple(phrases)


# ─────────────────────────────────────────────────────────────────────────────
# The pipeline in use until part-of-speech codes were added (see parse_gloss /
# normalize_gloss further down, which supersede it). Kept only so the two can
# be compared on real data: for a gloss with no POS cue and no parenthetical
# the two return the same candidates; they differ where a cue (to X, (v.), [n],
# X, be ...) is turned into a code.
#
# Steps 1-5 are unchanged from normalize_gloss_current; adds two steps:
#   6. Detect an English phrasal verb at the head of the phrase (verb +
#      particle, confirmed as a real WordNet lemma -- see
#      _find_phrasal_verb) and add it as its own candidate, e.g.
#      "give up the ship" -> also yields "give up". The verb and particle
#      are excluded from the individual words below for *this* phrase, since
#      alone they usually mean something different ("give" != "give up").
#   7. Individual words drop stopwords (language-aware -- see
#      _stopwords_for; the union of all known languages when the gloss's
#      language isn't known).
#
# lang is the gloss's xml:lang code if known (e.g. 'en', 'fr'), else None.
# See GLOSS_NORMALIZATION.md for the full write-up and worked examples.
def normalize_gloss_pre_pos(gloss, lang=None):
    # 1. Strip parentheticals / brackets.
    gloss = _PAREN_RE.sub('', gloss)
    # 2. Strip lexware keyterm marker
    gloss = gloss.replace('*', '')

    # 3. Lexware | handling — produce variants before splitting on /,;:.
    if '|' in gloss:
        variants = [gloss.replace('|', ''), re.sub(r'\|.*', '', gloss)]
    else:
        variants = [gloss]

    # 4 & 5. Split on delimiter characters, strip trailing punctuation,
    #         and strip leading particles.
    seen = set()
    phrases = []
    base_phrases = []             # phrase-level candidates only, for step 7
    consumed_by_phrase = {}       # base phrase -> {verb, particle} from step 6
    for v in variants:
        v = _TRAILING_SUPPORT_RE.sub('', v)
        for part in re.split(r'[/,;:]', v):
            part = part.strip().strip('?').rstrip('!.')
            part = _strip_particles(part.strip())
            if not part or part in seen:
                continue
            seen.add(part)
            phrases.append(part)
            base_phrases.append(part)

            # 6. Phrasal verb detection.
            found = _find_phrasal_verb(part, lang)
            if found:
                verb, particle = found
                mwe = f'{verb} {particle}'
                if mwe not in seen:
                    seen.add(mwe)
                    phrases.append(mwe)
                consumed_by_phrase[part] = {verb, particle}

    # 7. Individual words, excluding ones consumed by a phrasal verb in this
    #    phrase and stopwords.
    stopwords_set = _stopwords_for(lang)
    for phrase in base_phrases:
        consumed = consumed_by_phrase.get(phrase, ())
        for word in phrase.split():
            word = word.strip()
            if not word:
                continue
            wl = word.lower()
            if wl in consumed or wl in stopwords_set:
                continue
            if word not in seen:
                seen.add(word)
                phrases.append(word)

    return tuple(phrases)


# ─────────────────────────────────────────────────────────────────────────────
# The active pipeline, with part-of-speech codes (pos_taxonomy.toml, pos.py).
#
# A gloss is first cut into *segments* at its top-level delimiters / , ; :
# (a delimiter inside ( ) [ ] < > does not cut), and each segment is parsed:
#   * ( ) and [ ] pieces (split at , and ;) are classified: a POS marker
#     ('to_', 'v', 'v.t.', 'itr', 'n', 'adj', 'prep' ...) sets the segment's
#     code, wherever the marker sits in the segment; 'be' marks a stative
#     (adj); any other piece is a *qualifier* ('sun', 'hon.', 'of a person'),
#     which does not take part in matching. < > pieces are Lexware tags and are
#     dropped, as before.
#   * without an explicit marker: a leading 'to ' means v; a leading 'be ' /
#     'to be ' means adj (unless a/an/the follows: 'be a man' is a noun phrase,
#     unmarked); the particles are stripped from the base as before.
#   * a trailing segment 'to' ('ripen, to') marks everything before it v;
#     'be' / 'to be' / 'être' ('tired, be') marks it adj; 'become', 'get',
#     'make', 'avoir' ... are support verbs: dropped, no mark.
#   * a French reflexive, a leading 'se ' or "s'" ('se laver', "s'asseoir"), means v; the pronoun stays in the base.
#     (A bare French infinitive has no cue; see make_merged_mels.french_verbs for how a MEL gets its French verbs coded.)
#   * explicit markers win over cues; several codes in one segment resolve to
#     the most specific, or the nearest common ancestor ('v.t.' + 'v.i.' -> v).
# Each segment gives a token: 'ripen (v.)' or, with no code, 'ripen'.
class Segment:
    __slots__ = ('base', 'code', 'quals', 'delim', 'explicit', 'raw', 'starred')

    def __init__(self, base, code, quals, delim, explicit, raw, starred=False):
        self.base = base            # what is left of the segment: no brackets, no particles, no marker
        self.code = code            # POS code or None
        self.quals = quals          # qualifiers ('sun'), in order
        self.delim = delim          # the delimiter that followed the segment ('' for the last)
        self.explicit = explicit    # the code came from a marker in ( ) or [ ], not from a cue
        self.raw = raw              # the segment's own text, brackets removed, lowercased (for trailing support verbs)
        self.starred = starred      # it carried a Lexware keyterm '*': then it is a gloss in its own right ('*in, *to'), not a support verb

    def __repr__(self):
        return f'Segment({self.base!r}, {self.code!r}, {self.quals!r})'

_OPEN_CLOSE = {'(': ')', '[': ']', '<': '>'}
_MASK_OPEN, _MASK_CLOSE = '\x01', '\x02'

def _mask_brackets(text):
    """Replace every balanced ( ) [ ] < > span by a placeholder, so delimiters and Lexware | inside it do not count.
    Returns (masked text, [(opener, inner), ...]).  Brackets that are not closed stay ordinary characters."""
    out, store, i, n = [], [], 0, len(text)
    while i < n:
        ch = text[i]
        if ch in _OPEN_CLOSE:
            close, depth, j = _OPEN_CLOSE[ch], 0, i
            while j < n:
                if text[j] == ch:
                    depth += 1
                elif text[j] == close:
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            if j < n and depth == 0:
                store.append((ch, text[i + 1:j]))
                out.append(f'{_MASK_OPEN}{len(store) - 1}{_MASK_CLOSE}')
                i = j + 1
                continue
        out.append(ch)
        i += 1
    return ''.join(out), store

def _scan_segments(masked, store):
    """Cut a masked text at its top-level / , ; : -> [(outside text, [(opener, inner)], delimiter after)]."""
    segs, out, br = [], [], []
    i, n = 0, len(masked)
    while i < n:
        ch = masked[i]
        if ch == _MASK_OPEN:
            j = masked.index(_MASK_CLOSE, i)
            br.append(store[int(masked[i + 1:j])])
            i = j + 1
            continue
        if ch in '/,;:':
            segs.append((''.join(out), br, ch))
            out, br = [], []
        else:
            out.append(ch)
        i += 1
    segs.append((''.join(out), br, ''))
    return segs

def _parse_segment(text, brackets, delim):
    quals, codes, stative = [], [], False
    for opener, inner in brackets:
        if opener == '<':
            continue                                    # Lexware tag: dropped
        for piece in re.split(r'[;,]', inner):
            piece = piece.strip()
            if not piece:
                continue
            if _pos.is_stative(piece):
                stative = True
            else:
                c = _pos.code_for(piece)
                if c:
                    codes.append(c)
                else:
                    quals.append(piece)
    # the base: as the earlier pipeline (strip ?, trailing ! and ., then the particles to / be), with whitespace collapsed
    starred = '*' in text
    text = ' '.join(text.replace('*', '').split())
    raw = text.lower()
    base = text.strip().strip('?').rstrip('!.').strip()
    words = base.split()
    lead_to = lead_be = False
    if len(words) > 1 and words[0] == 'to':
        words, lead_to = words[1:], True
    if len(words) > 1 and words[0] == 'be':
        words, lead_be = words[1:], True
    base = ' '.join(words)
    # French reflexive: 'se laver', "s'asseoir".  The pronoun is part of the base (it stays in the token); it is a cue for v.
    lead_se = bool(words) and (
        (len(words) > 1 and words[0].lower() == 'se') or re.match(r"s['’]\w", words[0], re.IGNORECASE) is not None)
    explicit = True
    if stative:
        code = 'adj'
    elif codes:
        code = _pos.resolve(codes)
    else:
        explicit = False
        if lead_be and words[0].lower() not in ('a', 'an', 'the'):
            code = 'adj'
        elif lead_to and not lead_be:
            code = 'v'
        elif lead_se and not lead_to and not lead_be:
            code = 'v'
        else:
            code = None
    return Segment(base, code, quals, delim, explicit, raw, starred)

_LIGHT_VERBS = frozenset({'do', 'have', 'put', 'take', 'give', 'go'})

def parse_gloss(gloss):
    """The segments of *gloss*, in order, with their POS codes and qualifiers (see the comment above).
    Trailing support-verb segments are consumed: 'ripen, to' gives one segment, ripen, code v."""
    masked, store = _mask_brackets(gloss)
    variants = [masked.replace('|', ''), re.sub(r'\|.*', '', masked)] if '|' in masked else [masked]
    t = _pos.taxonomy()
    out = []
    for v in variants:
        segs = [_parse_segment(*seg) for seg in _scan_segments(v, store)]
        while len(segs) > 1 and segs[-2].delim == ',' and not segs[-1].starred:
            raw = segs[-1].raw
            if raw in t.verb_words:
                kind = 'v'
            elif raw in t.stative_words:
                kind = 'adj'
            elif raw in t.bare_words:
                kind = None
            else:
                break
            prev = segs[:-1]
            if kind == 'v' and all(s.raw.split()[:1] and s.raw.split()[0] in _stopwords_for('en') for s in prev):
                break                                   # 'in, to' / 'for, in order to, to': prepositions, 'to' is a gloss
            if prev[-1].raw in t.bare_words or prev[-1].raw in _LIGHT_VERBS:
                break                                   # 'do, make': two verbs, 'make' is a gloss
            segs.pop()
            segs[-1].delim = ''
            if kind:
                for s in segs:
                    if not s.explicit:
                        s.code = kind
        out.extend(s for s in segs if s.base)
    return out

def normalize_gloss(gloss, lang=None):
    """The candidate tokens of a gloss (a tuple of strings, in order: segments first, then phrasal verbs, then single words).
    Segment and phrasal-verb tokens carry the POS code when there is one ('ripen (v.)'); single words taken from a longer phrase
    do not (a bare token matches any POS).  lang is the gloss's xml:lang code if known."""
    seen, phrases, base_phrases, consumed_by_phrase = set(), [], [], {}
    for seg in parse_gloss(gloss):
        token = _pos.make_token(seg.base, seg.code)
        if token in seen:
            continue
        seen.add(token)
        phrases.append(token)
        base_phrases.append(seg.base)
        found = _find_phrasal_verb(seg.base, lang)          # 'give up the ship' -> 'give up' (a real WordNet lemma)
        if found:
            verb, particle = found
            mwe = _pos.make_token(f'{verb} {particle}', seg.code)
            if mwe not in seen:
                seen.add(mwe)
                phrases.append(mwe)
            consumed_by_phrase[seg.base] = {verb, particle}
    # individual words of the longer phrases, minus words consumed by a phrasal verb and stopwords
    stopwords_set = _stopwords_for(lang)
    for phrase in base_phrases:
        words = phrase.split()
        if len(words) < 2:
            continue
        consumed = consumed_by_phrase.get(phrase, ())
        for word in words:
            wl = word.lower()
            if wl in consumed or wl in stopwords_set:
                continue
            if word not in seen:
                seen.add(word)
                phrases.append(word)
    return tuple(phrases)


# Phrase-level tokens only: the segment tokens of normalize_gloss, no phrasal verbs and no single words.
# Used by merge_mels.py, which writes these strings into merged MELs: they are the whole phrases a MEL author would
# recognise as glosses, and normalize_gloss derives the word-level candidates from them at matching time. Every item
# returned here is also in normalize_gloss(gloss)'s result (tests/test_merge_mels.py checks this).
def normalize_gloss_phrases(gloss):
    seen, phrases = set(), []
    for seg in parse_gloss(gloss):
        token = _pos.make_token(seg.base, seg.code)
        if token not in seen:
            seen.add(token)
            phrases.append(token)
    return tuple(phrases)


_DELIM_OUT = {',': ', ', ';': '; ', ':': ': ', '/': '/', '': ''}
_TRAILING_BARE_RE = None

def canonical_gloss(gloss):
    """The gloss as it is written in a MEL: every segment that carries a POS cue is rewritten to 'base (code)' followed by its
    qualifiers ('to dry (clothes)' -> 'dry (v.) (clothes)'; 'ripen, to' -> 'ripen (v.)'; 'tired, be' -> 'tired (adj.)').
    A gloss with no cue is returned as it is; a trailing bare support verb ('tired, become') is left in place, and a gloss
    with a Lexware '|' is left alone.  Idempotent."""
    global _TRAILING_BARE_RE
    if '|' in gloss:
        return gloss
    t = _pos.taxonomy()
    if _TRAILING_BARE_RE is None:
        words = '|'.join(re.escape(w) for w in sorted(t.bare_words, key=len, reverse=True))
        _TRAILING_BARE_RE = re.compile(r',\s*(?:' + words + r')\s*$', re.IGNORECASE)
    m = _TRAILING_BARE_RE.search(gloss)
    head, tail = (gloss[:m.start()], gloss[m.start():]) if m else (gloss, '')
    segs = parse_gloss(head)
    if not any(s.code for s in segs):
        return gloss
    parts = []
    for i, s in enumerate(segs):
        piece = s.base
        if s.code:
            piece += f' ({_pos.canonical(s.code)})'
        piece += ''.join(f' ({q})' for q in s.quals)
        parts.append(piece)
        if i < len(segs) - 1:
            parts.append(_DELIM_OUT.get(s.delim, ', '))
    return ''.join(parts) + tail


# ─────────────────────────────────────────────────────────────────────────────
# A verbatim port of the previous ("legacy") normalize_gloss from
# ~/GitHub/RE.dev/src/mel.py (an earlier, separate repo), kept only for
# side-by-side comparison against normalize_gloss / normalize_gloss_current
# on real data. Not wired into anything. No dependency on any other legacy
# code -- it only ever used `re`, already imported here, so it ports over
# unchanged.
#
# It is much cruder than the current pipeline: no parenthetical/bracket
# handling at all (those characters just stay glued to whatever word they're
# next to, since splitting is on '/', ' ', ',' only), no leading-particle
# stripping, and critically, it splits on *spaces* -- so multi-word phrases
# (e.g. a MEL gloss like "clay pot") never survive as their own candidate,
# only their individual words do. It also returns a plain list with no
# deduplication, unlike the tuple-of-deduplicated-candidates the other two
# functions return.
def normalize_gloss_legacy(gloss):
    glosses = re.split(r'[/ ,]', gloss.replace('*', ''))
    if '|' in gloss:
        for i, g in enumerate(glosses):
            # handle lexware | delimiter: replace gloss with two term -- one trimmed, one with | removed
            if '|' in g:
                glosses.append(g.replace('|', ''))
                glosses.append(re.sub(r'\|.*', '', g))
                del glosses[i]
    glosses = [g for g in glosses if g != '']
    return glosses


def _candidates_lower(gloss):
    """All lowercased comparison candidates for a gloss: the raw form plus all
    normalized variants (tokens such as 'ripen (v.)' carry the POS code; see
    split_pos / pos_compatible for how two tokens are compared)."""
    return frozenset(c.lower() for c in (gloss,) + normalize_gloss(gloss))


# Re-exported for callers: split a token into (base, code), and the code relations.
split_pos = _pos.split_token
pos_compatible = _pos.compatible
pos_covers = _pos.covers
canonical_token = _pos.make_token


# A gloss G is deemed to map to a mel if any of the mel glosses are
# present in the set of `normalized' glosses for G.
#
# This is the single gloss<->MEL matching pass for a run: call it once, over
# the complete universe of attested glosses (every gloss in every attested
# lexicon, known as soon as the lexicons are read), and reuse the resulting
# table everywhere a gloss needs to be resolved to a MEL -- at every level of
# the reconstruction tree, for coverage statistics, and for the annotated
# coverage report. Because each unique gloss is only ever normalized here,
# there is no need to cache normalize_gloss itself.
def compile_associated_mels(mels, glosses):
    '''Compile a mapping of glosses to mels.

    Each entry is itself a mapping mel -> set of that mel's own synonym
    glosses which caused the association, so callers that need to know
    *which* synonym matched (e.g. per-synonym usage counts for the coverage
    report) can recover it without a second matching pass -- see
    matched_synonyms() below.'''
    elapsed_time = time.time()
    if mels is None:
        return None
    association = collections.defaultdict(lambda: collections.defaultdict(set))

    # Invert: base of a lowercased candidate → [(POS code or None, original gloss)]
    norm_to_glosses = collections.defaultdict(list)
    for gloss in glosses:
        for lc in _candidates_lower(gloss):
            base, code = split_pos(lc)
            norm_to_glosses[base].append((code, gloss))

    # For each mel, associate directly and via normalized glosses.
    # MEL glosses are normalized with the same pipeline as reflex glosses so
    # that e.g. a MEL gloss "badigeonner (avec terre)" matches a reflex "badigeonner".
    for mel in mels:
        for mel_gloss in mel.glosses:
            association[mel_gloss][mel].add(mel_gloss)
            for lc in _candidates_lower(mel_gloss):
                base, code = split_pos(lc)
                for gcode, gloss in norm_to_glosses.get(base, ()):
                    if _pos.compatible(code, gcode):
                        association[gloss][mel].add(mel_gloss)

    print('{:.2f} seconds to compile {} associated MELs.'.format(time.time() - elapsed_time, len(association)))
    return association

def associated_mels(association, gloss, only_with_mel):
    '''Lookup gloss in the table of MEL associations. Returns a list of Mels.'''
    entry = association.get(gloss) if association is not None else None
    if entry:
        return list(entry.keys())
    return [] if only_with_mel else [default_mel]

def matched_synonyms(association, gloss, mel):
    '''Return the set of *mel*'s own synonym glosses that matched *gloss*.'''
    if association is None:
        return frozenset()
    return association.get(gloss, {}).get(mel, frozenset())
