"""Boundaries a form marks: '-' between morphs, '=' before a clitic, a
space between words (RE.BOUNDARY_SYMBOLS).

A morph boundary is seen through and taken out of the reconstruction again,
so a form parses alike with or without it; where it was is kept. A clitic or
word boundary ends a phonological word, which must be able to end there, and
starts the syllable canon again; it stays in the reconstruction."""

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

