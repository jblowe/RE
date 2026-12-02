"""Tests for the core RE engine modules (src/RE.py, src/read.py, src/serialize.py).

These tests import the Python modules directly without going through REcli or
the Flask front-end, so they run quickly and don't require a display.
"""

import os
import sys
import pytest


# conftest.py already inserted src/ at the front of sys.path.


# ─────────────────────────────────────────────────────────────────────────────
# Import sanity
# ─────────────────────────────────────────────────────────────────────────────

class TestImports:
    def test_re_importable(self):
        import RE  # noqa: F401

    def test_read_importable(self):
        import read  # noqa: F401

    def test_serialize_importable(self):
        import serialize  # noqa: F401

    def test_mel_importable(self):
        import mel  # noqa: F401

    def test_projects_importable(self):
        import projects  # noqa: F401


# ─────────────────────────────────────────────────────────────────────────────
# parse_spec_value — codepoint / literal detection
# ─────────────────────────────────────────────────────────────────────────────

class TestParseSpecValue:
    """Unit tests for read.parse_spec_value."""

    @pytest.fixture(autouse=True)
    def _import(self):
        import read as _read
        self._parse = _read.parse_spec_value

    # ── codepoint mode ────────────────────────────────────────────────────────

    def test_single_codepoint(self):
        """U+0303 → COMBINING TILDE (U+0303)."""
        result = self._parse('U+0303')
        assert result == ['̃']

    def test_single_codepoint_lowercase(self):
        result = self._parse('u+0303')
        assert result == ['̃']

    def test_two_codepoints_comma_separated(self):
        result = self._parse('U+0303, U+0308')
        assert result == ['̃', '̈']

    def test_two_codepoints_space_separated(self):
        result = self._parse('U+0303 U+0308')
        assert result == ['̃', '̈']

    def test_six_hex_digit_codepoint(self):
        """Six-digit hex codepoints (supplementary plane) are accepted."""
        result = self._parse('U+1F600')
        assert result == ['\U0001F600']

    def test_codepoint_with_surrounding_whitespace(self):
        result = self._parse('  U+0303  ')
        assert result == ['̃']

    # ── literal mode ──────────────────────────────────────────────────────────

    def test_literal_single_char(self):
        result = self._parse('ˈ')
        assert result == ['ˈ']

    def test_literal_comma_separated(self):
        result = self._parse('ˊ,ˋ')
        assert result == ['ˊ', 'ˋ']

    def test_literal_with_spaces_around_comma(self):
        result = self._parse('ˊ, ˋ')
        assert result == ['ˊ', 'ˋ']

    def test_literal_mixed_latin_unicode(self):
        """A literal string that contains 'U' but not in U+XXXX format stays literal."""
        result = self._parse('Up,Down')
        assert result == ['Up', 'Down']

    # ── edge cases ────────────────────────────────────────────────────────────

    def test_empty_string_returns_empty(self):
        assert self._parse('') == []

    def test_whitespace_only_returns_empty(self):
        assert self._parse('   ') == []

    def test_trailing_comma_ignored(self):
        """A trailing comma after the last item produces no empty entry."""
        result = self._parse('ˊ,ˋ,')
        assert '' not in result
        assert result == ['ˊ', 'ˋ']

    # ── round-trip via read_syllable_canon ────────────────────────────────────

    def test_codepoint_spec_in_syllable_canon(self):
        """U+0303 stored in XML is converted to the actual combining tilde."""
        import read as _read
        import xml.etree.ElementTree as ET
        params = ET.fromstring(
            '<parameters>'
            '  <canon value="CV"/>'
            '  <spec value="U+0303"/>'
            '</parameters>')
        sc = _read.read_syllable_canon(params)
        assert sc.supra_segmentals == ['̃']

    def test_literal_spec_in_syllable_canon(self):
        """A literal supra-segmental string is preserved as-is."""
        import read as _read
        import xml.etree.ElementTree as ET
        params = ET.fromstring(
            '<parameters>'
            '  <canon value="CV"/>'
            '  <spec value="ˊ,ˋ"/>'
            '</parameters>')
        sc = _read.read_syllable_canon(params)
        assert 'ˊ' in sc.supra_segmentals
        assert 'ˋ' in sc.supra_segmentals

    # ── raw_spec roundtrip ────────────────────────────────────────────────────

    def test_codepoint_raw_spec_preserved(self):
        """raw_spec on SyllableCanon matches the verbatim XML attribute value."""
        import read as _read
        import xml.etree.ElementTree as ET
        params = ET.fromstring(
            '<parameters>'
            '  <canon value="CV"/>'
            '  <spec value="U+0303"/>'
            '</parameters>')
        sc = _read.read_syllable_canon(params)
        assert sc.raw_spec == 'U+0303'

    def test_literal_raw_spec_preserved(self):
        import read as _read
        import xml.etree.ElementTree as ET
        params = ET.fromstring(
            '<parameters>'
            '  <canon value="CV"/>'
            '  <spec value="ˈ"/>'
            '</parameters>')
        sc = _read.read_syllable_canon(params)
        assert sc.raw_spec == 'ˈ'

    def test_spec_for_storage_returns_raw_spec(self):
        """spec_for_storage returns raw_spec verbatim — even for a printable
        codepoint like U+02C8 that spec_display would collapse to the literal ˈ."""
        import read as _read
        from utils import spec_for_storage
        import xml.etree.ElementTree as ET
        params = ET.fromstring(
            '<parameters>'
            '  <canon value="CV"/>'
            '  <spec value="U+02C8"/>'
            '</parameters>')
        sc = _read.read_syllable_canon(params)
        # supra_segmentals has the actual char ˈ
        assert sc.supra_segmentals == ['ˈ']
        # but spec_for_storage gives back the original codepoint string
        assert spec_for_storage(sc) == 'U+02C8'

    def test_spec_for_storage_fallback_when_no_raw_spec(self):
        """spec_for_storage falls back to spec_display when raw_spec is None."""
        import RE as _RE
        from utils import spec_for_storage, spec_display
        sc = _RE.SyllableCanon({}, 'CV', ['ˈ'], 'constituent')
        assert sc.raw_spec is None
        assert spec_for_storage(sc) == spec_display(['ˈ'])


# ─────────────────────────────────────────────────────────────────────────────
# SyllableCanon defaults
# ─────────────────────────────────────────────────────────────────────────────

class TestSyllableCanon:
    """Test SyllableCanon construction via read_syllable_canon (the normal path)."""

    @pytest.fixture(autouse=True)
    def _import(self):
        import read as _read
        import xml.etree.ElementTree as ET
        self._read = _read
        self._ET   = ET

    def _params_el(self, xml_str):
        """Parse a <parameters>…</parameters> fragment and return the Element."""
        return self._ET.fromstring(xml_str)

    def test_default_context_match_type(self):
        """context_match_type defaults to 'constituent' when absent from XML."""
        params = self._params_el('<parameters><canon value="CV"/></parameters>')
        sc = self._read.read_syllable_canon(params)
        assert sc.context_match_type == 'constituent'

    def test_explicit_glyphs(self):
        params = self._params_el(
            '<parameters>'
            '  <canon value="CV"/>'
            '  <context_match_type value="glyphs"/>'
            '</parameters>')
        sc = self._read.read_syllable_canon(params)
        assert sc.context_match_type == 'glyphs'

    def test_supra_segmentals_parsed(self):
        params = self._params_el(
            '<parameters>'
            '  <canon value="CV"/>'
            '  <spec value="ˊ,ˋ"/>'
            '</parameters>')
        sc = self._read.read_syllable_canon(params)
        assert 'ˊ' in sc.supra_segmentals

    def test_default_supra_segmentals(self):
        params = self._params_el('<parameters><canon value="CV"/></parameters>')
        sc = self._read.read_syllable_canon(params)
        assert sc.supra_segmentals == []

    def test_fields_present(self):
        """SyllableCanon has the expected attributes."""
        params = self._params_el('<parameters><canon value="(C)V(C)"/></parameters>')
        sc = self._read.read_syllable_canon(params)
        assert hasattr(sc, 'context_match_type')
        assert hasattr(sc, 'supra_segmentals')
        assert hasattr(sc, 'regex')


# ─────────────────────────────────────────────────────────────────────────────
# read.read_correspondences on a real project file
# ─────────────────────────────────────────────────────────────────────────────

class TestReadCorrespondences:
    """Test loading a real correspondences file via read_correspondence_file.

    Returns a RE.Parameters object with .syllable_canon and .table attributes.
    """

    @pytest.fixture(autouse=True)
    def _setup(self, repo_root):
        self.corr_path = os.path.join(
            repo_root, 'projects', 'DIS', 'DIS.standard.correspondences.xml')
        if not os.path.isfile(self.corr_path):
            pytest.skip('DIS standard correspondences file not found')
        import read
        self._read = read

    def _load(self):
        return self._read.read_correspondence_file(
            self.corr_path, 'DIS', None, None)

    def test_reads_without_error(self):
        params = self._load()
        assert params is not None

    def test_syllable_canon_has_context_match_type(self):
        params = self._load()
        assert params.syllable_canon.context_match_type in ('constituent', 'glyphs')

    def test_table_has_correspondences(self):
        params = self._load()
        assert len(params.table.correspondences) > 0

    def test_each_correspondence_has_id(self):
        params = self._load()
        for c in params.table.correspondences[:5]:   # spot-check first five
            assert hasattr(c, 'id') and c.id is not None


# ─────────────────────────────────────────────────────────────────────────────
# partition_correspondences — unit tests with synthetic data
# ─────────────────────────────────────────────────────────────────────────────

class TestPartitionCorrespondences:
    """White-box tests for RE.partition_correspondences.

    partition_correspondences(correspondences, accessor)
    returns (partitions_dict, token_lengths_list).

    accessor is a callable that takes a Correspondence and returns an iterable
    of string tokens (the daughter forms for that correspondence).
    """

    @pytest.fixture(autouse=True)
    def _import(self):
        import RE as _RE
        self._RE = _RE

    def test_empty_correspondences_returns_empty_partitions(self):
        """No correspondences → empty partitions dict and empty lengths list."""
        partitions, lengths = self._RE.partition_correspondences(
            [], lambda c: [])
        assert dict(partitions) == {}
        assert lengths == []

    def test_returns_tuple(self):
        partitions, lengths = self._RE.partition_correspondences(
            [], lambda c: [])
        assert hasattr(partitions, '__getitem__')
        assert isinstance(lengths, list)

    def test_single_token_accessor(self):
        """A correspondence with a single known token is correctly partitioned."""
        from types import SimpleNamespace
        fake_corr = SimpleNamespace(id='1')
        # Accessor always returns ['a'] for any correspondence
        partitions, lengths = self._RE.partition_correspondences(
            [fake_corr], lambda c: ['a'])
        assert 'a' in partitions
        assert fake_corr in partitions['a']
        assert 1 in lengths   # length of 'a' is 1

    def test_tokens_are_indexed_as_written(self):
        """The table is the target of fuzzying: its tokens are never fuzzied,
        so partition_correspondences takes no fuzzy mapping and indexes each
        token under its own value."""
        import inspect
        from types import SimpleNamespace
        assert 'fuzzy_mapping' not in inspect.signature(
            self._RE.partition_correspondences).parameters
        fake_corr = SimpleNamespace(id='3')
        partitions, lengths = self._RE.partition_correspondences(
            [fake_corr], lambda c: ['eː', 'e'])
        assert set(partitions) == {'eː', 'e'}
        assert lengths == [1, 2]

    def test_empty_token_is_ignored(self):
        """The empty string token is not added to the partition."""
        from types import SimpleNamespace
        fake_corr = SimpleNamespace(id='2')
        partitions, lengths = self._RE.partition_correspondences(
            [fake_corr], lambda c: [''])
        assert '' not in partitions


# ─────────────────────────────────────────────────────────────────────────────
# MEL homophone filtering in create_sets
# ─────────────────────────────────────────────────────────────────────────────

class TestMelHomophoneFiltering:
    """A form whose gloss matches no MEL is never added to a MEL group, even
    when a same-language homophone (same surface form) of it is in the group.
    Homophones go where their own glosses put them; sharing a reconstruction
    is all they have in common. The unmatched form is emitted as an isolate.
    """

    @pytest.fixture(autouse=True)
    def _import(self):
        import RE as _RE
        self._RE = _RE

    def _make_modern(self, language, glyphs, gloss):
        return self._RE.ModernForm(language, glyphs, gloss, id=f'{language}-{gloss}')

    def _make_fuzzy(self, fuzzied_glyphs, actual_modern):
        return self._RE.FuzzyForm(fuzzied_glyphs, actual_modern)

    def _run_create_sets(self, support_forms, mels_list, only_with_mel=True):
        """Minimal wrapper: build a projections dict with one reconstruction.

        Returns (cognate_sets, statistics) — the raw tuple from create_sets.
        mels_list is a list of mel.Mel objects (the real type used in production).
        create_sets itself takes the *compiled* association table (see
        mel.compile_associated_mels), built once here exactly as RE.upstream
        does for a real run.
        """
        import mel as mel_module
        reconstruction = 'test-rcn'
        projections = {reconstruction: tuple(support_forms)}
        stats = self._RE.Statistics()
        glosses = {f.gloss for f in support_forms if getattr(f, 'gloss', None)}
        associated_mels_table = mel_module.compile_associated_mels(mels_list, glosses)
        # create_sets returns (set_of_tuples, statistics)
        return self._RE.create_sets(projections, stats, associated_mels_table, only_with_mel)

    def _mel(self, glosses, id_str):
        """Build a real mel.Mel object."""
        import mel as mel_module
        return mel_module.Mel(glosses, id_str)

    def _forms_in_sets(self, result):
        """Flatten all supporting forms from create_sets output."""
        cognate_sets, _stats = result
        all_forms = set()
        for entry in cognate_sets:
            # each entry is (reconstruction, frozen_support, attested_support, mel)
            frozen_support = entry[1]
            all_forms |= frozen_support
        return all_forms

    def test_homophone_without_mel_not_pulled_in(self):
        """Two ModernForms with the SAME glyphs in the same language: only the
        one whose gloss matches the MEL is in the set; the other is an isolate."""
        # 'tag' has two identical-sounding entries: 'Xs' "to know" and 'Xs' "to repeat"
        tag_know   = self._make_modern('tag',   'Xs', 'to know')
        tag_repeat = self._make_modern('tag',   'Xs', 'to repeat')
        lang2_form = self._make_modern('lang2', 'xs', 'to know')

        # One MEL that covers "to know"; "to repeat" has no MEL match.
        mels = [self._mel(['to know'], 'mel-know')]
        result = self._run_create_sets((tag_know, tag_repeat, lang2_form), mels)

        all_forms = self._forms_in_sets(result)
        assert tag_know   in all_forms, '"to know" should appear in a set'
        assert tag_repeat not in all_forms, \
            'homophone "to repeat" has no MEL match and must not ride along'
        isolates = [s for _rcn, s, _att, _mel in result[1].singleton_support]
        assert frozenset([tag_repeat]) in isolates, \
            '"to repeat" should be reported as an isolate'

    def test_fuzzy_coincident_forms_excluded(self):
        """Two FuzzyForms with DIFFERENT pre-fuzzy glyphs that normalise to the
        same string are NOT both pulled into the MEL group."""
        # 'mar' has two tonal variants that fuzzy to the same string '˥ɲi':
        #   ⁵⁴⁵ɲi "deux" — matches MEL 355
        #   ⁵¹ɲi  "nous" — no MEL match; different pre-fuzzy form
        mar_deux_actual = self._make_modern('mar', '⁵⁴⁵ɲi', 'deux')
        mar_nous_actual = self._make_modern('mar', '⁵¹ɲi',  'nous')
        mar_deux = self._make_fuzzy('˥ɲi', mar_deux_actual)
        mar_nous = self._make_fuzzy('˥ɲi', mar_nous_actual)
        lang2_form = self._make_modern('lang2', 'two', 'deux')

        mels = [self._mel(['deux'], 'mel-355')]
        sets = self._run_create_sets((mar_deux, mar_nous, lang2_form), mels)

        all_forms = self._forms_in_sets(sets)
        assert mar_deux in all_forms, '"deux" should appear in the mel-355 set'
        assert mar_nous not in all_forms, \
            'Fuzz-coincident "nous" should NOT appear in the mel-355 set'


# ─────────────────────────────────────────────────────────────────────────────
# mel.py / read.py — xml:lang on <gl>
#
# Some MEL files (e.g. the real TGTM.hand-extended-v4.mel.xml, external to
# this repo) tag individual glosses with xml:lang, e.g.
# <gl xml:lang="fr">abandonner</gl>. This fixture is a minimal, self-contained
# stand-in with the same shape so the test doesn't depend on a path outside
# the repo.
# ─────────────────────────────────────────────────────────────────────────────

MEL_WITH_XML_LANG = '''<?xml version="1.0" encoding="utf-8"?>
<semantics>
  <mel id="m1">
    <gl xml:lang="xx">abandon</gl>
    <gl xml:lang="fr">abandonner</gl>
    <gl>cast away</gl>
  </mel>
</semantics>
'''


class TestMelXmlLang:
    @pytest.fixture
    def mel_file(self, tmp_path):
        p = tmp_path / 'test.hand.mel.xml'
        p.write_text(MEL_WITH_XML_LANG, encoding='utf-8')
        return str(p)

    def test_read_mel_file_preserves_xml_lang(self, mel_file):
        import read as _read
        mels = _read.read_mel_file(mel_file)
        assert len(mels) == 1
        m = mels[0]
        assert m.glosses == ['abandon', 'abandonner', 'cast away']
        assert m.gloss_langs == {'abandon': 'xx', 'abandonner': 'fr'}
        assert 'cast away' not in m.gloss_langs, \
            'glosses without an xml:lang attribute should not appear'

    def test_matching_is_unaffected_by_gloss_langs(self, mel_file):
        """gloss_langs is purely descriptive -- it must not change which
        glosses/mels match."""
        import read as _read
        import mel as mel_module
        mels = _read.read_mel_file(mel_file)
        table = mel_module.compile_associated_mels(mels, {'abandonner'})
        matched = mel_module.associated_mels(table, 'abandonner', only_with_mel=True)
        assert matched == mels

    def test_coverage_xml_carries_xml_lang_on_gl(self, mel_file, tmp_path):
        """The whole backend pipeline (read -> mel -> coverage -> serialize)
        should carry xml:lang through to the <gl> elements in coverage.xml,
        exactly as mel2html.xsl already reads it straight off the MEL file."""
        import read as _read
        import mel as mel_module
        import coverage as _coverage
        import serialize as _serialize
        import RE as _RE
        import lxml.etree as ET
        from types import SimpleNamespace

        mels = _read.read_mel_file(mel_file)
        form = _RE.ModernForm('lang1', 'x', 'abandonner', id='lang1-1')
        attested_lexicons = {'lang1': _RE.Lexicon('lang1', [form])}
        table = mel_module.compile_associated_mels(mels, {'abandonner'})

        stats = _coverage.check_mel_coverage(mels, attested_lexicons, table)
        assert stats.mel_gloss_langs == {'m1': {'abandon': 'xx', 'abandonner': 'fr'}}

        settings = SimpleNamespace(mel_filename=mel_file,
                                    proto_languages={'root': 'x'},
                                    upstream_target='root')
        args = SimpleNamespace(run='test', only_with_mel=False)
        out_path = str(tmp_path / 'coverage.xml')
        _serialize.serialize_stats(stats, settings, args, out_path)

        tree = ET.parse(out_path)
        XML_LANG = '{http://www.w3.org/XML/1998/namespace}lang'
        fr_gl = tree.find(".//mel[@id='m1']/gl[.='abandonner']")
        assert fr_gl is not None, 'expected a <gl>abandonner</gl> under mel m1'
        assert fr_gl.get(XML_LANG) == 'fr'
        plain_gl = tree.find(".//mel[@id='m1']/gl[.='cast away']")
        assert plain_gl is not None
        assert plain_gl.get(XML_LANG) is None, \
            'glosses without xml:lang in the source should not gain one'


# ─────────────────────────────────────────────────────────────────────────────
# projects module
# ─────────────────────────────────────────────────────────────────────────────

class TestProjects:
    @pytest.fixture(autouse=True)
    def _import(self):
        import projects
        self._proj = projects

    def test_get_dirs_returns_dict(self):
        d = self._proj.get_dirs()
        assert isinstance(d, dict)

    def test_dis_in_projects(self):
        d = self._proj.get_dirs()
        assert 'DIS' in d, f'DIS not found in projects: {list(d)}'

    def test_dis_path_is_directory(self):
        d = self._proj.get_dirs()
        assert os.path.isdir(d['DIS']), f"DIS path {d['DIS']!r} is not a directory"

    def test_polynesian_in_projects(self):
        d = self._proj.get_dirs()
        assert 'POLYNESIAN' in d

    def test_falls_back_to_example_when_no_projects_toml(self, tmp_path, monkeypatch):
        """A fresh clone or CI has no (git-ignored) projects.toml: the
        projects.toml.example beside it is used instead."""
        (tmp_path / 'projects.toml.example').write_text('DIS = "projects/DIS"\n')
        monkeypatch.setattr(self._proj, '_config_path',
                            lambda: str(tmp_path / 'projects.toml'))
        d = self._proj.get_dirs()
        assert d == {'DIS': str(tmp_path / 'projects' / 'DIS')}

    def test_projects_toml_wins_over_example(self, tmp_path, monkeypatch):
        (tmp_path / 'projects.toml').write_text('MINE = "elsewhere"\n')
        (tmp_path / 'projects.toml.example').write_text('DIS = "projects/DIS"\n')
        monkeypatch.setattr(self._proj, '_config_path',
                            lambda: str(tmp_path / 'projects.toml'))
        assert list(self._proj.get_dirs()) == ['MINE']


class TestSetIds:
    """Sets are numbered 1, 2, 3 ... unless the run has a tree of
    proto-languages, where the id is n.level (the level of a subset)."""

    @staticmethod
    def _ids(upstream, is_tree=None):
        import read, serialize, RE
        repo = os.path.normpath(os.path.join(os.path.dirname(__file__), '..'))
        project = os.path.join(repo, 'projects', 'DIS')
        settings = read.read_settings(project, 'DIS', 'standard', mel_token='hand',
                                      fuzzy_token='fuzzy', upstream=upstream)
        B = RE.upstream(settings, only_with_mel=True)
        if is_tree is not None:
            B.statistics.is_tree = is_tree
        B.isolates_dict = RE.extract_isolates(B)
        B.isolates = sorted(B.isolates_dict, key=lambda x: x.language)
        B.failures = sorted(B.statistics.failed_parses, key=lambda x: x.language)
        root = serialize.create_xml_sets(B, list(settings.attested), True)
        return B, [s.findtext('id') for s in root.find('sets')]

    def test_is_tree(self):
        import RE
        assert RE.is_tree({'p': ['a', 'b', 'c']}) is False
        assert RE.is_tree({'p': ['m', 'c'], 'm': ['a', 'b']}) is True

    def test_no_upstream_gives_integer_ids(self):
        B, ids = self._ids(None)
        assert B.statistics.is_tree is False
        assert ids and ids == [str(n) for n in range(1, len(ids) + 1)]

    def test_upstream_listing_a_subset_of_languages_is_still_flat(self):
        B, ids = self._ids('standard: gha, mar, pra, tag')
        assert B.statistics.is_tree is False
        assert ids and all(i.isdigit() for i in ids)

    def test_a_tree_keeps_the_level(self):
        _, ids = self._ids(None, is_tree=True)
        assert ids and ids == [f'{n}.0' for n in range(1, len(ids) + 1)]
