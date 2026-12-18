"""src/clean_mel.py: redundant glosses inside one MEL."""
import pytest

import clean_mel
from clean_mel import Gloss


def run(*glosses, **kw):
    objs = [g if isinstance(g, Gloss) else Gloss(g, 'en') for g in glosses]
    return [g.t for g in clean_mel.clean(objs, **kw)[0]]


@pytest.mark.parametrize('before,after', [
    ('bark (to_)', 'bark (v.)'), ('to bark', 'bark (v.)'), ('bark, to', 'bark (v.)'), ('last (to)', 'last (v.)'),
    ('pay(to)', 'pay (v.)'), ('clear(v.)', 'clear (v.)'), ('to milk (a cow)', 'milk (v.) (a cow)'),
    ('add (rice etc, to_)', 'add (v.) (rice etc)'), ('to split (v.t.)', 'split (v.t.)'),
])
def test_to_cue_is_written_as_a_code(before, after):
    assert clean_mel.mark_to(before) == after


@pytest.mark.parametrize('gloss', ['to a fault', 'to where', 'to be tired', 'tired (be, to_)', 'go to', 'to go, to come', 'water|to rain'])
def test_to_that_is_left_alone(gloss):
    assert clean_mel.mark_to(gloss) == gloss


def test_bark_v_and_bark_to():
    assert run('bark (v.)', 'bark (to_)') == ['bark (v.)']


def test_slash_list_shares_its_pos_with_the_parts():
    assert run('ache', 'hurt', 'pain', 'hurt/ache/pain', 'hurt/ache/pain (v.)') == ['ache (v.)', 'hurt (v.)', 'pain (v.)']


def test_semicolon_list_gives_each_part_its_own_pos():
    assert run('hit', 'hit; to trample', 'trample') == ['hit', 'trample (v.)']


def test_list_with_a_missing_part_stays():
    assert run('burn', 'burn/blaze') == ['burn', 'burn/blaze']


def test_two_lists_do_not_count_each_other_as_the_parts():
    assert run('burn/blaze', 'blaze/burn') == ['burn/blaze', 'blaze/burn']


def test_list_stays_when_the_part_has_a_conflicting_pos():
    assert run('fly (n.)', 'wing', 'fly (v.)/wing') == ['fly (n.)', 'wing', 'fly (v.)/wing']


def test_list_stays_when_its_qualifier_would_be_lost():
    assert run('withdraw', 'go down', 'withdraw/go down (price)') == ['withdraw', 'go down', 'withdraw/go down (price)']


def test_unmarked_twin_of_a_verb_is_removed():
    assert run('spit', 'spit (v.)') == ['spit (v.)']
    assert run('to whip beer', 'whip beer') == ['whip beer (v.)']
    assert run('brew', 'brew (v.)', 'to brew') == ['brew (v.)']


def test_the_hand_gloss_keeps_its_element_and_takes_the_mark():
    core, extra = Gloss('spit', 'und', 'core'), Gloss('spit (v.)', 'en', 'extra')
    stay, _ = clean_mel.clean([core, extra])
    assert stay == [core] and core.t == 'spit (v.)' and core.lang == 'und'


def test_unmarked_gloss_stays_beside_only_vt_or_only_a_noun_or_a_qualified_verb():
    assert run('heat', 'heat (v.i.)') == ['heat', 'heat (v.i.)']
    assert run('heat', 'heat (v.i.)', 'heat (v.t.)') == ['heat (v.i.)', 'heat (v.t.)']
    assert run('fly', 'fly (n.)') == ['fly', 'fly (n.)']
    assert run('beat', 'beat (v.) (drum)') == ['beat', 'beat (v.) (drum)']


def test_another_language_is_not_a_twin():
    assert run(Gloss('danse', 'fr'), Gloss('danse (v.)', 'en')) == ['danse', 'danse (v.)']


def test_lines_keep_attributes_and_get_a_missing_lang():
    lines = ['<semantics>\n', '  <mel id="m1">\n', '    <gl pivot="key">spit</gl>\n',
             '    <gl xml:lang="en" source="extra">to spit</gl>\n', '    <gl>a &amp; b</gl>\n', '  </mel>\n', '</semantics>\n']
    new, log, added = clean_mel.clean_lines(lines, tagger=lambda t: 'en')
    assert new == ['<semantics>\n', '  <mel id="m1">\n', '    <gl xml:lang="en" pivot="key">spit (v.)</gl>\n',
                   '    <gl xml:lang="en">a &amp; b</gl>\n', '  </mel>\n', '</semantics>\n']
    assert added == {'en': 2} and {r[0] for r in log} == {'m1'}


# ── French verbs ─────────────────────────────────────────────────────────────

def fr(*french, en=()):
    return run(*[Gloss(t, 'fr') for t in french], *[Gloss(t, 'en') for t in en], french=True)


def test_french_reflexive_is_written_with_its_code():
    assert fr('se laver') == ['se laver (v.)']


def test_french_verb_known_only_as_a_verb_needs_no_context():
    assert fr('éclater') == ['éclater (v.)']


def test_french_infinitive_is_marked_when_the_english_glosses_are_verbs():
    assert fr('pêcher', en=['fish (v.)']) == ['pêcher (v.)', 'fish (v.)']
    assert fr('pêcher', en=['peach']) == ['pêcher', 'peach']


def test_french_noun_and_support_verb_are_never_marked():
    assert fr('loisir', 'avoir froid', en=['rest (v.)']) == ['loisir', 'avoir froid', 'rest (v.)']


def test_french_qualifier_stays_after_the_code_and_the_bare_twin_goes():
    assert fr('manger (hon.)', en=['eat (v.)']) == ['manger (v.) (hon.)', 'eat (v.)']
    assert fr('voler', 'voler (v.)') == ['voler (v.)']


def test_without_the_flag_french_is_left_alone():
    assert run(Gloss('éclater', 'fr')) == ['éclater']
