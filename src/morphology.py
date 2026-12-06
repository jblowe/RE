"""Morphology: the morphs of a proto-language, the order they come in (the
morph canon), and the levels above the word at which RE also makes sets
(by default stem and root). See doc/morphology.org.

A table of correspondences may have a <morphology> section:

    <morphology>
      <canon value="PFX* ROOT SFX* THM? END? REFL?">
        <slot name="END" kind="inflection"/>
        <slot name="ROOT" shape="C+VC*|VC+"/>       (see below)
        <slot name="REFL" bound="affix word"/>      (see below)
        <level name="root" slots="ROOT"/>          (optional; see levels)
      </canon>
      <morph id="ADJ.LONG" slot="END" function="definite adj.">   (opaque="yes": see below)
        <proto>ŭjĭ</proto>
        <modern dialecte="rus"><seg>ij</seg></modern>   (listed reflexes)
      </morph>
    </morphology>

Reconstructions are made as they always are, from whole words. Each is then
analysed into morphs: listed morphs where the canon allows them, and one
ROOT, which is what is left. A morph boundary the form marks must fall
between two morphs of an analysis (the data wins over the inference).
The ROOT may have a shape, a pattern the syllable types of its
correspondences must make, written as the syllable canon is: C+VC*|VC+,
a vowel and a consonant; ..+, two segments or more. It keeps a short
morph, matched wherever the form has it, from leaving a root of one
consonant.

A morph's listed reflexes (its <modern> cells, where analogy has made an
affix what sound change would not) are matched whole: the tokenizer reads
them as one correspondence (Listed), whose proto-form is the morph's,
wherever the form has them, and a reconstruction is kept only if the canon
can place each listed morph where it fell (an analysis keeps it as that
morph); a morph whose slot nothing may follow (an ending) only at the end
of a word. A language with no listed reflex parses the affix by the sound
correspondences, as any other. Its neighbours' contexts see the segment
at its edge, as sound change sees through a morph boundary, unless the
morph is opaque (<morph opaque="yes">): then they see only its whole
proto-form, as when analogy levelled the stem before it.

A slot says how bound its morph may be (bound), in the degrees the
boundaries mark: inside its word (affix, every slot's by default), beyond
a = (clitic), beyond a space (word). A word of an entry beyond a = or a
space that morphs of slots allowing that boundary fill wholly (bcs se in
"bojati se") is part of the word it leans on, the one before it or the one
after, and has no ROOT of its own; the canon places its slots as any
(*boj-a-ti sę). A word that has a root fits the canon by itself.

A morph with no <proto> is an innovation: an affix of the languages that
list reflexes for it, with no ancestor. It is read as a listed morph is
(Innovation), where the canon can place it, and only in those languages. It
adds nothing to the proto-form, which writes it as its id in ‹ › (*‹E›to,
*mat‹USK›a); the syllable canon does not see it, and its neighbours'
contexts see no segment there, only the morph boundaries at its edges. A
level that keeps its slot keeps it in a family's key (the stem *mat‹USK›-
is not *mat-); one that drops the slot drops it (√to).

Each level keeps some of the slots: word all of them, stem all but those of
kind inflection, root ROOT alone, unless the canon declares its own levels.
At each level above the word, reconstructions with the same morphs in the
level's slots are grouped, and sets are made of the groups as they are of
reconstructions (create_sets, filter_subsets, pick_derivation): these are
the level's families. A family holds the families of the level below it
whose reflexes it has, and at the lowest level the word-level sets.

A compound, a lexeme of more than one root (words apart, each with its
root: HALE73 ³pali ⁴pjoba "stamp", "foot" and "fall"), is in the family of
each of its roots, as STEDT has it. Its own family, keyed by its roots and
shown with a √ before each (√ᴬbalje √ᴮbjaː), is held in the family of each
of its roots, as a stem family is in its root's, not listed apart.
"""

import collections
import contextlib
import functools
import gc
import itertools
import threading
import unicodedata

import regex

import RE

ROOT = 'ROOT'
WORD = 'word'
# how bound a slot's morph may be (Morphology.bounds): inside its word, beyond
# a = (RE.Boundary kind 'clitic'), beyond a space (kind 'word')
BOUNDS = ('affix', 'clitic', 'word')
AFFIX = frozenset(['affix'])
# a compound's other roots, in the analysis that puts it in the family of one
# of them (families: one_root); not a slot of the canon, as no name with a + is
CO_ROOT = '+ROOT'
MAX_ANALYSES = 64          # a word, past which the rest are not tried
NO_SYLLABLE = frozenset([''])   # the syllable types of a place the table has no row for
MAX_SYLLABLE_TYPES = 256   # the syllable types a listed morph's proto-form may have


class Morph:
    def __init__(self, id, slot, function, proto, reflexes, opaque=False):
        self.id = id
        self.slot = slot
        self.function = function
        self.proto = proto              # '' for an innovation
        self.reflexes = reflexes        # language -> [listed reflexes]
        # whether its neighbours' contexts see only its whole proto-form, not
        # the segment at its edge (RE.seen_by_context): the sound change that
        # its segments would condition did not happen next to it, as when
        # analogy levelled the stem it follows
        self.opaque = opaque

    def __repr__(self):
        return f'<Morph({self.id}, {self.slot}, *{self.proto})>'

    def brief_summary(self):
        """As the correspondence/rule index names it, beside
        RE.Correspondence.brief_summary."""
        proto = f'*{self.proto}' if self.proto else 'no proto-form'
        function = f' ({self.function})' if self.function else ''
        return f'Morph: {self.id}: {self.slot} {proto}{function}'


class _Reflexes(dict):
    """A listed morph's reflexes by language: none where its cell is blank."""
    def __missing__(self, language):
        return []


class Listed(RE.Correspondence):
    """A morph's listed reflexes as the tokenizer reads them: one
    correspondence, matched whole, whose proto-form is the morph's, with the
    syllable types the table gives its segments (so the syllable canon sees
    the affix's syllables as it would see them spelled out); at the end of a
    word only (context _#) if final. Made by Morphology.listed_correspondences."""
    def __init__(self, morph, syllable_types, final, pieces):
        reflexes = _Reflexes()
        for language, listed in morph.reflexes.items():
            written = [r.strip('-') for r in listed if r.strip('-')]   # -yj: an ending
            if written:
                reflexes[language] = written
        super().__init__(morph.id, (None, ['#'] if final else None), list(syllable_types),
                         morph.proto, reflexes)
        self.morph = morph
        self.pieces = tuple(pieces)     # its proto-form in the table's proto-forms: its segments
        self.opaque = getattr(morph, "opaque", False)   # see RE.seen_by_context
        # language -> what the correspondences make of its segments there, as
        # a form whose cell is blank shows the morph (see RE.reflexes_of)
        self.regular = {}

    innovation = False

    def __repr__(self):
        return f'<Listed({self.morph.id}, *{self.proto_form})>'


class Innovation(Listed):
    """A morph with no proto-form (an innovation), as the tokenizer reads
    it: matched whole where the languages that list reflexes for it have
    them, as a Listed is. Its proto-form is its id in ‹ › (‹USK›), which
    writes it in a reconstruction (*mat‹USK›a) and is no segment: a context
    naming a segment or a class does not see one there, and by Panini's
    principle it blocks, and is blocked by, no other correspondence (only
    one with its proto-form could). The syllable canon does not see it
    (syllable type ''), as it does not see a morph boundary."""
    innovation = True

    def __init__(self, morph, final):
        super().__init__(morph, [''], final, ())
        self.proto_form = f'‹{morph.id}›'

    def __repr__(self):
        return f'<Innovation({self.morph.id})>'


class Level:
    def __init__(self, name, slots):
        self.name = name
        self.slots = frozenset(slots)

    def __repr__(self):
        return f'<Level({self.name}, {sorted(self.slots)})>'


class Morphology:
    def __init__(self, canon, morphs=(), kinds=None, levels=None, shapes=None, bounds=None):
        self.canon = canon
        self.morphs = list(morphs)
        self.kinds = dict(kinds or {})          # slot -> kind ('inflection', ...)
        # slot -> the pattern its syllable types must make (C+VC*|VC+), as the
        # syllable canon is written; only ROOT's is used, since a listed morph
        # has the form it has
        self.shapes = {slot: p.strip() for slot, p in (shapes or {}).items() if p and p.strip()}
        # slot -> how bound its morph may be, of BOUNDS, where not affix alone
        # (as every slot's is unless it says otherwise)
        self.bounds = {}
        for slot, bound in (bounds or {}).items():
            found = frozenset(bound.split() if isinstance(bound, str) else bound)
            if found and found != AFFIX:
                self.bounds[slot] = found
        self.declared_levels = list(levels or [])
        self.slots = canon_slots(canon)
        if ROOT not in self.slots:
            raise ValueError(f'The morph canon "{canon}" has no {ROOT}.')
        unknown = sorted({m.slot for m in self.morphs} - set(self.slots))
        if unknown:
            raise ValueError(f'Morphs in slots the morph canon "{canon}" does not '
                             f'have: {", ".join(unknown)}.')
        for level in self.declared_levels:
            if not level.name:
                raise ValueError('A level of the morph canon has no name.')
            unknown = sorted(level.slots - set(self.slots))
            if unknown:
                raise ValueError(f'The level {level.name} has slots the morph canon '
                                 f'"{canon}" does not have: {", ".join(unknown)}.')
        self._letter = {slot: chr(0xE000 + i) for i, slot in enumerate(self.slots)}
        try:
            self._regex = regex.compile(canon_pattern(canon, self._letter))
        except regex.error as e:
            raise ValueError(f'The morph canon "{canon}" cannot be read: {e}.') from None
        unknown = sorted(set(self.shapes) - set(self.slots))
        if unknown:
            raise ValueError(f'A shape for slots the morph canon "{canon}" does not have: '
                             f'{", ".join(unknown)}.')
        for slot, pattern in self.shapes.items():
            try:
                regex.compile(pattern)
            except regex.error as e:
                raise ValueError(f'The shape of the slot {slot}, "{pattern}", cannot be '
                                 f'read: {e}.') from None
        unknown = sorted(set(self.bounds) - set(self.slots))
        if unknown:
            raise ValueError(f'How bound the morphs of slots the morph canon "{canon}" does '
                             f'not have are: {", ".join(unknown)}.')
        for slot, bound in self.bounds.items():
            wrong = sorted(bound - set(BOUNDS))
            if wrong:
                raise ValueError(f'The slot {slot} is bound as {", ".join(wrong)}: a slot is '
                                 f'bound as {", ".join(BOUNDS)}.')
        if ROOT in self.bounds:
            raise ValueError(f'The {ROOT} is no morph that leans on a word: it is bound as an '
                             f'affix only.')
        # a proto-form of the table -> the syllable types of its rows (ŭ: Y and
        # y), which a root's shape is matched against (listed_correspondences)
        self._syllables = {}
        self._fit_cache = {}
        self._by_proto = collections.defaultdict(list)      # proto -> [Morph]
        for m in self.morphs:
            if m.proto:                     # an innovation has none to parse
                self._by_proto[m.proto].append(m)
        # not used now, but older versions reading a checkpoint need it
        self._longest = max((len(p) for p in self._by_proto), default=0)
        self._order = {m: i for i, m in enumerate(self.morphs)}
        self._listed = None             # (the table it was made for, [Listed])
        self.listed_notes = []          # what listed_correspondences could not use
        self._placed = {}               # (shape, breaks) -> whether can_place
        self._caches()

    def _caches(self):
        """What analysis and keys keep, to go faster: made anew for a
        morphology read back from a checkpoint, which does not hold them
        (__getstate__)."""
        # each beginning of a morph's proto-form -> the morphs it is the whole
        # proto-form of (none if it only begins some), in their order; and
        # each ending of one, the same
        self._starts, self._ends = {}, {}
        for proto in self._by_proto:
            for k in range(1, len(proto)):
                self._starts.setdefault(proto[:k], [])
                self._ends.setdefault(proto[k:], [])
        self._starts.update(self._by_proto)
        self._ends.update(self._by_proto)
        self._searched = {}     # what a word's analyses depend on -> its analyses
        self._places = {}       # suprasegmentals -> their _Places, for can_place
        self._parts = _Parts()  # a place of a shape -> its proto-segments
        self._texts = _Texts(self._parts)   # ... as the text of a key (_code)
        pattern = self.shapes.get(ROOT)
        self._root_shape = regex.compile(f'(?:{pattern})') if pattern else None
        self._root_fits = {}    # a root's places' syllable types -> whether they fit
        self._types_of = _TypesOf(None, self.root_fits)     # a place -> its syllable types
        # the slots whose morphs are never inside a word, and whether any slot's
        # may stand beyond a = or a space
        self._apart_only = frozenset(slot for slot, bound in self.bounds.items()
                                     if 'affix' not in bound)
        self._apart = any(bound - AFFIX for bound in self.bounds.values())

    def __getstate__(self):
        # the caches are not pickled (in a checkpoint): _searched may be
        # large, and _parts holds this program's proto-segments (segment),
        # which read back would be other objects than segment gives, and keys
        # made with them unlike keys made with segment's
        state = self.__dict__.copy()
        for cache in ('_starts', '_ends', '_searched', '_places', '_parts', '_texts', '_root_shape',
                      '_root_fits', '_types_of', '_apart_only', '_apart'):
            state.pop(cache, None)
        return state

    def __setstate__(self, state):
        state.setdefault('shapes', {})         # a checkpoint from before shapes
        state.pop('minimum', None)              # ... or with the retired min
        state.setdefault('bounds', {})         # ... or bounds
        state.setdefault('_syllables', {})
        self.__dict__.update(state)
        self._caches()

    def bound(self, slot):
        """How bound slot's morph may be: a set of BOUNDS."""
        return self.bounds.get(slot, AFFIX)

    def followed(self, slot):
        """Whether the canon lets another morph come after one in slot."""
        letter = self._letter[slot]
        frontier, seen = [''], set()
        for _ in range(len(self.slots) + 2):
            longer = []
            for letters in frontier:
                for s in self.slots:
                    next_letters = letters + self._letter[s]
                    if not self._fits(next_letters, True):
                        continue
                    if letters.endswith(letter) and letters:
                        return True
                    if next_letters not in seen:
                        seen.add(next_letters)
                        longer.append(next_letters)
            frontier = longer
        return False

    def can_place(self, cs, breaks=(), supra=()):
        """Whether an analysis of cs fits the canon: one that has each of its
        listed morphs (Listed) as that morph. A reconstruction with a listed
        morph the canon cannot place where it fell is not made."""
        if not isinstance(supra, frozenset):
            supra = frozenset(supra)
        places = self._places.get(supra)
        if places is None:
            places = self._places[supra] = _Places(supra)
        shape = tuple(map(places.__getitem__, cs))
        key = (shape, tuple(breaks))
        found = self._placed.get(key)
        if found is None:
            # all its analyses, as families will want them
            found = self._placed[key] = bool(self._analyses_of_shape(shape, tuple(breaks)))
        return found

    def word_ways(self, cs, breaks=(), supra=(), first=True, last=True):
        """All the canon reads of a word of an entry of several to place the
        entry (_analyses_of_shape), cs without its morph boundaries (breaks
        where they were), first and last whether it is the entry's: for each
        of its words between = (clitic boundaries), the slots of each of its
        analyses with a root and of each as morphs that may stand there
        leaning on the boundary before it, or after it (_piece_analyses), as
        letters. Words of an entry that the canon may place the same ways
        are alike in it (RE.make_tokenizer's fitting)."""
        if not isinstance(supra, frozenset):
            supra = frozenset(supra)
        places = self._places.get(supra)
        if places is None:
            places = self._places[supra] = _Places(supra)
        shape = tuple(map(places.__getitem__, cs))
        letters = lambda analyses: frozenset(''.join(self._letter[slot] for (slot, _, _, _) in a)
                                             for a in analyses)
        spans, start = [], 0
        for i, p in enumerate(shape):
            if isinstance(p, RE.Boundary):
                spans.append((start, i))
                start = i + 1
        spans.append((start, len(shape)))
        found = []
        for (start, end) in spans:
            proto, at = shape[start:end], tuple(b - start for b in breaks if start < b < end)
            before = (shape[start - 1].kind if start > 0 else None if first else 'word')
            after = (shape[end].kind if end < len(shape) else None if last else 'word')
            found.append((letters(self._word_analyses(proto, at)),
                          letters(self._piece_analyses(proto, before, at))
                          if self._apart and before else None,
                          letters(self._piece_analyses(proto, after, at))
                          if self._apart and after else None))
        return tuple(found)

    def listed_correspondences(self, correspondences):
        """A Listed for each morph with listed reflexes, for a table of these
        correspondences (an Innovation for one with no proto-form): the same
        objects each time for the same table, as the tokenizer and
        next_correspondence_map must share them. listed_notes says which
        morphs' listed reflexes are not used, and why."""
        table = tuple((c.proto_form, tuple(c.syllable_types)) for c in correspondences)
        if self._listed is not None and self._listed[0] == table:
            return self._listed[1]
        types = collections.defaultdict(set)        # proto-form -> its syllable types
        forms = collections.defaultdict(lambda: collections.defaultdict(set))  # proto-form -> language -> reflexes
        for c in correspondences:
            if c.proto_form and not isinstance(c, RE.Boundary):
                types[c.proto_form].update(c.syllable_types)
                for language, reflexes in c.daughter_forms.items():
                    forms[c.proto_form][language].update(r for r in reflexes if r)
        syllables = {proto: frozenset(t) for proto, t in types.items()}
        if syllables != self._syllables:
            self._syllables = syllables
            self._searched.clear()      # a root's shape is matched against them
        languages = sorted({language for by_language in forms.values() for language in by_language})
        lengths = sorted({len(p) for p in types})
        listed, notes = [], []
        for m in self.morphs:
            if not any(r.strip('-') for rs in m.reflexes.values() for r in rs):
                continue
            if not m.proto:
                listed.append(Innovation(m, not self.followed(m.slot)))
            else:
                found = _syllable_types(m.proto, types, lengths)
                if found:
                    morph = Listed(m, sorted(found), not self.followed(m.slot),
                                   _finest(m.proto, types, lengths))
                    for language in languages:
                        morph.regular[language] = _regular(morph.pieces, forms, language)
                    listed.append(morph)
                else:
                    notes.append(f'{m.id}: *{m.proto} cannot be written with the proto-forms '
                                 f'of the correspondences; its listed reflexes are not parsed')
        self._listed, self.listed_notes = (table, listed), notes
        return listed

    @property
    def levels(self):
        """The levels, word first, each keeping fewer slots than the last."""
        every = frozenset(self.slots)
        if self.declared_levels:
            levels = [Level(WORD, every)] + [l for l in self.declared_levels
                                              if l.name != WORD]
        else:
            levels = [Level(WORD, every)] + default_levels(self.slots, self.kinds)
        unique, seen = [], set()
        for level in levels:
            if level.slots not in seen:
                seen.add(level.slots)
                unique.append(level)
        return unique

    def matches(self, slots, partial=False):
        return self._fits(''.join(self._letter[s] for s in slots), partial)

    def _fits(self, letters, partial):
        """Whether a sequence of slots (one letter each) fits the canon, or
        (partial) could be the start of one that does."""
        found = self._fit_cache.get((letters, partial))
        if found is None:
            found = bool(self._regex.fullmatch(letters, partial=partial))
            self._fit_cache[(letters, partial)] = found
        return found

    # ── analysis ──────────────────────────────────────────────────────────────

    @staticmethod
    def shape(cs, supra=()):
        """All the analyses of cs depend on: each correspondence's proto-form
        without suprasegmentals, a word boundary as itself. Reconstructions
        with the same shape (ŭ-strong or ŭ-weak, say) parse alike."""
        supra = frozenset(supra)
        return tuple(c if isinstance(c, (RE.Boundary, Listed)) else _strip(c.proto_form, supra)
                     for c in cs)

    def analyses(self, cs, breaks=(), supra=()):
        """The analyses of a reconstruction (a tuple of correspondences, with
        word boundaries but no morph boundaries) that fit the canon: each a
        tuple of (slot, morph or None for ROOT, start, end) over cs, the
        word boundaries between words left out. breaks are the places where
        the form marks morph boundaries (RE.without_morph_boundaries)."""
        return self.analyses_of_shape(self.shape(cs, supra), tuple(breaks))

    def analyses_of_shape(self, shape, breaks=(), most=MAX_ANALYSES):
        return list(self._analyses_of_shape(shape, breaks, most))

    def _analyses_of_shape(self, shape, breaks=(), most=MAX_ANALYSES):
        """analyses_of_shape's, as a sequence not to be changed: one word's
        the same object for each word whose analyses depend on the same
        (_word_analyses), which families goes by."""
        if not any(map(isinstance, shape, itertools.repeat(RE.Boundary))):
            return self._word_analyses(shape, breaks, most)     # one word, as most are
        words, start = [], 0
        for i, p in enumerate(shape):
            if isinstance(p, RE.Boundary):
                words.append((start, i))
                start = i + 1
        words.append((start, len(shape)))
        if len(words) == 1:
            return self._word_analyses(shape, breaks, most)
        per_word, word_breaks = [], []
        for (first, last) in words:
            word_breaks.append(tuple(b - first for b in breaks if first < b < last))
            found = self._word_analyses(shape[first:last], word_breaks[-1], most)
            if not found and not self._apart:
                return []
            per_word.append([tuple((slot, m, s + first, e + first) for (slot, m, s, e) in a)
                             for a in found])
        if self._apart:
            found = self._entry_analyses(shape, words, word_breaks, per_word, most)
            if found:
                return found
            if not all(per_word):
                return []
        return [sum(combo, ()) for combo in
                itertools.islice(itertools.product(*per_word), most)]

    def _entry_analyses(self, shape, words, word_breaks, hosts, most):
        """The analyses of an entry of several words (words: (first, last)
        of each in shape) in which a word beyond a = or a space is wholly
        morphs of slots that may stand there (bound): it leans on the word
        before it or the one after, the canon placing its slots after that
        word's or before them, and has no ROOT; a word that may be such is
        not also a word with a root of its own. hosts: each word's analyses
        with its root (_word_analyses), placed in shape. [] if no word is
        such, or no analysis of the entry fits the canon so."""
        k = len(words)
        pieces = []             # word -> [(analysis placed in shape, -1 or 1: leans before, after)]
        for w, (first, last) in enumerate(words):
            proto, found = shape[first:last], []
            if w > 0:
                found += [(a, -1) for a in self._piece_analyses(
                    proto, shape[first - 1].kind, word_breaks[w], most)]
            if w < k - 1:
                found += [(a, 1) for a in self._piece_analyses(
                    proto, shape[last].kind, word_breaks[w], most)]
            pieces.append([(tuple((slot, m, s + first, e + first) for (slot, m, s, e) in a),
                            leans) for a, leans in found])
        if not any(pieces):
            return []
        letter, fits, found = self._letter, self._fits, []

        def search(w, done, letters, rooted):
            """done: the morphs of the words before w; letters: the slots of
            the words that lean together so far, rooted whether one has its
            root."""
            if len(found) >= most:
                return
            if w == k:
                if rooted and fits(letters, False):
                    found.append(done)
                return
            for analysis, leans in pieces[w] or [(a, 0) for a in hosts[w]]:
                own = ''.join(letter[slot] for (slot, _, _, _) in analysis)
                if leans < 0:                       # on the word before
                    if not rooted:
                        continue
                    more, now_rooted = letters + own, True
                elif rooted:                        # a word of its own begins
                    if not fits(letters, False):
                        continue
                    more, now_rooted = own, leans == 0
                else:                               # the word it leans on is to come
                    more, now_rooted = letters + own, leans == 0
                if fits(more, True):
                    search(w + 1, done + analysis, more, now_rooted)

        search(0, (), '', False)
        search = None           # (a cycle: see _search)
        return found

    def _piece_analyses(self, proto, bound, breaks=(), most=MAX_ANALYSES):
        """The ways a word beyond a boundary of this kind ('clitic', a =, or
        'word', a space) is wholly morphs of slots that may stand there
        (bound): each a tuple of (slot, morph, start, end) over proto, with
        no ROOT. breaks as for _word_analyses."""
        n, listed, matches = self._matches(proto)
        case = ('apart', bound, n, tuple(listed), tuple(matches), tuple(breaks), most)
        found = self._searched.get(case)
        if found is not None:
            return list(found)
        ends = collections.defaultdict(list)
        for (i, m, j) in matches:
            if bound in self.bound(m.slot):
                ends[i].append((m, j))
        found, analysis, breaks = [], [], set(breaks)

        def search(i):
            if len(found) >= most:
                return
            if i == n:
                if breaks <= {e for (_, _, _, e) in analysis[:-1]}:
                    found.append(tuple(analysis))
                return
            for (m, j) in ends[i]:
                analysis.append((m.slot, m, i, j))
                search(j)
                analysis.pop()

        if ends:
            search(0)
        search = None           # (a cycle: see _search)
        self._searched[case] = tuple(found)
        return found

    def _matches(self, proto, skip=frozenset()):
        """(n, listed, matches) of a word's places (proto): matches (i,
        morph, j) for each morph whose proto-form is proto[i:j], from the
        last i back, those from one i in the order of the morphs (a zero, a
        correspondence with no proto-form, is the morph's at its start, not
        at its end), but those of the slots in skip; listed, the places
        that are a listed morph's correspondence (Listed), the last first:
        that morph and no other, and no other morph, nor the ROOT, has a
        part of it.
        Only the matches an analysis may take: there is a ROOT at most
        (_search, _piece_analyses), the morphs before it a run from the
        word's start and those after it a run to its end, so a match in
        neither run leads nowhere (BIG SLAVIC: two in three). The runs are
        followed from the start on and from the end back."""
        n = len(proto)
        listed = []
        stop = [n] * (n + 1)    # i -> the first place from i on that is Listed
        for i in range(n - 1, -1, -1):
            if isinstance(proto[i], Listed):
                listed.append(i)
                stop[i] = i
            else:
                stop[i] = stop[i + 1]
        found = {}              # (i, morph, j), each once
        starts, ends = self._starts, self._ends
        reached = [True] + [False] * n          # from the start
        for i in range(n):
            if not reached[i]:
                continue
            piece = proto[i]
            if isinstance(piece, Listed):
                if piece.morph.slot not in skip:
                    found[(i, piece.morph, i + 1)] = reached[i + 1] = True
                continue
            text = ''
            for j in range(i, stop[i]):
                piece = proto[j]
                if piece:
                    text += piece
                    morphs = starts.get(text)
                    if morphs is None:          # no morph's proto-form begins so
                        break
                    for m in morphs:
                        if m.slot not in skip:
                            found[(i, m, j + 1)] = reached[j + 1] = True
        reaching = [False] * n + [True]         # the end
        for j in range(n, 0, -1):
            piece = proto[j - 1]
            if not reaching[j] or not piece:    # (no morph ends in a zero)
                continue
            if isinstance(piece, Listed):
                if piece.morph.slot not in skip:
                    found[(j - 1, piece.morph, j)] = reaching[j - 1] = True
                continue
            text = ''
            for i in range(j - 1, -1, -1):
                piece = proto[i]
                if isinstance(piece, Listed):
                    break
                if piece:
                    text = piece + text
                    morphs = ends.get(text)
                    if morphs is None:          # no morph's proto-form ends so
                        break
                for m in morphs:                # (a zero before it is the morph's)
                    if m.slot not in skip:
                        found[(i, m, j)] = reaching[i] = True
        order = self._order
        return n, listed, sorted(found, key=lambda imj: (-imj[0], order[imj[1]], imj[2]))

    def _word_analyses(self, proto, breaks, most=MAX_ANALYSES):
        # the morphs of a slot that is never inside a word are not taken here
        n, listed, matches = self._matches(proto, self._apart_only)
        # the analyses depend on no more than that, which many words share
        # (BIG SLAVIC's million words, nine thousand)
        case = (n, tuple(listed), tuple(matches), tuple(breaks), most)
        found = self._searched.get(case)
        if found is None:
            found = tuple(self._search(n, listed, matches, breaks, most))
            if self._root_shape is not None and self._syllables:
                found = _Rooted(found if len(found) < most else None)
            self._searched[case] = found
        if isinstance(found, tuple):
            return found
        # with a shape for the ROOT, a root depends on its places' syllable
        # types too (a zero has none; a listed morph is no part of a root)
        types_of = self._types_of
        if types_of.syllables is not self._syllables:
            types_of = self._types_of = _TypesOf(self._syllables, self.root_fits)
        types = ''.join(map(types_of.__getitem__, proto))
        if found.analyses is not None:
            return found.fitting(types, types_of.fits)
        case += (types,)                # as many as were tried: a search of its own
        found = self._searched.get(case)
        if found is None:
            found = self._searched[case] = tuple(self._search(n, listed, matches, breaks, most,
                                                              types))
        return found

    def root_fits(self, types):
        """Whether a root of places with these syllable types (each a set:
        the types of the rows of its proto-form) has the ROOT's shape, in
        one choice of them."""
        found = self._root_fits.get(types)
        if found is None:
            shape = self._root_shape
            found = self._root_fits[types] = any(
                shape.fullmatch(''.join(choice)) for choice in itertools.product(*types))
        return found

    def _search(self, n, listed, matches, breaks, most, types=None):
        """The analyses of a word of n places, with these matches, listed
        places and breaks (_word_analyses); types, the places' syllable
        types (_TypesOf), if a root is to fit the ROOT's shape."""
        ends = collections.defaultdict(list)        # i -> [(morph, j)]
        for (i, m, j) in matches:
            ends[i].append((m, j))
        listed = set(listed)
        listed_from = [n] * (n + 1)     # i -> the first place from i on that is Listed
        for i in range(n - 1, -1, -1):
            listed_from[i] = i if i in listed else listed_from[i + 1]
        found = []
        letter = self._letter
        root_letter = letter[ROOT]

        breaks = set(breaks)

        def search(i, analysis, letters, has_root):
            if len(found) >= most or not self._fits(letters, True):
                return
            if i == n:
                if (has_root and self._fits(letters, False)
                        and breaks <= {e for (_, _, _, e) in analysis[:-1]}):
                    found.append(tuple(analysis))
                return
            for (m, j) in ends[i]:
                analysis.append((m.slot, m, i, j))
                search(j, analysis, letters + letter[m.slot], has_root)
                analysis.pop()
            if not has_root:
                for j in range(i + 1, listed_from[i] + 1):
                    if types is not None and not self._types_of.fits(types[i:j]):
                        continue
                    analysis.append((ROOT, None, i, j))
                    search(j, analysis, letters + root_letter, True)
                    analysis.pop()

        search(0, [], '', False)
        # search refers to itself, a cycle that would keep it, ends and the
        # rest until the next collection: millions of objects for BIG SLAVIC,
        # whose collecting took half the time its families did
        search = None
        return found

    def key(self, cs, analysis, level, supra=()):
        """The proto-segments of cs in the level's slots, words apart: one
        object a proto-segment (segment), not the correspondences, so that
        two rows of the same proto-segment are alike here; e.g. a yer the
        table writes as ŭ-strong in *kortŭk-ŭ and as ŭ-weak in *kortŭk-ŭjĭ,
        as Havlík's law has it, is the same ŭ of the stem *kortŭk-.
        Suprasegmentals are left out."""
        return self.key_of_shape(self.shape(cs, supra), analysis, level)

    def key_of_shape(self, shape, analysis, level):
        return self.keys_of_shape(shape, [analysis], level)[0]

    def keys_of_shape(self, shape, analyses, level):
        """[key_of_shape(shape, a, level) for a in analyses]. A word
        boundary is kept only between morphs the level keeps: not before a
        word that leans on another (bound) and that the level sets aside
        (the stem *boj-a- of *boj-a-ti sę)."""
        return [_key_of_text(text) for text in self._key_texts(shape, analyses, level)]

    def _key_texts(self, shape, analyses, level, spans_of=None):
        """keys_of_shape's keys as text (_code), which families slices and
        hashes faster than tuples of proto-segments. spans_of: a dict to keep
        the analyses' spans (_key_spans) in, by the id of analyses, for
        words with the same analyses (_analyses_of_shape): the caller keeps
        analyses while it keeps spans_of."""
        text = ''.join(map(self._texts.__getitem__, shape))     # (which sees each place's parts)
        if not self._parts.uneven.keys().isdisjoint(shape):
            return self._uneven_key_texts(shape, analyses, level.slots)
        spans = spans_of.get(id(analyses)) if spans_of is not None else None
        if spans is None:
            slots = level.slots
            spans = [_key_spans(analysis, slots) for analysis in analyses]
            if spans_of is not None:
                spans_of[id(analyses)] = spans
        return [text[s] if s.__class__ is slice else ''.join([text[x] for x in s])
                for s in spans]

    def _uneven_key_texts(self, shape, analyses, slots):
        """_key_texts of a shape whose places are not a proto-segment each
        (a zero, a listed morph of more than one)."""
        pieces = list(map(self._texts.__getitem__, shape))
        text, at = ''.join(pieces), [0]
        for piece in pieces:
            at.append(at[-1] + len(piece))
        keys = []
        for analysis in analyses:
            kept = ''
            last_end = between = None
            for (slot, m, start, end) in analysis:
                if last_end is not None and start > last_end:
                    between = text[at[last_end]]            # the word boundary before it
                if slot in slots:
                    if between is not None and kept:
                        kept += between
                    between = None
                    kept += text[at[start]:at[end]]
                last_end = end
            keys.append(kept)
        return keys

    def display(self, cs, analysis, level=None):
        """kortŭk-ŭjĭ; at a level, only its slots: kortŭk-, a slot left out
        marked by a hyphen; at a root's (see bare), the root after a √:
        √krǫgl, not -krǫgl-, which reads as an infix; a compound's roots
        each after one: √ᴬbalje √ᴮbjaː."""
        # [boundary before it, its morphs, whether the level keeps one], a word
        # each; a word the level keeps nothing of (one that leans on another,
        # set aside) is left out, with the boundary before it
        words, last_end = [['', [], False]], None
        for (slot, m, start, end) in analysis:
            if last_end is not None and start > last_end:
                words.append([cs[last_end].proto_form, [], False])
            word = words[-1]
            if level is None or slot in level.slots:
                word[1].append(RE.correspondences_as_proto_form_string(cs[start:end]))
                word[2] = True
            elif not bare(level) and (not word[1] or word[1][-1] != ''):
                word[1].append('')
            last_end = end
        shown = [(sep, morphs) for sep, morphs, kept in words if kept] or [('', [])]
        radical = RADICAL if level is not None and bare(level) else ''
        return ''.join((sep if n else '') + radical + '-'.join(morphs)
                       for n, (sep, morphs) in enumerate(shown))


@functools.lru_cache(maxsize=None)
def _strip(proto_form, supra):
    return ''.join(ch for ch in proto_form if ch not in supra)


_SEGMENTS = {}
MANY = object()     # (families: the forms of a key are of more than one language)

# A key as text, each of its objects (a proto-segment, a word boundary, an
# innovation, a choice_marker) one character: families slices and hashes
# keys so, not as tuples of objects. The objects are kept as long as the
# program runs (a few hundred, from the tables read).
_CODE = {}          # an object of a key -> its character
_OBJECTS = []       # a character's code point -> its object
_CODE_LOCK = threading.Lock()   # (the GUI runs a reconstruction in a thread of its own)


def _code(obj):
    found = _CODE.get(obj)
    if found is None:
        with _CODE_LOCK:
            found = _CODE.get(obj)
            if found is None:
                found = chr(len(_OBJECTS))
                _OBJECTS.append(obj)
                _CODE[obj] = found
    return found


def _key_of_text(text):
    """The key (a tuple of its objects) that is text (_code)."""
    return tuple(map(_OBJECTS.__getitem__, map(ord, text)))


def _text_of_key(key):
    return ''.join(map(_code, key))


def _key_spans(analysis, slots):
    """Where an analysis's key (Morphology.keys_of_shape) is in its shape,
    in a shape of a proto-segment a place: a slice of the shape's places,
    or a tuple of them, () if it keeps none."""
    spans = []

    def add(start, end):                # places next to each other, one slice
        if spans and spans[-1][1] == start:
            spans[-1] = (spans[-1][0], end)
        else:
            spans.append((start, end))
    last_end = between = None
    for (slot, m, start, end) in analysis:
        if last_end is not None and start > last_end:
            between = last_end                      # the word boundary before it
        if slot in slots:
            if between is not None and spans:
                add(between, between + 1)
            between = None
            add(start, end)
        last_end = end
    return slice(*spans[0]) if len(spans) == 1 else tuple(slice(*s) for s in spans)


class _Places(dict):
    """A correspondence -> its place in a shape (Morphology.shape)."""
    def __init__(self, supra):
        super().__init__()
        self.supra = supra

    def __missing__(self, c):
        found = self[c] = Morphology.shape((c,), self.supra)[0]
        return found


class _Rooted:
    """The analyses of a word (Morphology._word_analyses) where the ROOT has
    a shape, with roots of any shape: a word's are those whose roots'
    places have syllable types that fit it, in the same order, since a
    search does not go on from a root that does not fit. analyses None if
    they were as many as are tried: a word's own search might find others."""
    __slots__ = ('analyses', 'roots', 'which', 'by_fit')

    def __init__(self, analyses):
        self.analyses = analyses
        self.by_fit = {}                # which roots fit (bits) -> their analyses
        roots, self.which = {}, []      # (an analysis's bit: its root's)
        for analysis in analyses or ():
            root = next((s, e) for (slot, _, s, e) in analysis if slot == ROOT)
            self.which.append(1 << roots.setdefault(root, len(roots)))
        self.roots = [slice(s, e) for (s, e) in roots]

    def fitting(self, types, fits):
        """The analyses of a word of these syllable types (_TypesOf),
        fits(types of a root) whether it fits."""
        bits = 0
        for k, root in enumerate(self.roots):
            if fits(types[root]):
                bits |= 1 << k
        found = self.by_fit.get(bits)
        if found is None:
            found = self.by_fit[bits] = tuple(
                analysis for analysis, bit in zip(self.analyses, self.which) if bits & bit)
        return found


class _TypesOf(dict):
    """A place of a shape -> its syllable types (syllables: proto-form ->
    the types of its rows; a zero has none, nor has a listed morph) as a
    character, one for each set of them (sets): a word's types as text,
    of which a root's is a slice, looked up fast (fits)."""
    def __init__(self, syllables, root_fits):
        super().__init__()
        self.syllables = syllables
        self.root_fits = root_fits      # Morphology.root_fits
        self.chars = {}                 # syllable types -> its character
        self.sets = []                  # a character's code point -> its syllable types
        self.fit = {}                   # a root's types as text -> whether it fits

    def __missing__(self, place):
        types = (self.syllables.get(place, NO_SYLLABLE) if isinstance(place, str)
                 else NO_SYLLABLE)
        found = self.chars.get(types)
        if found is None:
            found = self.chars[types] = chr(len(self.sets))
            self.sets.append(types)
        self[place] = found
        return found

    def fits(self, text):
        """Whether a root of places of these types (as text) fits the ROOT's shape."""
        found = self.fit.get(text)
        if found is None:
            found = self.fit[text] = self.root_fits(tuple(self.sets[ord(c)] for c in text))
        return found


class _Texts(dict):
    """A place of a shape -> its proto-segments (_Parts) as the text of a
    key (_code): a character each, none for a zero."""
    def __init__(self, parts):
        super().__init__()
        self.parts = parts

    def __missing__(self, place):
        found = self.parts[place]
        found = self.parts.uneven[place] if found is None else (found,)
        text = self[place] = ''.join(map(_code, found))
        return text


class _Parts(dict):
    """A place of a shape -> its proto-segment (segment), a word boundary
    or an innovation as itself (a key that keeps an innovation's slot has
    it, though it has no segments); or None, and uneven[place] its
    proto-segments, if it has more or fewer: a listed morph's own (*ka: k,
    a, as a regular parse has them), none for a zero."""
    def __init__(self):
        super().__init__()
        self.uneven = {}

    def __missing__(self, place):
        if isinstance(place, (RE.Boundary, Innovation)):
            found = (place,)
        elif isinstance(place, Listed):
            found = tuple(segment(x) for x in place.pieces)
        else:
            found = (segment(place),) if place else ()
        if len(found) == 1:
            self[place] = found[0]
        else:
            self[place], self.uneven[place] = None, found
        return self[place]


def _regular(pieces, forms, language):
    """What the correspondences make of pieces in language, contexts aside
    (forms: proto-form -> language -> reflexes): ∅ for nothing at all."""
    made = {''}
    for piece in pieces:
        made = {m + ('' if r == RE.ZERO else r) for m in made for r in forms[piece][language]}
        if not made or len(made) > MAX_SYLLABLE_TYPES:
            return sorted(made, key=len, reverse=True)[:MAX_SYLLABLE_TYPES]
    return sorted((m or RE.ZERO for m in made), key=lambda m: (-len(m), m))


def _finest(proto, types, lengths):
    """proto in the most proto-forms of types it can be written with: ĭjĭ
    as ĭ, j, ĭ, not as ĭj, ĭ."""
    best = [None] * (len(proto) + 1)
    best[0] = ()
    for i in range(len(proto)):
        if best[i] is None:
            continue
        for length in lengths:
            piece = proto[i:i + length]
            if len(piece) < length:
                break
            if piece in types and (best[i + length] is None
                                   or len(best[i]) + 1 > len(best[i + length])):
                best[i + length] = best[i] + (piece,)
    return best[-1]


def _syllable_types(proto, types, lengths):
    """The syllable types proto may have, written with the proto-forms of
    types (proto-form -> its syllable types): ĭjĭ, of ĭ (Y or y) and j (C),
    is YCY, YCy, yCY or yCy. None if it cannot be written with them."""
    ways = [set() for _ in range(len(proto) + 1)]
    ways[0].add('')
    for i in range(len(proto)):
        if not ways[i]:
            continue
        for length in lengths:
            piece = proto[i:i + length]
            if len(piece) < length:
                break
            for t in types.get(piece, ()):
                for w in ways[i]:
                    if len(ways[i + length]) < MAX_SYLLABLE_TYPES:
                        ways[i + length].add(w + t)
    return ways[-1]


def segment(proto):
    """The one object that stands for a proto-segment in a family's key."""
    found = _SEGMENTS.get(proto)
    if found is None:
        found = _SEGMENTS[proto] = RE.Correspondence(proto, (None, None), [''], proto, {})
    return found


RADICAL = '√'


def bare(level):
    """Whether a level's families are roots, each shown as its root after a
    √ (√krǫgl): the level keeps ROOT alone."""
    return level.slots == {ROOT}


def key_text(display):
    """A family's key (or another reconstruction of it) as it is written:
    *krǫgl-, a root's √krǫgl (the √ in place of the *)."""
    return display if display.startswith(RADICAL) else f'*{display}'


@functools.lru_cache(maxsize=None)
def sort_key(display):
    """The order of displays in a dictionary: by their letters, without
    their diacritics, the hyphens, * and √, and the ‹ › of an innovation:
    √krǫgl among the kr's (before krug-, though ǫ comes after u), o-krǫgl-
    among the o's, mat-‹USK›- as matusk."""
    letters = ''.join(ch for ch in unicodedata.normalize('NFD', display)
                      if not unicodedata.combining(ch) and ch not in '-*‹›' + RADICAL)
    return (letters.casefold(), display)


def bound_text(bound):
    """A slot's bound as it is written: affix word, in the order of BOUNDS."""
    return ' '.join(b for b in BOUNDS if b in bound)


def default_levels(slots, kinds):
    """The levels above the word of a morphology that declares none: stem,
    every slot but those of kind inflection, and root, ROOT alone."""
    return [Level('stem', set(slots) - {s for s, kind in kinds.items() if kind == 'inflection'}),
            Level('root', {ROOT})]


def kinds_for_levels(slots, levels):
    """The kinds (inflection) that make levels the default ones, or None if
    none do: levels must be stem, every slot but some and ROOT among them,
    and root, ROOT alone."""
    if [level.name for level in levels] != ['stem', 'root']:
        return None
    stem, root = levels
    if root.slots != {ROOT} or ROOT not in stem.slots or not stem.slots <= set(slots):
        return None
    return {slot: 'inflection' for slot in slots if slot not in stem.slots}


SLOT_NAME = r'[A-Za-z_][\w.]*'


def canon_sequence(canon):
    """[(slot, how often: '', '?', '*' or '+')] of a canon that is its
    slots one after another, or None for one with groups or alternatives."""
    found = []
    for token in canon.split():
        match = regex.fullmatch(rf'({SLOT_NAME})([?*+]?)', token)
        if match is None:
            return None
        found.append((match[1], match[2]))
    return found


def sequence_canon(sequence):
    """The canon of [(slot, how often)]: PFX? ROOT SFX* END?"""
    return ' '.join(slot + occurs for slot, occurs in sequence)


def canon_slots(canon):
    """The slot names of a morph canon, in order."""
    slots = []
    for name in regex.findall(SLOT_NAME, canon):
        if name not in slots:
            slots.append(name)
    return slots


def canon_pattern(canon, letter):
    """canon as a regular expression over one letter a slot."""
    pattern = regex.sub(r'[A-Za-z_][\w.]*', lambda m: regex.escape(letter[m.group(0)]), canon)
    return regex.sub(r'\s+', '', pattern)


# ── reading and writing ─────────────────────────────────────────────────────────

def read_morphology(tree, norm=lambda x: x):
    """The Morphology of a table's <morphology> section, or None."""
    element = tree.find('morphology')
    if element is None:
        return None
    canon_el = element.find('canon')
    if canon_el is None or not (canon_el.get('value') or '').strip():
        raise ValueError('The <morphology> section has no <canon value="…">.')
    kinds = {s.get('name'): s.get('kind') for s in canon_el.iterfind('slot')
             if s.get('kind')}
    for s in canon_el.iterfind('slot'):
        if s.get('min') is not None:
            raise ValueError(f'The slot {s.get("name")} says min="{s.get("min")}", which is no '
                             f'longer read: give the {ROOT} a shape instead, as '
                             f'shape="..+" for two segments or more.')
    shapes = {s.get('name'): s.get('shape').strip() for s in canon_el.iterfind('slot')
              if (s.get('shape') or '').strip()}
    bounds = {s.get('name'): s.get('bound') for s in canon_el.iterfind('slot')
              if (s.get('bound') or '').strip()}
    levels = [Level(l.get('name'), (l.get('slots') or '').split())
              for l in canon_el.iterfind('level')]
    morphs = []
    for m in element.iterfind('morph'):
        reflexes = {modern.get('dialecte'): [norm(seg.text) for seg in modern.iterfind('seg')
                                             if seg.text]
                    for modern in m.iterfind('modern')}
        morphs.append(Morph(m.get('id') or '', m.get('slot') or '', m.get('function') or '',
                            norm((m.findtext('proto') or '').strip()), reflexes,
                            opaque=(m.get('opaque') or '').strip().lower() in ('yes', 'true')))
    return Morphology(canon_el.get('value').strip(), morphs, kinds, levels, shapes, bounds)


def morphology_element(parent, morphology, ET):
    """Append morphology's <morphology> section to parent."""
    element = ET.SubElement(parent, 'morphology')
    canon_el = ET.SubElement(element, 'canon', value=morphology.canon)
    for slot in morphology.slots:
        attributes = {}
        if slot in morphology.kinds:
            attributes['kind'] = morphology.kinds[slot]
        if slot in getattr(morphology, 'shapes', {}):
            attributes['shape'] = morphology.shapes[slot]
        if slot in getattr(morphology, 'bounds', {}):
            attributes['bound'] = bound_text(morphology.bounds[slot])
        if attributes:
            ET.SubElement(canon_el, 'slot', name=slot, **attributes)
    for level in morphology.declared_levels:
        ET.SubElement(canon_el, 'level', name=level.name,
                      slots=' '.join(s for s in morphology.slots if s in level.slots))
    for m in morphology.morphs:
        attributes = {'id': m.id, 'slot': m.slot}
        if m.function:
            attributes['function'] = m.function
        if m.opaque:
            attributes['opaque'] = 'yes'
        morph_el = ET.SubElement(element, 'morph', **attributes)
        if m.proto:
            ET.SubElement(morph_el, 'proto').text = m.proto
        for language, reflexes in m.reflexes.items():
            modern = ET.SubElement(morph_el, 'modern', dialecte=language)
            for reflex in reflexes:
                ET.SubElement(modern, 'seg').text = reflex
    return element


# ── families ────────────────────────────────────────────────────────────────────

class Family:
    over_words = None       # whether its level is the first above the word (None: unknown)
    compound = False        # a compound's, held in the family of each of its roots

    def __init__(self, level, key, display, support, attested, mel):
        self.level = level
        self.key = key
        self.display = display
        self.support = support          # supporting forms
        self.attested = attested        # attested forms
        self.mel = mel
        self.children = []              # families of the level below, or word sets
        self.joined = frozenset()       # attested forms in no child
        self.how = {}                   # supporting form -> (cs, analysis)
        self.analysis = None            # (cs, analysis) it is shown by
        self.analyses = {}              # cs -> the analysis that puts that reconstruction in it
        self.splits = {}                # cs -> every analysis that puts it in it, analyses[cs] first
        self.alternatives = []          # displays of other keys with the same reflexes


# ── allomorphs ──────────────────────────────────────────────────────────────────
# Rows of the Morphology with one ID are allomorphs of one morph (INF *ti,
# INF *tʹi), told apart by their proto-forms: the stem they go on decides
# which (*tek-ti > *tetʹi), so a stem takes one. A family chooses the
# allomorphs of the morphs its level sets aside and the level below keeps
# (a stem its ending's, a root its affixes'), and does not hold two: the
# reconstructions of a key that have two are two stems (*te-tʹi 'flow',
# *te-ti 'cut'), and the key is split, a family an allomorph (see
# families). A root's stems choose their own endings: √pek holds *pek-tʹi
# and *pek-nǫ-ti. Variants any stem may take are morphs of their own, with
# IDs of their own and the same function, and block nothing.

def allomorphic(morphology):
    """The IDs of the morphs that have allomorphs: rows with that ID and
    different proto-forms."""
    protos = collections.defaultdict(set)
    for m in morphology.morphs:
        protos[m.id].add(m.proto)
    return frozenset(i for i, found in protos.items() if len(found) > 1)


def allomorphs_of(analysis, slots, ids):
    """frozenset((ID, proto-form)) of the allomorphs of ids an analysis has in
    slots."""
    return frozenset((m.id, m.proto) for (slot, m, _s, _e) in analysis
                     if m is not None and m.id in ids and slot in slots)


def row_order(morphology):
    """{(ID, proto-form): the place of its first row in the Morphology}: the
    order allomorphs are taken in, where nothing else decides."""
    order = {}
    for n, m in enumerate(morphology.morphs):
        order.setdefault((m.id, m.proto), n)
    return order


def allomorph_choices(seen, order=None):
    """seen: the allomorphs (allomorphs_of) a key's analyses have. [choice]:
    a frozenset of (ID, proto-form) for each way of taking one allomorph of
    each morph seen with more than one, the allomorphs in the order of
    their rows (order, row_order); [] if none is."""
    order = order or {}
    protos = collections.defaultdict(set)
    for found in seen:
        for i, proto in found:
            protos[i].add(proto)
    split = sorted(i for i, found in protos.items() if len(found) > 1)
    if not split:
        return []
    return [frozenset(zip(split, combination))
            for combination in itertools.product(*(
                sorted(protos[i], key=lambda p, i=i: (order.get((i, p), len(order)), p))
                for i in split))]


def agrees(found, choice):
    """Whether an analysis with the allomorphs found may be in the family of
    choice: it has no other allomorph of a morph choice takes one of."""
    taken = dict(choice)
    return all(taken.get(i, proto) == proto for i, proto in found)


_CHOICES = {}


def choice_marker(choice):
    """The one object that ends the key of a family split by allomorphs (a
    key is its proto-segments, RE.Correspondence; this one has none)."""
    found = _CHOICES.get(choice)
    if found is None:
        found = _CHOICES[choice] = RE.Correspondence('', (None, None), [''], '', {})
        found.choice = choice
    return found


def choice_text(choice):
    """INF *tʹi: the allomorphs a split family takes, as its key shows them."""
    return ', '.join(f'{i} *{proto}' if proto else i for i, proto in sorted(choice))


@contextlib.contextmanager
def _collector_paused():
    """Python's cycle collector off, as it was after. families makes
    millions of objects, most kept till it is done, and the collector,
    going through them again and again as they grew, took a third of its
    time (BIG SLAVIC); it makes no cycles (see _search) for the
    collector to find."""
    enabled = gc.isenabled()
    gc.disable()
    try:
        yield
    finally:
        if enabled:
            gc.enable()


@_collector_paused()
def families(morphology, statistics, word_sets, associated_mels_table, only_with_mel,
             supra=(), progress=None):
    """{level name: [Family]} for each level above the word, the coarsest
    last. word_sets are the final ProtoForms of the root. progress(text),
    if given, is told each level as it is made ('Stem families').

    Each level takes a form by every analysis of its reconstruction, the
    morphology having no ground to choose among them: oko, ok-o and o-ko,
    is in √ok and in √ko with bcs ko "who". A family says which analysis
    puts each reconstruction in it (Family.analyses), so a look-alike
    shows as one.

    A family takes one allomorph of a morph in the slots its level sets
    aside and the level below keeps (level_drops): a key whose
    reconstructions have two is split, a family each (*te- (INF *tʹi), *te-
    (INF *ti)), and one with neither is in each."""
    levels_told = []

    def making(level):          # each level once, the first from the start
        if progress is not None and levels_told[-1:] != [level.name]:
            levels_told.append(level.name)
            progress(f'{level.name[:1].upper()}{level.name[1:]} families')
    if len(morphology.levels) > 1:
        making(morphology.levels[1])        # (finding the analyses is the first's)
    supra = frozenset(supra or ())
    with_allomorphs = allomorphic(morphology)
    chosen = {name: frozenset(slots) for name, slots in level_drops(morphology).items()}
    breaks_of = statistics.morph_breaks
    # A form in a word set is in the families above only by a reconstruction
    # of a set it is in, not by one no set chose: SLAVIC's bcs oblak, in
    # *obolkŭ, is not also *o-blak-ŭ, in a stem family with rus óblako.
    readings = collections.defaultdict(set)    # attested form -> its sets' reconstructions
    for word_set in word_sets:
        cs = getattr(word_set, 'correspondences', None)
        if cs is not None:
            for attested in word_set.attested_support:
                readings[attested].add(tuple(cs))

    def chosen_by_its_sets(form, cs):
        found = set().union(*(readings.get(a, ()) for a in form.attested_support))
        return not found or cs in found
    # each reconstruction, with its supporting forms grouped by where they
    # mark morph boundaries (mostly nowhere)
    parses = []                      # (cs, breaks, way, forms)
    ways = {}                        # (shape, breaks) -> its number: the parses of a way are analysed once
    places = _Places(supra)
    phrases = []                     # (a phrase kept word by word, its support)
    for cs, support in statistics.keys.items():
        if isinstance(cs, RE.Phrase):
            # (one in a set is in the families by its sets' readings)
            if not set().union(*(readings.get(a, ()) for a in cs.attested_support)):
                phrases.append((cs, list(support)))
            continue
        if readings:
            support = [form for form in support if chosen_by_its_sets(form, cs)]
        shape = tuple(map(places.__getitem__, cs))
        if not breaks_of:
            if support:
                parses.append((cs, (), ways.setdefault((shape, ()), len(ways)), list(support)))
            continue
        by_breaks = collections.defaultdict(list)
        for form in support:
            breaks = next((breaks_of[(a, cs)] for a in form.attested_support
                           if (a, cs) in breaks_of), ())
            by_breaks[breaks].append(form)
        parses.extend((cs, breaks, ways.setdefault((shape, breaks), len(ways)), forms)
                      for breaks, forms in by_breaks.items())
    # statistics.keys comes in no fixed order; the first reconstruction to give
    # a key is the one shown for it, so take the shortest first, then by the
    # ids of its correspondences (a letter each, in the order of the ids;
    # allomorphs, of one id, in the order of their rows)
    def place(c):
        return (c.id, rows.get((c.id, c.proto_form), -1), c.proto_form)
    rows = row_order(morphology)
    for cs, breaks, support in _phrase_parses(morphology, phrases, parses, supra, place):
        shape = tuple(map(places.__getitem__, cs))
        parses.append((cs, breaks, ways.setdefault((shape, breaks), len(ways)), support))
    letter = dict(zip(sorted({place(c) for c in places}), map(chr, itertools.count())))
    letter = {c: letter[place(c)] for c in places}
    parses.sort(key=lambda p: (len(p[0]), ''.join(map(letter.__getitem__, p[0])), p[1]))
    ways = list(ways)                # way -> (shape, breaks)
    analysed = [None] * len(ways)    # way -> analyses
    shown = {}                       # (level, key) -> display
    how = {}                         # (level, key, supporting form) -> (cs, analysis)
    by_cs = collections.defaultdict(dict)   # (level, key) -> {cs: [its analyses]}
    result = {}
    lower = [('word', s) for s in word_sets]
    below = None          # the level below, if it made families
    # a compound is in the family of each of its roots (each_root): the ways
    # whose words are apart, and the word boundaries as key text (_code)
    apart, compounds = set(), set()
    for n, (shape, _) in enumerate(ways):
        found = [p for p in shape if isinstance(p, RE.Boundary)]
        if found:
            compounds.add(n)
            apart.update(map(morphology._texts.__getitem__, found))
    for level in morphology.levels[1:]:
        making(level)
        keyed = [None] * len(ways)                      # way -> [key, as text (_code)]
        spans_of = {}                                   # id(analyses) -> their keys' spans
        rooted = {} if apart and bare(level) else None  # way -> each_root's
        # a word of an entry that one of its readings has as a particle (a
        # listed morph, no root: bcs se of bojati se, as *sę) is no root's in
        # another (as *se): the entry is in no √se
        particles = collections.defaultdict(set)        # supporting form -> its words
        if rooted is not None:
            for cs, _, way, forms in parses:
                if way in compounds:
                    if analysed[way] is None:
                        analysed[way] = morphology._analyses_of_shape(*ways[way])
                    found = rootless_words(analysed[way])
                    for form in forms if found else ():
                        particles[form] |= found

        def projected(wanted=None, level=level, keyed=keyed, spans_of=spans_of, rooted=rooted,
                      particles=particles):
            """(cs, analysis, key, forms) for each analysis of each parse,
            in their order, that puts forms in a key of the level (of those
            in wanted, if given); a compound's in each of its roots' too."""
            for cs, _, way, forms in parses:
                analyses = analysed[way]
                if analyses is None:
                    analyses = analysed[way] = morphology._analyses_of_shape(*ways[way])
                keys = keyed[way]
                if keys is None:
                    keys = keyed[way] = morphology._key_texts(ways[way][0], analyses, level,
                                                              spans_of)
                    if rooted is not None and way in compounds:
                        rooted[way] = each_root(analyses, keys, apart)
                if rooted is not None and way in compounds:
                    analyses, keys, words = rooted[way]
                    if wanted is not None and wanted.isdisjoint(keys):
                        continue
                    for analysis, key, word in zip(analyses, keys, words):
                        if not key or (wanted is not None and key not in wanted):
                            continue
                        taken = forms
                        if word is not None and particles:
                            taken = [form for form in forms if word not in particles.get(form, ())]
                            if not taken:
                                continue
                        yield cs, analysis, key, taken
                    continue
                if wanted is not None and wanted.isdisjoint(keys):
                    continue        # (as most parses are, in the second pass)
                for analysis, key in zip(analyses, keys):
                    if not key or (wanted is not None and key not in wanted):
                        continue
                    yield cs, analysis, key, forms

        # a key makes a set only with the forms of more than one language
        # (RE.create_sets, at the root): of BIG SLAVIC's million keys, twenty
        # thousand, which this pass finds, and the next gathers the forms of
        languages = {}                                  # key -> its forms' language, or MANY
        for _, _, key, taken in projected():
            language = taken[0].language
            if len(taken) > 1 and any(form.language != language for form in taken):
                language = MANY
            if languages.setdefault(key, language) != language:
                languages[key] = MANY
        wanted = {key for key, language in languages.items() if language is MANY}
        languages = None
        projections = collections.defaultdict(list)     # key -> [form], each once
        seen = collections.defaultdict(set)             # key -> the allomorphs its analyses have
        allomorphs = {}                                 # id(analysis) -> allomorphs_of it
        for cs, analysis, key, taken in projected(wanted):
            projections[key] += taken
            if with_allomorphs:
                # (an analysis is many words', as their analyses are: _analyses_of_shape)
                found = allomorphs.get(id(analysis))
                if found is None:
                    found = allomorphs[id(analysis)] = allomorphs_of(
                        analysis, chosen[level.name], with_allomorphs)
                if found:
                    seen[key].add(found)
        allomorphs = None
        # keys with two allomorphs of a morph: a key a choice of one, with the
        # forms of the analyses that agree with it
        splits = {}                                     # key -> [(its key for a choice, choice)]
        for key, found in seen.items():
            choices = allomorph_choices(found, rows)
            if choices:
                splits[key] = [(key + _code(choice_marker(choice)), choice) for choice in choices]
        seen = None
        if splits:
            for key in splits:
                del projections[key]
            for cs, analysis, key, taken in projected(set(splits)):
                found = allomorphs_of(analysis, chosen[level.name], with_allomorphs)
                for split_key, choice in splits[key]:
                    if agrees(found, choice):
                        projections[split_key] += taken
            # parts with the same forms are one, the first; a key whose
            # parts all have the same forms is not split (*ov-: bcs ovaj,
            # ocs ovŭ, as *ov-ŭjĭ or *ov-ĭjĭ)
            for key, parts in list(splits.items()):
                kept, kept_forms = [], set()
                for split_key, choice in parts:
                    if split_key not in projections:
                        continue                        # no analysis agrees with it
                    forms = frozenset(projections[split_key])
                    if forms in kept_forms:
                        del projections[split_key]
                    else:
                        kept_forms.add(forms)
                        kept.append((split_key, choice))
                if len(kept) > 1:
                    splits[key] = kept
                else:
                    del splits[key]
                    if kept:
                        projections[key] = projections.pop(kept[0][0])
        split_of = {split_key: (key, choice) for key, parts in splits.items()
                    for split_key, choice in parts}
        split_rank = {split_key: n for parts in splits.values()
                      for n, (split_key, _) in enumerate(parts)}
        projections.default_factory = None
        for key, forms in projections.items():
            if len(forms) > 1:
                projections[key] = list(dict.fromkeys(forms))
        scratch = RE.Statistics()
        made, scratch = RE.create_sets(projections, scratch, associated_mels_table,
                                       only_with_mel, root=True)
        made, kept = set(made), RE.filter_subsets(made, scratch, root=True)[0]
        made = keep_other_splits(made, kept, projected,
                                 lambda key: split_of[key][0] if key in split_of else key)
        # from here on a key is its objects (Family.key), as pick_derivation reads it
        made = {(_key_of_text(made_set[0]),) + made_set[1:] for made_set in made}
        splits = {_key_of_text(key): [(_key_of_text(split_key), choice)
                                      for split_key, choice in parts]
                  for key, parts in splits.items()}
        split_of = {_key_of_text(split_key): (_key_of_text(key), choice)
                    for split_key, (key, choice) in split_of.items()}
        split_rank = {_key_of_text(split_key): n for split_key, n in split_rank.items()}
        projected = functools.partial(_keys_projected, projected)
        made, scratch = RE.pick_derivation(made, scratch, only_with_mel)
        projections = None
        # the analyses of the keys of the sets made (of the million keys of
        # BIG SLAVIC's, a few thousand), in a second pass, as the first
        # would give them in it
        best = {}                                       # key -> (cs, analysis)
        wanted = {made_set[0] for made_set in made}
        for cs, analysis, base, taken in projected({split_of.get(key, (key,))[0]
                                                    for key in wanted}):
            if base in splits:
                found = allomorphs_of(analysis, chosen[level.name], with_allomorphs)
                keys = [key for key, choice in splits[base]
                        if key in wanted and agrees(found, choice)]
            else:
                keys = (base,)
            for key in keys:
                found = by_cs[(level.name, key)].setdefault(cs, [])
                if analysis not in found:
                    found.append(analysis)
                for form in taken:
                    how.setdefault((level.name, key, form), (cs, analysis))
                # shown as the analysis that recognises the most morphs
                if key not in best or recognised(analysis) > recognised(best[key][1]):
                    best[key] = (cs, analysis)
        projected = keyed = spans_of = None

        told = set()                    # split keys whose families show their allomorphs

        def show(key, level=level, best=best, split_of=split_of, told=told):
            if (level.name, key) not in shown:
                display = morphology.display(*best[key], level)
                if key in told:                 # *te- (INF *tʹi)
                    display += f' ({choice_text(split_of[key][1])})'
                shown[(level.name, key)] = display
            return shown[(level.name, key)]
        # Keys with the same reflexes (*kortŭk- and *kortŭkŭjĭ, the latter not
        # analysed) are one family, under the shortest key: the analysis that
        # recognises the most.
        alike = collections.defaultdict(list)
        for made_set in made:
            alike[(made_set[2], made_set[3], focus(made_set[0], best[made_set[0]][1]))].append(
                made_set)
        # a key split by allomorphs that is still one family (a set's readings
        # have either: *bliz-ŭk-ŭjĭ ~ *bliz-ŭk-ĭjĭ), or whose other allomorph's
        # family is gone in a larger one, is shown as the key; one that is
        # two families, each with its allomorphs: *tě- (INF *ti), *tě- (INF *tʹi)
        families_of = collections.defaultdict(set)     # key split -> the groups of its parts
        for group, made_sets in alike.items():
            for made_set in made_sets:
                if made_set[0] in split_of:
                    families_of[split_of[made_set[0]][0]].add(group)
        told.update(key for key, (base, _) in split_of.items() if len(families_of[base]) > 1)
        families_of = None
        # the members below by one of their forms: a member is a family's
        # child if its forms are among the family's, so if that one is
        holders = collections.defaultdict(list)          # form -> [(i, member, its forms)]
        always = []                                      # members without forms
        for i, (kind, member) in enumerate(lower):
            member_attested = member.attested if kind == 'family' else member.attested_support
            if member_attested:
                holders[next(iter(member_attested))].append((i, member, member_attested))
            else:
                always.append((i, member, member_attested))
        level_families = []
        for group in alike.values():
            # (the parts of a split key still one family, alike but for
            # their allomorphs, in the order of their allomorphs' rows)
            group.sort(key=lambda s: (len(s[0]), show(s[0]), split_rank.get(s[0], 0)))
            (key, support, attested, mel) = group[0]
            family = Family(level.name, key, show(key), support, attested, mel)
            family.over_words = below is None
            others = alternatives(family, group[1:], best, show)
            family.alternatives = [display for _, display in others]
            family.how = {form: how.get((level.name, key, form)) for form in support}
            # each reconstruction by every analysis that puts it under the
            # key or one of the others (*kĭrǫgl-ŭjĭ, under *kĭrǫgl-), and
            # shown by the one that recognises the most morphs, the first
            for other in [key] + [other for other, _ in others]:
                for cs, found in by_cs[(level.name, other)].items():
                    family.splits.setdefault(cs, []).extend(found)
            for cs, found in family.splits.items():
                found.sort(key=lambda analysis: -recognised(analysis))
                family.analyses[cs] = found[0]
            family.analysis = best[key]
            family.children.extend(member for _, member, _ in sorted(
                always + [held for form in attested for held in holders.get(form, ())
                          if held[2] <= attested], key=lambda held: held[0]))
            covered = frozenset().union(*(
                (c.attested if isinstance(c, Family) else c.attested_support)
                for c in family.children)) if family.children else frozenset()
            family.joined = attested - covered
            level_families.append(family)
        if rooted:
            level_families = nest_compounds(level_families)
        level_families.sort(key=lambda f: (sort_key(f.display), len(f.attested)))
        result[level.name] = level_families
        lower = [('family', f) for f in level_families]
        below = level
    # the analyses of BIG SLAVIC's words, over a hundred MB, not kept with the morphology
    morphology._searched.clear()
    return result


def _phrase_parses(morphology, phrases, parses, supra, place):
    """(cs, breaks, support) of each reading the families can show of each
    phrase kept word by word (RE.Phrase; phrases: [(Phrase, its support)]),
    in place of every reading of it: tang Xkoleː lase nio has 85 million.
    Where the canon judges each word of a phrase on its own
    (RE.make_tokenizer's fitting), a reading's analyses are every
    combination of its words', and its key at a level its words' keys one
    after another. Of a phrase, a family takes, for each root of its words
    (each_root), its first reading with that root (how, below) and the one
    that recognises the most morphs (recognised: best, below); for each key
    of all its words that a form of another language has too, the first
    reading with it of each way its words' morphs go (Family.splits, which
    nest_compounds and keys_under read); and no other key of all its words
    makes a family. parses: the others' (cs, breaks, way, forms), whose
    keys of more than one word are looked at. A phrase where a word may
    lean on another (a morph standing as a word: SLAVIC's se) is judged
    whole, and every reading of it taken. place(c): a correspondence's
    place in the order of reconstructions (families')."""
    found = []
    if not phrases:
        return found
    levels = morphology.levels[1:]
    places = _Places(supra)
    boundary = RE.BOUNDARIES[' ']
    sep = morphology._texts[boundary]

    def order(cs):
        return (len(cs), tuple(map(place, cs)))
    # the keys of more than one word the others have: (level, number of
    # words, the first word's) -> {key, as its words: their languages}
    others = collections.defaultdict(lambda: collections.defaultdict(set))
    for cs, breaks, _, forms in parses:
        if boundary not in cs:
            continue
        shape = tuple(map(places.__getitem__, cs))
        analyses = morphology._analyses_of_shape(shape, breaks)
        languages = {form.language for form in forms}
        for level in levels:
            for key in morphology._key_texts(shape, analyses, level):
                if sep in key:
                    words = tuple(key.split(sep))
                    others[level.name, len(words), words[0]][words] |= languages
    entries = []        # (phrase, support, [each word's [(order, reading, shape, analyses)]])
    for phrase, support in phrases:
        readings = phrase.readings
        if readings.leaning:
            for product in readings.products:
                for words in itertools.product(*product):
                    found.append((RE.reading_of_words(words), readings.breaks_of(words), support))
            continue
        for product in readings.products:
            each = []
            for w, word in enumerate(product):
                options = []
                for reading in word:
                    shape = tuple(map(places.__getitem__, reading))
                    analyses = morphology._analyses_of_shape(shape, readings.breaks[w].get(reading, ()))
                    if analyses:
                        options.append((order(reading), reading, shape, analyses))
                if not options:         # (a word the canon has no analysis of: no keys)
                    break
                options.sort(key=lambda option: option[0])
                each.append(options)
            else:
                entries.append((phrase, support, each))
    taken = [set() for _ in entries]    # each entry's readings, as its words'
    for level in levels:
        # each entry's words' keys: {key: [(order, reading, analysis)]}
        keyed = []
        for _, _, each in entries:
            keyed.append([])
            for options in each:
                by_key = collections.defaultdict(list)
                for o, reading, shape, analyses in options:
                    for analysis, key in zip(analyses, morphology._key_texts(shape, analyses, level)):
                        by_key[key].append((o, reading, analysis, shape))
                keyed[-1].append(by_key)
        shared = [set() for _ in entries]   # keys of all its words another language has
        index = collections.defaultdict(list)   # (number of words, the first's key) -> [entry]
        for n, ((phrase, _, _), words) in enumerate(zip(entries, keyed)):
            for first in words[0]:
                index[len(words), first].append(n)
            for (_, _, first), keys in [(where, keys) for where, keys in others.items()
                                        if where[0] == level.name and where[1] == len(words)
                                        and where[2] in words[0]]:
                for key, languages in keys.items():
                    if languages - {phrase.language} and all(k in by_key for k, by_key
                                                            in zip(key, words)):
                        shared[n].add(key)
        tried = set()
        for bucket in index.values():
            for a, b in itertools.combinations(bucket, 2):
                if entries[a][0].language == entries[b][0].language or (a, b) in tried:
                    continue
                tried.add((a, b))
                common = [mine.keys() & theirs.keys() for mine, theirs in zip(keyed[a], keyed[b])]
                if all(common):
                    for key in itertools.product(*common):
                        shared[a].add(key)
                        shared[b].add(key)
        for n, ((_, _, each), words) in enumerate(zip(entries, keyed)):
            firsts = [options[0][1] for options in each]

            def with_word(w, reading, firsts=firsts):
                return tuple(reading if v == w else first for v, first in enumerate(firsts))
            if bare(level):
                first, best = {}, {}    # root -> its first reading's (order, readings), best's
                for w, by_key in enumerate(words):
                    for key, uses in by_key.items():
                        for o, reading, analysis, shape in uses:
                            for root, morphs in _roots_of(key, analysis, shape, morphology._texts):
                                readings_ = with_word(w, reading)
                                at = order(RE.reading_of_words(readings_))
                                if root not in first or at < first[root][0]:
                                    first[root] = (at, readings_)
                                if (root not in best
                                        or (-morphs, at) < (-best[root][0], best[root][1])):
                                    best[root] = (morphs, at, readings_)
                taken[n].update(readings_ for _, readings_ in first.values())
                taken[n].update(readings_ for _, _, readings_ in best.values())
            for key in shared[n]:
                # the first reading of each way its words' morphs go
                each_way = []
                for by_key, part in zip(words, key):
                    by_slots = {}
                    for o, reading, analysis, _ in by_key[part]:
                        slots = tuple(slot for slot, _, _, _ in analysis)
                        if slots not in by_slots or o < by_slots[slots][0]:
                            by_slots[slots] = (o, reading)
                    each_way.append([reading for _, reading in by_slots.values()])
                taken[n].update(itertools.product(*each_way))
    for (phrase, support, _), readings_ in zip(entries, taken):
        for words in sorted(readings_, key=lambda words: order(RE.reading_of_words(words))):
            found.append((RE.reading_of_words(words), phrase.readings.breaks_of(words), support))
    return found


def _roots_of(key, analysis, shape, texts):
    """(root, the morphs of its word between =s) of each root of a word's
    key at a root level (bare), of analysis, over shape: as each_root splits
    a compound's key at its boundaries (texts: Morphology._texts)."""
    words, last_end = [[]], None
    for (slot, _, start, end) in analysis:
        if last_end is not None and start > last_end:
            words.append([])
        words[-1].append(slot)
        last_end = end
    morphs = [len(word) for word in words if ROOT in word]
    inner = {texts[p] for p in shape if isinstance(p, RE.Boundary)}
    roots = (regex.split('[' + regex.escape(''.join(sorted(inner))) + ']', key) if inner
             else [key])
    return list(zip(roots, morphs)) if len(roots) == len(morphs) else []


def _keys_projected(projected, wanted):
    """families' projected(wanted), with keys as their objects, not text."""
    texts = {_text_of_key(key): key for key in wanted}
    for cs, analysis, text, forms in projected(set(texts)):
        yield cs, analysis, texts[text], forms


def each_root(analyses, keys, apart):
    """([analysis], [key], [word]) of a root level's keys (keys, as text)
    of analyses, with a compound's (a key with a word boundary, of apart) a
    key for each of its roots as well, by its analysis with its other
    roots CO_ROOT (one_root), and which of its words that root is in
    (words: None for the others): so a compound is in the family of each
    of its roots, shown there by that root alone, and in its own; a root it
    has twice (reduplicated), once."""
    if apart.isdisjoint(''.join(keys)):
        return analyses, keys, [None] * len(keys)
    split = regex.compile('[' + regex.escape(''.join(sorted(apart))) + ']')
    found_analyses, found_keys, found_words = [], [], []
    for analysis, key in zip(analyses, keys):
        found_analyses.append(analysis)
        found_keys.append(key)
        found_words.append(None)
        if not key or apart.isdisjoint(key):
            continue
        texts = split.split(key)
        at = [n for n, (slot, _, _, _) in enumerate(analysis) if slot == ROOT]
        if len(texts) != len(at):
            continue
        word_of = _words_of(analysis)
        seen = set()
        for text, n in zip(texts, at):
            if text not in seen:
                seen.add(text)
                found_analyses.append(one_root(analysis, n))
                found_keys.append(text)
                found_words.append(word_of[n])
    return found_analyses, found_keys, found_words


def _words_of(analysis):
    """Which word of its entry each morph of an analysis is in, from 0."""
    found, word, last_end = [], 0, None
    for (_, _, start, end) in analysis:
        if last_end is not None and start > last_end:
            word += 1
        found.append(word)
        last_end = end
    return found


def rootless_words(analyses):
    """The words of an entry (their numbers, from 0) that an analysis of
    it has no root in: particles, as bcs se in *boj-a-ti sę."""
    found = set()
    for analysis in analyses:
        words = _words_of(analysis)
        rooted = {word for word, (slot, _, _, _) in zip(words, analysis) if slot == ROOT}
        found.update(set(words) - rooted)
    return found


def one_root(analysis, n):
    """analysis with its roots but its nth morph CO_ROOT: a compound's as it
    is in the family of that root."""
    return tuple((CO_ROOT, m, s, e) if slot == ROOT and k != n else (slot, m, s, e)
                 for k, (slot, m, s, e) in enumerate(analysis))


def all_roots(analysis):
    """analysis with its CO_ROOTs roots again (one_root undone)."""
    if not any(slot == CO_ROOT for (slot, _, _, _) in analysis):
        return analysis
    return tuple((ROOT if slot == CO_ROOT else slot, m, s, e) for (slot, m, s, e) in analysis)


def is_compound(key):
    """Whether a key of a root level is a compound's: roots, words apart."""
    return any(isinstance(obj, RE.Boundary) for obj in key)


def focus(key, analysis):
    """What a key of a level stands for, which keys with the same reflexes
    (other readings of one thing, made one family) must share: a compound
    itself ('compound'), or which of its roots, from the first (0, as a
    word of one root is)."""
    if is_compound(key):
        return 'compound'
    n = 0
    for (slot, _, _, _) in analysis:
        if slot == ROOT:
            return n
        n += slot == CO_ROOT
    return 0


def recognised(analysis):
    """How many morphs an analysis recognises, as a family's analysis is
    chosen by: a compound's in the family of one of its roots (one_root),
    those of that root's word."""
    if not any(morph[0] == CO_ROOT for morph in analysis):
        return len(analysis)
    words, last_end = [[]], None
    for (slot, m, start, end) in analysis:
        if last_end is not None and start > last_end:
            words.append([])
        words[-1].append(slot)
        last_end = end
    return next(len(word) for word in words if ROOT in word)


def nest_compounds(level_families):
    """The families of a root level, a compound's (keyed by its roots: see
    each_root) held in the family of each of its roots instead, in place
    of what it holds: the root family holds the compound family as a
    root's holds a stem family. A compound family no root family holds
    (none of its roots made one) stays among them."""
    compounds = [f for f in level_families if is_compound(f.key)]
    if not compounds:
        return level_families
    roots = [f for f in level_families if not is_compound(f.key)]
    having = collections.defaultdict(list)      # attested form -> [root family]
    for family in roots:
        for form in family.attested:
            having[form].append(family)
    held = collections.defaultdict(list)        # id(root family) -> [compound family]
    kept = []
    for compound in compounds:
        compound.compound = True
        first = next(iter(compound.attested), None)
        holders = [family for family in having.get(first, ())
                   if compound.attested <= family.attested
                   and any(split_in_both(compound, family, cs) for cs in compound.splits)]
        for family in holders:
            held[id(family)].append(compound)
        if not holders:
            kept.append(compound)
    for family in roots:
        nested = held.get(id(family))
        if not nested:
            continue
        inside = {id(c) for compound in nested for c in compound.children}
        family.children = [c for c in family.children if id(c) not in inside] + nested
        family.joined = family.attested - frozenset().union(*(
            c.attested if isinstance(c, Family) else c.attested_support
            for c in family.children))
    return roots + kept


def compounds_in(family):
    """The compound families family holds (nest_compounds)."""
    return [c for c in getattr(family, 'children', ()) if getattr(c, 'compound', False)]


def kind_of(family):
    """What a family is called: 'compound', or its level ('stem', 'root')."""
    return 'compound' if getattr(family, 'compound', False) else family.level


def split_signature(analysis):
    """The morphs of an analysis in order, its ROOT as one: how it splits
    its word, the same for readings that differ only in their sounds
    (*april-ŭ, *apridl-ŭ), not for other splits (*ok-o, *o-ko)."""
    return tuple((slot, getattr(m, 'id', None)) for (slot, m, _, _) in analysis)


def refines(finer, coarser):
    """Whether the split finer is coarser or divides it further: coarser
    with morphs next to its ROOT taken into it (*mat-ŭk-a refines *matk-a,
    *tapa-ki the undivided *tapaki; neither of *ok-o and *o-ko the other).
    Splits with other than one ROOT refine only themselves."""
    if finer == coarser:
        return True
    root = (ROOT, None)
    if finer.count(root) != 1 or coarser.count(root) != 1:
        return False
    i, j = finer.index(root), coarser.index(root)
    before, after = coarser[:j], coarser[j + 1:]
    return (j <= i and finer[:j] == before and len(after) <= len(finer) - i - 1
            and finer[len(finer) - len(after):] == after)


def keep_other_splits(made, kept, projected, base_of):
    """kept (the sets of made that RE.filter_subsets keeps), with the sets
    it left out as subsets of others whose forms no larger set has by the
    same split or one that divides it further (refines): a family is part
    of another only as another reading of the same morphs (√mĭrĭznǭ in
    √mĭrznǭ) or as less divided (√matk, by matk-a, in √mat, by mat-ŭk-a),
    not as another split of its words (√ok, by ok-o, beside √ko, by o-ko,
    with bcs ko "who").
    projected(keys) as in families; base_of: a key split by allomorphs ->
    the key its analyses have."""
    lost = made - kept
    if not lost:
        return kept
    containing = collections.defaultdict(list)       # attested form -> sets with it
    for made_set in made:
        for form in made_set[2]:
            containing[form].append(made_set)
    larger = {}
    for made_set in lost:
        rarest = min(made_set[2], key=lambda form: len(containing[form]))
        larger[made_set] = [other for other in containing[rarest] if made_set[2] < other[2]]
    wanted = {base_of(s[0]) for s in lost} | {
        base_of(other[0]) for others in larger.values() for other in others}
    splits = collections.defaultdict(set)            # (key, supporting form) -> signatures
    for _, analysis, key, forms in projected(wanted):
        signature = split_signature(analysis)
        for form in forms:
            splits[(key, form)].add(signature)

    def part_of(made_set, other):
        key, other_key = base_of(made_set[0]), base_of(other[0])
        return all(any(refines(finer, coarser) for coarser in splits[(key, form)]
                       for finer in splits[(other_key, form)])
                   for form in made_set[1])
    return kept | {made_set for made_set, others in larger.items()
                   if not any(part_of(made_set, other) for other in others)}


def alternatives(family, others, best, show):
    """[(key, display)] of the other keys with family's reflexes (others:
    their sets) that are other reconstructions of it, each display once:
    *kĭrǫgl- beside *krǫgl-, each analysed as far as the key is. A key
    analysed less is the same reconstruction undivided (*krǫglŭjĭ, its
    ending not split off; the root √borti beside √bort), and is left out."""
    morphs = recognised(best[family.key][1])
    found, seen = [], {family.display}
    for made_set in others:
        key = made_set[0]
        display = show(key)
        if recognised(best[key][1]) >= morphs and display not in seen:
            seen.add(display)
            found.append((key, display))
    return found


def groups(family, in_sets=None):
    """How many sets or families (by their reflexes) a family groups; a
    set's several reconstructions are one. Given in_sets, the families
    below that hold nothing without the reflexes in no set are not
    counted (see kept)."""
    return len({c.attested if isinstance(c, Family) else c.attested_support
                for c in family.children
                if in_sets is None or not isinstance(c, Family) or kept(c, in_sets)})


def interesting(family, in_sets=None):
    """A family that groups more than one thing below it, or reflexes that
    are in nothing below it, or a compound (shown in the families of its
    other roots too, so not all of it); given in_sets, as it is with the
    reflexes in no set left out (see kept)."""
    if in_sets is None:
        return groups(family) > 1 or bool(family.joined) or bool(compounds_in(family))
    return (groups(family, in_sets) > 1 or bool(family.joined & in_sets)
            or any(kept(c, in_sets) for c in compounds_in(family)))


def in_sets(proto_forms):
    """The attested forms of a run's sets (its proto-forms). A reflex a
    family joins that is not among them is in no set: among the stems, a
    word whose exact reconstruction only one language supports, in a
    family as its stem matches more; among the roots, such a stem, in a
    family as its root does."""
    return frozenset().union(*(proto_form.attested_support for proto_form in proto_forms))


def kept(family, in_sets):
    """Whether family holds anything with the reflexes in no set left out
    (in_sets: the attested forms of the run's sets): a set, a family below
    it that holds something, or a reflex it joins that is in a set."""
    return bool(family.joined & in_sets) or any(
        kept(child, in_sets) if isinstance(child, Family) else True
        for child in family.children)


def summary(result):
    """Notes for the run: how many families each level makes."""
    notes = []
    for level, fams in result.items():
        merging = [f for f in fams if groups(f) > 1]
        joined = frozenset().union(*(f.joined for f in fams)) if fams else frozenset()
        compounds = {id(c) for f in fams for c in compounds_in(f)}
        held = (f', and {len(compounds)} compound{"s" if len(compounds) > 1 else ""} in them'
                if compounds else '')
        notes.append(f'{level} level: {len(fams)} families{held}, {len(merging)} of them group '
                     f'more than one {"set" if level == next(iter(result)) else "family"}; '
                     f'{len(joined)} reflexes are in a family but in no set below it')
    return notes


def subfamilies(family):
    """The families of the level below that family holds, by their keys:
    found once, as a stem family may hold a thousand sets, and the Sets
    pane and the dictionary ask for each of them (set_analysis)."""
    found = getattr(family, '_subfamilies', None)
    if found is None or found[0] != len(family.children):
        found = family._subfamilies = (len(family.children), sorted(
            (c for c in family.children if isinstance(c, Family)),
            key=lambda c: sort_key(c.display)))
    return list(found[1])


def one_below(family):
    """The family of the level below that family is all of: a root's one
    stem with nothing around the root (*krugl, the stem *krugl-), or None."""
    below = subfamilies(family)
    return below[0] if len(below) == 1 and below[0].key == family.key else None


def word_sets(family):
    """[(attested support, [proto-forms])] of the word sets family holds,
    a set's several reconstructions together."""
    return by_set(c for c in family.children if not isinstance(c, Family))


def joined_reconstructions(family, morphology, reflexes=None, under=None):
    """[(display, functions, correspondences, [supporting forms])] of the
    reflexes family joins (see joined_reflexes): by the analysed
    reconstruction each joins by, as a set of them would be shown, in the
    order of their displays; under: the family above it is shown in, as
    for set_shown."""
    reflexes = family.joined if reflexes is None else reflexes
    found = {}
    for form in family.support:
        if form.attested_support & reflexes:
            how = family.how.get(form)
            if how is not None and under is not None:
                how = split_in_both(family, under, how[0]) or how
            key = (morphology.display(*how), how[0]) if how else (form.glyphs, None)
            if key not in found:
                found[key] = (functions(how[1]) if how else [], [])
            found[key][1].append(form)
    return [(display, funcs, cs, sorted(forms, key=lambda f: (f.language, f.glyphs)))
            for (display, cs), (funcs, forms) in sorted(found.items(),
                                                        key=lambda kv: sort_key(kv[0][0]))]


def joined_sets(family, morphology, reflexes=None, under=None):
    """[(attested forms, [joined reconstruction])] of the reflexes family
    joins (see joined_reconstructions), a set's several reconstructions
    together, as a set of them would be."""
    found = {}
    for joined in joined_reconstructions(family, morphology, reflexes, under):
        attested = frozenset().union(*(form.attested_support for form in joined[3]))
        found.setdefault(attested, []).append(joined)
    return sorted(found.items(), key=lambda item: sort_key(item[1][0][0]))


def joined_reflexes(family, morphology, reflexes=None):
    """[(supporting form, the analysed reconstruction that put it in the
    family)] of the reflexes family joins: those in nothing below it, or
    else those of reflexes (attested forms)."""
    reflexes = family.joined if reflexes is None else reflexes
    found = []
    for form in family.support:
        if form.attested_support & reflexes:
            how = family.how.get(form)
            found.append((form, morphology.display(*how) if how else ''))
    return sorted(found, key=lambda fr: (fr[0].language, fr[0].glyphs, fr[0].gloss or '', fr[1]))


def family_sets(family):
    """[(attested support, [proto-forms])] of the word sets in family or in
    the families below it, a set's several reconstructions together."""
    found, seen = [], set()

    def gather(f):
        for c in f.children:
            if isinstance(c, Family):
                gather(c)
            elif id(c) not in seen:
                seen.add(id(c))
                found.append(c)
    gather(family)
    return by_set(found)


def _gloss_counts(forms):
    return collections.Counter(f.gloss.strip() for f in forms if (f.gloss or '').strip())


def glosses(forms):
    """The glosses of forms, the commonest first."""
    counts = _gloss_counts(forms)
    return [g for g, _ in sorted(counts.items(), key=lambda gc: (-gc[1], gc[0]))]


def family_meaning(family):
    """(glosses, differ): what a family means: its reflexes' glosses, the
    commonest first. Not its MEL's, which a broad MEL fills with glosses
    no reflex has (HALE73's √ᴬa, ris and sahu ¹apa "father", by a MEL of
    "épais, fat, father, graisse, …"): the MEL is named by its id. differ
    says it is a family of words that only look alike: a family
    of the level above the word differs when its words (each set, whatever
    its reflexes' glosses, and each reflex in no set) fall into groups that
    share no sense of a gloss (senses: *my-: *my "we", *myti "to wash";
    *kos-: bcs kosa "hair", rus kostʹ "bone"); a family of a level above
    that (a root's, whose stems derivation gives meanings of their own),
    or one that holds compounds (whose meanings are theirs: √ᴬbalje "foot"
    with ³pali ⁴pjoba "stamp"), when no two of its reflexes share one."""
    found = glosses(family.attested)
    if len(family.attested) < 2:
        return found, False
    over_words = getattr(family, 'over_words', None)
    if over_words is None:      # (a word set, as the dictionary has it: as its reflexes)
        children = getattr(family, 'children', None)
        over_words = children is not None and not any(isinstance(c, Family) for c in children)
    if not over_words or compounds_in(family):
        counts = collections.Counter(sense for f in family.attested for sense in senses(f.gloss))
        return found, max(counts.values(), default=0) < 2
    return found, _words_by_gloss(family) > 1


def senses(gloss):
    """The senses of a gloss as glosses are compared: split at commas and
    semicolons, a remark in parentheses aside, in lower case ('this, that':
    this and that; 'long (time)': long)."""
    text = regex.sub(r'\([^)]*(\)|$)', '', gloss or '')
    return {sense.strip().lower() for sense in regex.split(r'[,;]', text) if sense.strip()}


def _words_by_gloss(family):
    """How many groups a family of sets' glossed reflexes fall into, a set's
    reflexes one word and reflexes that share a sense (senses) together."""
    parent = {}

    def find(form):
        while parent[form] is not form:
            parent[form] = parent[parent[form]]
            form = parent[form]
        return form

    def join(a, b):
        parent[find(a)] = find(b)
    glossed = [f for f in family.attested if senses(f.gloss)]
    for form in glossed:
        parent[form] = form
    by_sense = {}
    for form in glossed:
        for sense in senses(form.gloss):
            if sense in by_sense:
                join(form, by_sense[sense])
            else:
                by_sense[sense] = form
    for child in family.children:
        word = [f for f in getattr(child, 'attested_support', ()) if f in parent]
        for form in word[1:]:
            join(form, word[0])
    return len({find(form) for form in glossed})


def meaning_text(found, most=4):
    """'foot, sole, …' of glosses; 'in, inside of; in, to; into' where one
    has a comma, so that each gloss reads as one."""
    shown = found[:most]
    between = '; ' if any(',' in gloss for gloss in shown) else ', '
    return between.join(shown) + (between + '…' if len(found) > most else '')


def set_analysis(family, proto_form, exact=False):
    """(cs, analysis) that put proto_form's set in family: of proto_form's
    own reconstruction where the family has it, else (unless exact) of
    another that its reflexes support; None if none did."""
    found = None
    cs = tuple(proto_form.correspondences)
    analysis = getattr(family, 'analyses', {}).get(cs)
    if analysis is not None:
        return (cs, analysis)
    for form in proto_form.supporting_forms:
        how = family.how.get(form)
        if how is not None:
            if tuple(how[0]) == cs:
                return how
            found = found or how
    if found is None:      # a root family: its stem families have the forms
        for child in subfamilies(family):
            found = set_analysis(child, proto_form)
            if found is not None and tuple(found[0]) == cs:
                return found
    return None if exact else found


def split_in_both(family, above, cs):
    """(cs, analysis) by which the reconstruction cs is in family and in
    above, the family above it that it is shown in (a stem under a root):
    family's first analysis of it (Family.splits) that above has too; None
    if none is. Under √ko, oko's stem *ok- is there as *o-ko."""
    cs = tuple(cs)
    theirs = {all_roots(analysis) for analysis in getattr(above, 'splits', {}).get(cs, ())}
    return next(((cs, analysis) for analysis in getattr(family, 'splits', {}).get(cs, ())
                 if all_roots(analysis) in theirs), None)


def keys_under(family, above, morphology):
    """How family is keyed in above, the family above it that it is shown
    in: as the analyses that put it in both (split_in_both) give its key,
    the shortest first, as set_shown has them (and its allomorphs, if its
    key shows them); its key and its other reconstructions (display,
    alternatives) if none does. Under √ko the stem *ok- ~ *o-ko is *o-ko;
    under √on, the stem *o-ni of oni is *on-i."""
    level = next((lv for lv in morphology.levels if lv.name == family.level), None)
    theirs = {cs: {all_roots(analysis) for analysis in found}
              for cs, found in getattr(above, 'splits', {}).items()}
    given = {morphology.display(cs, analysis, level)
             for cs, found in getattr(family, 'splits', {}).items() if cs in theirs
             for analysis in found if all_roots(analysis) in theirs[cs]} if level is not None else ()
    if not given:
        return [family.display] + list(family.alternatives)
    choice = getattr(family.key[-1], 'choice', None) if family.key else None
    told = f' ({choice_text(choice)})' if choice is not None else ''
    told = told if told and family.display.endswith(told) else ''
    return [display + told for display in sorted(given, key=lambda d: (len(d), d))]


def set_shown(family, proto_forms, morphology, under=None):
    """How family shows one of its sets (its reconstructions proto_forms):
    [(analysis as a display, functions of its morphs, a proto-form)] of
    each different analysis that puts the set in the family, the shortest
    first, each shown by the reconstruction whose analysis it is. Of a
    set's reconstructions (*kortŭkŭjĭ, *kortkŭjĭ, *korĭtkŭjĭ) often only
    one has the analysis that puts it in the family (*kortŭk-ŭjĭ).

    under: the family above that family is shown in (a stem's set under a
    root): each analysis is one that puts the set in both (split_in_both),
    as SLAVIC's oko, *ok-o in √ok, is *o-ko in √ko; by none, the set is
    shown as the family above has it."""
    ordered = sorted(proto_forms, key=lambda pf: (len(pf.glyphs), pf.glyphs))
    if under is not None:
        shown = {}
        for proto_form in ordered:
            how = split_in_both(family, under, proto_form.correspondences)
            if how is not None:
                shown.setdefault(morphology.display(*how), (functions(how[1]), proto_form))
        if shown:
            return [(display, funcs, proto_form) for display, (funcs, proto_form)
                    in sorted(shown.items(), key=lambda s: (len(s[0]), s[0]))]
        family = under
    shown = {}
    for proto_form in ordered:
        how = set_analysis(family, proto_form, exact=True)
        own = how is not None
        how = how or set_analysis(family, proto_form)
        display = morphology.display(*how) if how else proto_form.glyphs
        # shown by the reconstruction whose analysis it is, if one is
        if display not in shown or (own and not shown[display][3]):
            shown[display] = (display, functions(how[1]) if how else [], proto_form, own)
    return [s[:3] for s in sorted(shown.values(), key=lambda s: (len(s[0]), s[0]))]


def morph_index(morphology, forms, morph_breaks=None, supra=()):
    """{morph: {form}}: each morph of the table, and the reconstructions
    (forms, e.g. a run's sets) that have it in one of their analyses, as
    the correspondence index has the sets that use each correspondence.
    morph_breaks: {(attested form, correspondences): breaks}, where forms
    mark their morph boundaries (Statistics.morph_breaks)."""
    index = {m: set() for m in morphology.morphs}
    supra = frozenset(supra or ())
    for form in forms:
        cs = form.correspondences
        breaks = next((morph_breaks[(a, cs)] for a in form.attested_support
                       if (a, cs) in morph_breaks), ()) if morph_breaks else ()
        for analysis in morphology.analyses(cs, breaks, supra):
            for (_slot, m, _start, _end) in analysis:
                if m in index:
                    index[m].add(form)
    return index


def functions(analysis):
    """The functions of the listed morphs of an analysis (their ids where
    the table gives no function)."""
    return [m.function or m.id for (_slot, m, _s, _e) in analysis if m is not None]


def attested_of(form):
    """The attested forms a supporting form stands for, by language and
    form: a stage-0 form (one the rules changed) or an expected alternative
    stands for the form of the lexicon."""
    return sorted(form.attested_support, key=lambda a: (a.language, a.glyphs))


def in_no_set(family):
    """The reflexes of family in none of its sets (see family_sets)."""
    covered = frozenset().union(*(attested for attested, _ in family_sets(family)))
    return family.attested - covered


def reconstructions_text(proto_forms, most=3):
    """*a ~ *b ~ *c ~ … (5): a set's reconstructions."""
    recons = sorted({f'*{pf.glyphs}' for pf in proto_forms})
    return ' ~ '.join(recons[:most]) + (f' ~ … ({len(recons)})' if len(recons) > most else '')


# ── output ──────────────────────────────────────────────────────────────────────

def level_drops(morphology):
    """{level name: the slots it sets aside that the level below keeps, in
    the canon's order} for each level above the word."""
    order = canon_slots(morphology.canon)
    levels = morphology.levels
    return {levels[i].name: sorted(levels[i - 1].slots - levels[i].slots,
                                   key=lambda slot: (order.index(slot) if slot in order
                                                     else len(order), slot))
            for i in range(1, len(levels))}


def _rfx_element(parent, form, ET):
    rfx = ET.SubElement(parent, 'rfx')
    for tag, text in (('lg', form.language), ('lx', form.glyphs), ('gl', form.gloss),
                      ('id', form.id)):
        ET.SubElement(rfx, tag).text = text or ''
    return rfx


def families_element(parent, result, morphology, set_id, ET):
    """A run's families (families()) as the <families> element of its sets
    XML, under parent: a <level> for each level above the word, the finest
    first, saying the slots it sets aside (drops), with its families in
    their order. A family (id level.n) holds the families of the level
    below as <member ref> (same="yes" for a root that is all of one stem,
    whose sets it shows as its own), and its sets as <set ref>, by their
    ids in <sets> (set_id: a ProtoForm -> its id), each with the analyses
    that put it in the family, the first the one shown; and as <joined>,
    the reflexes in nothing it holds, with the reconstructions they join
    by. single="yes": it holds one thing and no reflex outside it, which
    a view may hide (interesting). A compound's family (compound="yes")
    follows its level's families, held as a <member> by the family of each
    of its roots (nest_compounds) and not one of them (families counts
    those)."""
    families_el = ET.SubElement(parent, 'families')
    ids, every = {}, {}
    for level, fams in result.items():
        every[level] = list(fams) + list(
            {id(c): c for family in fams for c in compounds_in(family)}.values())
        for n, family in enumerate(every[level], 1):
            ids[id(family)] = f'{level}.{n}'
    drops = level_drops(morphology)
    for level, fams in result.items():
        level_el = ET.SubElement(families_el, 'level', name=level, families=str(len(fams)),
                                 drops=' '.join(drops.get(level, ())))
        for family in every[level]:
            languages = sorted({f.language for f in family.attested})
            attrs = {'id': ids[id(family)], 'level': level, 'key': key_text(family.display),
                     'languages': ' '.join(languages), 'reflexes': str(len(family.attested))}
            if family.compound:
                attrs['compound'] = 'yes'
            if not interesting(family):
                attrs['single'] = 'yes'
            family_el = ET.SubElement(level_el, 'family', attrs)
            meaning, differ = family_meaning(family)
            meaning_el = ET.SubElement(family_el, 'meaning')
            meaning_el.text = ', '.join(meaning)
            if differ:
                meaning_el.set('differ', 'yes')
            if family.mel is not None and getattr(family.mel, 'glosses', None):
                meaning_el.set('melid', family.mel.id or '')
            for other in family.alternatives:
                ET.SubElement(family_el, 'also').text = key_text(other)
            same = one_below(family)
            for child in subfamilies(family):
                member = ET.SubElement(family_el, 'member', ref=ids.get(id(child), ''),
                                       key=key_text(child.display))
                if child is same:
                    member.set('same', 'yes')
            for attested, proto_forms in word_sets(family):
                set_el = ET.SubElement(family_el, 'set', ref=set_id(proto_forms[0]) or '')
                for display, funcs, _ in set_shown(family, proto_forms, morphology):
                    ET.SubElement(set_el, 'analysis', fn=', '.join(funcs)).text = display
            for attested, joined in joined_sets(family, morphology):
                joined_el = ET.SubElement(family_el, 'joined')
                for display, funcs, _, _ in joined:
                    ET.SubElement(joined_el, 'analysis', fn=', '.join(funcs)).text = display
                for form in sorted(attested, key=lambda a: (a.language, a.glyphs)):
                    _rfx_element(joined_el, form, ET)
    return families_el


def set_ids(sets_xml_file):
    """{frozenset of (lg, lx, gl) of a set's reflexes: its id} in a sets.xml."""
    import lxml.etree as ET
    ids = {}
    for s in ET.parse(sets_xml_file).getroot().iter('set'):
        reflexes = frozenset((r.findtext('lg'), r.findtext('lx'), r.findtext('gl'))
                             for r in s.iter('rfx'))
        ids.setdefault(reflexes, s.findtext('id'))
    return ids


def _reflexes(forms):
    return frozenset((f.language, f.glyphs, f.gloss) for f in forms)


def _forms_text(forms):
    return '; '.join(f'{f.language} {f.glyphs}' for f in
                     sorted(forms, key=lambda f: (f.language, f.glyphs)))


def by_set(proto_forms):
    """[(attested support, [proto-forms])]: a set's reconstructions together."""
    together = collections.defaultdict(list)
    for pf in proto_forms:
        together[pf.attested_support].append(pf)
    return sorted(together.items(), key=lambda item: min(pf.glyphs for pf in item[1]))


def write_families(result, morphology, sets_xml_file, txt_file):
    """The families of a run as text (the sets XML has them all, as
    families_element writes them); only those that group more than one
    thing, or reflexes in nothing below them."""
    ids = set_ids(sets_xml_file)

    def set_line(attested, proto_forms):
        sid = ids.get(_reflexes(proto_forms[0].attested_support), '?')
        return (sid, reconstructions_text(proto_forms), _forms_text(attested))

    def joined_lines(family):
        return ['; '.join(f'{a.language} {a.glyphs}' for a in attested_of(form)) + f' *{recon}'
                for form, recon in joined_reflexes(family, morphology)]

    text = []
    for level, fams in result.items():
        shown = [f for f in fams if interesting(f)]
        text.append(f'{level} level: {len(shown)} of {len(fams)} families group more '
                    f'than one thing, or have reflexes in nothing below them\n')
        for family in shown:
            languages = sorted({f.language for f in family.attested})
            also = (f'   also {", ".join(key_text(a) for a in family.alternatives[:3])}'
                    if family.alternatives else '')
            text.append(f'  {key_text(family.display)}   ({", ".join(languages)}){also}')
            for child in subfamilies(family):
                text.append(f'     {kind_of(child)} {key_text(child.display)}')
                for attested, pfs in word_sets(child):
                    sid, recon, forms = set_line(attested, pfs)
                    text.append(f'        set {sid:>4}  {recon:<28} {forms}')
                if child.compound:
                    for line in joined_lines(child):
                        text.append(f'        + {line}   (in nothing below)')
            for attested, pfs in word_sets(family):
                sid, recon, forms = set_line(attested, pfs)
                text.append(f'     set {sid:>4}  {recon:<28} {forms}')
            for line in joined_lines(family):
                text.append(f'     + {line}   (in nothing below)')
        text.append('')
    with open(txt_file, 'w', encoding='utf-8') as f:
        f.write('\n'.join(text) + '\n')