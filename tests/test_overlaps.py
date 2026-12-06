"""Tests for overlapping cognate sets (src/overlaps.py): the analysis, the
adapters from the engine and from sets.xml, the <overlap> statistics element
and its rendering in the Stats pane.
"""

import collections
import os
import random

import lxml.etree as ET
import pytest

import RE
import overlaps
import routes
import serialize
import xslt   # REwww/xslt.py (conftest puts REwww/ on sys.path)

REPO = os.path.normpath(os.path.join(os.path.dirname(__file__), '..'))


# ── helpers ───────────────────────────────────────────────────────────────────

def reflex(language, n, gloss='g'):
    rid, glyphs = f'{language}{n}', f'f{n}'
    return overlaps.Reflex(overlaps.reflex_key(language, glyphs, gloss),
                           rid, language, glyphs, gloss)


def build(spec):
    """spec: [(set id, mel, recons, [(language, n), ...])] -> (sets, reflexes)."""
    reflexes, sets = {}, []
    for sid, mel, recons, members in spec:
        keys = set()
        for language, n in members:
            r = reflex(language, n)
            reflexes[r.key] = r
            keys.add(r.key)
        sets.append(overlaps.CogSet(sid, mel, tuple(recons), frozenset(keys)))
    return sets, reflexes


# A chain A-B-C (A and B share fr1 and es1; B and C share it1), a separate pair
# E-F, and an unrelated set D.
CHAIN = [
    ('A', 'm1', ['ke'],  [('fr', 1), ('es', 1), ('it', 9)]),
    ('B', 'm1', ['ki'],  [('fr', 1), ('es', 1), ('it', 1)]),
    ('C', 'm1', ['kwi'], [('it', 1), ('pt', 1)]),
    ('D', 'm2', ['pa'],  [('fr', 5), ('es', 5)]),
    ('E', 'm3', ['to'],  [('fr', 7), ('es', 7)]),
    ('F', 'm4', ['to'],  [('fr', 7), ('pt', 7)]),
]


# ─────────────────────────────────────────────────────────────────────────────
# analysis
# ─────────────────────────────────────────────────────────────────────────────

class TestAnalysis:
    @pytest.fixture
    def ov(self):
        return overlaps.analyze(*build(CHAIN))

    def test_reflexes_in_more_than_one_set(self, ov):
        assert ov.multi == sorted([reflex('fr', 1).key, reflex('es', 1).key,
                                   reflex('it', 1).key, reflex('fr', 7).key])

    def test_sets_of_lists_every_owner(self, ov):
        assert ov.sets_of[reflex('it', 1).key] == [1, 2]
        assert ov.sets_of[reflex('fr', 5).key] == [3]

    def test_clusters_follow_chains(self, ov):
        # A-B-C is one chain even though A and C share nothing; E-F another
        assert ov.clusters == [[0, 1, 2], [4, 5]]

    def test_unrelated_set_is_not_in_a_cluster(self, ov):
        assert 3 not in ov.overlapping_sets()
        assert ov.overlapping_sets() == [0, 1, 2, 4, 5]

    def test_pairs_and_shared_reflexes(self, ov):
        pairs = {(p.a, p.b): p for p in ov.pairs}
        assert set(pairs) == {(0, 1), (1, 2), (4, 5)}
        assert pairs[(0, 1)].shared == {reflex('fr', 1).key, reflex('es', 1).key}
        # A has 3 reflexes, B has 3, two are shared: 2 of the smaller set's 3
        assert pairs[(0, 1)].fraction == pytest.approx(2 / 3)
        # C has 2 reflexes, one shared with B
        assert pairs[(1, 2)].fraction == pytest.approx(1 / 2)

    def test_causes(self, ov):
        pairs = {(p.a, p.b): p.cause for p in ov.pairs}
        assert pairs[(0, 1)] == overlaps.CAUSE_RECON      # same MEL, different proto-form
        assert pairs[(4, 5)] == overlaps.CAUSE_MEL        # same proto-form, different MEL

    def test_cause_both_and_same(self):
        sets, rfx = build([
            ('A', 'm1', ['ke'], [('fr', 1), ('es', 1)]),
            ('B', 'm2', ['ki'], [('fr', 1), ('it', 1)]),      # both differ
            ('C', 'm1', ['ke'], [('fr', 1), ('pt', 1)]),      # same as A
        ])
        causes = {(p.a, p.b): p.cause for p in overlaps.analyze(sets, rfx).pairs}
        assert causes[(0, 1)] == overlaps.CAUSE_BOTH
        assert causes[(0, 2)] == overlaps.CAUSE_SAME

    def test_sets_sharing_any_reconstruction_have_the_same_one(self):
        sets, rfx = build([
            ('A', 'm1', ['ke', 'kj'], [('fr', 1), ('es', 1)]),
            ('B', 'm1', ['kj'],       [('fr', 1), ('it', 1)]),
        ])
        assert overlaps.analyze(sets, rfx).pairs[0].cause == overlaps.CAUSE_SAME

    def test_metrics(self, ov):
        m = ov.metrics()
        assert m['sets'] == 6
        assert m['reflexes'] == len(ov.sets_of)
        assert m['reflexes_in_multiple_sets'] == 4
        assert m['sets_overlapping'] == 5
        assert m['clusters'] == 2
        # A-B-C: fr1, es1, it9, it1, pt1
        assert (m['largest_cluster_sets'], m['largest_cluster_reflexes']) == (3, 5)
        assert m['max_sets_per_reflex'] == 2
        assert m['redundancy'] == 4
        assert m['pairs'] == 3
        assert m['pairs_mostly_shared'] == 3            # 2/3, 1/2 and 1/2 of the smaller set
        assert m['sets_per_reflex'] == {2: 4}
        assert m['cluster_sizes'] == {2: 1, 3: 1}
        assert m['causes'] == {'recon': 2, 'mel': 1, 'both': 0, 'same': 0}

    def test_per_language_counts(self, ov):
        langs = ov.metrics()['languages']
        assert langs['fr'] == {'reflexes': 3, 'multiple': 2}     # fr1, fr7 overlap; fr5 does not
        assert langs['pt'] == {'reflexes': 2, 'multiple': 0}

    def test_hubs_are_ordered_by_number_of_sets(self):
        sets, rfx = build([
            ('A', 'm', ['a'], [('fr', 1), ('es', 1)]),
            ('B', 'm', ['b'], [('fr', 1), ('es', 1), ('it', 1)]),
            ('C', 'm', ['c'], [('fr', 1), ('it', 1)]),
        ])
        hubs = overlaps.analyze(sets, rfx).metrics()['hubs']
        assert [(h['id'], h['sets']) for h in hubs] == [('fr1', 3), ('es1', 2), ('it1', 2)]

    def test_no_sets(self):
        m = overlaps.analyze([], {}).metrics()
        assert m['sets'] == 0 and m['clusters'] == 0 and m['hubs'] == []
        assert m['largest_cluster_sets'] == 0

    @pytest.mark.parametrize('seed', range(20))
    def test_pair_figures_the_same_every_way(self, seed):
        # metrics counts the pairs without making them, with numpy when there
        # are many; every way must agree with the pairs themselves.
        rng = random.Random(seed)
        sets, rfx = build([
            (str(j), rng.choice(['', 'm1', 'm2']),
             sorted(rng.sample(['a', 'b', 'c', 'd'], rng.randint(0, 2))),
             rng.sample([(lg, n) for lg in ('fr', 'es') for n in range(15)], rng.randint(0, 10)))
            for j in range(rng.randint(0, 40))])
        ov = overlaps.analyze(sets, rfx)
        from_pairs = (len(ov.pairs),
                      sum(1 for p in ov.pairs if p.fraction >= overlaps.MOSTLY_SHARED),
                      collections.Counter(p.cause for p in ov.pairs))
        for block in (1, 7, 1_000_000):
            n, mostly, causes = ov._pair_figures_arrays(block=block)
            assert (n, mostly, +causes) == from_pairs
        n, mostly, causes = overlaps.analyze(sets, rfx)._pair_figures()   # pairs not made
        assert (n, mostly, +causes) == from_pairs

    def test_no_overlap(self):
        sets, rfx = build([('A', 'm', ['a'], [('fr', 1), ('es', 1)]),
                           ('B', 'm', ['b'], [('fr', 2), ('es', 2)])])
        m = overlaps.analyze(sets, rfx).metrics()
        assert m['reflexes_in_multiple_sets'] == 0
        assert m['clusters'] == 0 and m['pairs'] == 0
        assert m['sets_per_reflex'] == {}


def test_a_reflex_is_its_language_form_and_gloss():
    assert overlaps.reflex_key('fr', 'a', 'b') == 'fr:a:b'
    assert overlaps.reflex_key('fr', 'a', None) == 'fr:a:'
    assert overlaps.reflex_key('fr', 'a', 'b') != overlaps.reflex_key('es', 'a', 'b')
    assert overlaps.reflex_key('fr', 'a', 'b') != overlaps.reflex_key('fr', 'a', 'c')


def test_duplicate_lexicon_entries_are_one_reflex():
    # as in the engine, where two entries equal in language, form and gloss are
    # one ModernForm, even though their lexicon ids differ
    xml = ET.fromstring(
        '<sets><set><id>1</id><pfm>a</pfm><sf>'
        '<rfx><lg>fr</lg><lx>x</lx><gl>g</gl><id>fr.1</id></rfx>'
        '<rfx><lg>fr</lg><lx>x</lx><gl>g</gl><id>fr.2</id></rfx>'
        '</sf></set></sets>')
    sets, reflexes = overlaps.sets_from_xml(xml)
    assert len(sets[0].reflexes) == 1
    assert reflexes['fr:x:g'].id == 'fr.1'              # the first entry's id is kept


# ─────────────────────────────────────────────────────────────────────────────
# adapters
# ─────────────────────────────────────────────────────────────────────────────

SETS_XML = '''<reconstruction protolanguage="p">
  <sets>
    <set><id>1.0</id>
      <multi><plg>p</plg><pfm>Ake</pfm><rcn>c1 c2</rcn></multi>
      <multi><plg>p</plg><pfm>Akja</pfm><rcn>c1 c3</rcn></multi>
      <mel>itch</mel><melid>m345</melid>
      <sf>
        <rfx><lg>gha</lg><lx>¹ke</lx><gl>itch</gl><id>gha.91</id></rfx>
        <rfx><lg>tuk</lg><lx>¹ke</lx><lxf>ke</lxf><gl>itch</gl><id>tuk.106</id></rfx>
      </sf>
    </set>
    <set><id>2.0</id>
      <plg>p</plg><pfm>Akja</pfm><rcn>c1 c3</rcn>
      <mel>itch</mel><melid>m345</melid>
      <sf>
        <rfx><lg>gha</lg><lx>¹ke</lx><gl>itch</gl><id>gha.91</id></rfx>
        <subset level="1"><id>2.1</id><pfm>Q</pfm>
          <sf><rfx><lg>ris</lg><lx>¹kja</lx><gl>itch</gl><id>ris.283</id></rfx></sf>
        </subset>
      </sf>
    </set>
  </sets>
  <isolates><rfx><lg>zzz</lg><lx>no</lx><gl>no</gl><id>zzz.1</id></rfx></isolates>
</reconstruction>'''


class TestXmlAdapter:
    @pytest.fixture
    def parsed(self):
        return overlaps.sets_from_xml(ET.fromstring(SETS_XML))

    def test_sets_reconstructions_and_mels(self, parsed):
        sets, _ = parsed
        assert [s.id for s in sets] == ['1.0', '2.0']
        assert sets[0].recons == ('Ake', 'Akja')      # <multi> reconstructions
        assert sets[1].recons == ('Akja',)            # a single <pfm>
        assert sets[0].mel == 'm345'

    def test_reflexes_include_nested_ones_and_ignore_isolates(self, parsed):
        sets, reflexes = parsed
        assert sets[1].reflexes == frozenset({'gha:¹ke:itch', 'ris:¹kja:itch'})
        assert 'zzz:no:no' not in reflexes
        assert reflexes['tuk:¹ke:itch'].glyphs == '¹ke'       # <lx> is the original, not <lxf>

    def test_overlap_found_through_the_shared_reflex(self, parsed):
        ov = overlaps.analyze(*parsed)
        assert ov.multi == ['gha:¹ke:itch']
        assert ov.pairs[0].cause == overlaps.CAUSE_SAME     # share Akja, same MEL

    def test_reads_a_file_and_a_tree(self, tmp_path):
        path = tmp_path / 's.sets.xml'
        path.write_text(SETS_XML, encoding='utf-8')
        assert overlaps.sets_from_xml(str(path))[0][0].id == '1.0'
        assert overlaps.sets_from_xml(ET.parse(str(path)))[0][0].id == '1.0'
        assert overlaps.metrics_from_xml(str(path))['sets'] == 2

    def test_no_sets_element(self):
        assert overlaps.sets_from_xml(ET.fromstring('<reconstruction/>')) == ([], {})


class _Form:
    """Just enough of a ModernForm for sets_from_forms."""
    def __init__(self, language, rid, glyphs='x', gloss='g'):
        self.language, self.id, self.glyphs, self.gloss = language, rid, glyphs, gloss
        self.attested_support = frozenset([self])


def test_sets_from_forms_groups_proto_forms_with_the_same_support():
    a, b, c = _Form('fr', 'fr1'), _Form('es', 'es1'), _Form('it', 'it1')
    mel = type('M', (), {'id': 'm9'})()

    forms = [_proto('ke', [a, b], mel), _proto('ki', [a, b], mel), _proto('ke', [a, c], mel)]
    sets, reflexes = overlaps.sets_from_forms(forms)
    assert len(sets) == 2
    assert sets[0].recons == ('ke', 'ki') and sets[0].mel == 'm9'
    assert sets[0].reflexes == frozenset({'fr:x:g', 'es:x:g'})
    assert sets[1].reflexes == frozenset({'fr:x:g', 'it:x:g'})
    assert set(reflexes) == {'fr:x:g', 'es:x:g', 'it:x:g'}
    assert overlaps.analyze(sets, reflexes).multi == ['fr:x:g']


def test_engine_duplicates_with_different_ids_are_one_reflex():
    # RE.ModernForm equality ignores the lexicon id, so these are one form
    first = RE.ModernForm('fr', 'x', 'g', 'fr.1')
    second = RE.ModernForm('fr', 'x', 'g', 'fr.2')
    other = RE.ModernForm('es', 'y', 'g', 'es.1')
    forms = [_proto('a', [first, other], None), _proto('b', [second, other], None)]
    sets, reflexes = overlaps.sets_from_forms(forms)
    assert len(sets) == 1                       # equal supporting forms: one set
    assert sets[0].recons == ('a', 'b')
    assert len(sets[0].reflexes) == 2


def _proto(glyphs, support, mel):
    class PF:
        pass
    pf = PF()
    pf.glyphs = glyphs
    pf.supporting_forms = frozenset(support)
    pf.attested_support = frozenset().union(*(f.attested_support for f in support))
    pf.mel = mel
    return pf


# ─────────────────────────────────────────────────────────────────────────────
# the <overlap> element and the Stats pane
# ─────────────────────────────────────────────────────────────────────────────

class TestStatsElement:
    @pytest.fixture
    def metrics(self):
        return overlaps.analyze(*build(CHAIN)).metrics()

    def test_element_carries_the_figures(self, metrics):
        root = ET.Element('mel_analysis')
        el = serialize.add_overlap_element(root, metrics)
        assert root.find('overlap') is el
        assert el.get('reflexes_in_multiple_sets') == '4'
        assert el.get('clusters') == '2'
        assert [(b.get('sets'), b.get('clusters')) for b in el.find('cluster_sizes')] == \
            [('2', '1'), ('3', '1')]
        assert {c.get('key'): c.get('pairs') for c in el.find('causes')} == \
            {'recon': '2', 'mel': '1', 'both': '0', 'same': '0'}
        assert el.find('hubs/reflex/lx') is not None

    def test_stats_pane_renders_it(self, metrics):
        root = ET.Element('mel_analysis')
        ET.SubElement(root, 'createdat').text = 'now'
        serialize.add_overlap_element(root, metrics)
        html = xslt.xml_to_html_from_tree(ET.ElementTree(root), 'stats2html.xsl')
        assert 'Overlapping cognate sets' in html
        assert 'reflexes in more than one set' in html
        assert 'different reconstruction, same MEL' in html
        assert 'XSLT error' not in html

    def test_stats_pane_says_when_nothing_overlaps(self):
        sets, rfx = build([('A', 'm', ['a'], [('fr', 1), ('es', 1)])])
        root = ET.Element('mel_analysis')
        ET.SubElement(root, 'createdat').text = 'now'
        serialize.add_overlap_element(root, overlaps.analyze(sets, rfx).metrics())
        html = xslt.xml_to_html_from_tree(ET.ElementTree(root), 'stats2html.xsl')
        assert 'No reflex is in more than one of the 1 sets' in html

    def test_old_runs_get_overlap_from_their_sets_xml(self, tmp_path):
        stats = tmp_path / 's.statistics.xml'
        stats.write_text('<mel_analysis><createdat>then</createdat></mel_analysis>', encoding='utf-8')
        sets = tmp_path / 's.sets.xml'
        sets.write_text(SETS_XML, encoding='utf-8')
        tree = routes._stats_tree_with_overlap(str(stats), str(sets))
        assert tree.getroot().find('overlap').get('sets') == '2'

    def test_runs_that_already_have_it_are_left_alone(self, tmp_path):
        stats = tmp_path / 's.statistics.xml'
        stats.write_text('<mel_analysis><overlap sets="99"/></mel_analysis>', encoding='utf-8')
        tree = routes._stats_tree_with_overlap(str(stats), None)
        assert tree.getroot().find('overlap').get('sets') == '99'


# ─────────────────────────────────────────────────────────────────────────────
# end to end: the engine's figures equal those read back from its sets.xml
# ─────────────────────────────────────────────────────────────────────────────

@pytest.fixture(scope='module')
def romance_run(tmp_path_factory):
    import read
    project_path = os.path.join(REPO, 'projects', 'ROMANCE')
    if not os.path.isdir(project_path):
        pytest.skip('ROMANCE project not found')
    settings = read.read_settings(project_path, 'ROMANCE', 'standard')
    B = RE.upstream(settings, only_with_mel=False)
    B.isolates_dict = RE.extract_isolates(B)
    B.isolates = sorted(B.isolates_dict.keys(), key=lambda x: x.language)
    B.failures = sorted(B.statistics.failed_parses, key=lambda x: x.language)
    sets_xml = tmp_path_factory.mktemp('overlap') / 'ROMANCE.sets.xml'
    languages = list(settings.attested.keys())
    RE.dump_xml_sets(B, languages, str(sets_xml), False)
    return B, str(sets_xml)


class TestEndToEnd:
    def test_engine_records_overlap_statistics(self, romance_run):
        B, _ = romance_run
        m = B.statistics.overlap
        assert m is not None
        assert m['sets'] == len({pf.supporting_forms for pf in B.forms})
        # ROMANCE without a MEL has overlapping sets
        assert m['reflexes_in_multiple_sets'] > 0

    def test_engine_and_sets_xml_agree(self, romance_run):
        B, sets_xml = romance_run
        from_engine = B.statistics.overlap
        from_xml = overlaps.metrics_from_xml(sets_xml)
        for key in ('sets', 'reflexes', 'reflexes_in_multiple_sets', 'sets_overlapping',
                    'clusters', 'largest_cluster_sets', 'largest_cluster_reflexes',
                    'max_sets_per_reflex', 'redundancy', 'pairs', 'pairs_mostly_shared',
                    'sets_per_reflex', 'cluster_sizes', 'causes', 'languages'):
            assert from_engine[key] == from_xml[key], key

    def test_overlap_is_written_to_the_statistics_file(self, romance_run, tmp_path):
        B, _ = romance_run
        args = type('A', (), {'run': 'r', 'only_with_mel': False})()
        settings = type('S', (), {'mel_filename': None, 'proto_languages': {'x': 'f'},
                                  'upstream_target': 'x'})()
        out = tmp_path / 'stats.xml'
        serialize.serialize_stats(B.statistics, settings, args, str(out))
        el = ET.parse(str(out)).getroot().find('overlap')
        assert el is not None
        assert el.get('reflexes_in_multiple_sets') == str(B.statistics.overlap['reflexes_in_multiple_sets'])


# ─────────────────────────────────────────────────────────────────────────────
# the view model behind the Overlaps tab
# ─────────────────────────────────────────────────────────────────────────────

def _rfx(lg, lx, gl, rid, lxf=None):
    extra = f'<lxf>{lxf}</lxf>' if lxf else ''
    return f'<rfx><lg>{lg}</lg><lx>{lx}</lx>{extra}<gl>{gl}</gl><id>{rid}</id></rfx>'


def _set(sid, melid, mel, pfm, rcn, rfx):
    return (f'<set><id>{sid}</id><plg>p</plg><pfm>{pfm}</pfm><rcn>{rcn}</rcn>'
            f'<mel>{mel}</mel><melid>{melid}</melid><sf>{"".join(rfx)}</sf></set>')


# A chain 1-2-3 (1 and 2 share two reflexes, 2 and 3 one), a separate pair 4-5,
# and an unrelated set 6.
VIEW_XML = '<reconstruction><languages><lg>fr</lg><lg>es</lg><lg>it</lg></languages><sets>' + ''.join([
    _set('1.0', 'm1', 'itch', 'ke', 'c1 c2', [_rfx('fr', 'a', 'x', 'fr1'), _rfx('es', 'b', 'x', 'es1')]),
    _set('2.0', 'm1', 'itch', 'ki', 'c1 c3', [_rfx('fr', 'a', 'x', 'fr1'), _rfx('es', 'b', 'x', 'es1'),
                                              _rfx('it', 'c', 'x', 'it1', lxf='cc')]),
    _set('3.0', 'm1', 'itch', 'kw', 'c1 c4', [_rfx('it', 'c', 'x', 'it1', lxf='cc'), _rfx('fr', 'd', 'x', 'fr2')]),
    _set('4.0', 'm2', 'dog', 'to', 'c5',     [_rfx('fr', 'e', 'y', 'fr3'), _rfx('es', 'f', 'y', 'es3')]),
    _set('5.0', 'm3', 'cat', 'to', 'c5',     [_rfx('fr', 'e', 'y', 'fr3'), _rfx('it', 'g', 'y', 'it3')]),
    _set('6.0', 'm4', 'cow', 'mu', 'c6',     [_rfx('fr', 'h', 'z', 'fr4'), _rfx('es', 'i', 'z', 'es4')]),
]) + '</sets></reconstruction>'


class TestViewModel:
    @pytest.fixture
    def model(self):
        return overlaps.view_model(ET.fromstring(VIEW_XML))

    def test_only_overlapping_sets_and_their_reflexes_are_included(self, model):
        assert [s['id'] for s in model['sets']] == ['1.0', '2.0', '3.0', '4.0', '5.0']   # not 6.0
        assert 'h' not in [r['lx'] for r in model['reflexes']]
        assert model['languages'] == ['fr', 'es', 'it']

    def test_sets_carry_what_the_pane_displays(self, model):
        two = model['sets'][1]
        assert (two['mel'], two['melgloss']) == ('m1', 'itch')
        assert two['recons'] == [{'plg': 'p', 'pfm': 'ki', 'rcn': 'c1 c3', 'sup': []}]
        assert two['merged'] is None
        assert len(two['reflexes']) == 3

    def test_a_set_means_what_its_reflexes_mean_not_what_its_mel_does(self, model):
        # (HALE73's *ᴬklaŋ read "abattre", its MEL's first gloss, though its reflexes mean "play")
        assert model['sets'][1]['meaning'] == ['x'] and model['sets'][1]['melgloss'] == 'itch'
        assert [c['meaning'] for c in model['clusters']] == [['x'], ['y']]

    def test_reflexes_know_their_sets_cluster_and_fuzzied_form(self, model):
        by_lx = {r['lx']: r for r in model['reflexes']}
        assert by_lx['c']['lxf'] == 'cc'
        assert by_lx['a']['lxf'] == ''
        assert by_lx['a']['sets'] == [0, 1]
        assert by_lx['c']['sets'] == [1, 2]
        assert by_lx['a']['cluster'] == 1 and by_lx['e']['cluster'] == 2

    def test_clusters(self, model):
        first, second = model['clusters']
        assert (first['n'], len(first['sets'])) == (1, 3)
        assert (second['n'], len(second['sets'])) == (2, 2)
        assert [s['cluster'] for s in model['sets']] == [1, 1, 1, 2, 2]
        causes = {tuple(sorted((p['a'], p['b']))): p['cause'] for p in first['pairs']}
        assert causes == {(0, 1): 'recon', (1, 2): 'recon'}
        assert model['clusters'][1]['causes'] == {'mel': 1}
        assert model['cause_labels']['mel'] == 'Same reconstruction, different MEL'

    def test_chain_is_ordered_end_to_end(self, model):
        # 1-2-3 is a chain: the middle set is not first or last
        order = model['clusters'][0]['sets']
        assert order[1] == 1 and set(order) == {0, 1, 2}

    def test_rows_are_grouped_by_language_in_the_files_order(self, model):
        first = model['clusters'][0]
        langs = [model['reflexes'][i]['lg'] for i in first['reflexes']]
        assert langs == sorted(langs, key=['fr', 'es', 'it'].index)
        shared = [model['reflexes'][i]['lx'] for i in first['multi']]
        assert sorted(shared) == ['a', 'b', 'c']

    def test_no_overlaps(self):
        xml = '<reconstruction><sets>' + _set('1.0', 'm', 'g', 'a', 'c1', [_rfx('fr', 'a', 'x', 'fr1')]) + '</sets></reconstruction>'
        m = overlaps.view_model(ET.fromstring(xml))
        assert m['sets'] == [] and m['clusters'] == [] and m['reflexes'] == []
        assert m['metrics']['clusters'] == 0

    def test_is_json_serializable(self, model):
        import json
        assert json.loads(json.dumps(model, ensure_ascii=False))['metrics']['clusters'] == 2


class TestOverlapsRoute:
    @pytest.fixture
    def run(self, tmp_path, monkeypatch):
        sets = tmp_path / 'p.run.sets.xml'
        sets.write_text(VIEW_XML, encoding='utf-8')
        monkeypatch.setitem(routes._runs, 'ov-run', {'status': 'done', 'files': {'sets': str(sets)}})
        monkeypatch.setitem(routes._runs, 'ov-running', {'status': 'running', 'files': {}})
        monkeypatch.setitem(routes._runs, 'ov-nofile', {'status': 'done', 'files': {}})
        return sets

    def test_returns_the_model(self, client, run):
        r = client.get('/api/overlaps/ov-run')
        assert r.status_code == 200
        data = r.get_json()
        assert data['metrics']['clusters'] == 2
        assert [s['id'] for s in data['sets']][:2] == ['1.0', '2.0']

    def test_unknown_unfinished_and_missing(self, client, run):
        assert client.get('/api/overlaps/nope').status_code == 404
        assert client.get('/api/overlaps/ov-running').status_code == 409
        assert client.get('/api/overlaps/ov-nofile').status_code == 404

    def test_cache_is_refreshed_when_the_file_changes(self, client, run):
        import os
        assert client.get('/api/overlaps/ov-run').get_json()['metrics']['sets'] == 6
        run.write_text(VIEW_XML.replace(_set('6.0', 'm4', 'cow', 'mu', 'c6',
                                             [_rfx('fr', 'h', 'z', 'fr4'), _rfx('es', 'i', 'z', 'es4')]), ''),
                       encoding='utf-8')
        os.utime(run, (os.path.getmtime(run) + 5, os.path.getmtime(run) + 5))
        assert client.get('/api/overlaps/ov-run').get_json()['metrics']['sets'] == 5


class TestEulerRoute:
    BODY = {'n': 3, 'zones': {'1': [60, 45], '3': [70], '2': [40], '6': [65]},
            'labels': [[80, 20], [60, 20], [90, 36]]}

    def test_returns_the_layout(self, client):
        r = client.post('/api/overlaps/euler', json=self.BODY)
        assert r.status_code == 200
        layout = r.get_json()
        assert layout['kind'] == 'euler' and layout['n'] == 3
        assert sorted(region['mask'] for region in layout['regions']) == [1, 2, 3, 6]
        assert layout == overlaps.euler_layout(3, {1: [60, 45], 3: [70], 2: [40], 6: [65]},
                                               [(80, 20), (60, 20), (90, 36)])

    @pytest.mark.parametrize('change', [
        {'n': 1}, {'n': 11}, {'n': '3'}, {'zones': []}, {'zones': {'8': [50]}}, {'zones': {'0': [50]}},
        {'zones': {'x': [50]}}, {'zones': {'1': 50}}, {'zones': {'1': ['wide']}}, {'zones': {'1': [-1]}},
        {'zones': {'1': [1e9]}}, {'zones': {'1': [50] * 6000}}, {'labels': [[80, 20]]}, {'labels': None},
    ])
    def test_refuses_what_is_not_a_diagram(self, client, change):
        assert client.post('/api/overlaps/euler', json=dict(self.BODY, **change)).status_code == 400

    def test_refuses_what_is_not_json(self, client):
        assert client.post('/api/overlaps/euler', data='n=3').status_code == 400


def test_glosses_are_what_reflexes_mean_the_commonest_first():
    reflexes = {k: overlaps.Reflex(k, k, 'lg', k, gloss)
                for k, gloss in zip('abcdef', ['jouer', 'play', 'play ', '', 'jouer', 'play'])}
    assert overlaps.glosses(reflexes, reflexes) == ['play', 'jouer']
    assert overlaps.glosses('ae', reflexes) == ['jouer']
