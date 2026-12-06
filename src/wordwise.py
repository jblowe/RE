"""A phrase's readings kept word by word, at the root of a run (RE.project_back,
with words): every combination of its words' readings is one of it, and tang
(TGTM C2023-09-14-ed) Xkoleː lase nio has 1,040 × 224 × 367, 85 million, too
many to make. A Phrase stands for them among the reconstructions. A reading it
shares with another Phrase, or with a reconstruction of its own (a phrase made
whole: a table with a space in a cell), is a reconstruction too
(share_readings), so the sets are what they would be; the rest are its
isolate's (isolate_readings), and the families take of them each reading of
each word (family_readings)."""

import collections
import itertools
import math

import RE


class WordReadings:
    """A phrase's readings word by word. products: each a tuple of one
    {reading: how many parses give it} per word, every combination of a
    reading of each word of one product a reading of the phrase, no two
    products giving the same one (most phrases have one: see without and
    RE.make_tokenizer's fitting); words: the phrase's words, as parsed;
    breaks: of each word, {reading: where its morph boundaries are}, of those
    the form marks some in; leaning: whether a word may lean on another (a
    morph standing as a word), so that the canon judges the words together."""
    def __init__(self, products, words, breaks=None, leaning=False):
        self.products = products
        self.words = words
        self.breaks = breaks if breaks is not None else [{} for _ in words]
        self.leaning = leaning

    def breaks_of(self, words):
        """Where the morph boundaries of the reading of these words (one
        reading of each) are: each word's, after the words before it."""
        found, at = [], 0
        for marked, word in zip(self.breaks, words):
            found += [b + at for b in marked.get(word, ())]
            at += len(word) + 1
        return tuple(found)

    def parses(self):
        """How many parses give these readings."""
        return sum(math.prod(sum(word.values()) for word in product)
                   for product in self.products)

    def count(self):
        """How many readings these are."""
        return sum(math.prod(map(len, product)) for product in self.products)

    def __contains__(self, reading):
        words = words_of(reading)
        return any(len(product) == len(words) and all(map(dict.__contains__, product, words))
                   for product in self.products)

    def without(self, others):
        """These readings but those of others (WordReadings): a form
        fuzzying changed is not given again fuzzied a reading it gives as it
        is (RE.project_back)."""
        products = self.products
        for other in others:
            if len(other.words) == len(self.words):
                for theirs in other.products:
                    products = [rest for mine in products for rest in less(mine, theirs)]
        return WordReadings(products, self.words, self.breaks, self.leaning)


def less(mine, theirs):
    """The readings of product mine but those of product theirs, as products
    giving no reading twice: those whose first word's reading theirs has not;
    of the rest, those whose second's it has not; and so on."""
    found = []
    agreeing = []           # mine's words before the one at hand, less what theirs has not
    for i, (word, their_word) in enumerate(zip(mine, theirs)):
        rest = {reading: n for reading, n in word.items() if reading not in their_word}
        if rest:
            found.append((*agreeing, rest, *mine[i + 1:]))
        common = {reading: n for reading, n in word.items() if reading in their_word}
        if not common:
            return found
        agreeing.append(common)
    return found


class Phrase:
    """A key of the reconstructions in place of a phrase's readings
    (WordReadings), its support its forms', as a reading's would be. forms:
    those spelt alike, of one language, each with the same readings, for the
    same phrase twice is one key (add). shared: its readings that are keys of
    their own (share_readings)."""
    def __init__(self, form, readings, history):
        self.form = form
        self.forms = [form]
        self.language = form.language
        self.readings = readings
        self.history = history
        self.support = self._support(form)
        self.shared = set()

    def _support(self, form):
        return form if self.history == [] else RE.Stage0Form(form, self.history)

    def add(self, form):
        """Another form with these readings; its support."""
        self.forms.append(form)
        return self._support(form)

    @property
    def attested_support(self):
        return set().union(*(form.attested_support for form in self.forms))

    def supports(self, n):
        """The support a reading of it that n parses give has of its forms,
        as RE.project_back gives a reading's: each form once a parse."""
        if self.history == []:
            return [form for form in self.forms for _ in range(n)]
        return [RE.Stage0Form(form, self.history) for form in self.forms for _ in range(n)]


def words_of(reading):
    """A reading's words: its correspondences between word boundaries."""
    found, word = [], []
    for c in reading:
        if c is RE.BOUNDARIES[' ']:
            found.append(tuple(word))
            word = []
        else:
            word.append(c)
    found.append(tuple(word))
    return tuple(found)


def reading_of_words(words):
    """words_of's reading."""
    reading = list(words[0])
    for word in words[1:]:
        reading.append(RE.BOUNDARIES[' '])
        reading += word
    return tuple(reading)


def share_readings(reconstructions, morph_breaks=None):
    """Put into reconstructions (RE.project_back's) each reading of a Phrase
    that another Phrase has too, or that is a key already, as a key with the
    support of all that have it, for create_sets to make of it what it would
    of any reading: a set if a phrase of another language has it, else a
    singleton. Each Phrase's shared are those readings, which its isolate
    leaves out (isolate_readings). morph_breaks (RE.Statistics') gets where a
    phrase marks the morph boundaries of each."""
    phrases = [key for key in reconstructions if isinstance(key, Phrase)]
    # (number of words, a reading of the first) -> [(phrase, product with it)]
    index = collections.defaultdict(list)
    for phrase in phrases:
        for product in phrase.readings.products:
            for first in product[0]:
                index[len(product), first].append((phrase, product))

    def giving(words):
        """[(each phrase with the reading of these words, how many of its
        parses give it)]: a phrase's products give none twice."""
        return [(phrase, math.prod(map(dict.__getitem__, product, words)))
                for phrase, product in index.get((len(words), words[0]), ())
                if all(map(dict.__contains__, product, words))]

    shared = {}                 # reading -> giving's
    for key in reconstructions:
        if not isinstance(key, Phrase) and RE.BOUNDARIES[' '] in key:
            found = giving(words_of(key))
            if found:
                shared[key] = found
    tried = set()               # (two products sharing several first readings are met in each)
    for bucket in index.values():
        for (a, mine), (b, theirs) in itertools.combinations(bucket, 2):
            if a is b or (id(mine), id(theirs)) in tried:
                continue
            tried.add((id(mine), id(theirs)))
            for words in itertools.product(*map(_common, mine, theirs)):
                reading = reading_of_words(words)
                if reading not in shared:
                    shared[reading] = giving(words)
    for reading, found in shared.items():
        words = words_of(reading)
        reconstructions[reading] += [form for phrase, n in found for form in phrase.supports(n)]
        for phrase, _ in found:
            phrase.shared.add(reading)
            breaks = phrase.readings.breaks_of(words) if morph_breaks is not None else ()
            for attested in phrase.attested_support if breaks else ():
                morph_breaks.setdefault((attested, reading), breaks)
    return reconstructions


def _common(word, their_word):
    return word.keys() & their_word.keys()


def readings_made(reconstructions):
    """How many readings reconstructions (share_readings') have: a Phrase's
    as many as are not keys of their own."""
    return sum(key.readings.count() - len(key.shared) if isinstance(key, Phrase) else 1
               for key in reconstructions)


# the reconstructions (a reading under a MEL) listed of a phrase's isolate,
# when all are asked for: TGTM C2023-09-14-ed pra ³wo ¹tʰjepɤ has 1,827,360
# (67,680 readings, each under 27 MELs), tang Xkoleː lase nio 85 million readings
PHRASE_RECONSTRUCTIONS_MADE = 2000000


class PhraseReadings:
    """An isolate's readings, a phrase's, word by word, as the Isolates pane
    shows them (isolate_readings, with words). words: for each word, (its
    text, its first readings as ProtoForms, how many it has), every
    combination of a reading of each word a reading of the phrase; mels: the
    MELs its readings are under, each under every one."""
    def __init__(self, words, mels):
        self.words = words
        self.mels = mels


def isolate_readings(language, singletons, limit, places, words=False):
    """The reconstructions of an isolate (RE.extract_isolates) with a Phrase
    among its singletons: its other singletons' first, then of each Phrase
    each reading but those that are keys of their own (Phrase.shared), word
    by word in order (places), under the MEL of each of the Phrase's
    singletons with its forms there as support; at most limit, or
    PHRASE_RECONSTRUCTIONS_MADE. With words, if each of its other
    singletons' reading is a Phrase's, word by word instead
    (PhraseReadings), limit of each word's. With limit, they are
    RE.Reconstructions, which make more when asked."""
    phrases = {}            # id(phrase) -> (phrase, its singletons)
    others = []
    for singleton in singletons:
        if isinstance(singleton[0], Phrase):
            phrases.setdefault(id(singleton[0]), (singleton[0], []))[1].append(singleton)
        else:
            others.append(singleton)

    def mel_order(m):
        return str(getattr(m, 'id', '') or '')
    # (singletons come in no fixed order)
    phrases = sorted(((phrase, sorted(under, key=lambda s: mel_order(s[3])))
                      for phrase, under in phrases.values()),
                     key=lambda found: str(found[0].support))

    def order(word):
        return sorted(word, key=lambda reading: tuple(map(places.__getitem__, reading)))
    texts = phrases[0][0].readings.words
    if words and all(len(product) == len(texts) for phrase, _ in phrases
                     for product in phrase.readings.products) \
            and all(any(s[0] in phrase.readings for phrase, _ in phrases) for s in others):
        each = [{} for _ in texts]      # a word's reading -> {id(phrase): its support}
        for phrase, _ in phrases:
            for product in phrase.readings.products:
                for found, word in zip(each, product):
                    for reading in word:
                        found.setdefault(reading, {})[id(phrase)] = phrase.support
        attested = phrases[0][1][0][2]

        def readings(found):
            ordered = order(found)

            def first(n):
                return [RE.ProtoForm(language, reading, tuple(found[reading].values()), attested,
                                     None) for reading in ordered[:n]]
            return first(None) if limit is None else RE.Reconstructions(first(limit), len(found),
                                                                        first)
        return PhraseReadings(
            [(text, readings(found), len(found)) for text, found in zip(texts, each)],
            sorted({id(s[3]): s[3] for s in singletons}.values(), key=mel_order))
    found = [RE.ProtoForm(language, *singleton)
             for singleton in RE._first_singletons(others, limit, places)]

    def made():
        for phrase, under in phrases:
            for product in phrase.readings.products:
                for combination in itertools.product(*map(order, product)):
                    reading = reading_of_words(combination)
                    if reading not in phrase.shared:
                        for singleton in under:
                            yield RE.ProtoForm(language, reading, *singleton[1:])
    most = limit if limit is not None else PHRASE_RECONSTRUCTIONS_MADE
    shown = found + list(itertools.islice(made(), max(most - len(found), 0)))
    if limit is None:
        return shown
    return RE.Reconstructions(shown, None, lambda n: isolate_readings(language, singletons, n,
                                                                     places))


def family_readings(phrases, place):
    """(reading, its morph boundaries, support) of each phrase kept word by
    word (phrases: [(Phrase, its support)]) that the families take
    (morphology.families) in place of every one: each reading of each word,
    the other words' the first (the shortest, then by place(c) of its
    correspondences), so that the phrase is in the family of each root its
    words have."""
    for phrase, support in phrases:
        readings = phrase.readings
        for product in readings.products:
            each = [sorted(word, key=lambda reading: (len(reading), tuple(map(place, reading))))
                    for word in product]
            firsts = [word[0] for word in each]
            for w, word in enumerate(each):
                for reading in word if w == 0 else word[1:]:
                    words = (*firsts[:w], reading, *firsts[w + 1:])
                    yield reading_of_words(words), readings.breaks_of(words), support
