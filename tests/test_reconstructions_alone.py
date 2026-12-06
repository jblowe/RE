"""A form's reconstructions, parsed alone (RE.reconstructions_alone, for
REgtk's Show all reconstructions of this form): every one it allows, as an
isolate's would come, whether or not it is in a set; a form fuzzying
changes has those it gives as written, then those fuzzying adds."""

import pytest

import read
import RE

TABLE = """<?xml version="1.0"?>
<tableOfCorr>
  <parameters><canon value="(C*V)+C*"/></parameters>
  <corr num="1"><proto syll="C">t</proto><modern dialecte="a"><seg>t</seg></modern>
    <modern dialecte="b"><seg>t</seg></modern></corr>
  <corr num="2"><proto syll="V">i</proto><modern dialecte="a"><seg>i</seg></modern>
    <modern dialecte="b"><seg>i</seg></modern></corr>
  <corr num="3"><proto syll="V">e</proto><modern dialecte="a"><seg>i</seg></modern>
    <modern dialecte="b"><seg>e</seg></modern></corr>
  <corr num="4"><proto syll="V">u</proto><modern dialecte="a"><seg>u</seg></modern>
    <modern dialecte="b"><seg>u</seg></modern></corr>
</tableOfCorr>
"""
FUZZY = ('<?xml version="1.0"?>\n<fuzzy><item dial="a" to="ti"><from>tu</from></item>'
         '</fuzzy>\n')


def lexicon(language, *forms):
    entries = ''.join(f'<entry id="{language}.{n}"><gl>g{n}</gl><hw>{form}</hw></entry>'
                      for n, form in enumerate(forms))
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<lexicon dialecte="{language}">{entries}</lexicon>\n'


@pytest.fixture
def project(tmp_path):
    (tmp_path / 'P.T.correspondences.xml').write_text(TABLE)
    (tmp_path / 'P.F.fuz.xml').write_text(FUZZY)
    (tmp_path / 'a.data.xml').write_text(lexicon('a', 'ti', 'tu', 'pa'))
    (tmp_path / 'b.data.xml').write_text(lexicon('b', 'ti'))
    settings = read.read_settings(str(tmp_path), 'P', 'T', fuzzy_token='F')
    return settings, RE.parameter_tree_from_settings(settings, None), read.read_attested_lexicons(settings)


def alone(project, language, glyphs, limit=None):
    settings, tree, lexicons = project
    (form,) = [f for f in lexicons[language].forms if f.glyphs == glyphs]
    return [(type(found).__name__, found.glyphs, [p.glyphs for p in reconstructions])
            for found, reconstructions in RE.reconstructions_alone(
                form, settings.upstream_target, settings.upstream, tree, list(lexicons),
                limit=limit)]


def test_a_form_in_a_set_has_every_reconstruction_it_allows(project):
    # a ti is in a set with b ti (*ti); alone it has *te too (in the table's order)
    assert alone(project, 'a', 'ti') == [('ModernForm', 'ti', ['ti', 'te'])]


def test_a_form_fuzzying_changes_has_those_it_gives_as_written_then_those_fuzzying_adds(project):
    assert alone(project, 'a', 'tu') == [('ModernForm', 'tu', ['tu']),
                                         ('FuzzyForm', 'ti', ['ti', 'te'])]


def test_a_form_with_no_parse_has_none(project):
    assert alone(project, 'a', 'pa') == []


def test_the_first_and_the_rest_when_asked(project):
    settings, tree, lexicons = project
    (form,) = [f for f in lexicons['a'].forms if f.glyphs == 'ti']
    ((_, first),) = RE.reconstructions_alone(form, settings.upstream_target, settings.upstream,
                                             tree, list(lexicons), limit=1)
    assert [p.glyphs for p in first] == ['ti'] and first.total == 2
    assert [p.glyphs for p in first.first(2)] == ['ti', 'te']
