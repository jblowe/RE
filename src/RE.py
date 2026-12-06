import heapq
import itertools
import math
import operator
import read
import regex as re
import os
import sys
import serialize
import collections
import dataclasses
import mel
import utils
import overlaps
import parse_failures
import merges as merge_decisions_module
import unicodedata
from functools import lru_cache
from copy import copy, deepcopy

class Debug:
    debug = False
    panini = False

# Maximum number of distinct failure reasons kept per form.
# When the true count exceeds this, a trailing "… and N more" entry is added.

class SyllableCanon:
    def __init__(self, sound_classes, syllable_regex, supra_segmentals, context_match_type,
                 raw_spec=None):
        self.sound_classes = sound_classes
        self.regex = re.compile(syllable_regex)
        self.supra_segmentals = supra_segmentals
        self.context_match_type = context_match_type
        self.apply_panini = True
        # Raw spec string as it appeared in (or will be written to) the XML
        # <spec> attribute — e.g. "U+0303" or "ˈ".  Preserved verbatim through
        # save/load cycles so the user's chosen notation is never altered.
        self.raw_spec = raw_spec

class Correspondence:
    def __init__(self, id, context, syllable_types, proto_form, daughter_forms):
        self.id = id
        # context is a tuple of left and right contexts
        self.context = context
        self.syllable_types = syllable_types
        self.proto_form = proto_form
        # daughter forms indexed by language
        self.daughter_forms = daughter_forms

    def __repr__(self):
        return f'<Correspondence({self.id}, {self.syllable_types}, {self.proto_form})>'
        #return f'{self.id}, {",".join(self.syllable_types)}, {self.proto_form}'

    # Show a brief summary of the correspondence.
    def brief_summary(self):
        context = context_as_string(self.context)
        if context != '':
            context = f'/ {context}'
        return f'Correspondence: {self.id}: ({", ".join(self.syllable_types)}) *{self.proto_form} {context}'

    def as_row(self, names):
        return [self.id, context_as_string(self.context),
                ','.join(self.syllable_types),
                self.proto_form] + \
                [', '.join(v) for v in (self.daughter_forms[name] for name in names)]

    def from_row(row, names):
        return Correspondence(
            row[0],
            read_context_from_string(row[1]),
            [x.strip() for x in row[2].split(',')], row[3],
            dict(zip(names, ([x.strip() for x in token.split(',')]
                             for token in row[4:]))))

# A rule is like a correspondence that only applies to a subset of
# languages. Absence of a rule implies nothing changes. There is also
# chronology with rules, as they can be applied in stages until we
# reach a 'stage 0' form which is then used to compare with other
# daughter languages via Correspondences. Thus, rules can almost be
# viewed as staged "synchronic" phonology. We ignore syllable types
# for now since we don't have a reprsentation for a syllable canon at
# each stage,
class Rule:
    def __init__(self, id, context, input, outcome, languages, stage):
        self.id = id
        # context is a tuple of left and right contexts
        self.context = context
        self.input = input
        self.outcome = outcome
        self.languages = languages
        self.stage = stage

    def __repr__(self):
        return f'<Rule({self.id}, {self.input}, {self.outcome}, {self.languages}, {self.stage})>'

    # Show a brief summary of the rule.
    def brief_summary(self):
        context = context_as_string(self.context)
        if context != '':
            context = f'/ {context}'
        return f'Rule: {self.id}: *{self.input} > {",".join(self.outcome)} {context} ({",".join(self.languages)})'

    def as_row(self):
        return [self.id,
                context_as_string(self.context),
                self.input,
                ', '.join(self.outcome),
                ', '.join(self.languages),
                str(self.stage)]

    def from_row(row):
        """A rule from a row of the Rules table (see as_row). A blank
        stage is stage 1."""
        stage = row[5].strip()
        try:
            stage = int(stage) if stage else 1
        except ValueError:
            raise ValueError(f'Rule {row[0] or "(no RID)"}: the stage must be a '
                             f'whole number, not "{stage}".') from None
        return Rule(
            row[0],
            read_context_from_string(row[1]),
            row[2].strip(),
            [x.strip() for x in row[3].split(',')],
            [x.strip() for x in row[4].split(',')],
            stage)

class Lexicon:
    def __init__(self, language, forms, statistics=None):
        self.language = language
        self.forms = forms
        self.statistics = statistics

    # Finalize the statistics object if there is one.
    def finalize_statistics(self, params):
        correspondence_index = {c: set() for c in params.table.correspondences}
        rule_index = {r: set() for r in params.table.rules}
        # Create an index of correspondences to ProtoForms using the
        # correspondence.
        for form in self.forms:
            for correspondence in form.correspondences:
                if correspondence in correspondence_index:   # not a Boundary
                    correspondence_index[correspondence].add(form)
        # Create an index of rules to ProtoForms using the
        # rule.
        for form in self.forms:
            for support in form.supporting_forms:
                if isinstance(support, Stage0Form):
                    for (glyphs, applied_rules) in support.history:
                        for applied_rule in applied_rules:
                            rule_index[applied_rule].add(form)
        self.statistics.correspondence_index = correspondence_index
        self.statistics.rule_index = rule_index
        # and of exceptions to the ProtoForms a form parsed as its
        # exception's alternative supports
        quirks = params.table.quirks
        exception_index = {q: set() for q in quirks.values()}
        for form in self.forms:
            for support in form.supporting_forms:
                if isinstance(support, Stage0Form):
                    support = support.modern
                if isinstance(support, QuirkyForm):
                    actual = support.actual
                    quirk = quirks.get((actual.language, actual.glyphs, actual.gloss))
                    if quirk in exception_index:
                        exception_index[quirk].add(form)
        self.statistics.exception_index = exception_index
        # and of morphs to the ProtoForms that have them in an analysis
        morphs = getattr(params, 'morphology', None)
        self.statistics.morph_index = {}
        if morphs is not None:
            import morphology       # it imports RE
            self.statistics.morph_index = morphology.morph_index(
                morphs, self.forms, getattr(self.statistics, 'morph_breaks', None),
                params.syllable_canon.supra_segmentals if params.syllable_canon else ())
        # Find just how many attested reflexes there are.
        reflexes = set()
        for form in self.forms:
            reflexes |= form.attested_support
        reflex_count = len(reflexes)
        self.statistics.add_note(f'{reflex_count} attested reflexes in sets')
        self.statistics.add_stat('reflexes_in_sets', reflex_count)
        return self

    def __eq__(self, other):
        if not isinstance(other, Lexicon):
            return NotImplemented
        return (self.language == other.language and
                set(self.forms) == set(other.forms))

    # Given a lexicon and a set of quirks, return a list of forms
    # marked to use the exceptional form for parsing.
    def quirky_forms(self, quirks):
        quirky_forms = []
        for form in self.forms:
            quirk = quirks.get((form.language, form.glyphs, form.gloss))
            if quirk:
                quirky_forms.append(QuirkyForm(quirk.alternative, form))
        return quirky_forms

    # Given a lexicon and a set of fuzzy rules, return a list of
    # forms, some of which are marked as fuzzied, and a Counter of
    # how many times each from-string was substituted in the lexicon's
    # forms (keyed by (language, from_string); a rule that fires twice in
    # one form counts twice). This is what the Fuzzy tab shows: it counts
    # substitutions in the input, whether or not the fuzzied form goes on
    # to parse or to be in a cognate set.
    def fuzzied_forms(self, fuzzy):
        usage = collections.Counter()
        specific_mapping = {representative: target
                            for ((language1, representative), target) in fuzzy.items()
                            if self.language == language1}
        fuzzied_forms = []
        fuzzied_count = 0
        for form in self.forms:
            fuzzied_glyphs = fuzzy_string(specific_mapping, form.glyphs)
            if fuzzied_glyphs != form.glyphs:
                fuzzy_form = FuzzyForm(fuzzied_glyphs, form)
                fuzzied_forms.append(fuzzy_form)
                fuzzied_count += 1
                # Count the substitutions made in this form. Re-walk the
                # string the way fuzzy_string does (fuzzy_string itself
                # doesn't track because it has no language context).
                s = form.glyphs
                while s:
                    best_initial, best_len = None, 0
                    for initial in specific_mapping:
                        if s.startswith(initial) and len(initial) > best_len:
                            best_initial, best_len = initial, len(initial)
                    if best_initial:
                        usage[(self.language, best_initial)] += 1
                        s = s[best_len:]
                    else:
                        s = s[1:]
        return fuzzied_forms, fuzzied_count, usage

# a 'quirk' is the internal name by which we refer to 'exceptions'
# to avoid collisions, code or conceptual, with python components
# it is an distinct object in which the user can store info about
# exceptions to regular reconstruction for which a story can be told.
#
# type is the kind of story, in the linguist's words (morphology,
# borrowing, contamination, ...), so exceptions can be counted by kind;
# blank when not given.
class Quirk:
    def __init__(self, id, source_id, language, form, gloss, alternative, slot, value, notes,
                 type=''):
        self.id = id
        self.source_id = source_id
        self.language = language
        self.form = form
        self.gloss = gloss
        self.alternative = alternative
        self.slot = slot
        self.value = value
        self.notes = notes
        self.type = type

    def __repr__(self):
        return f'<Quirk({self.id}, {self.source_id}, {self.language}, {self.form}, {self.gloss}, {self.alternative}, {self.slot}, {self.value}, {" ".join(self.notes)}, {self.type})>'

    def brief_summary(self):
        """As the table index names it: 'Exception: pl skrzydło (wing) →
        ‡krzydło (morphology)', the form expected after the ‡."""
        gloss = f' ({self.gloss})' if self.gloss else ''
        kind = f' ({self.type})' if self.type else ''
        return f'Exception: {self.language} {self.form}{gloss} → ‡{self.alternative}{kind}'

    def as_row(self):
        return [self.language,
                self.form,
                self.gloss,
                self.alternative,
                self.type,
                # HACK.
                self.notes[0] if self.notes else '']

    def from_row(row):
        return Quirk('', '', row[0], row[1], row[2], row[3], '', '', [row[5]],
                     type=row[4].strip())

def exception_types_note(quirks):
    """'exceptions by type: borrowing 1, morphology 16, untyped 2'."""
    counts = collections.Counter(quirk.type or 'untyped' for quirk in quirks)
    return 'exceptions by type: ' + ', '.join(
        f'{kind} {n}' for kind, n in sorted(counts.items()))

def correspondences_as_proto_form_string(cs):
    return ''.join(c.proto_form for c in cs)

def correspondences_as_ids(cs):
    return ' '.join('%4s' % c.id for c in cs)

def syllable_structure(cs):
    return ''.join(pretty_join(c.syllable_types) for c in cs)

def pretty_join(c):
    if len(c) > 1:
        return f'({",".join(c)})'
    else:
        return c[0]

def context_as_string(context):
    return ('' if context == (None, None) else
            ','.join(context[0] or '') + '_'
            + ','.join(context[1] or ''))

def read_context_from_string(string):
    if string == '':
        return (None, None)
    if '_' not in string:
        raise Exception(f'Context missing _ divider: {string}')
    return tuple(None if x == '' else
                  [y.strip() for y in x.split(',')]
                  for x in string.replace('/', '').split('_'))

# Apply fuzzy substitution rules (longest-match, greedy) to a string.
# mapping: dict of {from_string: to_string}.  No usage tracking.
def fuzzy_string(mapping, string):
    if not string:
        return ''
    new_string = []
    while string:
        best_initial, best_target, best_len = None, None, 0
        for initial, target in mapping.items():
            if string.startswith(initial) and len(initial) > best_len:
                best_initial, best_target, best_len = initial, target, len(initial)
        if best_initial:
            new_string.append(best_target)
            string = string[best_len:]
        else:
            new_string.append(string[0])
            string = string[1:]
    return ''.join(new_string)

# build a map from tokens to lists of correspondences containing the
# token key.  The tokens are the ToC's own values, exactly as written:
# fuzzying is applied to the input lexicon (see Lexicon.fuzzied_forms), never
# to the table, which is the target of the fuzzying.
# also return all possible token lengths, sorted
def partition_correspondences(correspondences, accessor):
    partitions = collections.defaultdict(list)
    for c in correspondences:
        for token in accessor(c):
            # Ignore the empty cell, else it would be treated as a
            # zero rule.
            if token == '':
                break
            partitions[token].append(c)
    non_empty = [k for k in partitions if k != '']
    token_lengths = sorted(set(len(k) for k in non_empty)) if non_empty else []
    return partitions, token_lengths

# imperative interface
class TableOfCorrespondences:
    initial_marker = Correspondence('', (None, None), '', '$', [])

    def __init__(self, daughter_languages):
        self.correspondences = []
        self.rules = []
        # Quirk objects are keyed by (language, glyphs, gloss)
        self.quirks = dict()
        # All languages present in the table (not necessarily
        # processed by upstream).
        self.daughter_languages = daughter_languages

    def add_correspondence(self, correspondence):
        self.correspondences.append(correspondence)

    def add_rule(self, rule):
        self.rules.append(rule)

    def add_quirk(self, quirk):
        self.quirks[(quirk.language, quirk.form, quirk.gloss)] = quirk

    def correspondence_header_row(self):
        return ['ID', 'Context', 'Slot', '*'] + self.daughter_languages

    def rule_header_row(self):
        return ['RID', 'Context', 'Input', 'Outcome', 'Languages', 'Stage']

    def quirks_header_row(self):
        return ['Language', 'Form', 'Gloss', 'Alternative', 'Type', 'Notes']

    # The CSV files File > Export writes (tab-separated); the import also
    # reads comma- or semicolon-separated ones, as spreadsheets save them.
    def correspondences_from_csv(self, filename):
        self.correspondences = []
        header, rows = read.read_csv_table(filename)
        # element of redundancy here, but we can't assume order
        self.daughter_languages = [x.strip() for x in header[4:]]
        for row in rows:
            self.add_correspondence(Correspondence.from_row(row, self.daughter_languages))

    def rules_from_csv(self, filename):
        self.rules = []
        _, rows = read.read_csv_table(filename, columns=len(self.rule_header_row()))
        for row in rows:
            self.add_rule(Rule.from_row(row))

    def quirks_from_csv(self, filename):
        self.quirks = dict()
        header, rows = read.read_csv_table(filename, columns=len(self.quirks_header_row()))
        # a file exported before exceptions had a Type has Notes where Type is now
        has_type = 'type' in (x.strip().lower() for x in header)
        for row in rows:
            if not has_type:
                row = row[:4] + [''] + row[4:]
            self.add_quirk(Quirk.from_row(row))

    def rule_view(self):
        # make a rule view of the form
        # |Rule|Type|*|Outcome|Context|Language(s)
        partitions, lengths = partition_correspondences(self.correspondences,
                                                        lambda c: c.proto_form)

        def outcomes(c):
            outcomes = collections.defaultdict(list)
            for lang, forms in c.daughter_forms.items():
                for form in forms:
                    outcomes[form].append(lang)
            return outcomes

        return [[c.id, c.syllable_types, c.proto_form,
                 outcome, c.context, langs]
                for token, cs in partitions.items()
                for c in cs
                for outcome, langs in outcomes(c).items()]

class Parameters:
    # morphology: the table's morphology.Morphology, or None
    def __init__(self, table, syllable_canon, proto_language_name, mels, fuzzy,
                 morphology=None):
        self.table = table
        self.syllable_canon = syllable_canon
        self.proto_language_name = proto_language_name
        self.mels = mels
        self.fuzzy = fuzzy
        self.morphology = morphology

    def serialize(self, filename):
        serialize.serialize_correspondence_file(filename, self)

class Form:
    def __init__(self, language, glyphs):
        self.language = language
        self.glyphs = glyphs

    def __str__(self):
        return f'{self.language} {self.glyphs}'

class ModernForm(Form):
    def __init__(self, language, glyphs, gloss, id):
        super().__init__(language, glyphs)
        self.gloss = unicodedata.normalize('NFC', gloss) if gloss else gloss
        self.id = id
        self.attested_support = frozenset([self])
        self.failure_reasons     = None  # deepest dead-ends only (for Failures table)
        self.all_failure_reasons = None  # all depths {pos: [reasons]} (for Interactive)
        self.failure_whys        = None  # the deepest as facts (parse_failures.Failure, for REgtk)

    def __str__(self):
        return f'{super().__str__()}\t{self.gloss}\t{self.id}'

    # Two modern forms are considered equal if their meaning, glyphs,
    # and language.
    def __eq__(self, other):
        if not isinstance(other, ModernForm):
            return NotImplemented
        return (self.language == other.language and
                self.gloss == other.gloss and
                self.glyphs == other.glyphs)

    def __hash__(self):
        return hash((self.language, self.gloss, self.glyphs))

    # attested_support holds the form itself, so pickle (checkpoints) and
    # deepcopy must make the form from its arguments, hashable, before they
    # restore its attributes; by default they would put it in that frozenset,
    # hashing it, before language, gloss and glyphs were set.
    def __reduce__(self):
        return (type(self), (self.language, self.glyphs, self.gloss, self.id),
                self.__dict__)

class Stage0Form(Form):
    def __init__(self, form, history):
        glyphs = history[0][0]
        super().__init__(form.language, glyphs)
        self.modern = form
        self.gloss = form.gloss
        self.history = history
        self.attested_support = form.attested_support

    def __str__(self):
        return f'{"proto-" + self.language} *{self.glyphs}\t{self.gloss}'

class ProtoForm(Form):
    # Set only on the ProtoForms of a set made by merging overlapping sets
    # (merges.apply_merges). supporting_forms is then the whole merged set;
    # own_support is the part of it this reconstruction actually derives.
    own_support = None
    merge_id = None           # the id of the merge decision that made the set
    merged_mels = ()          # the MELs of the sets that were merged

    def __init__(self, language, correspondences, supporting_forms,
                 attested_support, mel,
                 sort_key=lambda form: (form.language, form.glyphs)):
        super().__init__(language,
                         correspondences_as_proto_form_string(
                             correspondences))
        self.correspondences = correspondences
        self.supporting_forms = supporting_forms
        self.attested_support = attested_support
        self.mel = mel
        self.sort_key = sort_key

    def __str__(self):
        return f'{self.language} *{self.glyphs} = {correspondences_as_ids(self.correspondences)} {syllable_structure(self.correspondences)}'

    def sorted_supporting_forms(self):
        return sorted(self.supporting_forms, key=self.sort_key)

# An alternate form is some kind of form which feeds some other string
# of glyphs into the regular sound change apparatus but otherwise
# should be noted as coming from some original form from the data.
class AlternateForm(Form):
    def __init__(self, glyphs, actual):
        self.glyphs = glyphs
        self.language = actual.language
        self.actual = actual
        self.gloss = actual.gloss
        self.attested_support = actual.attested_support

    def __str__(self):
        return 'An alternate form for {self.actual}'

# A quirky form is an unattested form we expect with a given
# hypothesis but for one reason or the other is not what is actually
# observed.
class QuirkyForm(AlternateForm):
    def __init__(self, glyphs, actual):
        super().__init__(glyphs, actual)

    def __str__(self):
        return f'!! {str(self.actual)} (expected ‡{self.glyphs})'

# A fuzzy form is an alternate form which has applied some
# phonological fuzziness rules.
class FuzzyForm(AlternateForm):
    def __init__(self, glyphs, actual):
        super().__init__(glyphs, actual)

    def __str__(self):
        return f'{str(self.actual)} (fuzzied to {self.glyphs})'

class WordReadings:
    """A phrase's readings word by word, for a phrase is read a word at a
    time and every combination of its words' readings is one of it: tang
    Xkoleː lase nio has 1,040 × 224 × 367, 85 million, too many to make
    (project_back, with words). products: each a tuple of one {reading:
    how many parses give it} per word, every combination of a reading of
    each word of one product a reading of the phrase, no two products
    giving the same one (most phrases have one: see without); words: the
    phrase's words, as they were parsed; breaks: of each word,
    {reading: where its morph boundaries are}, of those the form marks some
    in (see without_morph_boundaries); leaning: whether a word may lean on
    another (a morph standing as a word: make_tokenizer's fitting), so
    that the canon judges the words together."""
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

    def without(self, others):
        """These readings but those of others (WordReadings): a form
        fuzzying changed is not given again fuzzied a reading it gives as
        it is (project_back)."""
        products = self.products
        for other in others:
            if len(other.words) == len(self.words):
                for theirs in other.products:
                    products = [rest for mine in products for rest in _less(mine, theirs)]
        return WordReadings(products, self.words, self.breaks, self.leaning)

def _less(mine, theirs):
    """The readings of product mine but those of product theirs, as
    products giving no reading twice: those whose first word's reading
    theirs has not; of the rest, those whose second's it has not; and so on."""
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
    """A phrase's readings, kept word by word (WordReadings): in a run's
    reconstructions (project_back, with words), a key in place of each of
    them, their support the form's, wrapped as its readings' would be
    (support). The readings a phrase of another language shares with it
    are in the reconstructions too, as any reading is
    (share_phrase_readings); a Phrase is a singleton (create_sets) for its
    isolate to show (extract_isolates). forms: those spelt alike, of one
    language, each with the same readings, for the same phrase twice is no
    set (add)."""
    def __init__(self, form, readings, history):
        self.form = form
        self.forms = [form]
        self.language = form.language
        self.readings = readings
        self.history = history
        self.support = self._support(form)

    def _support(self, form):
        return form if self.history == [] else Stage0Form(form, self.history)

    def add(self, form):
        """Another form with these readings; its support."""
        self.forms.append(form)
        return self._support(form)

    @property
    def attested_support(self):
        return set().union(*(form.attested_support for form in self.forms))

    def supports(self, n):
        """What a reading of it that n parses give has as support from its
        forms, as project_back's commit_parses would put it."""
        if self.history == []:
            return [form for form in self.forms for _ in range(n)]
        return [Stage0Form(form, self.history) for form in self.forms for _ in range(n)]

class ProjectSettings:
    def __init__(self, directory_path, mel_filename, attested, proto_languages,
                 target, upstream, downstream, other, fuzzy_filename=None,
                 context_match_type=None, merges_filename=None, columns=None):
        self.mel_filename = (os.path.join(directory_path,
                                          mel_filename)
                             if mel_filename else None)
        self.directory_path = directory_path
        self.attested = attested
        self.proto_languages = proto_languages
        self.upstream_target = target
        self.upstream = upstream
        self.downstream = downstream
        self.other = other
        self.fuzzy_filename = (os.path.join(directory_path,
                                            fuzzy_filename)
                               if fuzzy_filename else None)
        self.context_match_type = context_match_type
        # PROJECT.merges.xml, when there is one: decisions to merge overlapping
        # cognate sets (see merges.py).
        self.merges_filename = (os.path.join(directory_path, merges_filename)
                                if merges_filename else None)
        # {language: the language whose column of its table it reads}, where
        # not its own (see proto_tables.borrow_columns)
        self.columns = dict(columns or {})

class Statistics:
    def __init__(self):
        self.failed_parses = []
        self.singleton_support = []
        self.summary_stats = {}
        self.language_stats = {}
        self.correspondences_used_in_recons = collections.Counter()
        self.correspondences_used_in_sets = collections.Counter()
        # (language, from_string) → number of times that fuzzy rule was
        # substituted in the input forms of the lexicons this level processed
        # (a rule that fires twice in one form counts twice), whether or not
        # the fuzzied form parsed or ended up in a cognate set. Filled in by
        # project_back; upstream_tree sums the levels.
        self.fuzzy_usage = collections.Counter()
        # proto-language name → {'rows': Counter(corr id),
        #                        'cells': Counter((corr id, language)),
        #                        'segs': Counter((corr id, language, seg index))}
        # counting reflexes in cognate sets (see tally_set_usage).
        self.toc_usage = {}
        # reflexes in cognate sets whose parse could not be re-aligned to
        # their glyphs (should always be 0; reported in the run notes).
        self.alignment_failures = 0
        # Overlapping-cognate-set figures (overlaps.Overlaps.metrics); filled in
        # by upstream() once the final sets are known.
        self.overlap = None
        # One entry per merge decision: {'id', 'status', 'parts', 'found'}
        # (merges.apply_merges); empty when the project has none.
        self.merge_report = []
        # quirk id → {'seen': N, 'reconstructed': N}, counting only the
        # alternative (QuirkyForm) outcome, never the raw attested original.
        self.quirk_usage = collections.defaultdict(lambda: {'seen': 0, 'reconstructed': 0})
        self.quirk_labels = {}   # quirk id → 'lg lx (gl) -> alternative', for display
        # (attested form, reconstruction) → where the form marks morph
        # boundaries in it (see without_morph_boundaries)
        self.morph_breaks = {}
        self.notes = []
        self.debug_notes = []

    def add_note(self, note):
        print(note)
        self.notes.append(note)

    def add_stat(self, stat, value):
        self.summary_stats[stat] = value

    def add_debug_note(self, note):
        # print(note)
        self.debug_notes.append(note)

# A context element may name a boundary (see BOUNDARY_SYMBOLS) next to the
# segment it conditions: '-' a morph boundary, '=' a clitic boundary. In a
# left context 'X-' is X and then a morph boundary, in a right context '-X'
# a morph boundary and then X; '-' alone is any morph boundary. X, a segment
# or a class, is seen past the boundary. An element that names none sees
# through a morph boundary, as it always has.
CONTEXT_BOUNDARIES = ('-', '=')

def split_boundary(element, side):
    """(the boundary element names next to the segment it conditions, or
    None; the rest of it): side 0 for a left context ('X-'), 1 for a right
    one ('-X')."""
    if side == 0 and element[-1:] in CONTEXT_BOUNDARIES:
        return element[-1], element[:-1]
    if side == 1 and element[:1] in CONTEXT_BOUNDARIES:
        return element[0], element[1:]
    return None, element

def join_boundary(boundary, rest, side):
    if boundary is None:
        return rest
    return rest + boundary if side == 0 else boundary + rest

def expanded_contexts(rule, i, sound_classes):
    contexts = set()
    if rule.context[i] is None:
        return None
    for context in rule.context[i]:
        boundary, rest = split_boundary(context, i)
        if rest in sound_classes:
            contexts.update(join_boundary(boundary, member, i) for member in sound_classes[rest])
        else:
            contexts.add(context)
    return contexts

# Statically compute which correspondences can actually follow from
# others based on context. This is also a good place to implement
# Panini's principle: more specific rules should block more general
# rules from applying, where specificity refers to applicable
# context. In order to implement Panini's principle for double-sided
# contexts, we compute an auxiliary table mapping (c, nextc) to a
# function blocked_given, where blocked_given is a function that takes
# the last correspondence parsed and the slot c was parsed in, and checks
# whether the transition to nextc from the current correspondence c is
# blocked given those. (A row blocks another only in the slots they
# share, so a block may also depend on the slot alone.)
#
# The end of the word is not a correspondence, so a correspondence that
# Panini's principle keeps from ending the word is recorded in the same
# table under (c, WORD_END): a function of the correspondence parsed before
# c and of c's slot that says whether c may not be the last one.
class _WordEnd:
    def __repr__(self):
        return 'WORD_END'

WORD_END = _WordEnd()

# Boundaries a form may mark, after the Leipzig glossing rules: '-' between
# morphs, '=' before a clitic, a space between words. The tokenizer reads
# them as it reads correspondences, but they are no sound:
#
# - a morph boundary is transparent: contexts and the syllable canon see
#   through it, and it is taken out of the reconstruction again
#   (without_morph_boundaries), so krát-k-ý and krátký reconstruct alike;
#   where it was is kept, for the morphology (data wins over inference).
# - a clitic or word boundary ends a phonological word: the word before
#   it must be able to end there, as at the end of the form, and the
#   syllable canon starts again after it. It stays in the reconstruction
#   (*smijati sę), so a phrase is only cognate with a phrase.
BOUNDARY_SYMBOLS = {'-': 'morph', '=': 'clitic', ' ': 'word'}

class _SameInEveryLanguage(dict):
    def __init__(self, symbol):
        super().__init__()
        self.symbol = symbol

    def __missing__(self, language):
        return [self.symbol]

class Boundary(Correspondence):
    def __init__(self, symbol):
        super().__init__({' ': '#'}.get(symbol, symbol), (None, None), [''], symbol,
                         _SameInEveryLanguage(symbol))
        self.kind = BOUNDARY_SYMBOLS[symbol]
        self.expanded_context = (None, None)

    def __repr__(self):
        return f'<Boundary({self.proto_form!r})>'

    # one object a symbol, also after a checkpoint is read back
    def __reduce__(self):
        return (boundary, (self.proto_form,))

BOUNDARIES = {symbol: Boundary(symbol) for symbol in BOUNDARY_SYMBOLS}

def boundary(symbol):
    return BOUNDARIES[symbol]

def boundary_text(glyphs):
    """glyphs as they are parsed: one space between words, none around."""
    return ' '.join(glyphs.split())

def without_morph_boundaries(cs):
    """(cs without its morph boundaries, the places they were): a place is
    the number of correspondences before it, e.g. (5,) for kratŭk-ŭjĭ."""
    kept, breaks = [], []
    for c in cs:
        if isinstance(c, Boundary) and c.kind == 'morph':
            if kept and (not breaks or breaks[-1] != len(kept)):
                breaks.append(len(kept))
        else:
            kept.append(c)
    breaks = tuple(b for b in breaks if b < len(kept))
    return tuple(kept), breaks

def parsing_correspondences(parameters):
    """The correspondences forms are parsed by: the table's, and one for
    each morph of its morphology with listed reflexes (morphology.Listed,
    morphology.Innovation for one with no proto-form), matched whole where
    the morph canon can place it."""
    morphology = getattr(parameters, 'morphology', None)
    if morphology is None:
        return parameters.table.correspondences
    listed = morphology.listed_correspondences(parameters.table.correspondences)
    return parameters.table.correspondences + listed if listed else parameters.table.correspondences

def seen_by_context(c, side):
    """What the context of c's neighbour sees of c, in a table matched by
    constituents (side -1: c's end, seen from its right; 0: its start, seen
    from its left): its proto-form, but for a listed morph
    (morphology.Listed) the proto-segment at that edge, as sound change
    sees through a morph boundary (*dobr-ŭjĭ: the r before a back ŭ),
    unless the morph is opaque, when it is its whole proto-form, which a
    context naming a class of segments does not match."""
    pieces = getattr(c, 'pieces', None)
    if pieces and not getattr(c, 'opaque', False):
        return pieces[side]
    return c.proto_form


def glyphs_context_matches(c, context, side):
    """Whether a context written in glyphs matches c's proto-form at that
    edge (side -1: its end; 0: its start); an opaque listed morph's only as
    a whole (see seen_by_context)."""
    if getattr(c, 'opaque', False):
        return c.proto_form == context
    return c.proto_form.endswith(context) if side == -1 else c.proto_form.startswith(context)


NO_BOUNDARIES = (frozenset(), frozenset())

def boundary_context(c):
    """(left, right): the elements of c's context that name a boundary
    (see CONTEXT_BOUNDARIES), as (symbol, rest) pairs; next_correspondence_map
    takes them out of c.expanded_context."""
    return getattr(c, 'boundary_context', NO_BOUNDARIES)

def _take_boundaries(c, side):
    expanded = c.expanded_context[side]
    if not expanded:
        return frozenset()
    named = frozenset(split_boundary(e, side) for e in expanded
                      if split_boundary(e, side)[0] is not None)
    if named:
        for symbol, rest in named:
            if symbol == '=' and rest:
                raise ValueError(
                    f'{c.id}: "{join_boundary(symbol, rest, side)}" in a context: in a '
                    f'correspondence, a clitic boundary stands alone ("=")')
        plain = {e for e in expanded if split_boundary(e, side)[0] is None}
        c.expanded_context = ((plain, c.expanded_context[1]) if side == 0
                              else (c.expanded_context[0], plain))
    return named

class NextMap(collections.defaultdict):
    """next_correspondence_map's {c: the correspondences that may follow c},
    with across: {(c, nextc): the boundary, '-' or '=', that nextc may
    follow c across only}, by a context that names it; and narrowed:
    {(c, nextc): the slots nextc may take after c}, where Panini's
    principle blocks it in its others only."""
    def __init__(self, default_factory=set, across=None, narrowed=None):
        super().__init__(default_factory)
        self.across = across if across is not None else {}
        self.narrowed = narrowed if narrowed is not None else {}

    def __reduce__(self):
        return (NextMap, (self.default_factory, self.across, self.narrowed),
                None, None, iter(self.items()))

def next_correspondence_map(parameters):
    regex = parameters.syllable_canon.regex
    sound_classes = parameters.syllable_canon.sound_classes
    correspondences = parsing_correspondences(parameters)
    supra_segmentals = parameters.syllable_canon.supra_segmentals
    context_match_type = parameters.syllable_canon.context_match_type

    # expand out the cover class abbreviations; the elements that name a
    # boundary are kept apart (boundary_context)
    named_boundaries = False
    for correspondence in correspondences:
        correspondence.expanded_context = (
            expanded_contexts(correspondence, 0, sound_classes),
            expanded_contexts(correspondence, 1, sound_classes))
        correspondence.boundary_context = (_take_boundaries(correspondence, 0),
                                           _take_boundaries(correspondence, 1))
        named_boundaries = named_boundaries or any(correspondence.boundary_context)

    def matches_this_left_context(c, last):
        return (c.context[0] is None or
                (any(glyphs_context_matches(last, context, -1)
                     for context in c.expanded_context[0])
                 if context_match_type == 'glyphs' else
                 seen_by_context(last, -1) in c.expanded_context[0]))

    def matches_last_right_context(c, last, bypass_supra=True):
        # implements bypassing of suprasegmentals the other way
        if bypass_supra:
            if c.proto_form in supra_segmentals:
                return True
        return (last.context[1] is None or
                (any(glyphs_context_matches(c, context, 0)
                     for context in last.expanded_context[1])
                 if context_match_type == 'glyphs' else
                 seen_by_context(c, 0) in last.expanded_context[1]))

    def matches_context(c, last, bypass_supra=True):
        return (matches_this_left_context(c, last) and
                matches_last_right_context(c, last, bypass_supra=bypass_supra))

    def more_specific_left_context(c1, c2):
        if c1.context[0] is None:
            return False
        if c2.context[0] is None:
            return True
        return c1.expanded_context[0] < c2.expanded_context[0]

    def more_specific_right_context(c1, c2):
        if c1.context[1] is None:
            return False
        if c2.context[1] is None:
            return True
        return c1.expanded_context[1] < c2.expanded_context[1]

    def shared_slots(c, c2):
        """The slots of c that c2 has too: where c2 could stand in c's place
        (see the Panini section below)."""
        return frozenset(c.syllable_types) & frozenset(c2.syllable_types)

    def make_blocked_given(clauses, c):
        """blocked_given for c, from clauses (c2, slots): blocked when c was
        parsed in one of slots and, for a c2, the correspondence parsed before
        c (last) is one c2's left context matches; for None, whatever it is.
        A function of last and of the slot c was parsed in."""
        every_slot = frozenset(c.syllable_types)
        clauses = tuple((c2, None if slots >= every_slot else slots) for c2, slots in clauses)
        return lambda last, slot: any(
            (slots is None or slot in slots) and
            (c2 is None or (last is not None and matches_this_left_context(c2, last)))
            for c2, slots in clauses)

    def seen_past_boundary(rest, c, side):
        """Whether c, across a boundary, is what a context element that
        names it wants: rest, or anything for none."""
        if not rest:
            return True
        if context_match_type == 'glyphs':
            return glyphs_context_matches(c, rest, side)
        return seen_by_context(c, side) == rest

    def boundary_between(nextc, c):
        """The boundary ('-' or '=') nextc may follow c across, though not
        without it, by a context that names it; or None."""
        left, right = boundary_context(nextc)[0], boundary_context(c)[1]
        if not left and not right:
            return None
        if c is parameters.table.initial_marker:      # the start, or after a clitic boundary
            return '=' if ('=', '') in left else None
        left_met = matches_this_left_context(nextc, c) or any(
            symbol == '-' and seen_past_boundary(rest, c, -1) for symbol, rest in left)
        right_met = matches_last_right_context(nextc, c) or any(
            symbol == '-' and seen_past_boundary(rest, nextc, 0) for symbol, rest in right)
        return '-' if left_met and right_met else None

    next_map = NextMap()
    across = next_map.across
    for c in [parameters.table.initial_marker] + correspondences:
        for nextc in correspondences:
            if matches_context(nextc, c):
                next_map[c].add(nextc)
            elif named_boundaries:
                symbol = boundary_between(nextc, c)
                if symbol:
                    next_map[c].add(nextc)
                    across[(c, nextc)] = symbol

    blocked_given_map = {}

    if not parameters.syllable_canon.apply_panini:
        return next_map, blocked_given_map

    # Apply Panini's principle by removing correspondence transitions
    # which are blocked by another possible transition with a more
    # specific context. For correspondences with one-sided contexts
    # which unconditionally block more general rules, we can directly
    # remove the correspondence transition. For correspondences with
    # double-sided contexts, more general rules may in general only be
    # conditionally blocked, so we have to build a function which
    # checks if the transition should be blocked given a parse state
    # (in this case, the correspondence parsed before the
    # correspondence with the double-sided context).
    #
    # The start of the word (the initial marker, whose proto-form is $)
    # is included, so that a correspondence for $_ blocks a more general
    # one word-initially.
    #
    # Only a correspondence with the same proto-form and a context on the
    # relevant side can block another, so the candidates are looked up by
    # proto-form instead of trying every pair: with no such candidates
    # (e.g. a large generated table with no contexts) the loops cost next
    # to nothing, rather than growing with the cube of the table's size.
    #
    # The principle orders the rows of the table. A morph's listed reflexes
    # (morphology.Listed) are no row: matched whole where the morph canon
    # places the morph, they neither block a row nor are blocked by one.
    # (NOM *i, listed in y only and so final only, _#, would else keep the
    # regular *i from ending a word in every language.)
    #
    # A row blocks another only where it could stand itself: in the slots
    # of the syllable canon the two share (shared_slots). HALE73's *o / _p,
    # in slot V only (a vowel before a final), blocks the context-free *o of
    # slots R, V where *o is a V before a final p, but not where it is an R,
    # a whole rhyme, before the onset p of *-pa: *ᴮblo-pa is the general
    # row's. Two rows with no slot in common block nothing. Where the
    # blocker has every slot of the other, the transition goes, as it
    # always has; where it has only some, the transition stays, with the
    # slots it is blocked in: those the next correspondence may not take
    # after c (next_map.narrowed) or those c may not have been parsed in
    # (a clause of the blocked_given function, which the tokenizer asks
    # with the slot it parsed c in).
    rows = parameters.table.correspondences
    listed = frozenset(correspondences[len(rows):])
    with_left_context = collections.defaultdict(list)
    with_right_context = collections.defaultdict(list)
    for c2 in rows:
        if c2.context[0] is not None:
            with_left_context[c2.proto_form].append(c2)
        if c2.context[1] is not None:
            with_right_context[c2.proto_form].append(c2)
    def in_slots(slots, c):
        """For Debug.panini: where c is blocked, if not in every slot."""
        return '' if slots >= frozenset(c.syllable_types) else f" in slot {','.join(sorted(slots))}"

    # (c, nextc) -> the slots nextc is blocked in after c
    next_blocked = collections.defaultdict(frozenset)
    # (c, nextc) -> [(c2, the slots c is blocked in before nextc)]: c2 None
    # unconditionally, else when what is before c is left of c2
    before_blocked = collections.defaultdict(list)
    for c in [parameters.table.initial_marker] + correspondences:
        nextcs_ = list(next_map[c])
        nextcs_set = set(nextcs_)
        for nextc1 in nextcs_:
            if nextc1 in listed:
                continue
            # more_specific_left_context(nextc2, nextc1) needs a left
            # context on nextc2
            for nextc2 in with_left_context[nextc1.proto_form]:
                if nextc2 not in nextcs_set or (c, nextc2) in across:
                    continue
                if (nextc1 != nextc2) and (nextc1.proto_form == nextc2.proto_form):
                    # The possible rules matching the context Y_R of
                    # the form X / Y_R unconditionally blocks all
                    # rules X / Z_R where Y is more specific than Z.
                    if (more_specific_left_context(nextc2, nextc1) and
                        nextc2.expanded_context[1] == nextc1.expanded_context[1]):
                        slots = shared_slots(nextc1, nextc2)
                        if not slots:
                            continue
                        next_blocked[(c, nextc1)] |= slots
                        if Debug.panini:
                            print(f"{nextc1} after {c} is blocked unconditionally by the more specific {nextc2} by Panini's principle{in_slots(slots, nextc1)}.")
        # both cases below need more_specific_right_context(c2, c), i.e. a
        # right context on c2
        for c2 in (() if c in listed else with_right_context[c.proto_form]):
            if (c != c2) and (c.proto_form == c2.proto_form):
                slots = shared_slots(c, c2)
                if not slots:
                    continue
                # X / R_Y unconditionally blocks all rules X / R_Z where Y
                # is more specific than Z from transitioning to
                # correspondences matching the context Y.
                if (more_specific_right_context(c2, c) and
                    c2.expanded_context[0] == c.expanded_context[0]):
                    for nextc in nextcs_:
                        if matches_context(nextc, c2, bypass_supra=False):
                            before_blocked[(c, nextc)].append((None, slots))
                            if Debug.panini:
                                print(f"{c} before {nextc} is blocked by the more specific {c2} by Panini's principle{in_slots(slots, c)}.")
                # The mixed case which isn't resolvable now: X / Y_Z
                # conditionally blocks all rules X / V_W where Y and Z
                # are more specific than V and W. At parse time, if
                # the last parse before X matches the context Y, then
                # we can block the parse. The ROMANCE intervocalic
                # lenition rules exercise this case a lot.
                elif (more_specific_left_context(c2, c) and
                      more_specific_right_context(c2, c)):
                    for nextc in nextcs_:
                        if matches_context(nextc, c2, bypass_supra=False):
                            before_blocked[(c, nextc)].append((c2, slots))
                            if Debug.panini:
                                print(f"{c} before {nextc} is conditionally blocked by the more specific {c2} by Panini's principle{in_slots(slots, c)}.")

    # A transition blocked in every slot goes; one blocked in some keeps
    # the others.
    for (c, nextc), slots in next_blocked.items():
        if slots >= frozenset(nextc.syllable_types):
            next_map[c].discard(nextc)
        else:
            next_map.narrowed[(c, nextc)] = tuple(s for s in nextc.syllable_types
                                                  if s not in slots)
    for (c, nextc), clauses in before_blocked.items():
        if nextc not in next_map[c]:
            continue
        unconditionally = frozenset().union(*(slots for c2, slots in clauses if c2 is None))
        if unconditionally >= frozenset(c.syllable_types):
            next_map[c].discard(nextc)
            next_map.narrowed.pop((c, nextc), None)
        else:
            blocked_given_map[(c, nextc)] = make_blocked_given(clauses, c)

    # Word-final: X / R_Y, where Y includes #, keeps X / R_Z (Y more
    # specific than Z) from ending the word, like it keeps it from going on
    # to a correspondence matching Y; and X / Y_Z, where Z includes #, keeps
    # X / V_W (Y, Z more specific than V, W) from ending the word when the
    # correspondence before it matches Y.
    final_blockers = collections.defaultdict(list)
    for c in rows:
        if not (c.context[1] is None or '#' in c.expanded_context[1]):
            continue      # c cannot end a word anyway
        for c2 in with_right_context[c.proto_form]:
            if (c is c2 or c.proto_form != c2.proto_form or c2.context[1] is None
                    or '#' not in c2.expanded_context[1]
                    or not more_specific_right_context(c2, c)):
                continue
            slots = shared_slots(c, c2)
            if not slots:
                continue
            if c2.expanded_context[0] == c.expanded_context[0]:
                final_blockers[c].append((None, slots))      # unconditionally
                if Debug.panini:
                    print(f"{c} cannot end a word: the more specific {c2} blocks it by Panini's principle{in_slots(slots, c)}.")
            elif more_specific_left_context(c2, c):
                final_blockers[c].append((c2, slots))        # after what c2 is left of
                if Debug.panini:
                    print(f"{c} at the end of a word is conditionally blocked by the more specific {c2} by Panini's principle{in_slots(slots, c)}.")

    for c, clauses in final_blockers.items():
        blocked_given_map[(c, WORD_END)] = make_blocked_given(clauses, c)

    return next_map, blocked_given_map

ZERO = '∅'   # in a rule: a segment that is not there (lost, or not yet there)

def rule_segment(text):
    """A rule's input or outcome as it is matched and built: ∅ (or a blank)
    is nothing."""
    text = (text or '').strip()
    return '' if text == ZERO else text

# build a map from tokens to lists of rules containing the token key.
# also return all possible token lengths, sorted. A rule whose outcome is
# nothing (∅ or blank: the segment was lost) is under '' (see
# make_apply_rules).
def partition_rules(rules, language):
    partitions = collections.defaultdict(list)
    token_lengths = set()
    max_stage = 1
    for rule in rules:
        if language in rule.languages:
            if rule.stage < 1:
                raise Exception('Stage must be greater than or equal to 1')
            for outcome in rule.outcome:
                outcome = rule_segment(outcome)
                partitions[outcome].append(rule)
                if outcome:
                    token_lengths.add(len(outcome))
            max_stage = max(max_stage, rule.stage)
    return partitions, sorted(list(token_lengths)), max_stage

# This class represents the state of yet-to-be-matched-and-consumed
# portions of right contexts during rule parsing, which people use to
# check that a potential parse is valid. This is a functional data
# structure which returns new instances rather than mutates itself.
#
# XXXXX Not 100% debugged yet especially with long segments or
# multiple outstanding contexts.
class RContextQueue:
    def __init__(self, todo):
        # todo is a list of lists (contexts which are valid)
        self.todo = todo

    # Add the expanded contexts for rule to self, returning a new
    # instance.
    def add_rule_right_contexts(self, rule):
        if rule.context[1] == None:
            return self
        return RContextQueue([rule.expanded_context[1]] + self.todo)

    # If segment matches some context group in self, consume the
    # segment in each matching context in the context group, returning
    # a new instance. Otherwise return false.
    def match_consume(self, segment):
        new = []
        for contexts in self.todo:
            new_group = []
            matches = False
            for context in contexts:
                if segment.startswith(context):
                    matches = True
                elif context.startswith(segment):
                    new_group.append(context[len(segment):])
                    matches = True
            if matches is False:
                return False
            if new_group:
                new.append(new_group)
        return RContextQueue(new)

    def pass_boundary(self, symbol):
        """The queue past a boundary in the form (BOUNDARY_SYMBOLS), or False
        if a context waiting to be met cannot pass it. A morph boundary is
        seen through, but by a context that names it ('-k', '-'), which
        meets it. A clitic or word boundary ends the phonological word: '#'
        is met there, and '=' (or '=k') at a clitic boundary."""
        new = []
        for contexts in self.todo:
            group, met = [], False
            for context in contexts:
                if context.startswith(symbol):
                    if context == symbol:
                        met = True
                    else:
                        group.append(context[len(symbol):])
                elif symbol == '-':
                    group.append(context)
                elif context == '#':
                    met = True
            if met:
                continue
            if not group:
                return False
            new.append(group)
        return RContextQueue(new)

    def names_morph_boundary(self):
        return any(context.startswith('-') for contexts in self.todo for context in contexts)

    # We are in the 'end' state if there are no outstanding contexts
    # or the only group left has an end of parse marker '#'.
    def end(self):
        for contexts in self.todo:
            ok = False
            for context in contexts:
                if context == '#':
                    ok = True
            if ok is False:
                return False
        return True

# create a rule applier that applies rules to yield stage 0
# forms. unlike for tokenizing we don't generate all possibilities;
# because we don't have a separate syllable canon there are not really
# multiple analysis to try, and hence we just scan the form at each
# stage and perform string substitution to get the form at a previous
# stage.
#
# Boundaries the form marks (BOUNDARY_SYMBOLS) take up no segment: a
# context sees through a morph boundary unless it names one ('-k'), and a
# clitic or word boundary ends a phonological word, so '#' is met before it
# and '$' after it. A context that names a morph boundary the form does not
# mark is met, in a table with a morphology, by one the morphology must
# find: the boundary is put in the earlier form, which the tokenizer then
# reads as marked, and the reconstruction is made only if an analysis has a
# morph boundary there (make_tokenizer's placed). Without a morphology, only
# boundaries the form marks meet it.
_INFERRED = 'inferred'

def make_apply_rules(parameters, language):
    rules = parameters.table.rules
    sound_classes = parameters.syllable_canon.sound_classes
    rule_map, token_lengths, max_stage = partition_rules(rules, language)
    lost = rule_map.get('', [])   # outcome ∅: the form has nothing where the input was
    infer = getattr(parameters, 'morphology', None) is not None

    # expand out the cover class abbreviations
    for rule in rules:
        rule.expanded_context = (
            expanded_contexts(rule, 0, sound_classes),
            expanded_contexts(rule, 1, sound_classes))

    def matches_this_left_context(rule, input):
        """Whether rule's left context is met at the end of input (the
        earlier form so far): True; _INFERRED if by a morph boundary to be
        put there (see above); or False."""
        if rule.context[0] is None:
            return True
        seen = input.replace('-', '') if '-' in input else input
        inferred = False
        for context in rule.expanded_context[0]:
            boundary, rest = split_boundary(context, 0)
            if context == '$':
                if seen == '' or seen.endswith((' ', '=')):
                    return True
            elif boundary is None:
                if seen.endswith(context):
                    return True
            elif input.endswith(context):
                return True
            elif (boundary == '-' and infer and seen and not seen.endswith((' ', '='))
                  and not input.endswith('-') and input.endswith(rest)):
                inferred = True
        return _INFERRED if inferred else False

    def consume(rqueue, segment):
        """(rqueue past segment, whether a morph boundary is to be put before
        it: see above), or None if a context waiting to be met is not."""
        rmatch = rqueue.match_consume(segment)
        if rmatch:
            return rmatch, False
        if infer and rqueue.names_morph_boundary():
            past = rqueue.pass_boundary('-')
            rmatch = past and past.match_consume(segment)
            if rmatch:
                return rmatch, True
        return None

    def apply_rules(form):
        # for each stage, generate the candidate forms for the next
        # stage.
        candidates = [(form, [])]
        next_candidates = []
        for stage in reversed(range(max_stage + 1)):
            def gen_next_candidates(form, history):
                form_length = len(form)
                def apply(rule, next_position, input, rqueue, applied_rules, restored):
                    segment = rule_segment(rule.input)
                    left = matches_this_left_context(rule, input)
                    consumed = consume(rqueue, segment) if left else None
                    if consumed is not None:
                        rmatch, boundary_before = consumed
                        if left is _INFERRED or boundary_before:
                            input += '-'
                        gen(next_position, input + segment,
                            rmatch.add_rule_right_contexts(rule),
                            applied_rules + [rule], restored)
                # consume tokens from the output form, applying all
                # possible applicable rules to build input, and also
                # generate a form where nothing changed.
                def gen(position, input, rqueue, applied_rules, restored=False):
                    # Undo a loss: a rule whose outcome is nothing puts its
                    # input back here, before the next token (or at the end).
                    # Once per place (restored), or it would go on forever.
                    if not restored:
                        for rule in lost:
                            if rule.stage == stage:
                                apply(rule, position, input, rqueue, applied_rules, True)
                    if position >= form_length:
                        if rqueue.end():
                            next_candidates.append((input,
                                                    [(input, applied_rules)] + history
                                                    if applied_rules != []
                                                    else history))
                        return
                    for token_length in token_lengths:
                        next_position = position + token_length
                        if next_position > form_length:
                            break
                        for rule in rule_map.get(form[position:next_position], ()):
                            if rule.stage == stage:
                                apply(rule, next_position, input, rqueue, applied_rules, False)
                    next_token = form[position]
                    if next_token in BOUNDARY_SYMBOLS:
                        past = rqueue.pass_boundary(next_token)
                        if past:
                            gen(position + 1, input + next_token, past, applied_rules)
                        return
                    consumed = consume(rqueue, next_token)
                    if consumed is not None:
                        rmatch, boundary_before = consumed
                        gen(position + 1, input + ('-' if boundary_before else '') + next_token,
                            rmatch, applied_rules)
                gen(0, '', RContextQueue([]), [])
            for (candidate, history) in candidates:
                gen_next_candidates(candidate, history)
            candidates = next_candidates
            next_candidates = []
        return candidates
    if rule_map:
        return apply_rules
    else:
        return lambda form: [(form, [])]

class EndlessParse(ValueError):
    """A table whose parse of a language would never end (see endless_chains)."""


ENDLESS_ROUNDS = 40     # how often a chain of zeros goes round with the canon still allowing it


def endless_chains(parameters, zeros, next_map, blocked_given_map, correspondences,
                   word_final_only):
    """[(chain, its syllable types)]: the chains of zeros (correspondences
    that take no text in the language: its reflex ∅) that a parse would
    follow at one place with no end, as gen takes them: each zero allowed
    after the last by the contexts (next_map) and not blocked there by a
    more specific row (blocked_given_map, Panini, given the one before and
    the slot it took), in a slot it may take there (next_map.narrowed),
    none an ending (word_final_only, which nothing follows), and the
    syllable canon still allowing the chain once it has gone round
    ENDLESS_ROUNDS times, after nothing or after any syllable type. That is
    the only way a parse can go on forever: every other step takes text,
    and the canon is what ends the chains of zeros that tables have
    (SLAVIC's, DEMO93's). A suprasegmental leaves last as it was, so a zero
    one may follow itself wherever it may come at all, unblocked. (A
    listed morph, taken as ∅ once a place, is never one of zeros.)"""
    canon = parameters.syllable_canon
    supra = frozenset(canon.supra_segmentals)
    narrowed = getattr(next_map, 'narrowed', {})
    after = [''] + sorted({t for c in correspondences for t in c.syllable_types})

    def canon_goes_on(round_):
        return any(canon.regex.fullmatch(p + round_ * ENDLESS_ROUNDS, partial=True) is not None
                   for p in after)

    def goes_round(chain):
        """The chain's syllable types, going round unblocked, that the canon
        lets repeat; else None."""
        n = len(chain)
        slots = [narrowed.get((chain[i - 1], chain[i]), chain[i].syllable_types) for i in range(n)]
        for types in itertools.islice(itertools.product(*slots), 200):
            if any(blocked_given_map.get((chain[i], chain[(i + 1) % n]), lambda *_: False)(
                    chain[i - 1], types[i]) for i in range(n)):
                continue
            round_ = ''.join(types)
            if canon_goes_on(round_):
                return round_
        return None

    def supra_goes_on(s):
        """The supra zero s's syllable type the canon lets repeat after some
        last it may follow unblocked, else None."""
        before = collections.defaultdict(list)       # x -> the ones x may follow
        for c, nexts in next_map.items():
            for x in nexts:
                before[x].append(c)
        for x, nexts in next_map.items():
            if s not in nexts or x in word_final_only:
                continue
            blocked_given = blocked_given_map.get((x, s))
            if blocked_given is not None and all(
                    blocked_given(y, slot) for y in before[x] + [None] for slot in x.syllable_types):
                continue
            for t in narrowed.get((x, s), s.syllable_types):
                if canon_goes_on(t):
                    return t
        return None

    found = []
    for s in zeros:
        if s.proto_form in supra:
            round_ = supra_goes_on(s)
            if round_ is not None:
                found.append(([s], round_))
    plain = [c for c in zeros if c.proto_form not in supra and c not in word_final_only]
    order = {c: n for n, c in enumerate(plain)}

    def cycles():
        """Each cycle among the plain zeros once, from its first in plain."""
        for start in plain:
            paths = [[start]]
            while paths:
                path = paths.pop()
                for c in next_map.get(path[-1], ()):
                    if c is start:
                        yield path
                    elif order.get(c, -1) > order[start] and c not in path and len(path) < 6:
                        paths.append(path + [c])

    for chain in itertools.islice(cycles(), 1000):
        round_ = goes_round(chain)
        if round_ is not None:
            found.append((chain, round_))
    return found


def endless_in(parameters, languages, next_map=None, blocked_given_map=None):
    """{language: endless_chains} for each of languages (of the table's
    columns) whose parse would never end, as make_tokenizer finds them: for
    a warning before a run (REgtk's)."""
    if next_map is None:
        next_map, blocked_given_map = next_correspondence_map(parameters)
    correspondences = parsing_correspondences(parameters)
    listed = frozenset(correspondences[len(parameters.table.correspondences):])
    final = word_final_only_of(correspondences)
    found = {}
    for language in languages:
        if language not in parameters.table.daughter_languages:
            continue
        rule_map, _ = partition_correspondences(correspondences,
                                                lambda c: c.daughter_forms[language])
        chains = endless_chains(parameters, [c for c in rule_map.get(ZERO, ()) if c not in listed],
                                next_map, blocked_given_map, correspondences, final)
        if chains:
            found[language] = chains
    return found


def word_final_only_of(correspondences):
    """The correspondences whose right context is only the end of the word."""
    return frozenset(c for c in correspondences
                     if c.context[1] and c.expanded_context[1] == {'#'}
                     and not boundary_context(c)[1])


def endless_text(chains, language, ran=False):
    """Why the parse of language would never end, from endless_chains (or,
    ran, why it did not: it was run anyway, and ran out of recursion)."""
    def name(c):
        return f'{c.id} *{c.proto_form}'
    in_ = f' in {language}' if language else ''
    told = []
    for chain, round_ in chains[:3]:
        again = f'the syllable canon allows {round_} {round_} …'
        if len(chain) == 1:
            told.append(f'{name(chain[0])} is ∅{in_}, so it takes no text, and may follow itself '
                        f'at one place again and again (its contexts allow it, and {again})')
        else:
            told.append(f'{", ".join(map(name, chain))} are ∅{in_}, so they take no text, and may '
                        f'follow one another at one place again and again (their contexts allow '
                        f'it, and {again})')
    more = f'; and {len(chains) - 3} more such' if len(chains) > 3 else ''
    whom = 'it' if len(chains) == 1 and len(chains[0][0]) == 1 else 'one of them'
    end = 'never ended (it ran out of recursion)' if ran else 'would never end'
    return (f'Parsing {language or "a language"} {end}: {"; ".join(told)}{more}. '
            f'Give {whom} a context that stops it, or make it an ending (nothing follows an ending).')


# tokenize an input string and return the set of all parses
# which also conform to the syllable canon.
# The ToC's tokens are matched as written; any fuzzying has already been
# applied to the input form.
# Raises EndlessParse if a chain of zeros would make a parse go on forever,
# unless endless_ok (run anyway): then if a parse does not end, the
# RecursionError becomes an EndlessParse that names the chain.
def make_tokenizer(parameters, accessor, next_map, blocked_given_map, language='',
                   endless_ok=False):
    regex = parameters.syllable_canon.regex
    supra_segmentals = parameters.syllable_canon.supra_segmentals
    correspondences = parsing_correspondences(parameters)
    context_match_type = parameters.syllable_canon.context_match_type
    rule_map, token_lengths = partition_correspondences(
        correspondences,
        accessor)
    # a morph's listed reflexes (morphology.Listed): a parse with one is kept
    # only if the morph canon can place it where it fell; and one with a
    # morph boundary (marked in the form, or put there for a context that
    # names one: see make_apply_rules) only if an analysis has one there
    listed = frozenset(correspondences[len(parameters.table.correspondences):])
    morphology = getattr(parameters, 'morphology', None)
    morph_boundary = BOUNDARIES['-']
    # nextc -> the boundary it may follow last across only, for each last
    across_after = {}
    for (c, nextc), symbol in getattr(next_map, 'across', {}).items():
        across_after.setdefault(c, {})[nextc] = symbol

    listed_or_boundary = listed | {morph_boundary}

    def placed(parse):
        if listed_or_boundary.isdisjoint(parse):
            return True
        cs, breaks = without_morph_boundaries(parse) if morph_boundary in parse else (parse, ())
        return morphology.can_place(cs, breaks, supra)

    def crossed_morph_boundary(parse):
        """Whether parse ends in a morph boundary (but suprasegmentals)."""
        for c in reversed(parse):
            if c is morph_boundary:
                return True
            if isinstance(c, Boundary) or c.proto_form not in supra:
                return False
        return False

    def boundary_needed(needs, c, parse):
        """For c to follow the end of parse: None if it may as it is; True
        if a morph boundary is to be put before it, for a context that names
        one the form does not mark; False if it may not (needs: across_after's
        for the last correspondence)."""
        symbol = needs.get(c) if needs else None
        if symbol is None:
            return None
        if symbol == '=':
            return None if parse and parse[-1] is BOUNDARIES['='] else False
        if crossed_morph_boundary(parse):
            return None
        return True if morphology is not None else False

    # a listed morph whose cell is blank in this language: its reflexes are
    # the regular ones, so the correspondences that spell its proto-form are
    # it too (regular_as_listed), and the reconstruction meets the listed one;
    # an innovation (no proto-form to spell) has none
    blank = collections.defaultdict(list)       # proto-form -> [Listed]
    for c in listed:
        if not accessor(c) and not c.innovation:
            blank[c.proto_form].append(c)
    longest_blank = max((len(proto) for proto in blank), default=0)
    # most parses have no such run, which these find quickly: a run begins
    # with a correspondence whose proto-form begins one of those proto-forms,
    # and its proto-forms, one after another, are in the parse's
    beginning = frozenset(c for c in correspondences
                          if c.proto_form and any(proto.startswith(c.proto_form) for proto in blank))
    blank_text = re.compile('|'.join(map(re.escape, blank))) if blank else None
    proto_form_of = operator.attrgetter('proto_form')
    MAX_VARIANTS = 16

    def neighbour(parse, i, step):
        """The correspondence a context at place i sees, looking back (step
        -1) or on (+1): past morph boundaries and suprasegmentals; the start
        (initial_marker) or end (None) of a word at its edge."""
        i += step
        while 0 <= i < len(parse):
            c = parse[i]
            if isinstance(c, Boundary):
                if c.kind != 'morph':
                    break
            elif c.proto_form not in supra:
                return c
            i += step
        return parameters.table.initial_marker if step < 0 else None

    def regular_as_listed(parse):
        """parse, each run of its correspondences that spells the proto-form
        of a listed morph blank here, where the morph may go, as that morph:
        every way of doing so, but parse itself."""
        if (beginning.isdisjoint(parse)
                or blank_text.search(''.join(map(proto_form_of, parse))) is None):
            return []
        n = len(parse)
        spans = collections.defaultdict(list)   # i -> [(j, Listed)]
        for i in range(n):
            if parse[i] not in beginning:
                continue
            text = ''
            for j in range(i, n):
                c = parse[j]
                if isinstance(c, Boundary):
                    break
                text += c.proto_form
                if len(text) > longest_blank:
                    break
                if not c.proto_form:
                    continue
                for morph in blank.get(text, ()):
                    after = neighbour(parse, j, 1)
                    if after is None:
                        fits = morph.context[1] is None or '#' in morph.expanded_context[1]
                    else:
                        fits = morph not in word_final_only and after in next_map.get(morph, ())
                    if fits and morph in next_map.get(neighbour(parse, i, -1), ()):
                        spans[i].append((j + 1, morph))
        if not spans:
            return []
        variants = []
        first, last = min(spans), max(spans)
        made = list(parse[:first])      # the variant so far: build adds to it and takes back

        def build(i, changed):
            if len(variants) >= MAX_VARIANTS:
                return
            if i > last:                # no run begins from here on
                if changed:
                    variants.append(tuple(made) + parse[i:])
                return
            for (j, morph) in spans.get(i, ()):
                made.append(morph)
                build(j, True)
                made.pop()
            made.append(parse[i])
            build(i + 1, changed)
            made.pop()
        build(first, False)
        build = None            # (a cycle: see morphology's _search)
        return variants

    @lru_cache(maxsize=None)
    def partial_regex_match(syllable_parse):
        return regex.fullmatch(syllable_parse, partial=True)

    # gen looks these up at every step of every parse, so they are worked
    # out once here.
    supra = frozenset(supra_segmentals)
    epenthesis = rule_map.get('∅', ())
    no_successors = frozenset()
    # blocked_given_map as last -> {next correspondence or WORD_END -> blocked_given}
    blocked_after = {}
    for (c, nextc), blocked_given in blocked_given_map.items():
        blocked_after.setdefault(c, {})[nextc] = blocked_given
    no_blocks = {}
    # next_map.narrowed as last -> {next correspondence -> the slots it may take}
    narrowed_after = {}
    for (c, nextc), slots in getattr(next_map, 'narrowed', {}).items():
        narrowed_after.setdefault(c, {})[nextc] = slots
    # correspondences whose right context is only the end of the word
    word_final_only = word_final_only_of(correspondences)
    none_here = frozenset()
    # a listed morph taken as ∅ is taken once a place (see gen's here), so
    # none is in a chain with no end
    chains = endless_chains(parameters, [c for c in epenthesis if c not in listed], next_map,
                            blocked_given_map, correspondences, word_final_only)
    if chains and not endless_ok:
        raise EndlessParse(endless_text(chains, language))

    # a phrase is parsed a word at a time (tokenize): the parse of a word
    # does not depend on the words before it, as a word boundary ends one
    # word as the end of the form does and starts the next as the start of
    # the form does (gen); but not where a reflex has a space in it
    words_apart = not any(' ' in text for text in rule_map)
    word_boundary = BOUNDARIES[' ']
    word_parses = {}            # a word of a phrase -> its parses (of_word)
    word_ways = {}              # (a parse of a word of a phrase, first, last) -> what the canon reads of it (fitting)

    def search(form, failures=None, attempts=None):
        """The parses of form, as the tuples of their correspondences: with
        failures (a ParseFailures), told each end of a path, to say why
        there is none; with attempts (Debug), each path that reached the
        end of the form added to it."""
        form_length = len(form)

        def gen(position, parse, last, lastlast, syllable_parse, last_slot, here=none_here):
            '''We generate context and "phonotactic" sensitive parses recursively,
            making sure to skip over suprasegmental features when matching
            contexts.

            parse is the path so far: one list for the whole search, which
            each step appends to before going deeper and pops after.
            last_slot is the slot last was parsed in (None for the start of a
            word), which Panini's principle may block it in (see
            next_correspondence_map).
            here is the listed morphs taken as ∅ at this place (since a step
            last took text): each is taken once, as ∅ ∅ is ∅, and so a ∅
            prefix or suffix, which could follow itself, ends.
            Returns the rests of the parses from here: each the tuple to put
            after parse.
            '''
            # where many paths meet (BIG SLAVIC: five a state), the rests
            # are found once: they depend on no more of the path than its
            # state; but the failures do (they tell the path)
            if failures or Debug.debug:
                found = []
            else:
                key = (position, last, lastlast, syllable_parse, last_slot, here,
                       across_after.get(last) is not None and (
                           crossed_morph_boundary(parse),
                           bool(parse) and parse[-1] is BOUNDARIES['=']))
                found = rests.get(key)
                if found is not None:
                    return found
                found = rests[key] = []     # (no state is reached again below itself)
            # we can abandon parses that we know can't be completed
            # to satisfy the syllable canon. for DEMO93 this cuts the
            # number of branches from 182146 to 61631
            match = partial_regex_match(syllable_parse)
            if match is None:
                if failures:
                    failures.pruned(position, syllable_parse, parse)
                return found
            if Debug.debug:
                pass
                #filler = '. ' * len(parse)
                #statistics.add_debug_note(f'{filler}{len(parse)}, {form}, *{correspondences_as_proto_form_string(parse)}, {correspondences_as_ids(parse)}, {syllable_parse}')
            blocked = blocked_after.get(last, no_blocks)
            narrowed = narrowed_after.get(last)
            needs = across_after.get(last)
            if position >= form_length:
                # check whether the last token's right context had a word final
                # marker or a catch all environment, and that no more
                # specific correspondence blocks it there (Panini)
                may_end = (last.context[1] is None or
                           '#' in last.expanded_context[1])
                blocked_given = blocked.get(WORD_END)
                if may_end and blocked_given is not None and blocked_given(lastlast, last_slot):
                    if failures:
                        failures.blocked_at_end(position, parse, last)
                elif may_end:
                    if match.partial is False:
                        found.append(())
                    elif failures:
                        failures.canon_unmet(position, syllable_parse, parse)
                    if Debug.debug:
                        attempts.add(tuple(parse))
                elif failures:
                    failures.no_end(position, parse, last)
            # A boundary the form marks (see BOUNDARY_SYMBOLS) is read here,
            # before word_final_only stops the parse: the end of a word is
            # where those correspondences go.
            b = BOUNDARIES.get(form[position]) if position < form_length else None
            if b is not None and b.kind == 'morph':
                parse.append(b)
                found += [(b,) + rest
                          for rest in gen(position + 1, parse, last, lastlast, syllable_parse,
                                          last_slot)]
                parse.pop()
            elif b is not None:
                blocked_given = blocked.get(WORD_END)
                if (last is not parameters.table.initial_marker
                        and match.partial is False
                        and (last.context[1] is None or '#' in last.expanded_context[1]
                             or (b.proto_form == '=' and ('=', '') in boundary_context(last)[1]))
                        and not (blocked_given is not None and blocked_given(lastlast, last_slot))):
                    parse.append(b)
                    found += [(b,) + rest
                              for rest in gen(position + 1, parse,
                                              parameters.table.initial_marker, None, '', None)]
                    parse.pop()
                elif failures:
                    failures.no_end_before(position, parse, b)
            # if the last token was marked as only word final then stop
            if last in word_final_only:
                return found
            # otherwise keep building parses from epenthesis rules.
            # A suprasegmental is skipped over when matching contexts, so it
            # does not become last.
            text_progress = False   # whether a step takes text from here (else a failure)
            successors = next_map.get(last, no_successors)
            for c in epenthesis:
                if c in successors and c not in here:
                    blocked_given = blocked.get(c)
                    need = boundary_needed(needs, c, parse) if needs else None
                    if need is not False and (blocked_given is None
                                              or not blocked_given(lastlast, last_slot)):
                        if need:
                            parse.append(morph_boundary)
                        parse.append(c)
                        step = (morph_boundary, c) if need else (c,)
                        supra_c = c.proto_form in supra
                        if supra_c:
                            next_last, next_lastlast = last, lastlast
                        else:
                            next_last, next_lastlast = c, last
                        for syllable_type in (narrowed.get(c, c.syllable_types) if narrowed
                                              else c.syllable_types):
                            # most steps (BIG SLAVIC: two in three) are ones the
                            # syllable canon ends, which are quicker not taken
                            # than taken to stop (but taken, for the failures)
                            next_syllables = syllable_parse + syllable_type
                            if failures or partial_regex_match(next_syllables) is not None:
                                found += [step + rest
                                          for rest in gen(position, parse, next_last, next_lastlast,
                                                          next_syllables,
                                                          last_slot if supra_c else syllable_type,
                                                          here | {c} if c in listed else here)]
                        parse.pop()
                        if need:
                            parse.pop()
            if position >= form_length:
                return found
            for token_length in token_lengths:
                next_position = position + token_length
                if next_position > form_length:
                    break
                for c in rule_map.get(form[position:next_position], ()):
                    if c in successors:
                        blocked_given = blocked.get(c)
                        need = boundary_needed(needs, c, parse) if needs else None
                        if need is not False and (blocked_given is None
                                                  or not blocked_given(lastlast, last_slot)):
                            text_progress = True
                            if need:
                                parse.append(morph_boundary)
                            parse.append(c)
                            step = (morph_boundary, c) if need else (c,)
                            supra_c = c.proto_form in supra
                            if supra_c:
                                next_last, next_lastlast = last, lastlast
                            else:
                                next_last, next_lastlast = c, last
                            for syllable_type in (narrowed.get(c, c.syllable_types) if narrowed
                                                  else c.syllable_types):
                                next_syllables = syllable_parse + syllable_type
                                if failures or partial_regex_match(next_syllables) is not None:
                                    found += [step + rest
                                              for rest in gen(next_position, parse, next_last,
                                                              next_lastlast, next_syllables,
                                                              last_slot if supra_c
                                                              else syllable_type)]
                            parse.pop()
                            if need:
                                parse.pop()
            if failures and not text_progress and b is None:
                failures.no_step(position, parse, last, lastlast)
            return found

        rests = {}              # a state of gen -> its rests
        return set(gen(0, [], parameters.table.initial_marker, None, '', None))

    def of_word(word):
        """A word of a phrase's parses: search's, and with a listed morph
        blank here, as that morph too (regular_as_listed: of a phrase, its
        words' are its)."""
        found = word_parses.get(word)
        if found is None:
            found = search(word)
            if blank and found:
                found = found | {v for p in found for v in regular_as_listed(p)}
            word_parses[word] = found
        return found

    def join(parses):
        """A phrase's parse of one parse of each of its words."""
        parse = list(parses[0])
        for rest in parses[1:]:
            parse.append(word_boundary)
            parse += rest
        return tuple(parse)

    def fitting(words, each):
        """The parses of a phrase (words, each: each's parses, of_word) that
        the morph canon places (placed), as products: [a tuple of one list
        of parses per word], every combination of a parse of each word of a
        product one of them, no two products giving the same; and, if there
        are none, why: (the words before those it says why by, the parses
        that say why: unplaced); and whether a word may lean on another
        (WordReadings.leaning). Never every combination: tang Xkoleː lase
        nio has 1,040 × 224 × 367 (85 million).
        A canon that judges each word on its own places a phrase if it
        places each of its words, or the phrase has no listed morph nor
        morph boundary (placed). One where a morph may stand as a word of
        its own, leaning on a word, judges neighbours together, but only by
        the slots their analyses have (Morphology.word_ways): the parses of
        a word it reads alike go together, and each way of taking one such
        group of each word is placed as one parse of it would be."""
        if morphology is None:
            return [tuple(map(list, each))], None, False
        k = len(words)

        def ways(parse, w):
            key = (parse, w == 0, w == k - 1)
            found = word_ways.get(key)
            if found is None:
                cs, breaks = (without_morph_boundaries(parse) if morph_boundary in parse
                              else (parse, ()))
                found = word_ways[key] = morphology.word_ways(cs, breaks, supra, w == 0,
                                                              w == k - 1)
            return found

        def placeable(parse, w):         # its every word between = has an analysis
            return all(hosts for hosts, _, _ in ways(parse, w))
        clean = [[p for p in found if listed_or_boundary.isdisjoint(p)] for found in each]
        leaning = [any(before or after for p in found for _, before, after in ways(p, w))
                   for w, found in enumerate(each)]
        if not any(leaning):
            alone = [[p for p in found if placeable(p, w)] for w, found in enumerate(each)]
            products = [tuple(dict.fromkeys(found) for found in alone)] if all(alone) else []
            if all(clean):
                mine = tuple(dict.fromkeys(found) for found in clean)
                products += _less(mine, products[0]) if products else [mine]
            products = [tuple(map(list, product)) for product in products]
            groups = None
        else:
            # a word that leans, or that one may lean on, by the slots of its
            # analyses; any other by whether it has one at all
            near = [leaning[w] or (w > 0 and leaning[w - 1]) or (w < k - 1 and leaning[w + 1])
                    for w in range(k)]
            groups = []
            for w, found in enumerate(each):
                by = {}
                for p in found:
                    by.setdefault((listed_or_boundary.isdisjoint(p),
                                   ways(p, w) if near[w] else placeable(p, w)), []).append(p)
                groups.append([group for (fine, way), group in by.items()
                               if near[w] or fine or way])
            products = [combination for combination in itertools.product(*groups)
                        if placed(join([group[0] for group in combination]))]
        if products:
            return products, None, any(leaning)
        # why: the first word with a listed morph that the canon has no place
        # for whatever its neighbours, or else a parse of each way of taking
        # its words
        for w, found in enumerate(each):
            if not leaning[w] and not any(placeable(p, w) for p in found):
                listed_ = [p for p in found if not listed_or_boundary.isdisjoint(p)]
                if listed_:
                    return [], (''.join(word + ' ' for word in words[:w]), listed_), any(leaning)
        if groups is None:
            groups = []
            for w, found in enumerate(each):
                by = {}
                for p in found:
                    by.setdefault((listed_or_boundary.isdisjoint(p), placeable(p, w)), [p])
                groups.append(list(by.values()))
        return [], ('', [join([group[0] for group in combination])
                         for combination in itertools.product(*groups)]), any(leaning)

    def readings_of_words(form):
        """A phrase's readings word by word, for project_back to keep so
        (WordReadings): products, each a tuple of one {reading (a parse of a
        word without its morph boundaries): how many of its parses give it}
        per word, every combination of a reading of each word of one product
        a reading of the phrase, as tokenize's parses of it are (fitting);
        and of each word {reading: where its morph boundaries are}, of those
        that have some; and whether a word may lean on another. None if
        form is one word, or has no parse."""
        if ' ' not in form or not words_apart or Debug.debug:
            return None
        words = form.split(' ')
        each = [of_word(word) for word in words]
        if not all(each):
            return None
        products, _, leaning = fitting(words, each)
        if not products:
            return None
        found, breaks = [], [{} for _ in words]
        for product in products:
            counted = []
            for w, parses in enumerate(product):
                readings = collections.Counter()
                for parse in parses:
                    cs, at = (without_morph_boundaries(parse) if morph_boundary in parse
                              else (parse, ()))
                    readings[cs] += 1
                    if at and at > breaks[w].get(cs, ()):     # (the latest: see project_back)
                        breaks[w][cs] = at
                counted.append(readings)
            found.append(tuple(counted))
        return found, breaks, leaning

    def tokenize(form, statistics):
        attempts = set() if Debug.debug else None
        # a form with no parse is searched again with a ParseFailures, which
        # each path's end is told to, to say why (see parse_failures): a
        # phrase, its first word with none, after the words before it
        failures = None
        words = (form.split(' ') if ' ' in form and words_apart and not Debug.debug
                 else None)
        unplaced, unplaced_before = set(), ''
        if words is None:
            parses = search(form, attempts=attempts)
            if blank and parses:
                parses.update([v for p in list(parses) for v in regular_as_listed(p)])
            if morphology is not None and parses:
                unplaced = {p for p in parses if not placed(p)}
                parses -= unplaced
        else:
            # every combination of its words' parses the canon places (fitting)
            each = [of_word(word) for word in words]
            parses = set()
            if all(each):
                products, why, _ = fitting(words, each)
                for product in products:
                    parses.update(map(join, itertools.product(*product)))
                if why is not None:
                    unplaced_before, unplaced = why[0], set(why[1])
        if not parses and not unplaced:
            # no parse: the same search again, telling why each path ends
            if words is None:
                at, before, after = form, '', ''
            else:
                n = next(n for n, found in enumerate(each) if not found)
                at = words[n]
                before = ''.join(word + ' ' for word in words[:n])
                after = ''.join(' ' + word for word in words[n + 1:])
            failures = parse_failures.ParseFailures(at, accessor, supra_segmentals, next_map,
                                                    context_match_type, rule_map, token_lengths,
                                                    before, after)
            parses.update(search(at, failures, attempts))
        if Debug.debug:
            statistics.add_debug_note(f'{len(parses)} reconstructions generated')
            for p in attempts:
                if p in parses:
                    # Append the step breakdown (tab-separated) so the
                    # Interactive pane can render a proper tree table.
                    steps = parse_failures.consumed(form, p, accessor, supra_segmentals)
                    base  = (f' *{correspondences_as_proto_form_string(p)} - '
                             f'{correspondences_as_ids(p)} {syllable_structure(p)}')
                    statistics.add_debug_note(
                        base + (f'\t{steps}' if steps else ''))
                else:
                    statistics.add_debug_note(
                        f' xx {correspondences_as_proto_form_string(p)} - '
                        f'{correspondences_as_ids(p)} {syllable_structure(p)}')

        # the reasons, for project_back to pick up if this form failed
        statistics._pending_failure_reasons = statistics._pending_all_failure_reasons = None
        statistics._pending_failure_whys = None
        if not parses and unplaced:
            # every parse had a listed morph where the morph canon has no place
            # (of a phrase, perhaps a word's: see fitting)
            statistics._pending_failure_reasons = parse_failures.unplaced(unplaced, listed)
            at = form[len(unplaced_before):].split(' ')[0] if unplaced_before else form
            shift = len(unplaced_before)
            statistics._pending_failure_whys = parse_failures.Failure(
                form, unplaced_before,
                tuple(dataclasses.replace(why, place=why.place + shift, start=why.start + shift,
                                          end=why.end + shift) if shift else why
                      for why in parse_failures.unplaced_whys(at, unplaced, listed, rule_map)))
        elif not parses:
            (statistics._pending_failure_reasons,
             statistics._pending_all_failure_reasons) = failures.reasons()
            statistics._pending_failure_whys = failures.failure(form)

        return parses
    if chains:      # (endless_ok) run anyway: say why, if it does not end
        def tokenize_anyway(form, statistics):
            try:
                return tokenize(form, statistics)
            except RecursionError:
                raise EndlessParse(endless_text(chains, language, ran=True)) from None

        def readings_of_words_anyway(form):
            try:
                return readings_of_words(form)
            except RecursionError:
                raise EndlessParse(endless_text(chains, language, ran=True)) from None
        tokenize_anyway.words = readings_of_words_anyway
        return tokenize_anyway
    tokenize.words = readings_of_words
    return tokenize

# set of all possible forms for a daughter language given correspondences
def postdict_forms_for_daughter(correspondences, daughter):
    return frozenset(''.join(token) for token in
                     itertools.product(*[c.daughter_forms[daughter]
                                         for c in correspondences]))

# return a mapping from daughter language to all possible forms given a proto-form
def postdict_daughter_forms(proto_form, parameters):
    postdict = {}  # pun?
    # big speed difference between [c.proto_form] vs c.proto_form
    # c.proto_form does lots of slow substring comparisons. [c.proto_form]
    # parallels the usage of the other daughter form accessors
    tokenize = make_tokenizer(parameters, lambda c: [c.proto_form])
    for cs in iter(tokenize(proto_form)):
        for language in parameters.table.daughter_languages:
            postdict[language] = postdict_forms_for_daughter(cs, language)
    return postdict

# return a mapping from reconstructions to its supporting forms
def project_back(lexicons, parameters, statistics, progress=None, endless_ok=False,
                 words=False):
    """progress(text), if given, is told each language as it is parsed
    ('Parsing cz'), for REgtk to show while it runs. endless_ok: parse a
    language even if a chain of zeros may make it go on forever (see
    make_tokenizer). words: keep a phrase's readings word by word where
    every combination of its words' readings is one (a Phrase, in place of
    them: see make_tokenizer's readings_of_words), but those a phrase of
    another language shares (share_phrase_readings); batch_upstream's at
    the root, where the rest are an isolate's, shown so."""
    reconstructions = collections.defaultdict(list)
    next_map, blocked_given_map = next_correspondence_map(parameters)
    morphology = getattr(parameters, 'morphology', None)
    if morphology is not None:
        for c in parsing_correspondences(parameters)[len(parameters.table.correspondences):]:
            statistics.add_note(listed_note(c))
        for note in morphology.listed_notes:
            statistics.add_note(note)
    number_of_forms = 0
    morph_boundary = BOUNDARIES['-']
    for lexicon in lexicons:
        # we don't want to tokenize the same glyphs more than once, so
        # memoize each parse
        memo = {}
        if lexicon.language in parameters.table.daughter_languages:
            daughter_form = lambda c: c.daughter_forms[lexicon.language]
        else:
            print(f'Could not determine daughter forms for {lexicon.language}, deleted it.')
            continue
        count_of_parses = 0
        count_of_no_parses = 0
        if progress is not None:
            progress(f'Parsing {lexicon.language}')
        tokenize = make_tokenizer(parameters, daughter_form, next_map, blocked_given_map,
                                  lexicon.language, endless_ok)
        apply_rules = make_apply_rules(parameters, lexicon.language)

        # Build fuzzy-pairing map: id(original_form) → FuzzyForm.
        # There's no reason to fuzzy exceptional (quirky) forms because
        # the linguist writes the expected form in conformity with the table.
        fuzzied_count = 0
        fuzzied_map = {}
        if parameters.fuzzy:
            fuzzied_list, fuzzied_count, fuzzy_usage = lexicon.fuzzied_forms(parameters.fuzzy)
            statistics.fuzzy_usage.update(fuzzy_usage)
            fuzzied_map = {id(ff.actual): ff for ff in fuzzied_list}

        quirky_forms = []
        if parameters.table.quirks:
            quirky_forms = lexicon.quirky_forms(parameters.table.quirks)
            if lexicon is lexicons[0]:
                statistics.add_note(exception_types_note(parameters.table.quirks.values()))
            statistics.add_note(f'{lexicon.language}: found {len(quirky_forms)} forms with expected alternatives')

        failure_memo     = {}   # glyphs → deepest failure reasons
        all_failure_memo = {}   # glyphs → all-depths {pos: [reasons]} dict
        failure_whys_memo = {}  # glyphs → the deepest reasons as facts (Failure)

        # glyphs → {reconstruction: where its morph boundaries are}, for the
        # forms that mark some (see without_morph_boundaries). Parses of one
        # reconstruction may divide it in more than one place, where a
        # correspondence the form has no letters for is beside a boundary
        # (DEMO93 tuk ⁴ʈo-sim: *ᴮgro-tsim and *ᴮgrot-sim, *t being ∅ in
        # tuk): the latest division is kept, so such a correspondence goes
        # with the morph before the boundary, as a final does, whatever
        # order the parses come in. (With a morphology, a division no
        # analysis has is gone already: see make_tokenizer's placed.)
        breaks_memo = {}
        phrases = {}            # id(WordReadings) -> the Phrase with them
        withouts = {}           # (id(WordReadings), ids of a form's own) -> the first without the rest

        def without(cs, own_words):
            """cs.without(own_words), once for forms spelt alike, which
            share a Phrase then (commit_parses)."""
            key = (id(cs), *map(id, own_words))
            found = withouts.get(key)
            if found is None:
                found = withouts[key] = cs.without(own_words)
            return found

        def get_parses(glyphs):
            """Return list of (cs, history) for a glyph string, memoised.
            A morph boundary the form marks is not in cs (see
            without_morph_boundaries); breaks_memo says where it was."""
            if glyphs in memo:
                return memo[glyphs]
            parses = []
            for (stage_0_form, history) in apply_rules(boundary_text(glyphs)):
                found = tokenize.words(stage_0_form) if words else None
                if found is not None:   # a phrase's, word by word
                    parses.append((WordReadings(found[0], stage_0_form.split(' '), found[1],
                                                found[2]), history))
                    continue
                for x in tokenize(stage_0_form, statistics):
                    cs, breaks = (without_morph_boundaries(x) if morph_boundary in x
                                  else (x, ()))
                    parses.append((cs, history))
                    if breaks:
                        known = breaks_memo.setdefault(glyphs, {})
                        if breaks > known.get(cs, ()):
                            known[cs] = breaks
            memo[glyphs] = parses
            if not parses:
                # Capture failure reasons left by the last tokenize call.
                failure_memo[glyphs] = getattr(
                    statistics, '_pending_failure_reasons', None)
                all_failure_memo[glyphs] = getattr(
                    statistics, '_pending_all_failure_reasons', None)
                failure_whys_memo[glyphs] = getattr(
                    statistics, '_pending_failure_whys', None)
                statistics._pending_failure_reasons     = None
                statistics._pending_all_failure_reasons = None
                statistics._pending_failure_whys        = None
            return parses

        def commit_parses(form, parses):
            """Add successful parses to reconstructions, incrementing count_of_parses."""
            nonlocal count_of_parses
            marked = breaks_memo.get(form.glyphs, {})
            for (cs, history) in parses:
                if isinstance(cs, WordReadings):
                    if not cs.products:     # (fuzzied, all the form's as it is)
                        continue
                    count_of_parses += cs.parses()
                    phrase = phrases.get(id(cs))    # a form spelt alike's (get_parses memoizes)
                    if phrase is None:
                        phrase = phrases[id(cs)] = Phrase(form, cs, history)
                        reconstructions[phrase].append(phrase.support)
                    else:
                        reconstructions[phrase].append(phrase.add(form))
                    continue
                count_of_parses += 1
                if history == []:
                    reconstructions[cs].append(form)
                else:
                    reconstructions[cs].append(Stage0Form(form, history))
                if cs in marked:
                    for attested in form.attested_support:
                        statistics.morph_breaks.setdefault((attested, cs), marked[cs])

        for form in list(lexicon.forms) + quirky_forms:
            # nothing but boundaries (e.g. '-------') is a missing form too
            if (not form.glyphs or form.glyphs.strip() == '?'
                    or not boundary_text(form.glyphs).strip(''.join(BOUNDARY_SYMBOLS))):
                continue
            statistics.add_debug_note(f'!Parsing {form}...')
            orig_parses = get_parses(form.glyphs)

            # A form fuzzying changed is parsed both as it is and fuzzied
            # (fuzzying only adds a way to read a form; it never takes away
            # one the table already allows), and whichever parses is kept.
            fuzzied = fuzzied_map.get(id(form))
            if fuzzied is not None:
                fuzz_parses = get_parses(fuzzied.glyphs)
                if orig_parses and fuzz_parses:
                    # Both succeed: keep both.
                    commit_parses(form, orig_parses)
                    # but a reconstruction the form gives as it is does not
                    # get it again fuzzied, which would list it twice in a set
                    own = {cs for cs, _ in orig_parses}
                    own_words = [cs for cs in own if isinstance(cs, WordReadings)]
                    commit_parses(fuzzied, [(without(cs, own_words), history)
                                            if isinstance(cs, WordReadings) else (cs, history)
                                            for cs, history in fuzz_parses if cs not in own])
                elif orig_parses:
                    # Only original parsed; fuzzied silently discarded.
                    commit_parses(form, orig_parses)
                elif fuzz_parses:
                    # Only fuzzied parsed; original silently discarded (not a failure).
                    commit_parses(fuzzied, fuzz_parses)
                else:
                    # Neither parsed: original is a failure; attach the fuzzied
                    # form so serialization can show both.
                    count_of_no_parses += 1
                    form.fuzzied = fuzzied
                    form.failure_reasons     = failure_memo.get(form.glyphs)
                    form.all_failure_reasons = all_failure_memo.get(form.glyphs)
                    form.failure_whys        = failure_whys_memo.get(form.glyphs)
                    statistics.failed_parses.append(form)
            else:
                # No fuzzied version: original behaviour.
                # Only a QuirkyForm's alternative glyphs are counted here;
                # the raw attested original (a separate ModernForm, processed
                # in its own iteration of this loop) never touches quirk_usage.
                quirk = (parameters.table.quirks.get(
                            (form.actual.language, form.actual.glyphs, form.actual.gloss))
                         if isinstance(form, QuirkyForm) else None)
                if quirk is not None:
                    statistics.quirk_labels[quirk.id] = (
                        f'{quirk.language} {quirk.form} ({quirk.gloss}) '
                        f'→ {quirk.alternative}')
                if orig_parses:
                    commit_parses(form, orig_parses)
                    if quirk is not None:
                        statistics.quirk_usage[quirk.id]['seen'] += 1
                        statistics.quirk_usage[quirk.id]['reconstructed'] += 1
                else:
                    count_of_no_parses += 1
                    form.failure_reasons     = failure_memo.get(form.glyphs)
                    form.all_failure_reasons = all_failure_memo.get(form.glyphs)
                    form.failure_whys        = failure_whys_memo.get(form.glyphs)
                    statistics.failed_parses.append(form)
                    if quirk is not None:
                        statistics.quirk_usage[quirk.id]['seen'] += 1

        number_of_forms += len(lexicon.forms)
        statistics.language_stats[lexicon.language] = {
            'forms':           len(lexicon.forms),
            'no_parses':       count_of_no_parses,
            'reconstructions': count_of_parses,
        }
        n = len(lexicon.forms)
        fuzz_detail = (f' ({fuzzied_count} fuzzied, {n - fuzzied_count} unfuzzied)'
                       if fuzzied_count else '')
        statistics.add_note(
            f'{lexicon.language}: {n} forms{fuzz_detail}, '
            f'{count_of_no_parses} no parses, {count_of_parses} reconstructions')
    statistics.add_stat('lexicons', len(lexicons))
    statistics.add_stat('reflexes', number_of_forms)
    statistics.add_note(f'{number_of_forms} attested forms')
    if words:
        reconstructions = share_phrase_readings(reconstructions, statistics.morph_breaks)
    statistics.add_note(f'{readings_made(reconstructions)} reconstructions generated')
    statistics.keys = reconstructions
    return reconstructions, statistics

def words_of(reading):
    """A reading's words: its correspondences between word boundaries."""
    found, word = [], []
    for c in reading:
        if c is BOUNDARIES[' ']:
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
        reading.append(BOUNDARIES[' '])
        reading += word
    return tuple(reading)

def readings_made(reconstructions):
    """How many readings reconstructions (project_back's) has, each once:
    a Phrase's as many as they are, but those an earlier Phrase of its
    language has too or that are keys themselves (share_phrase_readings)."""
    made = 0
    found = collections.defaultdict(list)   # (language, number of words) -> its Phrases' products, disjoint
    starting = collections.defaultdict(list)    # (language, number of words, a first word) -> those with it
    for key in reconstructions:
        if not isinstance(key, Phrase):
            made += 1
            continue
        where = (key.language, len(key.readings.words))
        new = []
        for product in key.readings.products:
            earlier = {id(theirs): theirs for first in product[0]
                       for theirs in starting.get((*where, first), ())}
            rest = [product]
            for theirs in earlier.values():
                rest = [less for mine in rest for less in _less(mine, theirs)]
            new += rest
        for product in new:
            for first in product[0]:
                starting[(*where, first)].append(product)
        found[where] += new
        made += sum(math.prod(map(len, product)) for product in new)
    index = collections.defaultdict(set)    # (number of words, a first word) -> its languages' products
    for (language, n), products in found.items():
        for product in products:
            for first in product[0]:
                index[n, first].add((language, id(product)))
    products = {id(product): product for each in found.values() for product in each}
    for key in reconstructions:
        if not isinstance(key, Phrase) and BOUNDARIES[' '] in key:
            words = words_of(key)
            made -= len({language for language, at in index.get((len(words), words[0]), ())
                         if all(word in products[at][i] for i, word in enumerate(words))})
    return made

def share_phrase_readings(reconstructions, morph_breaks=None):
    """reconstructions (project_back's) with each reading of a Phrase that
    a phrase of another language has too in them as that reading, its
    forms all those with it, for create_sets to make the sets it would of
    every reading of a phrase: no form of one word has it, only a phrase of
    as many words; and so a reading of a phrase made whole (a language
    whose table has a space in a cell parses a phrase whole). The rest of a
    Phrase's are kept word by word, a singleton (create_sets) for its
    isolate to show, those it shares with a phrase of its own language
    too: the same phrase twice is no set. A reading goes where the first
    form to give it would have put it, its forms in the order they gave it;
    where a phrase marks its morph boundaries, in morph_breaks (Statistics')."""
    phrases = []
    whole = []                  # the readings of a phrase made whole
    place = {}                  # a phrase, or such a reading -> where it is among the readings
    for i, key in enumerate(reconstructions):
        if isinstance(key, Phrase):
            phrases.append(key)
            place[key] = i
        elif BOUNDARIES[' '] in key:
            whole.append(key)
            place[key] = i
    if not phrases:
        return reconstructions
    # (number of words, a reading of the first) -> [(phrase, product with it)]
    index = collections.defaultdict(list)
    for phrase in phrases:
        for product in phrase.readings.products:
            for first in product[0]:
                index[len(product), first].append((phrase, product))

    def giving(words):
        """[(each phrase with the reading of these words, how many parses
        of it give it)]: a phrase's products give none twice."""
        return [(phrase, math.prod(product[i][word] for i, word in enumerate(words)))
                for phrase, product in index.get((len(words), words[0]), ())
                if all(word in product[i] for i, word in enumerate(words))]

    shared = {}                 # reading -> giving's
    for reading in whole:
        found = giving(words_of(reading))
        if found:
            shared[reading] = found
    tried = set()
    for bucket in index.values():
        for (a, mine), (b, theirs) in itertools.combinations(bucket, 2):
            if a.language == b.language or (id(a), id(mine), id(b), id(theirs)) in tried:
                continue
            tried.add((id(a), id(mine), id(b), id(theirs)))
            common = [word.keys() & their_word.keys() for word, their_word in zip(mine, theirs)]
            if all(common):
                for words in itertools.product(*common):
                    reading = reading_of_words(words)
                    if reading not in shared:
                        shared[reading] = giving(words)
    if not shared:
        return reconstructions
    if morph_breaks is not None:
        for reading, found in shared.items():
            words = words_of(reading)
            for phrase, _ in found:
                breaks = phrase.readings.breaks_of(words)
                if breaks:
                    for attested in phrase.attested_support:
                        morph_breaks.setdefault((attested, reading), breaks)

    def support(reading):
        at = place.get(reading)         # if made whole too, where
        found = shared[reading]
        return ([form for phrase, n in found if at is None or place[phrase] < at
                 for form in phrase.supports(n)]
                + (reconstructions[reading] if at is not None else [])
                + [form for phrase, n in found if at is not None and place[phrase] > at
                   for form in phrase.supports(n)])
    first_by = collections.defaultdict(list)   # phrase -> the readings it gives first
    for reading, found in shared.items():
        first = found[0][0]
        if reading not in place or place[first] < place[reading]:
            first_by[first].append(reading)
    result = collections.defaultdict(list)
    for key, forms in reconstructions.items():
        if isinstance(key, Phrase):
            for reading in first_by.get(key, ()):
                result[reading] = support(reading)
            result[key] = forms
        elif key in shared:
            if key not in result:
                result[key] = support(key)
        else:
            result[key] = forms
    return result

# we create cognate sets by comparing meaning.
#
# associated_mels_table is a single gloss->MEL lookup table (from
# mel.compile_associated_mels), built once for the whole run over the
# complete universe of attested glosses and shared by every level of the
# reconstruction tree -- create_sets never rebuilds it itself.
def create_sets(projections, statistics, associated_mels_table, only_with_mel, root=True):
    cognate_sets = set()

    attested_forms_memo = {}
    def attested_forms(support):
        if support in attested_forms_memo:
            return attested_forms_memo[support]
        else:
            attested = set()
            for x in support:
                attested |= x.attested_support
            freeze = frozenset(attested)
            attested_forms_memo[support] = freeze
            return freeze

    # A form is in the support of each of its parses, so the same glosses
    # are looked up over and over: look each up once.
    mels_by_gloss = {}
    def mels_for(gloss):
        found = mels_by_gloss.get(gloss)
        if found is None:
            found = mels_by_gloss[gloss] = tuple(
                mel.associated_mels(associated_mels_table, gloss, only_with_mel))
        return found

    for reconstruction, support in projections.items():
        distinct_mels = collections.defaultdict(list)
        # MEL-based grouping only happens at the root. Intermediate levels
        # must pass every reconstruction upward as a single, undivided
        # ProtoForm -- splitting them by gloss/MEL here would fragment one
        # phonological reconstruction into several ProtoForms sharing the
        # same glyphs but smaller, disjoint support sets. If that shape then
        # fails to compose further up the tree, each fragment counts as its
        # own failure even though the undivided form (full combined support)
        # might have succeeded. (A ProtoForm's own .mel is never read by any
        # downstream consumer except at the root -- coverage.py's walk_set
        # attributes intermediate nodes using the *root* set's mel, and the
        # next level's create_sets re-derives MEL matches from
        # attested_support, not from a child ProtoForm's stored .mel -- so
        # this is safe.)
        if root and associated_mels_table is not None:
            unmatched = []  # forms with no MEL match when only_with_mel is True
            for supporting_form in support:
                # stage0 forms also have meaning
                if isinstance(supporting_form, (ModernForm, Stage0Form, AlternateForm)):
                    matched = mels_by_gloss.get(supporting_form.gloss)
                    if matched is None:
                        matched = mels_for(supporting_form.gloss)
                    if matched:
                        for associated_mel in matched:
                            distinct_mels[associated_mel].append(supporting_form)
                    else:
                        # No MEL match (only_with_mel=True): becomes an isolate.
                        unmatched.append(supporting_form)
                else:
                    # ProtoForm from an intermediate level.  ProtoForms carry no
                    # gloss of their own; their semantic content is the union of
                    # their attested daughters' glosses.  Look up each daughter
                    # gloss in the association table and assign the ProtoForm to
                    # every MEL bucket that any daughter matches.
                    matched_mels = set()
                    for attested_form in supporting_form.attested_support:
                        if hasattr(attested_form, 'gloss') and attested_form.gloss:
                            matched_mels.update(mels_for(attested_form.gloss))
                    if matched_mels - {mel.default_mel}:
                        for m in matched_mels - {mel.default_mel}:
                            distinct_mels[m].append(supporting_form)
                    elif mel.default_mel in matched_mels:
                        distinct_mels[mel.default_mel].append(supporting_form)
                    else:
                        unmatched.append(supporting_form)
            # A form whose gloss matches no MEL goes into no set of this
            # reconstruction. Homophones are not kept together: each form goes
            # wherever its own gloss puts it, so a same-language homophone of a
            # matched form is NOT pulled into that form's set. (Forms that
            # share the reconstruction share it, nothing more.) The unmatched
            # forms parsed, so they are not failures: emit them as singletons
            # so they reach the Isolates output.
            for u in unmatched:
                frozen_u = frozenset([u])
                statistics.singleton_support.append(
                    (reconstruction, frozen_u, attested_forms(frozen_u), mel.default_mel))
        else:
            distinct_mels[mel.default_mel] = support
        for distinct_mel, support in distinct_mels.items():
            frozen_support = frozenset(support)
            attested_support = attested_forms(frozen_support)
            if not root or len({form.language for form in support}) > 1:
                cognate_sets.add((reconstruction,
                                  frozen_support,
                                  attested_support,
                                  distinct_mel))
            else:
                statistics.singleton_support.append((reconstruction,
                                                     frozen_support,
                                                     attested_support,
                                                     distinct_mel))
    if root:    # (a form no MEL takes is a singleton alone: extract_isolates)
        statistics.unmatched_alone = associated_mels_table is not None and only_with_mel
    statistics.add_note(
        f'{len(cognate_sets)} sets supported by multiple languages'
        if root else
        f'{len(cognate_sets)} cognate sets')
    return cognate_sets, statistics

# given a collection of sets, we want to find all maximal sets,
# i.e. ones which are not proper subsets of any other set in the
# collection. A support that is a proper subset of another is also a
# proper subset of a maximal one (one in no larger support), so it loses
# exactly when some larger support contains it. Every support containing
# it contains each of its members, so only the supports containing its
# least shared member need to be compared with it.
def filter_subsets(cognate_sets, statistics, root=True):
    index = 2 if root else 1
    support_class = collections.defaultdict(list)
    # collect all sets with the same support. if one loses, they all lose.
    for cognate_set in cognate_sets:
        support_class[cognate_set[index]].append(cognate_set)
    containing = collections.defaultdict(list)   # member -> supports with it
    for support in support_class:
        for member in support:
            containing[member].append(support)
    losers = set()
    for support in support_class:
        if support:
            rarest = min(support, key=lambda member: len(containing[member]))
            candidates = containing[rarest]
        else:
            candidates = support_class   # the empty support is in every other
        size = len(support)
        if any(len(other) > size and support < other for other in candidates):
            losers.update(support_class[support])
    statistics.subsets = losers
    statistics.add_note(f'threw away {len(losers)} subsets')
    statistics.add_stat('subsets_tossed', len(losers))
    return cognate_sets - losers, statistics

# pick a representative derivation, i.e. choose a reconstruction from
# reconstructions with the same supporting forms yielding the same
# surface string
def pick_derivation(cognate_sets, statistics, only_with_mel):
    uniques = {}
    # Sets with the same support and the same reconstruction string are
    # collapsed to one. Break ties on the MEL's id as well as on the
    # correspondences, or which MEL such a set is credited to would depend on
    # the order in which the candidate sets happened to be produced.
    for cognate_set in sorted(cognate_sets,
                              key=lambda cs: (correspondences_as_ids(cs[0]),
                                              str(getattr(cs[3], 'id', '') or ''))):
        key = (correspondences_as_proto_form_string(cognate_set[0]), cognate_set[1])
        uniques.setdefault(key, cognate_set)
    statistics.add_note(f'{len(uniques)} cognate sets with distinct reconstructions and distinct supporting forms')
    return uniques.values(), statistics

# ── Usage accounting for cognate sets ────────────────────────────────────────
#
# Every count shown for the table of correspondences, its classes and the
# fuzzy rules is a count of *reflexes in cognate sets*: a reflex (a form
# directly supporting a set) adds at most 1 to any one counter, however
# many times it uses the item within the word. Forms that end up as
# isolates or failures are never counted.
#
# A set's reconstruction is the tuple of correspondences its supporting
# forms were parsed with, so what each reflex used is known exactly except
# for *which variant* ("seg") of each correspondence's cell matched.
# align_parse recovers that by walking the parse against the reflex's
# glyphs the same way the tokenizer matched them (the glyphs are those that
# were parsed, i.e. already fuzzied; the table's tokens are matched as written).

def listed_note(c):
    """The run's note on a listed morph (morphology.Listed): its reflexes,
    and where they are matched: an ending's at the end of a word only."""
    where = ('at the end of a word' if c.context[1] == ['#']
             else 'where the morph canon places it')
    what = 'an innovation, no proto-form' if c.innovation else f'*{c.proto_form}'
    return (f'listed reflexes of {c.id} ({what}), {where}: '
            + '; '.join(f'{language} {", ".join(reflexes)}'
                        for language, reflexes in c.daughter_forms.items()))

def reflexes_of(c, language):
    """c's reflexes in language as a form shows them: for a listed morph
    whose cell is blank there, the regular ones (morphology.Listed.regular),
    as a regular parse of it was read as the morph. A word or clitic
    boundary's is its symbol, in every language (its daughter_forms has it
    by __missing__, which get does not call)."""
    if isinstance(c, Boundary):
        return c.daughter_forms[language]
    return c.daughter_forms.get(language) or getattr(c, 'regular', {}).get(language) or []

def align_parse(parse, glyphs, accessor):
    """Return [(correspondence, variant_index), ...] aligning parse to glyphs,
    or None when no alignment exists.

    variant_index is the position of the matched token in accessor(c), i.e.
    the index of the <seg> within the correspondence's <modern> cell. When
    several segmentations fit, longer tokens are preferred.
    """
    def ordered_tokens(c):
        tokens = []
        for index, token in enumerate(accessor(c)):
            if token == '':
                break      # same as partition_correspondences: ignore the rest
            tokens.append((index, token))
        tokens.sort(key=lambda t: -len(t[1]))
        return tokens

    options = [ordered_tokens(c) for c in parse]
    n = len(glyphs)

    def walk(i, position):
        if i == len(parse):
            return [] if position == n else None
        for (index, token) in options[i]:
            if token == '∅':           # epenthesis: consumes no text
                rest = walk(i + 1, position)
                if rest is not None:
                    return [(parse[i], index)] + rest
            elif glyphs.startswith(token, position):
                rest = walk(i + 1, position + len(token))
                if rest is not None:
                    return [(parse[i], index)] + rest
        return None

    return walk(0, 0)

def tally_set_usage(root_forms, param_tree, statistics):
    """Count the reflexes in the final cognate sets against the table of
    correspondences (rows, cells and segs). (Fuzzy rules are not counted here:
    they are counted over the input forms, see Lexicon.fuzzied_forms.)

    root_forms are the root-level ProtoForms, one per derivation of each final
    set (a set whose support can be derived in several ways appears once per
    derivation). A set is identified by its supporting forms; a reflex counts
    once for each set it belongs to, however many derivations the set has or
    times it uses an item, and counts under an item if ANY derivation of the
    set uses it for that reflex. At every level of the tree, the forms
    directly supporting a ProtoForm are its reflexes, counted against that
    level's table.
    """
    def usage_for(level):
        return statistics.toc_usage.setdefault(
            level,
            {'rows': collections.Counter(),
             'cells': collections.Counter(),
             'segs': collections.Counter()})

    derivations_of = collections.defaultdict(list)
    for proto_form in root_forms:
        derivations_of[proto_form.supporting_forms].append(proto_form)

    for derivations in derivations_of.values():
        # (level, reflex) -> what that reflex used, over all derivations of this set
        used = {}

        def walk(proto_form):
            parameters = param_tree[proto_form.language]
            level = parameters.proto_language_name
            seen_here = set()
            # a reconstruction of a merged set derives only part of the set
            own = proto_form.own_support
            for form in (own if own is not None else proto_form.supporting_forms):
                # the same attested reflex can support a set through more than
                # one form (e.g. a quirk's alternative and the original): once
                if form.attested_support in seen_here:
                    continue
                seen_here.add(form.attested_support)
                language = form.language
                item = used.setdefault((level, form.attested_support),
                                       {'language': language, 'corrs': set(),
                                        'segs': set(), 'unaligned': False})
                # as the form was parsed: its morph boundaries are not in
                # the reconstruction
                aligned = align_parse(
                    proto_form.correspondences,
                    boundary_text(form.glyphs).replace('-', ''),
                    lambda c, language=language: reflexes_of(c, language))
                item['corrs'].update(c.id for c in proto_form.correspondences
                                     if not isinstance(c, Boundary))
                if aligned is None:
                    item['unaligned'] = True
                else:
                    item['segs'].update((c.id, index) for (c, index) in aligned
                                        if not isinstance(c, Boundary))
                if isinstance(form, ProtoForm):
                    walk(form)

        for proto_form in derivations:
            walk(proto_form)

        for (level, _reflex), item in used.items():
            usage = usage_for(level)
            language = item['language']
            for c_id in item['corrs']:
                usage['rows'][c_id] += 1
                usage['cells'][(c_id, language)] += 1
            for (c_id, index) in item['segs']:
                usage['segs'][(c_id, language, index)] += 1
            if item['unaligned']:
                statistics.alignment_failures += 1

def batch_upstream(lexicons, params, only_with_mel, root, associated_mels_table,
                   progress=None, endless_ok=False):
    projections, statistics = project_back(lexicons, params, Statistics(), progress, endless_ok,
                                           words=root)
    if progress is not None:
        progress('Making sets')

    # Collect every original ModernForm that has at least one parse.
    # These must all appear somewhere in the output (set / isolate / failure).
    forms_in_projections = set()
    for support in projections.values():
        for sf in support:
            forms_in_projections |= sf.attested_support

    cognate_sets, statistics = create_sets(
        projections, statistics, associated_mels_table, only_with_mel, root)
    cognate_sets, statistics = filter_subsets(cognate_sets, statistics, root)
    final_sets, statistics = pick_derivation(cognate_sets, statistics, only_with_mel)

    # ── Checksum (invariant, not rescue) ──────────────────────────────────────
    # create_sets now emits every parsed-but-unmatched form directly to
    # singleton_support, so the residue must be empty.  If it isn't, the
    # pipeline has a new gap and we want to know about it loudly.
    in_sets = set()
    for (_, _, attested_support, _) in final_sets:
        in_sets |= attested_support
    forms_accounted_for = in_sets | set(statistics.failed_parses)
    for (_, _, attested_support, _) in statistics.singleton_support:
        forms_accounted_for |= attested_support

    silent_drops = forms_in_projections - forms_accounted_for
    if silent_drops:
        for form in sorted(silent_drops, key=lambda f: (f.language, f.glyphs)):
            print(f'WARNING: {form.language} {form.glyphs!r} ({form.gloss!r}) '
                  f'parsed but reached no output bucket — pipeline gap!')

    # Of the singletons, only those of a form in no set (an isolate) are
    # used again (extract_isolates), so only those are kept: the others were
    # most of what a big run holds (BIG SLAVIC: 400 MB of its 550).
    statistics.singleton_support = [singleton for singleton in statistics.singleton_support
                                    if not singleton[2] <= in_sets]

    return final_sets, statistics

def upstream_tree(target, tree, param_tree, attested_lexicons, only_with_mel,
                  associated_mels_table, merge_decisions=None, progress=None, endless_ok=False):
    # progress(text), if given, is told what the run is doing as it goes
    # ('Parsing cz', 'Making sets'), for REgtk to show while it runs
    # batch upstream repeatedly up the action graph tree from leaves,
    # which are necessarily attested. we filter forms with singleton
    # supporting sets for the root language
    accumulated_language_stats = {}
    accumulated_debug_notes = []
    accumulated_fuzzy_usage = collections.Counter()

    # A set's forms go in the order the user gave them -- languages as the
    # columns of the table, a language's forms as the entries of its
    # lexicon -- and only then by spelling (see ProtoForm.sorted_supporting_forms).
    entry_order = {id(form): i for lexicon in attested_lexicons.values()
                   for i, form in enumerate(lexicon.forms)}
    def input_order(form):
        return min((entry_order.get(id(attested), len(entry_order))
                    for attested in form.attested_support), default=len(entry_order))

    def rec(target, root):
        if target in attested_lexicons:
            return attested_lexicons[target]
        daughter_lexicons = [rec(daughter, False)
                             for daughter in tree[target]]
        # MEL involvement -- both strict filtering (only_with_mel) and the
        # semantic splitting create_sets does when a MEL is loaded at all --
        # is root-only: intermediate proto-languages must pass all valid
        # reconstructions upward as single, undivided ProtoForms so the root
        # has the full set of candidates to group against the MEL. Doing
        # either at intermediate levels prematurely fragments or discards
        # reconstructions, producing incomplete or artificially-split
        # cognate sets at the root (see create_sets).
        forms, statistics = batch_upstream(daughter_lexicons,
                                           param_tree[target],
                                           only_with_mel if root else False,
                                           root,
                                           associated_mels_table,
                                           progress, endless_ok)
        # Accumulate stats from every level so the top-level Statistics object
        # reflects the full tree, not just the root level.
        accumulated_language_stats.update(statistics.language_stats)
        accumulated_debug_notes.extend(statistics.debug_notes)
        accumulated_fuzzy_usage.update(statistics.fuzzy_usage)
        columns = list(param_tree[target].table.daughter_languages)
        language_order = {language: i for i, language in
                          enumerate(columns + [d for d in tree[target] if d not in columns])}
        def sort_key(form, language_order=language_order):
            return (language_order.get(form.language, len(language_order)),
                    input_order(form), form.glyphs)
        proto_forms = [ProtoForm(target, correspondences, supporting_forms,
                                 attested_support, mel, sort_key=sort_key)
                       for (correspondences, supporting_forms, attested_support, mel)
                       in forms]
        # Decisions to merge overlapping sets apply to the root's final sets.
        if root and merge_decisions:
            proto_forms, statistics.merge_report = merge_decisions_module.apply_merges(
                proto_forms, merge_decisions)
            counts = collections.Counter(entry['status'] for entry in statistics.merge_report)
            statistics.add_note(
                f"{len(statistics.merge_report)} merge decisions: {counts[merge_decisions_module.APPLIED]} applied, "
                f"{counts[merge_decisions_module.PARTIAL]} partly, {counts[merge_decisions_module.STALE]} not found")
        return Lexicon(target, proto_forms, statistics).finalize_statistics(param_tree[target])

    result = rec(target, True)
    result.statistics.language_stats = accumulated_language_stats
    result.statistics.debug_notes = accumulated_debug_notes
    result.statistics.fuzzy_usage = accumulated_fuzzy_usage
    # Usage counts are reporting only: if they cannot be made, say so in the
    # log rather than losing the reconstruction itself.
    try:
        tally_set_usage(result.forms, param_tree, result.statistics)
    except Exception as exc:
        result.statistics.add_note(
            f'WARNING: usage counts for cognate sets could not be made: {exc!r}')
    if result.statistics.alignment_failures:
        result.statistics.add_note(
            f'WARNING: {result.statistics.alignment_failures} reflexes in sets could not '
            f'be aligned to their correspondences; their segment counts are missing')
    return result

# Return a mapping from protolanguage to its associated parameter object.
# `mels` is the run's already-parsed MEL list (or None), read once by the
# caller and shared by every proto-language node -- this no longer re-reads
# the MEL file per node.
def parameter_tree_from_settings(settings, mels):
    return {language:
            read.read_correspondence_file(os.path.join(settings.directory_path,
                                                       correspondence_filename),
                                          language,
                                          mels,
                                          settings.fuzzy_filename,
                                          settings.context_match_type)
            for (language, correspondence_filename)
            in settings.proto_languages.items()}

# Read the MEL file once and compile the single gloss->MEL association table
# for the whole run, over the complete universe of attested glosses. Every
# tree level, plus later coverage reporting, reuses this same table instead
# of rebuilding it.
def semantic_setup(settings, attested_lexicons):
    mels = (read.read_mel_file(settings.mel_filename)
            if settings.mel_filename else None)
    associated_mels_table = mel.compile_associated_mels(
        mels, utils.all_glosses(attested_lexicons))
    return mels, associated_mels_table

def is_tree(upstream_graph):
    """True if the action graph (proto-language -> daughters) has a daughter
    that is itself a proto-language, i.e. there is a mesolanguage."""
    return any(daughter in upstream_graph
               for daughters in upstream_graph.values() for daughter in daughters)

def upstream(settings, attested_lexicons=None, only_with_mel=False):
    # attested_lexicons may be passed in already read (e.g. REwww's
    # interactive runs); otherwise read them from settings.
    if attested_lexicons is None:
        attested_lexicons = read.read_attested_lexicons(settings)
    mels, associated_mels_table = semantic_setup(settings, attested_lexicons)
    param_tree = parameter_tree_from_settings(settings, mels)
    import proto_tables
    proto_tables.borrow_columns(param_tree, settings.upstream, getattr(settings, 'columns', None))
    result = upstream_tree(settings.upstream_target,
                           settings.upstream,
                           param_tree,
                           attested_lexicons,
                           only_with_mel,
                           associated_mels_table,
                           merge_decisions_module.read_merges(
                               getattr(settings, 'merges_filename', None)))
    # A tree has at least one proto-language below the target (a
    # mesolanguage). Anything else, including an Upstream that just lists a
    # subset of the attested languages, is flat: sets get integer ids.
    result.statistics.is_tree = is_tree(settings.upstream)
    # Stash the shared, already-computed objects on the statistics so the
    # coverage report can reuse them without re-reading or re-normalizing.
    result.statistics.mels = mels
    result.statistics.associated_mels_table = associated_mels_table
    result.statistics.attested_lexicons = attested_lexicons
    # Reporting only, like the usage counts: never lose the reconstruction.
    try:
        result.statistics.overlap = overlaps.analyze(
            *overlaps.sets_from_forms(result.forms)).metrics()
        o = result.statistics.overlap
        result.statistics.add_note(
            f"{o['reflexes_in_multiple_sets']} of {o['reflexes']} reflexes are in more than one set; "
            f"{o['sets_overlapping']} of {o['sets']} sets overlap another, in {o['clusters']} clusters")
    except Exception as exc:
        result.statistics.add_note(f'WARNING: overlap statistics could not be made: {exc!r}')
    add_families(result, param_tree.get(settings.upstream_target),
                 associated_mels_table, only_with_mel)
    return result

def add_families(result, root_parameters, associated_mels_table, only_with_mel,
                 progress=None):
    """The families above the word (morphology.families) of a run's result,
    when the root's table has a morphology, in result.statistics.families,
    with notes that count them; otherwise None there. The table's
    morphology goes in result.statistics.morphology. progress(text), if
    given, is told each level as it is made ('Stem families')."""
    statistics = result.statistics
    statistics.morphology = getattr(root_parameters, 'morphology', None)
    statistics.families = None
    if statistics.morphology is None:
        return result
    import morphology
    statistics.families = morphology.families(
        statistics.morphology, statistics, result.forms, associated_mels_table,
        only_with_mel, supra=root_parameters.syllable_canon.supra_segmentals,
        progress=progress)
    for note in morphology.summary(statistics.families):
        statistics.add_note(note)
    return result

def print_form(form, level):
    if isinstance(form, (ModernForm, AlternateForm)):
        print('  ' * level + str(form))
    elif isinstance(form, ProtoForm):
        print('  ' * level + str(form) + ' ' +
              correspondences_as_ids(form.correspondences))
        for supporting_form in form.sorted_supporting_forms():
            print_form(supporting_form, level + 1)
    elif isinstance(form, Stage0Form):
        print(" TODO don't know how to display Stage0FOrm yet ")

def print_sets(lexicon):
    # for form in lexicon.forms:
    for form in sorted(lexicon.forms, key=lambda corrs: correspondences_as_ids(corrs.correspondences)):
        print_form(form, 0)

def dump_sets(lexicon, filename):
    out = sys.stdout
    with open(filename, 'w', encoding='utf-8') as sys.stdout:
        print_sets(lexicon)
    sys.stdout = out

def dump_xml_sets(sets, languages, filename, only_with_mel):
    serialize.serialize_sets(sets, languages, filename, only_with_mel)

def dump_keys(lexicon, filename):
    out = sys.stdout
    forms = []
    with open(filename, 'w', encoding='utf-8') as sys.stdout:
        for reconstruction, support in lexicon.statistics.keys.items():
            if isinstance(reconstruction, Phrase):
                # each word's readings, not every combination of them
                words = reconstruction.readings.words
                for i, word in enumerate(words):
                    for reading in {reading: None for product in reconstruction.readings.products
                                    for reading in product[i]}:
                        for support1 in support:
                            forms.append(
                                f'{support1}\t*{correspondences_as_proto_form_string(reading)}'
                                f'\t*{correspondences_as_ids(reading)}'
                                f'\tword {i + 1} of {len(words)}, {word}')
                continue
            proto_form_string = correspondences_as_proto_form_string(reconstruction)
            id_string = correspondences_as_ids(reconstruction)
            for support1 in support:
                forms.append(str(support1) + f'\t*{proto_form_string}\t*{id_string}')
        print('\t'.join('language & form,gloss,id,protoform,correspondences'.split(',')))
        for i,f in enumerate(sorted(forms)):
            if i > 100000:
                print('**** output terminated after 100,000 lines')
                break
            print(f)
        print('***failures')
        for failure in lexicon.statistics.failed_parses:
            print(str(failure))
    sys.stdout = out

# only works for non-tree lexicons for now (because of the str method)
def compare_support(lex1_forms, forms):
    # FIXME: there's a subtle dependency here on the Form.str method.
    return sorted([str(k) for k in lex1_forms]) == sorted([str(k) for k in forms])

def set_compare(lex1, lex2, languages):
    union = lex1 + lex2
    list_of_sf = collections.defaultdict(list)
    overlap = collections.defaultdict(list)
    for i in union:
        # print(i)
        for j in i.supporting_forms:
            # print(f'   {j}')
            if not i in list_of_sf[j]:
                list_of_sf[j].append(i)

    graph = collections.defaultdict(list)
    pfms = set()
    for i, form in enumerate(list_of_sf):
        sets = list_of_sf[form]
        for protoform in sets:
            pformshort = f'{protoform.glyphs} {correspondences_as_ids(protoform.correspondences)}'
            try:
                reflexshort = f'{form.language} {form.glyphs} {form.gloss}'
            except:
                reflexshort = f'{form.language} {form.glyphs} {i}'
            pfms.add(pformshort)
            if not pformshort in graph[reflexshort]:
                graph[reflexshort].append(pformshort)

    pfms = list(pfms)
    refs = list(graph.keys())

    return list_of_sf, graph, pfms, refs



def make_set(l1,l2,diff, union):
    MF = []
    for s in sorted(diff):
        for x in diff[s]:
            m = deepcopy(union[x])
            m.membership = s
            MF.append(m)
    # ProtoForm(lexicon.language, correspondences, supporting_forms, attested_support, mel)
    return ProtoForm(l1.language,
              l1.correspondences,
              MF,
              MF,
              l1.mel
              )


# Compare two proto-lexicons and return a sub-proto-lexicon with the
# forms only in lexicon1, and a sub-proto-lexicon with the forms only
# in lexicon2. We consider two proto-forms the same if they have the
# same glyphs and the same attested support. This ignores variations
# in rule history or the exact correspondences used.
def compare_proto_lexicons_modulo_details(lexicon1, lexicon2):
    language = lexicon1.language
    assert language == lexicon2.language
    def form_key(form):
        return (form.glyphs, form.attested_support)

    dict1 = {form_key(f): f for f in lexicon1.forms}
    dict2 = {form_key(f): f for f in lexicon2.forms}

    set1_keys = set(dict1.keys())
    set2_keys = set(dict2.keys())

    only_in_1 = [dict1[k] for k in set1_keys - set2_keys]
    only_in_2 = [dict2[k] for k in set2_keys - set1_keys]

    return (Lexicon(language, only_in_1, None),
            Lexicon(language, only_in_2, None))

def compare_proto_lexicons(lexicon1, lexicon2, languages):
    table = collections.defaultdict(list)
    common = set()
    only_lex2 = set()
    for form in lexicon1.forms:
        table[form.glyphs].append(form)
    for form in lexicon2.forms:
        if table[form.glyphs] == []:
            only_lex2.add(form)
        else:
            lex1_forms = table[form.glyphs]
            form_matched = False
            for lex1_form in lex1_forms:
                if compare_support(lex1_form.supporting_forms, form.supporting_forms):
                    common.add(lex1_form)
                    form_matched = True
            if not form_matched:
                only_lex2.add(form)
    only_lex1 = set(lexicon1.forms).difference(common)
    ncommon = len(common)
    nl1 = len(lexicon1.forms)
    nl2 = len(lexicon2.forms)
    precision = ncommon / nl1
    recall = ncommon / nl2
    fscore = 2 * (precision * recall) / (precision + recall)
    # TODO: is it useful to simply print these stats. Ever?
    print(f'Number of sets in lexicon 1: {nl1}')
    print(f'Number of sets in lexicon 2: {nl2}')
    print(f'Number of sets in common: {ncommon}')
    print(f'Number of sets only in lexicon 1: {len(only_lex1)}')
    print(f'Number of sets only in lexicon 2: {len(only_lex2)}')
    print('Assuming set 1 is gold:')
    print(f'  Precision: {precision}')
    print(f'  Recall: {recall}')
    print(f'  F-score: {fscore}')
    # TODO: leave in for now, but figure out how to render the diff better..
    # print(f'Sets only in lexicon1:')
    # for form in only_lex1:
    #     print_form(form, 0)
    # print(f'Sets only in lexicon2:')
    # for form in only_lex2:
    #     print_form(form, 0)
    # print('Sets in common:')
    # for form in common:
    #     print_form(form, 0)
    list_of_sf, graph, pfms, refs = set_compare(list(only_lex1), list(only_lex2), languages)

    return {
        'number_of_sets_in_lexicon_1': nl1,
        'number_of_sets_in_lexicon_2': nl2,
        'number_of_sets_in_common': ncommon,
        'number_of_sets_only_in_lexicon_1': len(only_lex1),
        'number_of_sets_only_in_lexicon_2': len(only_lex2),
        'venn': f'{len(only_lex1)},{len(only_lex2)},{ncommon}',
        'precision': ('{:04.3f}'.format(precision), 'float'),
        'recall': ('{:04.3f}'.format(recall), 'float'),
        'fscore': ('{:04.3f}'.format(fscore), 'float'),
        'sets_in_common': list(common),
        'sets_only_in_lexicon1': list(only_lex1),
        'sets_only_in_lexicon2': list(only_lex2),
        'list_of_sf': list_of_sf,
        'number_of_pfms': len(pfms),
        'number_of_refs': len(refs),
        'graph': graph,
        'pfms': pfms,
        'refs': refs
    }

# Collect isolates from the `singleton' cognate sets and return a
# dictionary of isolates to all the singleton sets they belong in. An
# isolate is a modern form which exists only in singleton sets and not
# in any real cognate sets (those with support of more than 2). We do
# this by collecting all non-isolate forms in the lexicon and then
# grovelling over the singleton sets. This process can be done
# post-subset-filtering since non-isolates do not get lost during
# filtering.
def extract_isolates(lexicon, limit=None, words=False):
    """{isolate (a form in no set): [its reconstructions as ProtoForms]};
    with limit, at most that many of each, for a display that shows no
    more: a big run's isolates have hundreds of thousands. With words, a
    phrase whose readings are every combination of its words' has them
    word by word instead (PhraseReadings), limit of each word's; without,
    a phrase kept so (Phrase) has its first limit made, or, with no limit,
    its first PHRASE_RECONSTRUCTIONS_MADE: tang Xkoleː lase nio has 85
    million readings.

    Both come in the same order every run, though the singletons do not
    (statistics.keys has a form's parses in the order of a set of tuples
    of correspondences, which hash by address). An isolate's
    reconstructions go by their correspondences' ids (each one's, then
    its proto-form: see _CorrespondencePlaces), then their MEL's, much as
    pick_derivation sorts sets, and limit takes the first of them.
    The isolates go in the order of the forms whose parses first gave
    them (in statistics.keys, the first form of each reconstruction: the
    forms come in the input's order); of those one form's parses first
    gave, that form first, then the others by language, spelling and
    gloss."""
    non_isolate_forms = set()
    for proto_form in lexicon.forms:
        non_isolate_forms |= proto_form.attested_support
    statistics = lexicon.statistics
    keys = getattr(statistics, 'keys', None) or {}
    singletons = {}     # isolate → the singletons it is in
    order = []          # the isolates
    group = []          # the isolates the parses of the latest form gave first
    giver = None        # that form's attested_support

    def put_group():
        if len(group) > 1:
            group.sort(key=lambda form: (form.attested_support is not giver,
                                         _form_order(form)))
        order.extend(group)
        group.clear()

    for singleton in statistics.singleton_support:
        correspondences, supporting_forms, attested_support, _ = singleton
        # Build a map from original ModernForm → FuzzyForm for this set,
        # so that isolates rendered via fuzzying carry both forms.
        fuzzied_by_actual = {sf.actual: sf for sf in supporting_forms
                             if isinstance(sf, FuzzyForm)}
        for form in attested_support:
            if form not in non_isolate_forms:
                effective_form = (fuzzied_by_actual.get(form, form) if fuzzied_by_actual
                                  else form)
                found = singletons.get(effective_form)
                if found is not None:
                    found.append(singleton)
                    continue
                singletons[effective_form] = [singleton]
                # the singletons of one form's parses come together, as its
                # parses do in keys, where the first form to give a
                # reconstruction is first
                given = keys.get(correspondences)
                first = given[0].attested_support if given else singleton
                if first is not giver:
                    put_group()
                    giver = first
                group.append(effective_form)
    put_group()

    places = _CorrespondencePlaces()
    givers = _PhraseGivers(statistics.singleton_support,
                           getattr(statistics, 'unmatched_alone', False))
    isolates = collections.defaultdict(list)
    for form in order:
        isolates[form] = _readings_of(form, lexicon.language, singletons[form], limit, places,
                                      words, givers)
    return isolates

class _PhraseGivers:
    """The Phrases of a run's singletons, for each reading of a phrase's
    isolate to have as support every form of its language with it under
    its MEL, as the reading's singleton would have had (create_sets): two
    phrases spelt apart may share readings (syang ˥ke ˥ʃi and ˥kja ˥ʃi,
    fuzzied, coiffer), as may a form's stage-0 forms' Phrases. A form whose
    gloss no MEL takes, with only_with_mel, is a singleton alone
    (unmatched_alone: create_sets)."""
    def __init__(self, singleton_support, unmatched_alone=False):
        self.unmatched_alone = unmatched_alone
        self.under = {}         # (id(phrase), id(mel)) -> its forms with that MEL (a singleton's)
        self.index = None       # (language, number of words, a first word) -> [(phrase, product)]
        self.phrases = {}
        for singleton in singleton_support or ():
            phrase = singleton[0]
            if isinstance(phrase, Phrase):
                self.under[id(phrase), id(singleton[3])] = singleton[1]
                self.phrases[id(phrase)] = phrase
        self.attested = {}      # support -> its attested forms (create_sets' attested_forms)
        self.alone_memo = {}    # id(a product) -> alone's

    def support(self, language, words, m, own):
        """The support of the reading of these words (one of each word) of
        a phrase of language under MEL m, as commit_parses and create_sets
        would have put it, a stage-0 form once a parse, for an isolate
        whose Phrases' forms under each MEL are own ({(id(phrase), id(m)):
        forms}, its singletons')."""
        alone = self.unmatched_alone and m is mel.default_mel
        found = []
        for phrase, product in self._index().get((language, len(words), words[0]), ()):
            if all(word in readings for word, readings in zip(words, product)):
                forms = own.get((id(phrase), id(m)))
                if forms is None and not alone:
                    forms = self.under.get((id(phrase), id(m)))
                if forms:
                    parses = math.prod(readings[word] for word, readings in zip(words, product))
                    found += [Stage0Form(form.modern, form.history) for form in forms
                              if isinstance(form, Stage0Form) for _ in range(parses)]
                    found += [form for form in forms if not isinstance(form, Stage0Form)]
        return frozenset(found)

    def _index(self):
        if self.index is None:
            self.index = collections.defaultdict(list)
            for phrase in self.phrases.values():
                for product in phrase.readings.products:
                    for first in product[0]:
                        self.index[phrase.language, len(product), first].append((phrase, product))
        return self.index

    def alone(self, phrase, product):
        """Whether no other product of a Phrase has a reading of this one."""
        found = self.alone_memo.get(id(product))
        if found is None:
            others = {id(theirs): theirs for first in product[0]
                      for _, theirs in self._index().get((phrase.language, len(product), first), ())
                      if theirs is not product}
            found = self.alone_memo[id(product)] = not any(
                all(mine.keys() & their_word.keys() for mine, their_word in zip(product, theirs))
                for theirs in others.values())
        return found

    def forms(self, phrase, m, own):
        """support's of a reading only phrase has, if that is its forms
        under m whatever the reading (no stage-0 form among them); else None."""
        forms = own.get((id(phrase), id(m)))
        if forms is None and not (self.unmatched_alone and m is mel.default_mel):
            forms = self.under.get((id(phrase), id(m)))
        if forms is None:
            return frozenset()
        return None if any(isinstance(form, Stage0Form) for form in forms) else forms

    def attested_of(self, support):
        found = self.attested.get(support)
        if found is None:
            found = self.attested[support] = frozenset().union(
                *(form.attested_support for form in support))
        return found

# the reconstructions (a reading under a MEL) made of a phrase kept word by
# word (Phrase), when all are asked for: TGTM C2023-09-14-ed pra ³wo ¹tʰjepɤ
# has 1,827,360 (67,680 readings, each under 27 MELs)
PHRASE_RECONSTRUCTIONS_MADE = 2000000

class PhraseReadings:
    """An isolate's readings, a phrase's, word by word, as the Isolates
    pane shows them (extract_isolates, with words). words: for each word,
    (its text, its readings as ProtoForms, how many it has), every
    combination of a reading of each word a reading of the phrase, those
    made, with a limit, the first limit of them; mels: the MELs its
    readings are under, each under every one."""
    def __init__(self, words, mels):
        self.words = words
        self.mels = mels

def _readings_of(form, language, singletons, limit, places, words, givers):
    """An isolate's readings, its singletons' (extract_isolates)."""
    phrases = {}            # id(WordReadings) -> a Phrase with them
    for singleton in singletons:
        if isinstance(singleton[0], Phrase):
            phrases.setdefault(id(singleton[0].readings), singleton[0])
    if not phrases:
        found = _word_by_word(form, language, singletons, limit, places) if words else None
        if found is not None:
            return found
        return [ProtoForm(language, *singleton)
                for singleton in _first_singletons(singletons, limit, places)]
    # its readings are its Phrases' (a form's stage-0 forms' each), the ones
    # another language's shares among them
    phrases = list(phrases.values())
    sources = [(phrase, product) for phrase in phrases for product in phrase.readings.products]
    others = [singleton for singleton in singletons if not isinstance(singleton[0], Phrase)]
    made = {(singleton[0], id(singleton[3])) for singleton in others}   # (a reading, id(its MEL))
    own = {}            # (id(phrase), id(mel)) -> its forms in the isolate's singletons
    for singleton in singletons:
        if isinstance(singleton[0], Phrase):
            key = (id(singleton[0]), id(singleton[3]))
            own[key] = own.get(key, frozenset()) | singleton[1]
    mels = sorted({id(singleton[3]): singleton[3] for singleton in singletons}.values(),
                  key=lambda m: str(getattr(m, 'id', '') or ''))
    attested = next(singleton[2] for singleton in singletons if isinstance(singleton[0], Phrase))
    texts = phrases[0].readings.words
    if (words and all(len(product) == len(texts) for _, product in sources)
            and not any(not any(_gives(phrase, singleton[0]) for phrase in phrases)
                        for singleton in others)):
        each = [{} for _ in texts]      # a word's reading -> {id(phrase): its support} of those with it
        for phrase, product in sources:
            for found, word in zip(each, product):
                for reading in word:
                    found.setdefault(reading, {})[id(phrase)] = phrase.support
        if math.prod(map(len, each)) == sum(phrase.readings.count() for phrase in phrases):
            return _phrase_readings(language, texts, each, attested, mels, limit, places)
    # the first readings, of every product and the others, in _first_singletons' order
    def place(reading):
        return tuple(map(places.__getitem__, reading))
    between = (BOUNDARIES[' '],)

    def mel_order(m):
        return str(getattr(m, 'id', '') or '')

    def made_of(phrase, product):
        # a word before another goes by its places and then the boundary's
        last = len(product) - 1
        each = [_in_order(word, places) if i == last else
                [w[:-1] for w in _in_order([w + between for w in word], places)]
                for i, word in enumerate(product)]
        alone = givers.alone(phrase, product)
        for combination in itertools.product(*each):
            yield place(reading_of_words(combination)), combination, phrase, alone

    quick = {}          # (id(phrase), id(mel)) -> givers.forms'

    most = limit if limit is not None else PHRASE_RECONSTRUCTIONS_MADE

    def phrases_made():
        n = 0           # reconstructions made
        for at, alike in itertools.groupby(
                heapq.merge(*itertools.starmap(made_of, sources), key=lambda made: made[0]),
                key=lambda made: made[0]):
            # (two Phrases of a form may share a reading)
            by = {}
            for _, combination, phrase, alone in alike:
                by.setdefault(combination, []).append((phrase, alone))
            for combination, giving in by.items():
                reading = reading_of_words(combination)
                for m in mels:
                    if (reading, id(m)) in made:    # (a singleton of its own: others)
                        continue
                    # most readings only their own product has: their support
                    # is its forms under m, if no stage-0 form, whatever the reading
                    support = None
                    if len(giving) == 1 and giving[0][1]:
                        key = (id(giving[0][0]), id(m))
                        support = quick.get(key, quick)
                        if support is quick:
                            support = quick[key] = givers.forms(giving[0][0], m, own)
                    if support is None:
                        support = givers.support(phrases[0].language, combination, m, own)
                    if support:
                        if n == most:
                            return
                        n += 1
                        yield (at, mel_order(m)), ProtoForm(language, reading, support,
                                                            givers.attested_of(support), m)

    def others_made():
        for singleton in _first_singletons(others, limit, places):
            yield (place(singleton[0]), mel_order(singleton[3])), ProtoForm(language, *singleton)
    return [proto_form for _, proto_form in
            itertools.islice(heapq.merge(phrases_made(), others_made(), key=lambda made: made[0]),
                             limit)]

def _gives(phrase, reading):
    """Whether a Phrase has this reading."""
    if BOUNDARIES[' '] not in reading:
        return False
    words = words_of(reading)
    return any(len(product) == len(words) and all(word in product[i] for i, word in enumerate(words))
               for product in phrase.readings.products)

def _word_by_word(form, language, singletons, limit, places):
    """An isolate's readings word by word (PhraseReadings), if it is a
    phrase made whole whose readings are every combination of its words'
    (HALE73 tuk ˥tsə ²tsjuwə ¹tsəm: 6 × 39 × 4); else None."""
    readings = {singleton[0] for singleton in singletons}
    texts = boundary_text(form.glyphs).split(' ')
    if len(texts) < 2 or not all(BOUNDARIES[' '] in reading for reading in readings):
        return None
    each = [{} for _ in texts]          # a word's reading -> {str(form): form} supporting it
    for singleton in singletons:
        words = words_of(singleton[0])
        if len(words) != len(texts):
            return None
        for found, word in zip(each, words):
            found.setdefault(word, {}).update((str(f), f) for f in singleton[1])
    if math.prod(map(len, each)) != len(readings):
        return None
    mels = sorted({id(singleton[3]): singleton[3] for singleton in singletons}.values(),
                  key=lambda m: str(getattr(m, 'id', '') or ''))
    return _phrase_readings(language, texts, each, singletons[0][2], mels, limit, places)

def _phrase_readings(language, texts, each, attested, mels, limit, places):
    """PhraseReadings of words texts with readings each ({reading: {key:
    a form supporting it}} each, in the order they came)."""
    words = []
    for text, readings in zip(texts, each):
        first = _in_order(readings, places)[:limit]
        words.append((text, [ProtoForm(language, word, tuple(readings[word].values()), attested,
                                       None) for word in first],
                      len(readings)))
    return PhraseReadings(words, mels)

class _CorrespondencePlaces(dict):
    """{correspondence: where it goes among others}, each found once: by id,
    as correspondences_as_ids writes it, then by what tells apart those of
    one id, as the listed morphs of one id are (SLAVIC's ADJ.LONG, *ŭjĭ
    and *ĭjĭ)."""
    def __missing__(self, c):
        place = self[c] = ('%4s' % c.id, str(c.proto_form), tuple(c.syllable_types),
                           str(c.context), str(sorted(c.daughter_forms.items())))
        return place

def _in_order(readings, places):
    """readings in _first_singletons' order: by their correspondences one
    by one, a reading before those it begins, those of correspondences
    alike in place (of one id, told apart only by their expanded contexts)
    in the order they came."""
    found = []
    def take(readings, at):
        buckets = {}
        for reading in readings:
            buckets.setdefault(reading[at] if at < len(reading) else None, []).append(reading)
        found.extend(buckets.pop(None, ()))
        for c in sorted(buckets, key=places.__getitem__):
            bucket = buckets[c]
            if len(bucket) == 1:
                found.append(bucket[0])
            else:
                take(bucket, at + 1)
    take(list(readings), 0)
    return found

def _first_singletons(singletons, limit, places):
    """The first limit of singletons (all, if limit is None) in the order
    of their reconstructions: by their correspondences one by one (places),
    a reconstruction before those it begins, then by MEL id. They are
    sorted a correspondence at a time, so that of an isolate's hundred
    thousand reconstructions (BIG SLAVIC) only those that begin first are
    sorted further."""
    if len(singletons) == 1:
        return singletons[:limit]
    first = []
    def take(singletons, at):
        # singletons whose reconstructions agree before at
        buckets = {}
        for singleton in singletons:
            correspondences = singleton[0]
            c = correspondences[at] if at < len(correspondences) else None
            bucket = buckets.get(c)
            if bucket is None:
                buckets[c] = [singleton]
            else:
                bucket.append(singleton)
        ended = buckets.pop(None, ())   # the same reconstruction: by MEL
        first.extend(sorted(ended, key=lambda s: str(getattr(s[3], 'id', '') or '')))
        for c in sorted(buckets, key=places.__getitem__):
            if limit is not None and len(first) >= limit:
                return
            bucket = buckets[c]
            if len(bucket) == 1:
                first.append(bucket[0])
            else:
                take(bucket, at + 1)
    take(singletons, 0)
    return first[:limit]

def _form_order(form):
    """Forms (of no set) by language, spelling and gloss; an alternate form
    by the form it stands for as well."""
    actual = getattr(form, 'actual', form)
    return (form.language, form.glyphs, form.gloss or '',
            type(form).__name__, actual.glyphs)

# Given a lexicon of protoforms, return a mapping between cognate sets
# and possible reconstructions.
def collate_proto_lexicon(proto_lexicon):
    mapping = collections.defaultdict(list)
    for proto_form in proto_lexicon:
        mapping[proto_form.supporting_forms].append(proto_form)
    return mapping
