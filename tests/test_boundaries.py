"""Boundaries a form marks: '-' between morphs, '=' before a clitic, a
space between words (RE.BOUNDARY_SYMBOLS).

A morph boundary is seen through and taken out of the reconstruction again,
so a form parses alike with or without it; where it was is kept. A clitic or
word boundary ends a phonological word, which must be able to end there, and
starts the syllable canon again; it stays in the reconstruction."""

import collections
import types

import RE

LANGUAGE = 'x'


def parameters(rows=(), canon='(CV)+'):
    """A table where each of p, t, k, a, i corresponds to itself, plus rows
    (ID, Context, Slot, *, x)."""
    table = RE.TableOfCorrespondences([LANGUAGE])
    for segment in 'ptkai':
        slot = 'V' if segment in 'ai' else 'C'
        table.add_correspondence(RE.Correspondence.from_row(
            [segment, '', slot, segment, segment], [LANGUAGE]))
    for row in rows:
        table.add_correspondence(RE.Correspondence.from_row(list(row), [LANGUAGE]))
    syllable_canon = RE.SyllableCanon({'V': ['a', 'i']}, canon, [], 'constituent')
    return RE.Parameters(table, syllable_canon, 'P', None, None)


def reconstructions(form, params=None):
    """{(proto-form, morph breaks)} of form."""
    params = params or parameters()
    lexicon = RE.Lexicon(LANGUAGE, [RE.ModernForm(LANGUAGE, form, 'gloss', 'x.1')])
    projections, statistics = RE.project_back([lexicon], params, RE.Statistics())
    attested = lexicon.forms[0]
    return {(RE.correspondences_as_proto_form_string(cs),
             statistics.morph_breaks.get((attested, cs), ()))
            for cs in projections}


def test_a_morph_boundary_does_not_change_the_reconstruction():
    assert reconstructions('pata') == {('pata', ())}
    assert reconstructions('pa-ta') == {('pata', (2,))}
    assert reconstructions('pa-ta-ki') == {('pataki', (2, 4))}


def test_contexts_see_through_a_morph_boundary():
    # t may be *d before i, also across a boundary
    rows = [('d', '_i', 'C', 'd', 't')]
    assert reconstructions('pati', parameters(rows)) == {('pati', ()), ('padi', ())}
    assert reconstructions('pat-i', parameters(rows)) == {('pati', (3,)), ('padi', (3,))}
    assert reconstructions('pata', parameters(rows)) == {('pata', ())}


def test_the_canon_sees_through_a_morph_boundary():
    # pat-a: the canon (CV)+ is met by pata as a whole, not by pat
    assert reconstructions('pat-a') == {('pata', (3,))}


def test_a_word_boundary_stays_in_the_reconstruction():
    assert reconstructions('pata ki') == {('pata ki', ())}


def test_a_clitic_boundary_too():
    assert reconstructions('pata=ki') == {('pata=ki', ())}


def test_each_word_must_meet_the_canon():
    # 'pat aki' as one word would be (CV)+, but pat is not a word
    assert reconstructions('pat aki') == set()


def test_a_word_must_be_able_to_end_before_a_word_boundary():
    # k is *g only at the end of a word
    rows = [('g', '_#', 'C', 'g', 'k')]
    params = parameters(rows, canon='(CV)+|(CV)*CVC')
    assert ('patag ki', ()) in reconstructions('patak ki', params)
    assert ('patag', ()) in reconstructions('patak', params)
    assert not any(pfm.startswith('pag') for pfm, _ in reconstructions('pak-ata', params))


def test_spaces_are_tidied_before_parsing():
    assert reconstructions('  pata   ki ') == {('pata ki', ())}


def test_a_form_of_only_boundaries_is_missing_not_a_failure():
    lexicon = RE.Lexicon(LANGUAGE, [RE.ModernForm(LANGUAGE, '-------', 'liver', 'x.1')])
    projections, statistics = RE.project_back([lexicon], parameters(), RE.Statistics())
    assert not projections and not statistics.failed_parses


def test_a_word_that_cannot_end_says_so():
    lexicon = RE.Lexicon(LANGUAGE, [RE.ModernForm(LANGUAGE, 'pat aki', 'gloss', 'x.1')])
    _, statistics = RE.project_back([lexicon], parameters(), RE.Statistics())
    (failed,) = statistics.failed_parses
    assert failed.failure_reasons


def test_a_phrase_is_its_words_readings_in_every_combination():
    # parsed a word at a time: t is also *d
    rows = [('d', '', 'C', 'd', 't')]
    assert reconstructions('pata ti', parameters(rows)) == {
        ('pata ti', ()), ('pada ti', ()), ('pata di', ()), ('pada di', ())}


def test_a_phrase_says_why_its_first_word_with_no_parse_has_none():
    # as the search of the whole phrase did, but the words before it, which
    # parse, are the text they take, and their dead ends are not told
    for form, place, reason in [
            ('pata tixa pa', 7, "Constituent “xa pa” not found after 'pata ' + 't' t + 'i' i"),
            ('pata tik pa', 8, "'pata ' + 't' t + 'i' i + 'k' k : "
                               "the word cannot end before word boundary ' '"),
            ('pat aki', 3, "'p' p + 'a' a + 't' t : the word cannot end before word boundary ' '")]:
        lexicon = RE.Lexicon(LANGUAGE, [RE.ModernForm(LANGUAGE, form, 'gloss', 'x.1')])
        _, statistics = RE.project_back([lexicon], parameters(), RE.Statistics())
        (failed,) = statistics.failed_parses
        assert failed.failure_reasons == [reason]
        assert failed.all_failure_reasons == {place: [reason]}


def test_a_reconstruction_divided_in_two_places_keeps_the_later_whatever_the_order(monkeypatch):
    # *t is nothing in x: pa-ki is *pat-ki or *pa-tki, one reconstruction;
    # the later division is kept, *t with the morph before, as a final
    rows = [('t0', '', 'C', 't', '∅')]
    params = parameters(rows, canon='(C?VC?)+')
    make_tokenizer = RE.make_tokenizer
    for backwards in (False, True):
        def ordered(*args, **kw):
            tokenize = make_tokenizer(*args, **kw)
            return lambda form, statistics: sorted(
                tokenize(form, statistics), reverse=backwards,
                key=lambda parse: [i for i, c in enumerate(parse) if c is RE.BOUNDARIES['-']])
        monkeypatch.setattr(RE, 'make_tokenizer', ordered)
        assert ('patki', (3,)) in reconstructions('pa-ki', params)
        assert ('patki', (2,)) not in reconstructions('pa-ki', params)



# ── a phrase kept word by word ──────────────────────────────────────────────────

# t is also *d in x; y's d is *d
T_IS_D = [('d', '', 'C', 'd', 't', 'd')]


def run_words(entries, rows=T_IS_D):
    """The sets and statistics of a run of lexicons {language: [form]} of x
    and y, whose table is parameters()' and rows (ID, Context, Slot, *, x, y),
    a phrase kept word by word, as at the root of a run."""
    languages = ['x', 'y']
    table = RE.TableOfCorrespondences(languages)
    for segment in 'ptkai':
        table.add_correspondence(RE.Correspondence.from_row(
            [segment, '', 'V' if segment in 'ai' else 'C', segment, segment, segment], languages))
    for row in rows:
        table.add_correspondence(RE.Correspondence.from_row(list(row), languages))
    params = RE.Parameters(table, RE.SyllableCanon({'V': ['a', 'i']}, '(CV)+', [], 'constituent'),
                           'P', None, None)
    lexicons = [RE.Lexicon(lg, [RE.ModernForm(lg, f, f'gloss {i}', f'{lg}.{i}')
                                for i, f in enumerate(forms)])
                for lg, forms in entries.items()]
    return RE.batch_upstream(lexicons, params, False, True, None)


def proto_lexicon(word_sets, statistics):
    return types.SimpleNamespace(forms=[RE.ProtoForm('P', *s) for s in word_sets],
                                 statistics=statistics, language='P')


def protos(proto_forms):
    return [RE.correspondences_as_proto_form_string(p.correspondences) for p in proto_forms]


def test_a_phrase_s_readings_are_kept_word_by_word_each_counted_once():
    # tang Xkoleː lase nio has 1,040 × 224 × 367 readings, too many to make
    _, statistics = run_words({'x': ['pata ti']})
    (phrase,) = statistics.keys
    assert isinstance(phrase, RE.Phrase) and phrase.readings.words == ['pata', 'ti']
    assert phrase.readings.count() == 4 and phrase.readings.parses() == 4
    assert '4 reconstructions generated' in statistics.notes


def test_a_reading_a_phrase_of_another_language_shares_makes_a_set_as_it_would_made():
    word_sets, statistics = run_words({'x': ['pata ti'], 'y': ['pata di']})
    assert [(RE.correspondences_as_proto_form_string(cs), sorted(f.language for f in attested))
            for cs, _, attested, _ in word_sets] == [('pata di', ['x', 'y'])]
    assert '4 reconstructions generated' in statistics.notes


def test_a_phrase_spelt_alike_twice_in_a_language_is_one_with_both_forms():
    # the same phrase twice is no set, but each is an isolate
    word_sets, statistics = run_words({'x': ['pata ti', 'pata ti']})
    (phrase,) = statistics.keys
    assert [f.gloss for f in statistics.keys[phrase]] == ['gloss 0', 'gloss 1']
    isolates = RE.extract_isolates(proto_lexicon(word_sets, statistics))
    assert [f.gloss for f in isolates] == ['gloss 0', 'gloss 1']
    assert all(len(readings) == 4 for readings in isolates.values())
    assert '4 reconstructions generated' in statistics.notes


def test_a_reading_two_phrases_of_a_language_share_has_both_as_support():
    # x's *d is t or d: pata ti and pada ti share *pada ti and *pada di, as
    # syang ˥ke ˥ʃi and ˥kja ˥ʃi (fuzzied, coiffer) share readings; each
    # isolate lists them with both forms, as their singletons had
    word_sets, statistics = run_words({'x': ['pata ti', 'pada ti']},
                                      [('d', '', 'C', 'd', 't,d', 'd')])
    isolates = RE.extract_isolates(proto_lexicon(word_sets, statistics))
    assert '4 reconstructions generated' in statistics.notes
    for readings in isolates.values():
        supports = {RE.correspondences_as_proto_form_string(p.correspondences):
                    sorted(f.glyphs for f in p.supporting_forms) for p in readings}
        assert supports['pada ti'] == supports['pada di'] == ['pada ti', 'pata ti']
        assert all(len(forms) == 1 for proto, forms in supports.items() if proto.startswith('pat'))


def test_a_phrase_isolate_has_its_words_readings_or_the_first_of_every_combination(monkeypatch):
    lexicon = proto_lexicon(*run_words({'x': ['pata ti']}))
    (shown,) = RE.extract_isolates(lexicon, 1, words=True).values()
    assert isinstance(shown, RE.PhraseReadings)
    assert [(text, protos(readings), n) for text, readings, n in shown.words] == \
        [('pata', ['pada'], 2), ('ti', ['di'], 2)]
    # made, as _first_singletons orders a form's reconstructions (*d before
    # *t), as many as there are, or PHRASE_RECONSTRUCTIONS_MADE
    (made,) = RE.extract_isolates(lexicon).values()
    assert protos(made) == ['pada di', 'pada ti', 'pata di', 'pata ti']
    assert protos(next(iter(RE.extract_isolates(lexicon, 2).values()))) == ['pada di', 'pada ti']
    monkeypatch.setattr(RE, 'PHRASE_RECONSTRUCTIONS_MADE', 3)
    (made,) = RE.extract_isolates(lexicon).values()
    assert protos(made) == ['pada di', 'pada ti', 'pata di']


def test_a_phrase_made_whole_whose_readings_multiply_out_is_shown_word_by_word_too():
    # a table with a space in a cell parses a phrase whole; one read across
    # the space has no words to show
    rows = T_IS_D + [('pk', '', 'C', 'p k', 'p k', 'p k')]
    word_sets, statistics = run_words({'x': ['pata ti', 'tap kati']}, rows)
    assert not any(isinstance(key, RE.Phrase) for key in statistics.keys)
    isolates = RE.extract_isolates(proto_lexicon(word_sets, statistics), None, words=True)
    shown, across = isolates.values()
    assert [(text, protos(readings), n) for text, readings, n in shown.words] == \
        [('pata', ['pada', 'pata'], 2), ('ti', ['di', 'ti'], 2)]
    assert protos(across) == ['dap kadi', 'dap kati', 'tap kadi', 'tap kati']


def test_readings_fuzzying_gives_that_a_form_gives_as_it_is_are_not_given_again():
    w = RE.WordReadings([(collections.Counter('ab'), collections.Counter('cd'))], ['A', 'C'])
    own = RE.WordReadings([(collections.Counter('a'), collections.Counter('c'))], ['A', 'C'])
    rest = w.without([own])
    assert rest.count() == 3
    assert {(a, b) for product in rest.products for a in product[0] for b in product[1]} == \
        {('a', 'd'), ('b', 'c'), ('b', 'd')}


def test_the_keys_list_a_phrase_s_readings_word_by_word(tmp_path):
    _, statistics = run_words({'x': ['pata ti']})
    RE.dump_keys(types.SimpleNamespace(statistics=statistics), tmp_path / 'keys.csv')
    lines = (tmp_path / 'keys.csv').read_text().splitlines()
    assert sum('word 1 of 2, pata' in line for line in lines) == 2
    assert sum('word 2 of 2, ti' in line for line in lines) == 2
