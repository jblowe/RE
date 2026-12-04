"""Tests for REwww Flask route handlers.

Fast tests (no RE reconstruction):
  - index page, /api/projects, error handling, history, poll for unknown run

Slow tests (marked @pytest.mark.slow — run a real DIS reconstruction):
  - POST /api/run → poll until done → inspect result structure
"""

import json
import time
import pytest


# ─────────────────────────────────────────────────────────────────────────────
# Fast tests
# ─────────────────────────────────────────────────────────────────────────────

class TestIndexPage:
    def test_returns_200(self, client):
        r = client.get('/')
        assert r.status_code == 200

    def test_html_content_type(self, client):
        r = client.get('/')
        assert 'text/html' in r.content_type

    def test_contains_known_project(self, client):
        r = client.get('/')
        body = r.data.decode()
        # DIS and POLYNESIAN are checked-in projects; at least one must appear.
        assert 'DIS' in body or 'POLYNESIAN' in body


class TestApiProjects:
    def test_returns_200(self, client):
        r = client.get('/api/projects')
        assert r.status_code == 200

    def test_returns_json(self, client):
        r = client.get('/api/projects')
        data = r.get_json()
        assert isinstance(data, dict)

    def test_dis_project_present(self, client):
        r = client.get('/api/projects')
        data = r.get_json()
        assert 'DIS' in data

    def test_dis_has_expected_keys(self, client):
        r = client.get('/api/projects')
        dis = r.get_json()['DIS']
        for key in ('path', 'recons', 'mels', 'fuzzies'):
            assert key in dis, f'missing key {key!r} in DIS project data'

    def test_dis_has_standard_recon(self, client):
        r = client.get('/api/projects')
        recons = r.get_json()['DIS']['recons']
        assert any('standard' in rc for rc in recons), \
            f'standard recon not found in {recons}'


class TestApiRunValidation:
    def test_unknown_project_returns_400(self, client):
        r = client.post('/api/run',
                        data=json.dumps({'project': 'NO_SUCH_PROJECT'}),
                        content_type='application/json')
        assert r.status_code == 400

    def test_error_message_mentions_project(self, client):
        r = client.post('/api/run',
                        data=json.dumps({'project': 'NO_SUCH_PROJECT'}),
                        content_type='application/json')
        body = r.get_json()
        assert 'error' in body
        assert 'NO_SUCH_PROJECT' in body['error']

    def test_empty_body_returns_400(self, client):
        # project key is missing → treated as unknown project
        r = client.post('/api/run',
                        data=json.dumps({}),
                        content_type='application/json')
        assert r.status_code == 400


class TestApiPoll:
    def test_unknown_run_id_returns_404(self, client):
        """Polling an unknown run_id returns 404 with an error payload."""
        r = client.get('/api/poll/00000000-0000-0000-0000-000000000000')
        assert r.status_code == 404

    def test_unknown_run_id_has_error_key(self, client):
        r = client.get('/api/poll/00000000-0000-0000-0000-000000000000')
        data = r.get_json()
        assert 'error' in data


class TestNewRunId:
    """Run ids are 8 hex digits and never repeat a live or historical id."""

    def test_is_8_lowercase_hex_digits(self):
        import re, routes
        for _ in range(50):
            assert re.fullmatch(r'[0-9a-f]{8}', routes._new_run_id())

    def test_skips_an_id_held_by_a_live_run(self, monkeypatch):
        import routes, uuid
        ids = iter(['aaaaaaaa' + 'b' * 24, 'cccccccc' + 'd' * 24])
        monkeypatch.setattr(uuid, 'uuid4', lambda: uuid.UUID(next(ids)))
        monkeypatch.setattr(routes, '_runs', {'aaaaaaaa': {}})
        monkeypatch.setattr(routes.runlog, 'get_run', lambda rid: None)
        assert routes._new_run_id() == 'cccccccc'

    def test_skips_an_id_in_the_history(self, monkeypatch):
        import routes, uuid
        ids = iter(['aaaaaaaa' + 'b' * 24, 'cccccccc' + 'd' * 24])
        monkeypatch.setattr(uuid, 'uuid4', lambda: uuid.UUID(next(ids)))
        monkeypatch.setattr(routes, '_runs', {})
        monkeypatch.setattr(routes.runlog, 'get_run',
                            lambda rid: {'run_id': rid} if rid == 'aaaaaaaa' else None)
        assert routes._new_run_id() == 'cccccccc'


class TestApiHistory:
    """api_history returns { "runs": [...] } — a dict with a 'runs' key."""

    def test_dis_history_returns_200(self, client):
        r = client.get('/api/history/DIS')
        assert r.status_code == 200

    def test_dis_history_has_runs_key(self, client):
        r = client.get('/api/history/DIS')
        data = r.get_json()
        assert 'runs' in data

    def test_dis_history_runs_is_list(self, client):
        r = client.get('/api/history/DIS')
        assert isinstance(r.get_json()['runs'], list)

    def test_unknown_project_history_runs_is_empty(self, client):
        r = client.get('/api/history/NO_SUCH_PROJECT')
        data = r.get_json()
        assert data['runs'] == []


class TestApiRaw:
    def test_unknown_run_returns_error_or_404(self, client):
        r = client.get('/api/raw/no-such-run/sets')
        # Implementation may return 200 with error HTML, 404, or 400 — all acceptable.
        assert r.status_code in (200, 400, 404)

    def test_unknown_run_not_empty(self, client):
        r = client.get('/api/raw/no-such-run/sets')
        assert len(r.data) > 0


class TestApiLoadRun:
    def test_missing_run_id_returns_error(self, client):
        r = client.post('/api/load_run',
                        data=json.dumps({'run_id': 'nonexistent-run'}),
                        content_type='application/json')
        data = r.get_json()
        # Should indicate failure somehow
        assert data is not None
        assert 'error' in data or data.get('done') is False


class TestLoadRunRestoresMelLexicon:
    """A run loaded from history must keep its annotated MEL (mel_lexicon.xml),
    or the MEL pane falls back to the plain list stylesheet."""

    def _load(self, client, monkeypatch, tmp_path, files):
        import routes
        monkeypatch.setattr(routes, '_runs', {})
        monkeypatch.setattr(routes.runlog, 'get_run', lambda run_id: {
            'run_id': run_id, 'project': 'PROJ', 'run_name': 'r1', 'params': {},
            'files': files})
        r = client.post('/api/load_run', data=json.dumps({'run_id': 'hist'}),
                        content_type='application/json')
        assert r.status_code == 200
        return routes._runs['hist']['files']

    def test_derived_from_sets_name_when_record_lacks_it(self, client, monkeypatch, tmp_path):
        (tmp_path / 'PROJ.r1.sets.xml').write_text('<sets/>')
        (tmp_path / 'PROJ.r1.mel_lexicon.xml').write_text('<mel_analysis/>')
        files = self._load(client, monkeypatch, tmp_path,
                           {'sets': str(tmp_path / 'PROJ.r1.sets.xml')})
        assert files['mel_lexicon'] == str(tmp_path / 'PROJ.r1.mel_lexicon.xml')

    def test_stored_path_is_kept(self, client, monkeypatch, tmp_path):
        files = self._load(client, monkeypatch, tmp_path,
                           {'sets': str(tmp_path / 'x.sets.xml'),
                            'mel_lexicon': str(tmp_path / 'stored.xml')})
        assert files['mel_lexicon'] == str(tmp_path / 'stored.xml')

    def test_none_when_there_is_no_file(self, client, monkeypatch, tmp_path):
        files = self._load(client, monkeypatch, tmp_path,
                           {'sets': str(tmp_path / 'PROJ.r2.sets.xml')})
        assert files['mel_lexicon'] is None


class TestResearchTocOpen:
    """The Research pane (which asks for subpanes) shows the ToC section open;
    the Parameters tab does not."""

    @pytest.fixture
    def run(self, tmp_path, monkeypatch):
        import routes
        toc = tmp_path / 'P.x.correspondences.xml'
        toc.write_text('<tableOfCorr><parameters><canon value="CV"/></parameters>'
                       '<corr num="1"><proto>a</proto>'
                       '<modern dialecte="L"><seg>a</seg></modern></corr></tableOfCorr>',
                       encoding='utf-8')
        monkeypatch.setitem(routes._runs, 'tocrun', {
            'status': 'done', 'project': 'P', 'files': {'recon': [str(toc)]}})
        return 'tocrun'

    @staticmethod
    def _toc_open(html):
        import lxml.etree as ET
        page = ET.fromstring(html.encode('utf-8'), ET.HTMLParser(encoding='utf-8'))
        header = page.xpath("//button[contains(@class,'params-sec-hdr')]"
                            "[normalize-space()='Table of correspondences']")
        return bool(header) and 'collapsed' not in header[0].get('class').split()

    def test_research_pane_has_it_open(self, client, run):
        r = client.get(f'/api/tab/{run}/parameters?mode=paragraph&subpanes=1')
        assert r.status_code == 200 and self._toc_open(r.get_data(as_text=True))

    def test_parameters_tab_keeps_it_collapsed(self, client, run):
        r = client.get(f'/api/tab/{run}/parameters?mode=paragraph')
        assert r.status_code == 200 and not self._toc_open(r.get_data(as_text=True))


class TestDeleteRun:
    """Deleting a run removes every file the run wrote, and nothing else."""

    def _setup(self, client, monkeypatch, tmp_path):
        import routes
        runs = tmp_path / 'runs'
        runs.mkdir()
        mine = {key: runs / f'PROJ.r1.{ext}' for key, ext in (
            ('sets', 'sets.xml'), ('stats', 'upstream.statistics.xml'), ('log', 'log.txt'),
            ('coverage', 'coverage.xml'), ('fuzzy_cov', 'fuzzy_cov.xml'),
            ('mel_lexicon', 'mel_lexicon.xml'))}
        compares = [runs / 'PROJ.r1-vs-r2.compare.xml', runs / 'PROJ.r0-vs-r1.compare.xml']
        keep = [runs / 'PROJ.r2.sets.xml', runs / 'PROJ.r2-vs-r3.compare.xml',
                tmp_path / 'PROJ.hand.mel.xml', tmp_path / 'PROJ.fuzzy.fuz.xml']
        for path in [*mine.values(), *compares, *keep]:
            path.write_text('x')
        record = {'run_id': 'rid', 'project': 'PROJ', 'run_name': 'r1', 'params': {},
                  'files': {**{k: str(v) for k, v in mine.items()},
                            'mel': str(tmp_path / 'PROJ.hand.mel.xml'),
                            'fuzzy': str(tmp_path / 'PROJ.fuzzy.fuz.xml')}}
        monkeypatch.setattr(routes, '_runs', {})
        monkeypatch.setattr(routes.runlog, 'delete_run', lambda run_id: record)
        monkeypatch.setattr(routes.runlog, 'count_runs', lambda project: 0)
        return [*mine.values(), *compares], keep

    def test_removes_all_output_files_and_keeps_inputs_and_other_runs(self, client, monkeypatch, tmp_path):
        gone, keep = self._setup(client, monkeypatch, tmp_path)
        r = client.post('/api/delete_run', data=json.dumps({'run_id': 'rid'}),
                        content_type='application/json')
        assert r.status_code == 200 and not r.get_json()['errors']
        assert not [p for p in gone if p.exists()]
        assert all(p.exists() for p in keep)

    def test_a_stray_path_in_the_record_is_not_deleted(self, client, monkeypatch, tmp_path):
        import routes
        stray = tmp_path / 'precious.xml'
        stray.write_text('x')
        record = {'project': 'PROJ', 'run_name': 'r1',
                  'files': {'fuzzy_cov': str(stray), 'mel_lexicon': str(stray)}}
        assert routes._run_output_files(record) == []


# ─────────────────────────────────────────────────────────────────────────────
# Slow integration tests — run real DIS reconstructions
# ─────────────────────────────────────────────────────────────────────────────

def _start_run(client, project, recon, mel=None, fuzzy=None, upstream=None):
    """POST /api/run and return the JSON response."""
    body = {'project': project, 'recon': recon}
    if mel:
        body['mel'] = mel
    if fuzzy:
        body['fuzzy'] = fuzzy
    if upstream:
        body['upstream'] = upstream
    r = client.post('/api/run',
                    data=json.dumps(body),
                    content_type='application/json')
    assert r.status_code == 200, f'api_run failed: {r.data}'
    return r.get_json()


def _poll_until_done(client, run_id, timeout=120, interval=2):
    """Poll /api/poll/<run_id> until status is 'done' or 'error', or timeout.

    Note: api_poll does NOT include a 'done' key; completion is indicated by
    status == 'done'.  The 'error' status means the run thread threw an
    exception; returning immediately avoids spinning for the full timeout.
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(f'/api/poll/{run_id}')
        data = r.get_json()
        if data.get('status') in ('done', 'error'):
            return data
        time.sleep(interval)
    raise TimeoutError(f'Run {run_id} did not complete within {timeout}s')


@pytest.mark.slow
def test_slavic_run_none(client):
    """Full reconstruction: SLAVIC / standard / no MEL.

    SLAVIC has no hook (no Perl pipeline) and no MEL file, making it the
    lightest project for integration testing.  The poll response should
    reach done=True with no error and carry context_match_type / spec.
    """
    start = _start_run(client, 'SLAVIC', 'standard')
    assert 'run_id' in start
    assert 'run_name' in start

    result = _poll_until_done(client, start['run_id'])

    assert result.get('status') == 'done', \
        f"Run did not complete: status={result.get('status')!r}, error={result.get('error')}"
    assert not result.get('error'), \
        f"Run finished with error: {result.get('error')}"


@pytest.mark.slow
def test_slavic_poll_returns_context_match_type(client):
    """context_match_type and spec are present in the poll response once done."""
    start = _start_run(client, 'SLAVIC', 'standard')
    result = _poll_until_done(client, start['run_id'])
    assert result.get('status') == 'done', \
        f"Run did not complete: {result.get('status')!r}"

    # These are read from the correspondences file inside the run thread.
    assert 'context_match_type' in result, \
        'context_match_type missing from poll response'
    assert 'spec' in result, \
        'spec missing from poll response'
    assert result['context_match_type'] in ('constituent', 'glyphs'), \
        f"unexpected context_match_type: {result['context_match_type']!r}"


@pytest.mark.slow
def test_slavic_lexicon_langs_after_run(client):
    """After a completed run /api/lexicon_langs returns a non-empty language list."""
    start = _start_run(client, 'SLAVIC', 'standard')
    result = _poll_until_done(client, start['run_id'])
    assert result.get('status') == 'done', \
        f"Run did not complete: {result.get('status')!r}"

    r = client.get(f"/api/lexicon_langs/{start['run_id']}")
    assert r.status_code == 200
    data = r.get_json()
    assert 'languages' in data
    assert len(data['languages']) > 0
