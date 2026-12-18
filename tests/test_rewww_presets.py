"""Tests for presets in REwww: the Preset column of the Projects pane (listing,
New Preset dialog endpoints) and a run that takes a preset.

The logic of a preset itself (reading, writing, validating) is src/presets.py,
tested in test_presets.py; these tests are the web side. They work on a
temporary copy of ROMANCE, which has two presets, so nothing in the repository
or in a real project is written."""

import json
import os
import shutil
import time

import pytest

import routes


@pytest.fixture
def romance(tmp_path, repo_root, monkeypatch):
    src = os.path.join(repo_root, 'projects', 'ROMANCE')
    if not os.path.isdir(src):
        pytest.skip('ROMANCE project not found')
    dst = tmp_path / 'ROMANCE'
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns('runs', '__pycache__'))
    monkeypatch.setitem(routes.proj_module.projects, 'ROMANCE', str(dst))
    return str(dst)


def post_preset(client, name, setup):
    return client.post('/api/presets/ROMANCE', data=json.dumps({'name': name, 'setup': setup}),
                       content_type='application/json')


class TestListing:
    def test_projects_list_their_presets(self, client, romance):
        rows = {p['name']: p for p in routes._project_presets(romance, 'ROMANCE')}
        assert set(rows) == {'standard', 'tree'}
        assert rows['tree']['summary'].startswith('PIWR: PWR, it, scn')
        assert rows['tree']['fixes_table'] and rows['standard']['fixes_table']

    def test_the_page_has_a_preset_dropdown_and_no_upstream_box(self, client, romance):
        html = client.get('/').get_data(as_text=True)
        assert 'id="sel-preset-ROMANCE"' in html and '<option value="__new__">' in html
        assert 'inp-upstream' not in html

    def test_a_preset_that_cannot_be_read_is_listed_with_its_error(self, client, romance):
        with open(os.path.join(romance, 'ROMANCE.bad.preset.toml'), 'w') as f:
            f.write('table = "nope"\n')
        rows = {p['name']: p for p in routes._project_presets(romance, 'ROMANCE')}
        assert 'nope' in rows['bad']['error'] and 'summary' not in rows['bad']


class TestOptions:
    def test_what_a_preset_can_be_made_of(self, client, romance):
        d = client.get('/api/preset_options/ROMANCE').get_json()
        assert d['languages'] == ['es', 'fr', 'it', 'oldpt', 'pt', 'scn']
        assert {'standard', 'PIR', 'PWR', 'PIWR'} <= set(d['tables'])
        assert d['own']['es'] == 'ROMANCE.es.data.xml'
        assert set(d['existing']) == {'standard', 'tree'}

    def test_unknown_project(self, client):
        assert client.get('/api/preset_options/NOPE').status_code == 404


class TestSave:
    def test_a_tree_preset_is_saved_and_listed(self, client, romance):
        r = post_preset(client, 'iberia', {
            'table': None, 'languages': None, 'lexicons': {}, 'columns': {},
            'tree': {'PIR': ['es', 'pt', 'oldpt']}, 'tables': {}})
        assert r.status_code == 200, r.get_data(as_text=True)
        assert 'iberia' in {p['name'] for p in r.get_json()['presets']}
        assert os.path.isfile(os.path.join(romance, 'ROMANCE.iberia.preset.toml'))

    def test_languages_and_a_table_alone_make_a_preset(self, client, romance):
        r = post_preset(client, 'some', {'table': 'standard', 'languages': ['es', 'pt']})
        assert r.status_code == 200
        import presets
        s = presets.read_preset(romance, 'ROMANCE', 'some')
        assert s.table == 'standard' and s.languages == ['es', 'pt']

    def test_an_existing_name_is_refused_and_left_alone(self, client, romance):
        before = open(os.path.join(romance, 'ROMANCE.tree.preset.toml')).read()
        r = post_preset(client, 'tree', {'table': 'standard'})
        assert r.status_code == 409
        assert open(os.path.join(romance, 'ROMANCE.tree.preset.toml')).read() == before

    @pytest.mark.parametrize('name', ['', 'a b', '../x', 'a/b'])
    def test_a_bad_name_is_refused(self, client, romance, name):
        assert post_preset(client, name, {'table': 'standard'}).status_code == 400

    def test_a_setup_read_preset_rejects_is_not_kept(self, client, romance):
        # PIR's daughters must be languages of the project
        r = post_preset(client, 'broken', {'tree': {'PIR': ['es', 'klingon']}})
        assert r.status_code == 400 and r.get_json()['error']
        assert not os.path.exists(os.path.join(romance, 'ROMANCE.broken.preset.toml'))
        r = post_preset(client, 'empty', {})
        assert r.status_code == 400
        assert not os.path.exists(os.path.join(romance, 'ROMANCE.empty.preset.toml'))

    def test_a_lexicon_and_a_borrowed_column_round_trip(self, client, romance):
        import presets
        r = post_preset(client, 'borrow', {'table': 'standard', 'columns': {'pt': 'es'}})
        assert r.status_code == 200, r.get_data(as_text=True)
        assert presets.read_preset(romance, 'ROMANCE', 'borrow').columns == {'pt': 'es'}


class TestEditAndDelete:
    def put(self, client, name, setup):
        return client.put(f'/api/presets/ROMANCE/{name}', data=json.dumps({'setup': setup}),
                          content_type='application/json')

    def test_get_gives_the_setup_the_dialog_shows(self, client, romance):
        d = client.get('/api/presets/ROMANCE/tree').get_json()
        assert d['name'] == 'tree'
        assert d['setup']['tree'] == {'PIWR': ['PWR', 'it', 'scn'], 'PWR': ['PIR', 'fr'],
                                      'PIR': ['es', 'pt', 'oldpt']}

    def test_put_overwrites_in_place(self, client, romance):
        import presets
        r = self.put(client, 'tree', {'tree': {'PIR': ['es', 'pt']}, 'columns': {'pt': 'es'}})
        assert r.status_code == 200, r.get_data(as_text=True)
        s = presets.read_preset(romance, 'ROMANCE', 'tree')
        assert s.tree == {'PIR': ['es', 'pt']} and s.columns == {'pt': 'es'}
        assert sorted(f for f in os.listdir(romance) if f.endswith('.preset.toml')) == \
            ['ROMANCE.standard.preset.toml', 'ROMANCE.tree.preset.toml']

    def test_an_invalid_change_leaves_the_preset_as_it_was(self, client, romance):
        path = os.path.join(romance, 'ROMANCE.tree.preset.toml')
        before = open(path, 'rb').read()
        r = self.put(client, 'tree', {'tree': {'PIR': ['es', 'klingon']}})
        assert r.status_code == 400 and r.get_json()['error']
        assert open(path, 'rb').read() == before

    def test_the_dialog_round_trips_a_preset_unchanged(self, client, romance):
        """Opening a preset and saving it without changes keeps its meaning,
        including a lexicon the dialog has no choice for."""
        import presets
        with open(os.path.join(romance, 'ROMANCE.fancy.preset.toml'), 'w') as f:
            f.write('table = "standard"\nlanguages = ["es", "pt"]\n[columns]\npt = "es"\n')
        before = presets.read_preset(romance, 'ROMANCE', 'fancy')
        setup = client.get('/api/presets/ROMANCE/fancy').get_json()['setup']
        assert self.put(client, 'fancy', setup).status_code == 200
        assert presets.read_preset(romance, 'ROMANCE', 'fancy') == before

    def test_delete_removes_only_that_preset(self, client, romance):
        r = client.delete('/api/presets/ROMANCE/tree')
        assert r.status_code == 200
        assert [p['name'] for p in r.get_json()['presets']] == ['standard']
        assert not os.path.exists(os.path.join(romance, 'ROMANCE.tree.preset.toml'))
        assert os.path.exists(os.path.join(romance, 'ROMANCE.standard.preset.toml'))

    def test_an_unknown_preset_or_name_is_refused(self, client, romance):
        for name in ('nope', '..', 'a b', 'es'):          # es: a language, not a preset
            assert client.get(f'/api/presets/ROMANCE/{name}').status_code == 404, name
            assert client.delete(f'/api/presets/ROMANCE/{name}').status_code == 404, name
            assert self.put(client, name, {'table': 'standard'}).status_code == 404, name
        assert os.path.exists(os.path.join(romance, 'ROMANCE.es.data.xml'))

    def test_a_preset_whose_file_is_not_named_for_the_project_is_not_overwritten(self, client, romance):
        os.rename(os.path.join(romance, 'ROMANCE.tree.preset.toml'),
                  os.path.join(romance, 'tree.preset.toml'))
        assert client.get('/api/presets/ROMANCE/tree').status_code == 200   # found by its bare name
        r = self.put(client, 'tree', {'table': 'standard'})
        assert r.status_code == 409 and 'cannot be changed' in r.get_json()['error']
        assert not os.path.exists(os.path.join(romance, 'ROMANCE.tree.preset.toml'))


class TestRunWithAPreset:
    def test_an_unknown_preset_is_refused_before_a_run_starts(self, client, romance):
        r = client.post('/api/run', data=json.dumps({'project': 'ROMANCE', 'preset': 'nope'}),
                        content_type='application/json')
        assert r.status_code == 400 and 'nope' in r.get_json()['error']

    def test_a_preset_that_names_a_table_or_tree_ignores_recon(self, client, romance, monkeypatch):
        seen = {}

        def fake_read_settings(project_path, project, recon, **kw):
            seen.update(recon=recon, setup=kw.get('setup'))
            raise RuntimeError('stop here')       # the run need not go further

        import read
        monkeypatch.setattr(read, 'read_settings', fake_read_settings)
        for preset, expected in (('tree', None), ('standard', None)):
            seen.clear()
            r = client.post('/api/run', data=json.dumps(
                {'project': 'ROMANCE', 'recon': 'PIR', 'preset': preset}),
                content_type='application/json')
            assert r.status_code == 200
            for _ in range(50):
                if seen:
                    break
                time.sleep(0.1)
            assert seen['recon'] is expected and seen['setup'] is not None, preset

    def test_a_preset_that_names_no_table_keeps_recon(self, client, romance, monkeypatch):
        with open(os.path.join(romance, 'ROMANCE.few.preset.toml'), 'w') as f:
            f.write('languages = ["es", "pt"]\n')
        seen = {}

        def fake_read_settings(project_path, project, recon, **kw):
            seen.update(recon=recon, setup=kw.get('setup'))
            raise RuntimeError('stop here')

        import read
        monkeypatch.setattr(read, 'read_settings', fake_read_settings)
        client.post('/api/run', data=json.dumps(
            {'project': 'ROMANCE', 'recon': 'standard', 'preset': 'few'}),
            content_type='application/json')
        for _ in range(50):
            if seen:
                break
            time.sleep(0.1)
        assert seen['recon'] == 'standard' and seen['setup'].languages == ['es', 'pt']

    def test_a_run_never_writes_a_preset(self, client, romance, monkeypatch):
        import read
        monkeypatch.setattr(read, 'read_settings',
                            lambda *a, **k: (_ for _ in ()).throw(RuntimeError('stop here')))
        before = sorted(os.listdir(romance))
        client.post('/api/run', data=json.dumps(
            {'project': 'ROMANCE', 'recon': 'standard', 'preset': 'tree'}),
            content_type='application/json')
        time.sleep(0.5)
        assert sorted(f for f in os.listdir(romance) if f != 'runs') == \
            sorted(f for f in before if f != 'runs')


class TestRomanceTreePreset:
    """ROMANCE.tree.preset.toml is the preset that replaces the Upstream text
    "PIWR: PWR, it, scn; PWR: PIR, fr; PIR: es, pt, oldpt;" the Projects pane
    used to take: a run with it reads the same settings."""
    UPSTREAM = 'PIWR: PWR, it, scn; PWR: PIR, fr; PIR: es, pt, oldpt;'

    @pytest.fixture
    def path(self, repo_root):
        path = os.path.join(repo_root, 'projects', 'ROMANCE')
        if not os.path.isdir(path):
            pytest.skip('ROMANCE project not found')
        return path

    def test_the_preset_has_the_trees_of_the_upstream_text(self, path):
        import presets
        import read
        tree = presets.read_preset(path, 'ROMANCE', 'tree').tree
        assert tree == read.parse_upstream(self.UPSTREAM)
        assert list(tree) == ['PIWR', 'PWR', 'PIR']              # the top first

    def test_a_run_reads_the_same_settings_either_way(self, path):
        import presets
        import read
        by_text = read.read_settings(path, 'ROMANCE', None, upstream=self.UPSTREAM)
        by_preset = read.read_settings(path, 'ROMANCE', None,
                                       setup=presets.read_preset(path, 'ROMANCE', 'tree'))
        assert by_preset.upstream == by_text.upstream
        assert by_preset.proto_languages == by_text.proto_languages
        assert by_preset.upstream_target == by_text.upstream_target == 'PIWR'
        assert by_preset.attested == by_text.attested

    def test_the_projects_list_offers_it_and_it_fixes_the_table(self, path):
        rows = {p['name']: p for p in routes._project_presets(path, 'ROMANCE')}
        assert rows['tree']['fixes_table']
        assert rows['tree']['summary'].startswith('PIWR: PWR, it, scn; PWR: PIR, fr; PIR: es, pt, oldpt')


class TestSavedSetup:
    def test_interactive_languages_follow_the_runs_tree(self, client, monkeypatch):
        with routes._runs_lock:
            routes._runs['t1'] = {
                'id': 't1', 'project': 'ROMANCE', 'status': 'done',
                'files': {'data': {lg: 'x' for lg in ('es', 'fr', 'it', 'pt', 'oldpt', 'scn')}},
                'run_params': {'setup': {'tree': {'PIWR': ['PWR', 'it', 'scn'],
                                                  'PWR': ['PIR', 'fr'],
                                                  'PIR': ['es', 'pt', 'oldpt']}}}}
        try:
            langs = client.get('/api/interactive_langs/t1').get_json()['languages']
        finally:
            with routes._runs_lock:
                routes._runs.pop('t1', None)
        assert langs == ['it', 'scn', 'fr', 'es', 'pt', 'oldpt']

    def test_a_run_without_a_tree_lists_languages_by_name(self, client):
        with routes._runs_lock:
            routes._runs['t2'] = {'id': 't2', 'project': 'DIS', 'status': 'done',
                                  'files': {'data': {'tag': 'x', 'gha': 'x'}},
                                  'run_params': {'setup': {}}}
        try:
            assert client.get('/api/interactive_langs/t2').get_json()['languages'] == ['gha', 'tag']
        finally:
            with routes._runs_lock:
                routes._runs.pop('t2', None)


@pytest.mark.slow
def test_a_tree_preset_runs_end_to_end(client, romance):
    """ROMANCE's tree preset: the run reconstructs in three stages and the run
    record keeps the preset and the setup it gave."""
    start = client.post('/api/run', data=json.dumps({'project': 'ROMANCE', 'preset': 'tree'}),
                        content_type='application/json').get_json()
    assert start['preset'] == 'tree'
    deadline = time.time() + 300
    while time.time() < deadline:
        d = client.get(f"/api/poll/{start['run_id']}").get_json()
        if d.get('status') in ('done', 'error'):
            break
        time.sleep(2)
    assert d.get('status') == 'done', d.get('error')
    with routes._runs_lock:
        params = routes._runs[start['run_id']]['run_params']
    assert params['preset'] == 'tree' and params['setup']['tree']['PIWR'] == ['PWR', 'it', 'scn']
    langs = client.get(f"/api/interactive_langs/{start['run_id']}").get_json()['languages']
    assert langs[:2] == ['it', 'scn']
