"""Tests for merging overlapping cognate sets (src/merges.py): the decisions
file, applying decisions to the engine's final sets, the sets.xml that results,
and the routes that record decisions."""

import os
import types

import lxml.etree as ET
import pytest

import RE
import mel as mel_module
import merges
import overlaps
import routes
import serialize

REPO = os.path.normpath(os.path.join(os.path.dirname(__file__), '..'))


# ── helpers ───────────────────────────────────────────────────────────────────

def modern(language, glyphs, gloss='g'):
    return RE.ModernForm(language, glyphs, gloss, f'{language}-{glyphs}')


def corr(num, proto):
    return types.SimpleNamespace(id=num, proto_form=proto)


def proto(corrs, forms, mel):
    support = frozenset(forms)
    attested = frozenset().union(*(f.attested_support for f in forms))
    return RE.ProtoForm('p', tuple(corrs), support, attested, mel, sort_key=lambda f: f.language)


M1 = mel_module.Mel(['itch'], 'm1')
M2 = mel_module.Mel(['scratch'], 'm2')


def part_of(forms, mel_id, recons=()):
    return merges.Part(mel_id, frozenset((f.language, f.glyphs, f.gloss) for f in forms), tuple(recons))


# Two sets that share one reflex (es) and are reconstructed differently.
FR, ES, IT, PT = modern('fr', 'a'), modern('es', 'b'), modern('it', 'c'), modern('pt', 'd')
SET_A = proto([corr('c1', 'k'), corr('c2', 'e')], [FR, ES], M1)
SET_B = proto([corr('c1', 'k'), corr('c3', 'i')], [ES, IT, PT], M1)
SET_Z = proto([corr('c9', 'z')], [modern('fr', 'z'), modern('es', 'z')], M2)


# ─────────────────────────────────────────────────────────────────────────────
# the decisions file
# ─────────────────────────────────────────────────────────────────────────────

class TestDecisionsFile:
    def parts(self):
        return [part_of([FR, ES], 'm1', ['ke']), part_of([ES, IT], 'm1', ['ki'])]

    def test_no_file_means_no_decisions(self, tmp_path):
        assert merges.read_merges(str(tmp_path / 'nope.xml')) == []
        assert merges.read_merges(None) == []

    def test_round_trip(self, tmp_path):
        path = str(tmp_path / 'P.merges.xml')
        merge = merges.add_merge(path, self.parts(), mel='m1', note='same word')
        assert merge.id == '1'
        (read,) = merges.read_merges(path)
        assert read.id == '1' and read.mel == 'm1' and read.note == 'same word'
        assert [p.reflexes for p in read.parts] == [p.reflexes for p in self.parts()]
        assert read.parts[0].recons == ('ke',)

    def test_recording_the_same_sets_again_returns_the_decision_already_there(self, tmp_path):
        path = str(tmp_path / 'P.merges.xml')
        first = merges.add_merge(path, self.parts())
        again = merges.add_merge(path, list(reversed(self.parts())))
        assert again.id == first.id
        assert len(merges.read_merges(path)) == 1

    def test_ids_do_not_repeat_after_a_removal(self, tmp_path):
        path = str(tmp_path / 'P.merges.xml')
        merges.add_merge(path, self.parts())
        second = merges.add_merge(path, [part_of([FR], 'm1'), part_of([PT], 'm1')])
        merges.remove_merge(path, '1')
        third = merges.add_merge(path, [part_of([IT], 'm1'), part_of([PT], 'm1')])
        assert (second.id, third.id) == ('2', '3')

    def test_remove(self, tmp_path):
        path = str(tmp_path / 'P.merges.xml')
        merges.add_merge(path, self.parts())
        assert merges.remove_merge(path, '1') is True
        assert merges.remove_merge(path, '1') is False
        assert merges.read_merges(path) == []

    def test_reflexes_with_awkward_characters_survive(self, tmp_path):
        weird = modern('tag', '²kʰi » "x" <y>', 'a & b')
        path = str(tmp_path / 'P.merges.xml')
        merges.add_merge(path, [part_of([weird], 'm1'), part_of([FR], 'm1')])
        (read,) = merges.read_merges(path)
        assert ('tag', '²kʰi » "x" <y>', 'a & b') in read.parts[0].reflexes or \
               ('tag', '²kʰi » "x" <y>', 'a & b') in read.parts[1].reflexes


# ─────────────────────────────────────────────────────────────────────────────
# applying decisions
# ─────────────────────────────────────────────────────────────────────────────

def decision(*parts, mel='', mid='1'):
    return merges.Merge(mid, mel, '', tuple(parts))


A_PART = part_of([FR, ES], 'm1')
B_PART = part_of([ES, IT, PT], 'm1')


class TestApply:
    def test_two_sets_become_one_with_both_reconstructions(self):
        out, report = merges.apply_merges([SET_A, SET_B, SET_Z], [decision(A_PART, B_PART)])
        assert report == [{'id': '1', 'parts': 2, 'found': 2, 'status': merges.APPLIED}]
        assert len({pf.supporting_forms for pf in out}) == 2          # the merged set, and Z
        merged = [pf for pf in out if pf.merge_id == '1']
        assert len(merged) == 2
        assert {pf.glyphs for pf in merged} == {'ke', 'ki'}
        union = frozenset([FR, ES, IT, PT])
        assert all(pf.supporting_forms == union and pf.attested_support == union for pf in merged)

    def test_each_reconstruction_remembers_what_it_derives(self):
        out, _ = merges.apply_merges([SET_A, SET_B], [decision(A_PART, B_PART)])
        own = {pf.glyphs: pf.own_support for pf in out}
        assert own == {'ke': frozenset([FR, ES]), 'ki': frozenset([ES, IT, PT])}

    def test_the_unmerged_set_is_untouched(self):
        out, _ = merges.apply_merges([SET_A, SET_B, SET_Z], [decision(A_PART, B_PART)])
        z = [pf for pf in out if pf.glyphs == 'z']
        assert z == [SET_Z] and z[0].own_support is None and z[0].merge_id is None

    def test_the_merged_set_is_filed_under_the_mel_of_the_biggest_part(self):
        a = proto([corr('c1', 'k')], [FR, ES], M2)                   # 2 reflexes, m2
        b = proto([corr('c2', 'k')], [ES, IT, PT], M1)               # 3 reflexes, m1
        out, _ = merges.apply_merges([a, b], [decision(part_of([FR, ES], 'm2'),
                                                       part_of([ES, IT, PT], 'm1'))])
        assert {pf.mel.id for pf in out} == {'m1'}
        assert [m.id for m in out[0].merged_mels] == ['m2', 'm1']     # all the MELs are kept

    def test_the_decision_can_choose_the_mel(self):
        a = proto([corr('c1', 'k')], [FR, ES], M2)
        b = proto([corr('c2', 'k')], [ES, IT, PT], M1)
        out, _ = merges.apply_merges([a, b], [decision(part_of([FR, ES], 'm2'),
                                                       part_of([ES, IT, PT], 'm1'), mel='m2')])
        assert {pf.mel.id for pf in out} == {'m2'}

    def test_a_decision_whose_sets_are_gone_is_stale(self):
        gone = part_of([modern('fr', 'nope'), ES], 'm1')
        out, report = merges.apply_merges([SET_A, SET_B], [decision(A_PART, gone)])
        assert report[0]['status'] == merges.STALE and report[0]['found'] == 1
        assert out == [SET_A, SET_B]

    def test_a_set_with_another_mel_is_not_the_same_set(self):
        out, report = merges.apply_merges([SET_A, SET_B],
                                          [decision(part_of([FR, ES], 'm2'), B_PART)])
        assert report[0]['status'] == merges.STALE

    def test_missing_parts_are_reported_but_the_rest_are_merged(self):
        gone = part_of([modern('fr', 'nope'), ES], 'm1')
        out, report = merges.apply_merges([SET_A, SET_B], [decision(A_PART, B_PART, gone)])
        assert report[0]['status'] == merges.PARTIAL
        assert (report[0]['found'], report[0]['parts']) == (2, 3)
        assert len({pf.supporting_forms for pf in out}) == 1

    def test_three_sets_merge_into_one(self):
        c = proto([corr('c1', 'k'), corr('c4', 'o')], [IT, PT, modern('scn', 'q')], M1)
        out, _ = merges.apply_merges([SET_A, SET_B, c], [decision(A_PART, B_PART,
                                                                  part_of([IT, PT, modern('scn', 'q')], 'm1'))])
        assert len({pf.supporting_forms for pf in out}) == 1
        assert len(out) == 3

    def test_identical_derivations_are_one_reconstruction(self):
        twin = proto([corr('c1', 'k'), corr('c2', 'e')], [ES, IT], M1)    # same correspondences as A
        out, _ = merges.apply_merges([SET_A, twin], [decision(A_PART, part_of([ES, IT], 'm1'))])
        assert len(out) == 1
        assert out[0].own_support == frozenset([FR, ES, IT])

    def test_a_later_decision_can_name_a_set_an_earlier_one_made(self):
        out, report = merges.apply_merges(
            [SET_A, SET_B, SET_Z],
            [decision(A_PART, B_PART, mid='1'),
             decision(part_of([FR, ES, IT, PT], 'm1'), part_of([modern('fr', 'z'), modern('es', 'z')], 'm2'),
                      mid='2')])
        assert [r['status'] for r in report] == [merges.APPLIED, merges.APPLIED]
        assert len({pf.supporting_forms for pf in out}) == 1
        assert {pf.glyphs for pf in out} == {'ke', 'ki', 'z'}

    def test_no_decisions_changes_nothing(self):
        forms = [SET_A, SET_B]
        out, report = merges.apply_merges(forms, [])
        assert out == forms and report == []


# ─────────────────────────────────────────────────────────────────────────────
# the sets.xml of a merged set, and the engine end to end
# ─────────────────────────────────────────────────────────────────────────────

@pytest.fixture(scope='module')
def romance(tmp_path_factory):
    """ROMANCE run twice: as is, and with a decision merging the sets of its
    biggest overlap cluster. Returns (before, after, merge, sets.xml of each)."""
    import read
    project_path = os.path.join(REPO, 'projects', 'ROMANCE')
    if not os.path.isdir(project_path):
        pytest.skip('ROMANCE project not found')
    work = tmp_path_factory.mktemp('merge')

    def run(name, merges_file=None):
        settings = read.read_settings(project_path, 'ROMANCE', 'standard')
        settings.merges_filename = merges_file
        B = RE.upstream(settings, only_with_mel=False)
        B.isolates_dict = RE.extract_isolates(B)
        B.isolates = sorted(B.isolates_dict.keys(), key=lambda x: x.language)
        B.failures = sorted(B.statistics.failed_parses, key=lambda x: x.language)
        path = str(work / f'{name}.sets.xml')
        RE.dump_xml_sets(B, list(settings.attested.keys()), path, False)
        return B, path

    before, before_xml = run('before')
    model = overlaps.view_model(before_xml)
    cluster = model['clusters'][-1]                       # a small cluster
    set_ids = [model['sets'][i]['id'] for i in cluster['sets']]
    decisions = str(work / 'ROMANCE.merges.xml')
    merge = merges.add_merge(decisions, merges.parts_from_sets_xml(before_xml, set_ids))
    after, after_xml = run('after', decisions)
    return before, after, merge, before_xml, after_xml, set_ids


class TestEndToEnd:
    def test_the_decision_is_applied(self, romance):
        _, after, merge, *_ = romance
        assert after.statistics.merge_report == [
            {'id': merge.id, 'parts': len(merge.parts), 'found': len(merge.parts),
             'status': merges.APPLIED}]

    def test_the_sets_are_one_fewer_per_set_merged(self, romance):
        before, after, merge, *_ = romance
        n = len({pf.supporting_forms for pf in before.forms})
        m = len({pf.supporting_forms for pf in after.forms})
        assert m == n - (len(merge.parts) - 1)

    def test_every_reflex_is_still_somewhere(self, romance):
        before, after, *_ = romance
        reflexes = lambda B: frozenset().union(*(pf.attested_support for pf in B.forms))
        assert reflexes(after) == reflexes(before)
        assert len(after.isolates_dict) == len(before.isolates_dict)

    def test_usage_counts_find_every_reflex_under_its_own_reconstruction(self, romance):
        _, after, *_ = romance
        assert after.statistics.alignment_failures == 0

    def test_overlap_goes_down(self, romance):
        before, after, *_ = romance
        assert after.statistics.overlap['reflexes_in_multiple_sets'] < \
            before.statistics.overlap['reflexes_in_multiple_sets']

    def test_the_sets_xml_shows_the_merge(self, romance):
        _, _, merge, _, after_xml, set_ids = romance
        root = ET.parse(after_xml).getroot()
        merged = [s for s in root.find('sets').findall('set') if s.find('merged') is not None]
        assert len(merged) == 1
        (the_set,) = merged
        assert the_set.find('merged').get('id') == merge.id
        multi = the_set.findall('multi')
        assert len(multi) >= 2
        # each reconstruction lists the reflexes it derives, and not all of them
        everything = len(the_set.findall('sf/rfx'))
        assert all(m.find('sup') is not None and len(m.findall('sup/ref')) < everything for m in multi)

    def test_the_merge_can_be_read_back_from_the_sets_xml(self, romance):
        *_, after_xml, _ = romance
        _, _, details = overlaps.read_sets_xml(after_xml)
        merged = [d for d in details['sets'] if d['merged']]
        assert len(merged) == 1 and merged[0]['merged']['mels'] is not None
        assert all(r['sup'] for r in merged[0]['recons'])

    def test_the_statistics_file_reports_the_decision(self, romance, tmp_path):
        _, after, merge, *_ = romance
        args = types.SimpleNamespace(run='r', only_with_mel=False)
        settings = types.SimpleNamespace(mel_filename=None, proto_languages={'x': 'f'}, upstream_target='x')
        out = tmp_path / 'stats.xml'
        serialize.serialize_stats(after.statistics, settings, args, str(out))
        entry = ET.parse(str(out)).getroot().find('merges/merge')
        assert (entry.get('id'), entry.get('status')) == (merge.id, 'applied')


# ─────────────────────────────────────────────────────────────────────────────
# the routes
# ─────────────────────────────────────────────────────────────────────────────

SETS_XML = '''<reconstruction><languages><lg>fr</lg><lg>es</lg></languages><sets>
<set><id>1.0</id><plg>p</plg><pfm>ke</pfm><rcn>c1</rcn><mel>itch</mel><melid>m1</melid><sf>
  <rfx><lg>fr</lg><lx>a</lx><gl>x</gl><id>fr1</id></rfx><rfx><lg>es</lg><lx>b</lx><gl>x</gl><id>es1</id></rfx></sf></set>
<set><id>2.0</id><plg>p</plg><pfm>ki</pfm><rcn>c2</rcn><mel>itch</mel><melid>m1</melid><sf>
  <rfx><lg>es</lg><lx>b</lx><gl>x</gl><id>es1</id></rfx><rfx><lg>it</lg><lx>c</lx><gl>x</gl><id>it1</id></rfx></sf></set>
</sets></reconstruction>'''


class TestRoutes:
    @pytest.fixture
    def run(self, tmp_path, monkeypatch):
        project = tmp_path / 'PROJ'
        project.mkdir()
        sets = tmp_path / 'PROJ.run.sets.xml'
        sets.write_text(SETS_XML, encoding='utf-8')
        monkeypatch.setitem(routes._runs, 'mrun', {'status': 'done', 'project': 'PROJ',
                                                   'files': {'sets': str(sets)}})
        monkeypatch.setitem(routes.proj_module.projects, 'PROJ', str(project))
        return project, sets

    def post(self, client, **body):
        return client.post('/api/overlaps/mrun/merge', json=body)

    def test_recording_a_merge(self, client, run):
        project, _ = run
        r = self.post(client, sets=['1.0', '2.0'], note='same word')
        assert r.status_code == 200
        assert r.get_json() == {'id': '1', 'file': 'PROJ.merges.xml', 'existed': False}
        (merge,) = merges.read_merges(str(project / 'PROJ.merges.xml'))
        assert merge.note == 'same word' and len(merge.parts) == 2
        assert merge.parts[0].reflexes == frozenset({('fr', 'a', 'x'), ('es', 'b', 'x')})

    def test_recording_it_twice_says_so(self, client, run):
        self.post(client, sets=['1.0', '2.0'])
        assert self.post(client, sets=['2.0', '1.0']).get_json()['existed'] is True

    def test_bad_requests(self, client, run):
        assert self.post(client, sets=['1.0']).status_code == 400
        assert self.post(client, sets=['1.0', '1.0']).status_code == 400
        assert self.post(client, sets=['1.0', '9.9']).status_code == 400
        assert self.post(client, sets=['1.0', '2.0'], mel='m99').status_code == 400
        assert self.post(client, sets='1.0').status_code == 400
        assert client.post('/api/overlaps/nope/merge', json={'sets': ['1.0', '2.0']}).status_code == 404

    def test_listing_with_status(self, client, run):
        project, sets = run
        self.post(client, sets=['1.0', '2.0'])
        data = client.get('/api/overlaps/mrun/merges').get_json()
        assert data['file'] == 'PROJ.merges.xml'
        (merge,) = data['merges']
        assert merge['status'] == 'pending'                # made after the run
        assert merge['parts'][0]['recons'] == ['ke']
        assert merge['parts'][1]['reflexes'] == [{'lg': 'es', 'lx': 'b', 'gl': 'x'},
                                                 {'lg': 'it', 'lx': 'c', 'gl': 'x'}]
        # a run newer than the decision that did not apply it: stale
        path = project / 'PROJ.merges.xml'
        os.utime(sets, (os.path.getmtime(path) + 10,) * 2)
        assert client.get('/api/overlaps/mrun/merges').get_json()['merges'][0]['status'] == 'stale'

    def test_a_merge_in_the_sets_is_applied(self, client, run):
        project, sets = run
        self.post(client, sets=['1.0', '2.0'])
        sets.write_text(SETS_XML.replace('<mel>itch</mel>', '<mel>itch</mel><merged id="1"/>', 1),
                        encoding='utf-8')
        assert client.get('/api/overlaps/mrun/merges').get_json()['merges'][0]['status'] == 'applied'

    def test_removing_a_merge(self, client, run):
        self.post(client, sets=['1.0', '2.0'])
        assert client.delete('/api/overlaps/mrun/merges/1').get_json() == {'removed': '1'}
        assert client.delete('/api/overlaps/mrun/merges/1').status_code == 404
        assert client.get('/api/overlaps/mrun/merges').get_json()['merges'] == []

    def test_no_decisions_file_is_an_empty_list(self, client, run):
        assert client.get('/api/overlaps/mrun/merges').get_json()['merges'] == []
