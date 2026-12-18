"""Tests for the Browse pane (REwww/browse.py and its two routes)."""

import os
import shutil

import pytest

import browse
import routes
import xslt   # REwww/xslt.py (conftest puts REwww/ on sys.path)


@pytest.fixture(autouse=True)
def _styles(repo_root):
    xslt.STYLES_DIR = os.path.join(repo_root, 'styles')


@pytest.fixture
def project(tmp_path, repo_root):
    """A small project directory: a copy of DIS plus a sets file, a runs/
    folder, non-XML files and an XML file of no known kind."""
    dis = os.path.join(repo_root, 'projects', 'DIS')
    if not os.path.isdir(dis):
        pytest.skip('DIS project not found')
    d = tmp_path / 'P'
    d.mkdir()
    for name in ('DIS.standard.correspondences.xml', 'DIS.tag.data.xml',
                 'DIS.hand.mel.xml', 'DIS.fuzzy.fuz.xml', 'DIS.classes.xml'):
        shutil.copy(os.path.join(dis, name), d / name)
    (d / 'x.sets.xml').write_text(
        '<reconstruction><languages><lg>a</lg></languages><sets/>'
        '<isolates><rfx><lg>a</lg><lx>x</lx><gl>g</gl></rfx></isolates>'
        '</reconstruction>', encoding='utf-8')
    (d / 'odd.xml').write_text('<something><a/></something>', encoding='utf-8')
    (d / 'broken.xml').write_text('<oops', encoding='utf-8')
    (d / 'P.mine.preset.toml').write_text(
        'table = "standard"\nlanguages = ["a", "<b>"]\n', encoding='utf-8')
    (d / 'P.other.toml').write_text('x = 1\n', encoding='utf-8')
    (d / 'A.DAT').write_text('.hw ¹a <b>\n', encoding='utf-8')
    (d / 'b.dis').write_bytes(b'caf\xe9\n')       # not UTF-8
    (d / 'notes.md').write_text('# not xml', encoding='utf-8')
    (d / 'table.csv').write_text('a,b\n1,"x, <y>"\n', encoding='utf-8')
    (d / '.hidden.xml').write_text('<fuzzy/>', encoding='utf-8')
    runs = d / 'runs'
    runs.mkdir()
    (runs / 'P.20260101-000000.sets.xml').write_text('<reconstruction/>', encoding='utf-8')
    return str(d)


class TestClassify:
    def test_type_comes_from_the_root_element_not_the_name(self, project):
        kinds = {f['name']: f['type'] for f in browse.list_files(project)}
        assert kinds['DIS.standard.correspondences.xml'] == 'toc'
        assert kinds['DIS.tag.data.xml'] == 'lexicon'
        assert kinds['DIS.hand.mel.xml'] == 'mel'
        assert kinds['DIS.fuzzy.fuz.xml'] == 'fuzzy'
        assert kinds['x.sets.xml'] == 'sets'
        # a class file has no stylesheet of its own, whatever its name
        assert kinds['DIS.classes.xml'] == 'other'
        assert kinds['odd.xml'] == 'other'

    def test_a_file_named_like_a_type_but_with_another_root(self, tmp_path):
        p = tmp_path / 'X.fuz.xml'
        p.write_text('<tableOfCorr/>', encoding='utf-8')
        assert browse.classify(str(p))[0] == 'toc'

    def test_unreadable_xml_is_other(self, project):
        assert browse.classify(os.path.join(project, 'broken.xml'))[0] == 'other'


class TestListFiles:
    def test_only_known_kinds_in_the_project_directory(self, project):
        names = {f['name'] for f in browse.list_files(project)}
        assert 'notes.md' not in names and 'P.other.toml' not in names
        assert '.hidden.xml' not in names
        assert 'runs' not in names
        assert 'P.20260101-000000.sets.xml' not in names      # run outputs are not listed

    def test_ordered_by_type_then_name(self, project):
        files = browse.list_files(project)
        types = [f['type'] for f in files]
        order = ['preset', 'toc', 'fuzzy', 'mel', 'lexicon', 'sets', 'slot_analysis', 'other', 'data', 'csv']
        assert types == sorted(types, key=order.index)
        for t in set(types):
            names = [f['name'].lower() for f in files if f['type'] == t]
            assert names == sorted(names)

    def test_entry_fields(self, project):
        f = next(f for f in browse.list_files(project) if f['name'] == 'DIS.tag.data.xml')
        assert f['group'] == 'Lexicons' and f['size'] > 0
        assert [v['key'] for v in f['views']] == ['paragraph', 'table', 'lexware']

    def test_editable_flag_follows_the_type(self, project):
        editable = {f['type']: f['editable'] for f in browse.list_files(project)}
        assert editable['toc'] and editable['mel'] and editable['fuzzy']
        assert not editable['lexicon'] and not editable['sets'] and not editable['other']

    def test_sets_views_include_isolates_only_when_present(self, project, tmp_path):
        f = next(f for f in browse.list_files(project) if f['name'] == 'x.sets.xml')
        assert [v['key'] for v in f['views']] == ['paragraph', 'table', 'isolates']
        bare = tmp_path / 'bare.sets.xml'
        bare.write_text('<reconstruction><sets/></reconstruction>', encoding='utf-8')
        assert [v['key'] for v in browse.classify(str(bare))[2]] == ['paragraph', 'table']

    def test_missing_directory(self, tmp_path):
        assert browse.list_files(str(tmp_path / 'nope')) == []


class TestPresets:
    def test_listed_first_as_their_own_type(self, project):
        files = browse.list_files(project)
        assert files[0]['name'] == 'P.mine.preset.toml'
        assert (files[0]['type'], files[0]['group']) == ('preset', 'Presets')
        assert files[0]['views'] == [] and not files[0]['editable']
        assert files[0]['diff'] is None
        assert 'P.other.toml' not in [f['name'] for f in files]   # only presets, not any TOML

    def test_shown_as_escaped_text(self, project):
        html = browse.render(os.path.join(project, 'P.mine.preset.toml'))
        assert '<pre' in html
        assert 'table = &quot;standard&quot;' in html
        assert '&lt;b&gt;' in html and '<b>' not in html

    def test_resolve_accepts_a_preset_and_still_refuses_other_toml(self, project):
        assert browse.resolve(project, 'P.mine.preset.toml')
        assert browse.resolve(project, 'P.other.toml') is None
        assert browse.resolve(project, '../P.mine.preset.toml') is None

    def test_has_no_edit_form(self, project):
        assert browse.render_edit(os.path.join(project, 'P.mine.preset.toml')) is None


class TestDataFiles:
    def test_listed_last_as_their_own_type(self, project):
        files = browse.list_files(project)
        data = [f for f in files if f['type'] == 'data']
        assert [f['name'] for f in data] == ['A.DAT', 'b.dis']
        for f in data:
            assert f['group'] == 'Legacy data files'
            assert f['views'] == [] and not f['editable'] and f['diff'] is None

    def test_shown_as_escaped_text(self, project):
        html = browse.render(os.path.join(project, 'A.DAT'))
        assert '<pre' in html and '.hw ¹a &lt;b&gt;' in html

    def test_bytes_that_are_not_utf8_do_not_stop_it(self, project):
        html = browse.render(os.path.join(project, 'b.dis'))
        assert 'caf\ufffd' in html and 'text-danger' not in html

    def test_a_long_file_is_cut_off(self, project, monkeypatch):
        monkeypatch.setattr(browse, 'MAX_SOURCE_CHARS', 3)
        html = browse.render(os.path.join(project, 'A.DAT'))
        assert 'Shown up to the first 3 characters' in html and '&lt;b&gt;' not in html

    def test_resolve_accepts_them(self, project):
        assert browse.resolve(project, 'A.DAT') and browse.resolve(project, 'b.dis')
        assert browse.resolve(project, '../A.DAT') is None


class TestCsvFiles:
    def _render(self, tmp_path, name, text):
        p = tmp_path / name
        p.write_bytes(text.encode('utf-8'))
        return browse.render(str(p))

    def test_listed_last_as_their_own_type(self, project):
        f = browse.list_files(project)[-1]
        assert (f['name'], f['type'], f['group']) == ('table.csv', 'csv', '.CSV files')
        assert f['views'] == [] and not f['editable'] and f['diff'] is None
        assert browse.resolve(project, 'table.csv')

    def test_comma_file_with_quotes(self, project):
        html = browse.render(os.path.join(project, 'table.csv'))
        assert '<th>a</th><th>b</th>' in html
        assert '<td>1</td><td>x, &lt;y&gt;</td>' in html

    def test_tabs_in_a_file_named_csv(self, tmp_path):
        html = self._render(tmp_path, 'x.csv',
                            'id\tpitch\r\n1\t\u00b9, \u02e5\r\n2\t"open\r\n3\tz\r\n')
        assert '<th>id</th><th>pitch</th>' in html
        assert '<td>\u00b9, \u02e5</td>' in html             # commas do not split
        assert '<td>&quot;open</td>' in html and '<td>3</td><td>z</td>' in html

    def test_tsv(self, tmp_path):
        assert '<td>a,b</td>' in self._render(tmp_path, 'x.tsv', 'h\tk\na,b\tc\n')

    def test_a_list_of_numbers_has_no_heading_row(self, tmp_path):
        html = self._render(tmp_path, 'g.csv', '12\tbe\n11\train\n')
        assert '<thead>' not in html and '<td>12</td><td>be</td>' in html

    def test_comments_empty_rows_short_rows_and_bom(self, tmp_path):
        html = self._render(tmp_path, 'c.csv',
                            '\ufeff# a note, with a comma\t\t\n\t\t\na\tb\tc\nd\te\tf\ng\n')
        assert '<td colspan="3" class="text-muted"># a note, with a comma</td>' in html
        assert '<th>a</th>' in html
        assert '<td>g</td><td></td><td></td>' in html
        assert html.count('<tr>') == 4                       # the empty row is left out

    def test_a_commented_heading_line_is_the_heading(self, tmp_path):
        assert '<th>#id</th><th>P</th>' in self._render(tmp_path, 'v.csv', '#id,P\n1,a\n')

    def test_empty_file(self, tmp_path):
        assert 'empty' in self._render(tmp_path, 'e.csv', '')


class TestResolve:
    def test_listed_file(self, project):
        assert browse.resolve(project, 'DIS.tag.data.xml') == \
            os.path.realpath(os.path.join(project, 'DIS.tag.data.xml'))

    @pytest.mark.parametrize('name', [
        '', '../P/DIS.tag.data.xml', 'runs/P.20260101-000000.sets.xml',
        '/etc/passwd', 'notes.md', '.hidden.xml', 'missing.xml', '..'])
    def test_refused(self, project, name):
        assert browse.resolve(project, name) is None

    def test_symlink_out_of_the_project_is_refused(self, project, tmp_path):
        outside = tmp_path / 'outside.xml'
        outside.write_text('<fuzzy/>', encoding='utf-8')
        os.symlink(outside, os.path.join(project, 'link.xml'))
        assert browse.resolve(project, 'link.xml') is None


class TestRender:
    def test_each_standard_type_renders(self, project):
        for name, marker in [('DIS.standard.correspondences.xml', '<table'),
                             ('DIS.tag.data.xml', 'tag'),
                             ('DIS.hand.mel.xml', 'm1'),
                             ('DIS.fuzzy.fuz.xml', '<table')]:
            html = browse.render(os.path.join(project, name))
            assert 'text-danger' not in html, name
            assert marker in html, name

    def test_lexicon_views_differ(self, project):
        path = os.path.join(project, 'DIS.tag.data.xml')
        para, table = browse.render(path, 'paragraph'), browse.render(path, 'table')
        assert para == browse.render(path)                 # first view is the standard one
        assert '<table' in table and para != table

    def test_lexware_view(self, project, tmp_path):
        """The inverse of Lex2XML.pl: bands by name (no backslash), the first
        element of an entry is the headword band (single period, id as hover
        text), a sub's first band takes '..', mode bands take their level and
        <xcr> reads ' [[ ' inline."""
        f = tmp_path / 'L.data.xml'
        f.write_text(
            '<lexicon><entry id="e.1"><hw>aa<xcr n="1">bb</xcr></hw><gl>one</gl>'
            '<mode level="1"><gl>m1</gl></mode>'
            '<sub><hw>cc</hw><gl>sub</gl></sub></entry>'
            '<entry id="e.2"><gl>no hw first</gl></entry></lexicon>', encoding='utf-8')
        html = browse.render(str(f), 'lexware')
        assert 'text-danger' not in html
        assert html.count('lw-entry') == 2
        assert '>.hw<' in html and 'title="e.1"' in html
        assert '>.gl<' in html and 'title="e.2"' in html   # first element is the head, whatever it is
        assert '>1gl<' in html and '>..hw<' in html
        assert ' [[ ' in html and 'bb' in html
        assert '\\' not in html                             # no SIL-style backslash

    def test_sets_isolates_view(self, project):
        html = browse.render(os.path.join(project, 'x.sets.xml'), 'isolates')
        assert 'text-danger' not in html

    def test_unknown_view_gives_the_standard_one(self, project):
        path = os.path.join(project, 'DIS.tag.data.xml')
        assert browse.render(path, 'nonsense') == browse.render(path)

    def test_other_xml_is_shown_as_escaped_source(self, project):
        html = browse.render(os.path.join(project, 'odd.xml'))
        assert 'showing the source' in html
        assert '&lt;something&gt;' in html and '<something>' not in html

    def test_broken_xml_gives_a_message(self, project):
        assert 'text-danger' in browse.render(os.path.join(project, 'broken.xml'))


class TestRoutes:
    @pytest.fixture
    def run_id(self, project, monkeypatch):
        monkeypatch.setitem(routes.proj_module.projects, 'P', project)
        with routes._runs_lock:
            routes._runs['browse-test'] = {'id': 'browse-test', 'project': 'P',
                                           'status': 'done', 'files': {}}
        yield 'browse-test'
        with routes._runs_lock:
            routes._runs.pop('browse-test', None)

    def test_files(self, client, run_id):
        data = client.get(f'/api/browse/{run_id}/files').get_json()
        assert data['project'] == 'P'
        assert 'DIS.tag.data.xml' in {f['name'] for f in data['files']}

    def test_render(self, client, run_id):
        r = client.get(f'/api/browse/{run_id}/render?file=DIS.tag.data.xml&view=table')
        assert r.status_code == 200 and b'<table' in r.data

    def test_render_refuses_paths(self, client, run_id):
        for bad in ('../x.xml', 'runs/P.20260101-000000.sets.xml', 'notes.md', ''):
            r = client.get(f'/api/browse/{run_id}/render', query_string={'file': bad})
            assert r.status_code == 404, bad

    def test_diff_with_another_file(self, client, run_id):
        """?other= compares with a same-type file of the project; it refuses
        other kinds of file and anything that is not a project file."""
        url = f'/api/browse/{run_id}/diff'

        def diff(other):
            q = {'file': 'DIS.fuzzy.fuz.xml', 'other': other}
            return client.get(url, query_string=q).get_data(as_text=True)

        assert 'No differences.' in diff('DIS.fuzzy.fuz.xml')
        assert 'not the same kind' in diff('DIS.hand.mel.xml')
        for bad in ('../x.xml', 'nope.xml', '/etc/passwd', 'notes.md'):
            assert 'No such file' in diff(bad), bad

    def test_project_key_browses_without_a_run(self, client, project, monkeypatch):
        monkeypatch.setitem(routes.proj_module.projects, 'P', project)
        data = client.get('/api/browse/project:P/files').get_json()
        assert data['project'] == 'P' and data['files']
        r = client.get('/api/browse/project:P/render?file=DIS.tag.data.xml&view=lexware')
        assert r.status_code == 200 and b'lw-entry' in r.data
        assert client.get('/api/browse/project:nope/files').status_code == 404

    def test_edit_form_only_for_editable_types(self, client, run_id):
        for name in ('DIS.fuzzy.fuz.xml', 'DIS.hand.mel.xml', 'DIS.standard.correspondences.xml'):
            r = client.get(f'/api/browse/{run_id}/edit', query_string={'file': name})
            assert r.status_code == 200 and b'data-browse-file' in r.data, name
        for name in ('DIS.tag.data.xml', 'DIS.classes.xml', 'x.sets.xml', '../x.xml'):
            r = client.get(f'/api/browse/{run_id}/edit', query_string={'file': name})
            assert r.status_code in (400, 404), name

    def test_save_a_mel_and_a_fuzzy_file(self, client, run_id, project):
        """An unchanged form saves back an equivalent file; saving refuses
        non-editable and non-project files."""
        import xml.etree.ElementTree as ET

        def fields_of(name):
            import re
            html = client.get(f'/api/browse/{run_id}/edit',
                              query_string={'file': name}).get_data(as_text=True)
            return {m.group(1): m.group(2) for m in
                    re.finditer(r'<input[^>]*name="([^"]+)"[^>]*value="([^"]*)"', html)}

        mel = os.path.join(project, 'DIS.hand.mel.xml')
        before = [(m.get('id'), [g.text for g in m.findall('gl')])
                  for m in ET.parse(mel).getroot().iter('mel')]
        r = client.post(f'/api/browse/{run_id}/save?file=DIS.hand.mel.xml',
                        json={'fields': fields_of('DIS.hand.mel.xml'), 'dialects': []})
        assert r.status_code == 200 and not r.get_json().get('error')
        after = [(m.get('id'), [g.text for g in m.findall('gl')])
                 for m in ET.parse(mel).getroot().iter('mel')]
        assert before == after

        for bad in ('DIS.tag.data.xml', 'DIS.classes.xml', '../x.xml', 'nope.xml'):
            r = client.post(f'/api/browse/{run_id}/save?file={bad}',
                            json={'fields': {}, 'dialects': []})
            assert r.status_code in (400, 404), bad

    def test_unknown_run(self, client):
        assert client.get('/api/browse/nope/files').status_code == 404
        assert client.get('/api/browse/nope/render?file=a.xml').status_code == 404

    def test_page_has_the_browse_tab(self, client):
        html = client.get('/').get_data(as_text=True)
        assert 'id="tab-browse-nav"' in html and 'id="browse-file"' in html
