"""Part-of-speech codes in gloss normalization and matching (src/pos.py, src/pos_taxonomy.toml, mel.parse_gloss)."""
import pytest
import mel as mel_module
import pos


def norm(g, lang='en'):
    return mel_module.normalize_gloss(g, lang)


# ── the cue forms all normalize to one literal token ─────────────────────────

@pytest.mark.parametrize('gloss', [
    'ripen (to_)', 'ripen (to__)', 'ripen (to)', 'to ripen', 'ripen, to', 'ripen (v)', 'ripen (v.)', 'ripen (vb)',
    'ripen [v]', '(v.) ripen', '[v] ripen', 'to *ripen', 'ripen (verb)',
])
def test_verb_cues_give_ripen_v(gloss):
    assert norm(gloss) == ('ripen (v.)',)


@pytest.mark.parametrize('gloss,token', [
    ('break (v.t.)', 'break (v.t.)'), ('break (tr)', 'break (v.t.)'), ('break (vt)', 'break (v.t.)'), ('break [vt]', 'break (v.t.)'),
    ('break (transitive)', 'break (v.t.)'), ('break (v.i.)', 'break (v.i.)'), ('break (itr)', 'break (v.i.)'),
    ('break (intr)', 'break (v.i.)'), ('break [vi]', 'break (v.i.)'), ('break (intransitive)', 'break (v.i.)'),
    ('bear (n.)', 'bear (n.)'), ('bear (n)', 'bear (n.)'), ('bear [n]', 'bear (n.)'), ('bear (noun)', 'bear (n.)'),
    ('deep (adj.)', 'deep (adj.)'), ('deep (adj)', 'deep (adj.)'), ('away (adv.)', 'away (adv.)'),
    ('in (prep.)', 'in (prep.)'), ('he (pron.)', 'he (pron.)'), ('he (pronoun)', 'he (pron.)'),
])
def test_marker_spellings(gloss, token):
    assert norm(gloss) == (token,)


def test_no_cue_no_code():
    assert norm('bear') == ('bear',)
    assert norm('bark (of a tree)') == ('bark',)           # a qualifier is not a marker
    assert norm('bark (tree)') == ('bark',)


# ── stative: be X / X, be -> X (adj.) ─────────────────────────────────────────

@pytest.mark.parametrize('gloss', ['tired, be', 'tired, to be', 'to be tired', 'be tired', 'tired (be, to_)', 'tired (be)', 'fatigué, être'])
def test_stative_is_adj(gloss):
    lang = 'fr' if 'être' in gloss else 'en'
    assert norm(gloss, lang) == (('fatigué' if lang == 'fr' else 'tired') + ' (adj.)',)


def test_be_noun_phrase_stays_unmarked():
    assert 'a man' in norm('be a man') and not any('(' in t for t in norm('be a man'))


def test_support_become_get_make_are_not_split_and_not_marked():
    for g in ('tired, become', 'tired, make', 'angry, get', 'faim, avoir'):
        toks = norm(g, 'fr' if 'avoir' in g else 'en')
        assert len(toks) == 1 and '(' not in toks[0]


def test_light_verb_pairs_and_prepositions_are_glosses():
    assert norm('do, make') == ('do', 'make')              # two glosses, not 'do' + support
    assert norm('in, to') == ('in', 'to')                  # 'to' is a gloss here, not a verb marker
    assert norm('*for, in order to, *to')[:3] == ('for', 'in order to', 'to')


# ── several segments, qualifiers, conflicts ──────────────────────────────────

def test_marker_applies_per_segment():
    assert norm('(v.) bake food in stone oven; (n.) oven')[:2] == ('bake food in stone oven (v.)', 'oven (n.)')
    assert norm('mature (to_), ripen (to_)') == ('mature (v.)', 'ripen (v.)')


def test_marker_position_does_not_matter():
    assert norm('comb (v.) (hair)') == norm('(hair) comb (v.)') == norm('comb (hair) (v.)') == ('comb (v.)',)
    assert norm('milk (cow)(v.t.)') == ('milk (v.t.)',)


def test_qualifier_inside_the_marker_parenthesis():
    assert norm('add (rice etc, to_)') == ('add (v.)',)


def test_conflicts():
    assert norm('(v.) be alive') == ('alive (v.)',)                 # an explicit marker beats the 'be' cue
    assert norm('tired (be, to_)') == ('tired (adj.)',)             # 'be' beside 'to_': a state
    assert norm('walk (v.t.) (v.i.)') == ('walk (v.)',)             # nearest common ancestor
    assert norm('walk (v.) (v.t.)') == ('walk (v.t.)',)             # the most specific
    assert norm('walk (n.) (v.)') == ('walk',)                      # unrelated codes: no mark


def test_phrasal_verb_keeps_the_code_and_words_stay_bare():
    assert norm('to give up the ship') == ('give up the ship (v.)', 'give up (v.)', 'ship')
    assert norm('to bear fruit') == ('bear fruit (v.)', 'bear', 'fruit')


def test_pipe_and_unclosed_brackets():
    assert norm('water|rain') == ('waterrain', 'water')
    assert norm('ground *shrew (maybe the grey musk shrew, %Suncus murinus|, Linneaus)')[0] == 'ground shrew'
    assert norm('x (b') == ('x (b', 'x', '(b')


# ── the taxonomy ────────────────────────────────────────────────────────────

def test_compatibility():
    c = pos.compatible
    assert c('vi', 'v') and c('v', 'vi') and c('vt', 'v')
    assert not c('vi', 'vt') and not c('n', 'v') and not c('adj', 'adv')
    assert c(None, 'n') and c('n', None) and c('n', 'n')


def test_covers_is_directional():
    assert pos.covers(None, 'vi') and pos.covers('v', 'vi') and pos.covers('vi', 'vi')
    assert not pos.covers('vi', 'v') and not pos.covers('n', None)


def test_split_token_round_trip():
    assert pos.split_token('ripen (v.)') == ('ripen', 'v')
    assert pos.split_token('break (v.t.)') == ('break', 'vt')
    assert pos.split_token('ripen') == ('ripen', None)
    assert pos.split_token('ripen (to_)') == ('ripen (to_)', None)       # not canonical: all base
    assert pos.make_token('ripen', 'v') == 'ripen (v.)'


# ── canonical glosses (what is written in a MEL) ─────────────────────────────

@pytest.mark.parametrize('gloss,canon', [
    ('to ripen', 'ripen (v.)'), ('ripen (to_)', 'ripen (v.)'), ('ripen, to', 'ripen (v.)'), ('ripen (v.)', 'ripen (v.)'),
    ('tired, be', 'tired (adj.)'), ('to dry (clothes)', 'dry (v.) (clothes)'), ('mature (to_), ripen (to_)', 'mature (v.), ripen (v.)'),
    ('bear', 'bear'), ('bark (tree)', 'bark (tree)'), ('tired, become', 'tired, become'), ('water|rain', 'water|rain'),
])
def test_canonical_gloss(gloss, canon):
    assert mel_module.canonical_gloss(gloss) == canon
    assert mel_module.canonical_gloss(canon) == canon                     # idempotent


# ── matching ────────────────────────────────────────────────────────────────

def match(mel_glosses, input_glosses):
    m = mel_module.Mel(mel_glosses, 'm1')
    table = mel_module.compile_associated_mels([m], set(input_glosses))
    return {g for g in input_glosses if table.get(g)}


def test_bare_input_matches_any_marked_mel_gloss():
    assert match(['bear (n.)'], ['bear']) == {'bear'}
    assert match(['bear (v.)'], ['bear']) == {'bear'}


def test_marked_input_matches_bare_and_same_but_not_opposite():
    assert match(['bear'], ['bear (v.)', 'to bear']) == {'bear (v.)', 'to bear'}
    assert match(['bear (v.)'], ['to bear', 'bear (v.)', 'bear (v)']) == {'to bear', 'bear (v.)', 'bear (v)'}
    assert match(['bear (n.)'], ['to bear', 'bear (v.)']) == set()


def test_different_spellings_of_the_same_cue_match():
    assert match(['ripen (to_)'], ['to ripen']) == {'to ripen'}
    assert match(['to be hungry'], ['hungry (adj.)', 'hungry, be']) == {'hungry (adj.)', 'hungry, be'}
    assert match(['hungry (adj.)'], ['to be hungry']) == {'to be hungry'}


def test_vi_matches_v_but_not_vt():
    assert match(['break (v.)'], ['break (v.i.)', 'break (v.t.)']) == {'break (v.i.)', 'break (v.t.)'}
    assert match(['break (v.i.)'], ['break (v.)', 'break (v.t.)', 'break']) == {'break (v.)', 'break'}


def test_marked_mel_gloss_still_matches_through_a_word_of_a_phrase():
    assert match(['bear (n.)'], ['to bear fruit']) == {'to bear fruit'}   # a word of a phrase is bare: matches any code


# ── French reflexive: 'se X' / "s'X" is a verb cue ────────────────────────────

@pytest.mark.parametrize('gloss,token', [
    ('se laver', 'se laver (v.)'), ("s'asseoir", "s'asseoir (v.)"), ('s’arrêter', 's’arrêter (v.)'),
    ('Se lever', 'Se lever (v.)'), ('se laver le visage', 'se laver le visage (v.)'),
])
def test_french_reflexive_is_a_verb_cue(gloss, token):
    assert norm(gloss, 'fr')[0] == token
    assert mel_module.canonical_gloss(gloss) == token


def test_se_alone_and_words_that_merely_start_with_se_are_not_reflexives():
    for g in ('se', 'sea', 'set up', 's', 'seven'):
        assert not any('(' in t for t in norm(g))


def test_an_explicit_marker_beats_the_reflexive_cue():
    assert norm('se laver (n.)', 'fr')[0] == 'se laver (n.)'


def test_reflexive_verb_matches_its_bare_gloss_but_not_a_noun():
    assert match(['se laver (v.)'], ['se laver']) == {'se laver'}
    assert match(["s'asseoir (n.)"], ["s'asseoir"]) == {"s'asseoir"}
    assert match(["s'asseoir (n.)"], ["s'asseoir (v.)"]) == set()          # a one-word base: no bare word to match through
