"""Why a form has no parse, in words (explain_failures), from the facts a
failed parse keeps (parse_failures.Why): where it stopped, and what is said
of it."""

import RE
import explain_failures
from explain_failures import explain, marked, plain
from .test_boundaries import parameters, LANGUAGE
from . import test_morphology


def failed(form, rows=()):
    """The form, failed, of a run of the table of test_boundaries."""
    lexicon = RE.Lexicon(LANGUAGE, [RE.ModernForm(LANGUAGE, form, 'gloss', 'x.1')])
    _, statistics = RE.project_back([lexicon], parameters(rows), RE.Statistics())
    (form,) = statistics.failed_parses
    return form


def said(failure):
    """What is said of failure, as text."""
    e = explain(LANGUAGE, failure)
    return (plain(e.head), e.strip, [(plain(what), plain(why)) for what, why in e.items], e.read)


def unplaced_failure():
    """sitapa of y, whose DIM si the morph canon has no place for."""
    params = test_morphology.parameters(morph=test_morphology.affixes(DIM=['si']))
    next_map, blocked = RE.next_correspondence_map(params)
    tokenize = RE.make_tokenizer(params, lambda c: c.daughter_forms['y'], next_map, blocked)
    statistics = RE.Statistics()
    assert tokenize('sitapa', statistics) == set()
    return statistics._pending_failure_whys


def test_a_row_refused_by_its_context_marks_what_it_would_read():
    failure = failed('paqa', [('q', 'i_', 'C', 'q', 'q')]).failure_whys     # q after i only
    assert (failure.text, failure.before, marked(failure)) == ('paqa', '', (2, 3))
    assert explain_failures.form_parts('paqa', failure) == ('pa', 'q', 'a', False)
    assert said(failure) == ('The parse stopped at q: no row may read it here.', (),
                             [('q *q', 'needs i just before it, but here it follows a (a)')],
                             [('p', 'p'), ('a', 'a')])


def test_a_letter_no_row_reads_is_marked():
    failure = failed('paz').failure_whys
    assert marked(failure) == (2, 3)
    assert said(failure) == ('After a, no row of x reads z, or anything longer from there.', (),
                             [], [('p', 'p'), ('a', 'a')])


def test_a_word_that_cannot_end_marks_its_last_segment_and_shows_its_syllables():
    failure = failed('patak').failure_whys
    assert marked(failure) == (4, 5)
    assert said(failure) == (
        'The word can’t end after k.',
        (('p', 'C'), ('a', 'V'), ('t', 'C'), ('a', 'V'), ('k', 'C')),
        [('k *k', 'as C: CVCVC doesn’t fit the syllable canon')], [])


def test_in_a_phrase_the_word_that_cannot_end_is_named():
    failure = failed('pata tik pa').failure_whys
    assert (failure.text, failure.before, marked(failure)) == ('pata tik pa', 'pata ', (7, 8))
    assert explain_failures.form_parts('pata tik pa', failure) == ('pata ti', 'k', ' pa', False)
    assert said(failure)[0] == 'The second word, tik, can’t end before the space.'


def test_a_parse_the_canon_stops_marks_where():
    failure = failed('apa').failure_whys
    assert marked(failure) == (0, 1)
    assert said(failure)[:2] == ('The syllable canon stops the parse at a. No word may begin V.',
                                 (('a', 'V'),))


def test_a_listed_morph_the_morph_canon_cannot_place_is_marked_and_the_rest_was_read():
    failure = unplaced_failure()
    assert explain_failures.form_parts('sitapa', failure) == ('', 'si', 'tapa', True)
    assert said(failure) == (
        'Every reading has si as DIM, which the morph canon has no place for.', (),
        [('*katapa', 'has DIM *ka where the morph canon has no place for it')], [])


def test_nothing_is_marked_of_a_text_not_the_one_parsed():
    failure = failed('paz').failure_whys
    assert explain_failures.form_parts('pas', failure) is None
