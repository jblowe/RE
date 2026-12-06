"""Every worked example in the Help (help_pages) shows what RE does: each
example's table is built, RE runs on its forms, and every line it shows is
checked (a form's reconstruction and the rows it names, a form that does
not parse, a set, a family)."""
import dataclasses

import pytest

import help_pages as hp
import mel
import RE
import utils
from morphology import Morph, Morphology, ROOT, key_text


def split(form):
    language, glyphs = form.split(' ', 1)
    return language, glyphs


def run(example):
    """(parameters, {(language, form): [(reconstruction, as a tuple of
    correspondences, the places the form marks morph boundaries in it)]},
    the run's sets, its families or None). With MELs, a run is strict, as
    REgtk's is: forms whose glosses match no MEL go into no set."""
    languages = example.languages
    table = RE.TableOfCorrespondences(languages)
    for row in example.all_rows():
        table.add_correspondence(RE.Correspondence.from_row(list(row), languages))
    for n, (context, input, outcome, langs, stage) in enumerate(example.rules, 1):
        table.add_rule(RE.Rule.from_row([f'r{n}', context, input, outcome, langs, stage]))
    for form, alternative in example.exceptions:
        language, glyphs = split(form)
        table.add_quirk(RE.Quirk.from_row(
            [language, glyphs, example.glosses.get(form, ''), alternative, '', '']))
    canon = RE.SyllableCanon(example.sound_classes(), example.canon, [], 'constituent')
    morphology = None
    if example.morph_canon:
        morphology = Morphology(
            example.morph_canon,
            [Morph(id, slot, function, proto, reflexes, opaque)
             for id, slot, function, proto, reflexes, opaque in example.morphs],
            kinds={slot: 'inflection' for slot in example.inflections},
            shapes={ROOT: example.root_shape}, bounds=example.bounds)
    mels = [mel.Mel(list(glosses), id) for id, glosses in example.mels] or None
    params = RE.Parameters(table, canon, 'P', mels, None, morphology)
    entries = {language: [] for language in languages}
    for language, glyphs in example.forms():
        gloss = example.glosses.get(f'{language} {glyphs}', '')
        entries[language].append(
            RE.ModernForm(language, glyphs, gloss, f'{language}.{len(entries[language])}'))
    lexicons = {language: RE.Lexicon(language, forms) for language, forms in entries.items()}
    associated = (mel.compile_associated_mels(mels, utils.all_glosses(lexicons))
                  if mels else None)

    projections, statistics = RE.project_back(list(lexicons.values()), params,
                                              RE.Statistics())
    parses = {}
    for cs, support in projections.items():
        for supporting in support:
            for attested in supporting.attested_support:
                breaks = statistics.morph_breaks.get((attested, cs), ())
                parses.setdefault((attested.language, attested.glyphs), []).append((cs, breaks))

    strict = bool(mels)
    result = RE.upstream_tree('P', {'P': languages}, {'P': params}, lexicons, strict,
                              associated)
    RE.add_families(result, params, associated, strict)
    return params, parses, result.forms, result.statistics.families


def readings(params, cs, breaks=()):
    """How a reconstruction may be written: its proto-form, and each of its
    analyses into morphs (da-ti) that has a boundary where the form marks
    one (breaks)."""
    found = {RE.correspondences_as_proto_form_string(cs)}
    if params.morphology is not None:
        found |= {params.morphology.display(cs, a)
                  for a in params.morphology.analyses(cs, breaks)}
    return found


def reflexes(forms):
    return sorted(f'{f.language} {f.glyphs}' for f in forms)


def problems(example):
    """What of the example RE does not do, as sentences; none if it all holds."""
    params, parses, sets, families = run(example)
    wrong = []

    def reconstructions(form, recon):
        return [cs for cs, breaks in parses.get(split(form), [])
                if recon.lstrip('*') in readings(params, cs, breaks)]

    def all_readings(form):
        return sorted(r for cs, breaks in parses.get(split(form), [])
                      for r in readings(params, cs, breaks))

    for line in example.lines:
        if isinstance(line, hp.Gives):
            found = reconstructions(line.form, line.recon)
            ids = line.ids.split()
            if not found:
                wrong.append(f'{line.form} has no {line.recon}: it has {all_readings(line.form)}')
            elif not any(all(i in [c.id for c in cs] for i in ids) for cs in found):
                wrong.append(f'{line.form} {line.recon} does not use {line.ids}: it uses '
                             f'{[" ".join(c.id for c in cs) for cs in found]}')
        elif isinstance(line, hp.Fails):
            if parses.get(split(line.form)):
                wrong.append(f'{line.form} parses, as {all_readings(line.form)}')
        elif isinstance(line, hp.Not):
            if not parses.get(split(line.form)):
                wrong.append(f'{line.form} does not parse at all')
            if reconstructions(line.form, line.recon):
                wrong.append(f'{line.form} has {line.recon}')
        elif isinstance(line, hp.InSet):
            want = sorted(line.forms)
            if not any(reflexes(pf.attested_support) == want
                       and line.recon.lstrip('*') in readings(params, pf.correspondences)
                       for pf in sets):
                wrong.append(f'no set {line.recon} of {want}: the sets are '
                             f'{[(pf.glyphs, reflexes(pf.attested_support)) for pf in sets]}')
        elif isinstance(line, hp.NoSet):
            want = set(line.forms)
            if any(want <= set(reflexes(pf.attested_support)) for pf in sets):
                wrong.append(f'a set has {sorted(want)}')
        elif isinstance(line, hp.InFamily):
            level = (families or {}).get(line.level, [])
            if not any(key_text(f.display) == line.key and reflexes(f.attested) == sorted(line.forms)
                       for f in level):
                wrong.append(f'no {line.level} family {line.key} of {sorted(line.forms)}: '
                             f'{[(key_text(f.display), reflexes(f.attested)) for f in level]}')
        else:
            wrong.append(f'a line of no known kind: {line!r}')
    return wrong


@pytest.mark.parametrize('example', hp.EXAMPLES, ids=lambda e: e.title)
def test_the_example_shows_what_re_does(example):
    assert problems(example) == []


def test_every_example_is_on_a_page_and_every_page_s_example_is_tested():
    on_pages = [block for _name, _title, _heading, blocks in hp.PAGES
                for block in blocks if isinstance(block, hp.Example)]
    assert sorted(id(e) for e in on_pages) == sorted(id(e) for e in hp.EXAMPLES)


def test_an_example_that_is_wrong_is_caught():
    wrong = hp.Example('wrong', ['it'], rows=hp.PANINI.rows, same=hp.PANINI.same,
                       lines=[hp.Gives('it kena', '*kena', 'k1')])
    assert problems(wrong) == ["it kena has no *kena: it has []"]


def test_the_pages_keep_the_topics_the_help_buttons_open():
    names = [name for name, *_ in hp.PAGES]
    assert {'start', 'contexts', 'mels', 'results', 'tree', 'lexicons'} <= set(names)
    assert len(names) == len(set(names))


def test_a_zero_with_no_context_has_no_end_as_the_help_says():
    # Contexts and Markers ▸ A ∅ needs a context: with s1's context blank,
    # it ama could be *amas, *amass, … under (C*V)+C*, but not under (CV)+C?
    blank = [('s1', '', 'C', 's', 's', '∅'), ('s2', '', 'C', 's', 's', 's')]
    with pytest.raises(RE.EndlessParse, match=r'^Parsing it would never end: s1 \*s is ∅ in it'):
        run(dataclasses.replace(hp.WORD_FINAL, rows=blank, lines=[]))
    run(dataclasses.replace(hp.WORD_FINAL, rows=blank, canon='(CV)+C?', lines=[]))
