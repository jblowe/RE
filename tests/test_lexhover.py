"""The hover that shows a form's lexicon record (static/asset/js/lexhover.js).

Pills and reflexes carry only the id of the lexicon entry behind them
(data-lex); the record is fetched on demand. These tests cover the three
server-side parts: the ids written into the annotated MEL and Coverage XML,
the data-lex attributes the stylesheets put on the page, and the
/api/lexicon_entry route that serves a record.
"""

import os
import types

import lxml.etree as ET
import pytest

import RE
import coverage
import mel as mel_module
import routes
import serialize
import xslt   # REwww/xslt.py (conftest puts REwww/ on sys.path)


def modern(language, glyphs, gloss, entry_id):
    return RE.ModernForm(language, glyphs, gloss, entry_id)


def proto_form(forms, mel=None):
    attested = frozenset().union(*(f.attested_support for f in forms))
    return RE.ProtoForm('proto', (), frozenset(forms), attested, mel)


@pytest.fixture(autouse=True)
def _styles(repo_root):
    xslt.STYLES_DIR = os.path.join(repo_root, 'styles')


# ── ids in the annotated MEL and Coverage XML ─────────────────────────────────

class TestIdsInXml:
    def test_mel_lexicon_pills_carry_entry_ids(self, tmp_path):
        m1 = mel_module.Mel(['rice'], 'm1')
        # two entries share a form: one pill, both ids
        lexicons = {'L': RE.Lexicon('L', [modern('L', 'pa', 'rice', 'L.1'),
                                          modern('L', 'pa', 'rice', 'L.2'),
                                          modern('L', 'po', 'rice', 'L.3')])}
        table = mel_module.compile_associated_mels([m1], {'rice'})
        out = tmp_path / 'mel_lexicon.xml'
        serialize.serialize_mel_lexicon_annotated([m1], lexicons, table, ['L'], 'x.mel.xml', str(out))
        forms = {f.text: f.get('lex') for f in ET.parse(str(out)).getroot().iter('form')}
        assert forms == {'pa': 'L.1 L.2', 'po': 'L.3'}

    def test_coverage_forms_carry_entry_ids(self, tmp_path):
        m1 = mel_module.Mel(['rice'], 'm1')
        in_set, other = modern('L', 'pa', 'rice', 'L.1'), modern('M', 'ba', 'rice', 'M.7')
        isolate = modern('L', 'pi', 'rice', 'L.2')
        failure = modern('M', 'qq', 'rice', 'M.9')
        table = mel_module.compile_associated_mels([m1], {'rice'})
        root = types.SimpleNamespace(
            forms=[proto_form([in_set, other], mel=m1)],
            isolates_dict={isolate: [proto_form([isolate], mel=m1)]},
            failures=[failure])
        lexicons = {'L': types.SimpleNamespace(forms=[in_set, isolate]),
                    'M': types.SimpleNamespace(forms=[other, failure])}
        stats = coverage.build_coverage_statistics([m1], lexicons, table, ['L', 'M'], root)
        out = tmp_path / 'coverage.xml'
        serialize.serialize_stats(stats, types.SimpleNamespace(directory_path=str(tmp_path)),
                                  types.SimpleNamespace(project='P', run='r'), str(out))
        forms = {f.text: (f.get('status'), f.get('lex'))
                 for f in ET.parse(str(out)).getroot().iter('form')}
        assert forms['pa'] == ('set', 'L.1')
        assert forms['ba'] == ('set', 'M.7')
        assert forms['pi'] == ('isolate', 'L.2')
        assert forms['qq'] == ('failure', 'M.9')

    def test_a_fuzzied_form_carries_the_id_of_its_original_entry(self):
        original = modern('L', 'pa:', 'rice', 'L.5')
        fuzzied = RE.FuzzyForm('pa', original)
        assert coverage._reflex_id(fuzzied) == 'L.5'
        assert coverage._reflex_id(original) == 'L.5'
        assert coverage._reflex_id(types.SimpleNamespace()) == ''


# ── data-lex on the rendered pages ────────────────────────────────────────────

def render(xml, sheet):
    tree = ET.fromstring(xml.encode('utf-8')).getroottree()
    html = xslt.xml_to_html_from_tree(tree, sheet)
    return ET.fromstring(html.encode('utf-8'), ET.HTMLParser(encoding='utf-8'))


class TestMarkup:
    def test_coverage_pills_have_data_lex_only_when_they_have_an_id(self):
        page = render('''<mel_analysis><languages><lg>L</lg></languages><semantics>
            <mel id="m1"><gl uses="1">rice</gl><lg name="L">
              <form status="set" gl="rice" lex="L.1 L.2">pa</form>
              <form status="set" gl="">*pa</form></lg></mel></semantics></mel_analysis>''',
                      'coverage2html.xsl')
        pills = {p.text.strip(): p.get('data-lex') for p in page.xpath("//span[contains(@class,'badge')]")
                 if p.text and p.text.strip() in ('pa', '*pa')}
        assert pills == {'pa': 'L.1 L.2', '*pa': None}

    SETS = '''<reconstruction><languages><lg>L</lg></languages><sets>
        <set><id>1.0</id><plg>p</plg><pfm>ke</pfm><rcn>c1</rcn><mel>rice</mel><melid>m1</melid><sf>
          <rfx><lg>L</lg><lx>pa</lx><gl>rice</gl><id>L.1</id></rfx></sf></set></sets>
        <isolates><rfx id="L.2"><lx>pi</lx><lg>L</lg><gl>rice</gl></rfx></isolates>
        <failures><rfx id="L.3"><lx>pu</lx><lg>L</lg><gl>rice</gl></rfx></failures>
        </reconstruction>'''

    def test_sets_pane_reflexes(self):
        page = render(self.SETS, 'sets2tabular.xsl')
        assert page.xpath("//div[@data-lex='L.1']")

    def test_sets_paragraph_mode_reflexes(self):
        page = render(self.SETS, 'sets2html.xsl')
        assert page.xpath("//td[@class='lx'][@data-lex='L.1']")

    def test_isolates_and_failures(self):
        for sheet, entry_id in (('isolates2html.xsl', 'L.2'), ('failures2html.xsl', 'L.3')):
            page = render(self.SETS, sheet)
            assert page.xpath(f"//span[@class='lx-interactive-link'][@data-lex='{entry_id}']"), sheet
            assert page.xpath(f"//span[@class='rfx-interactive-link'][@data-lex='{entry_id}']"), sheet


# ── /api/lexicon_entry ────────────────────────────────────────────────────────

LEXICON = '''<lexicon dialecte="tuk">
  <entry id="tuk.1"><hw headword="true">²əpta<xcr n="1">²əpta ²tsʰje</xcr></hw>
    <ngl xml:lang="en">decide</ngl><gl xml:lang="en">decide</gl><Sno>11.B.1</Sno></entry>
  <entry id="tuk.2"><hw headword="true">⁴ʈi</hw><gl>perhaps</gl></entry>
</lexicon>'''


class TestEntryRoute:
    @pytest.fixture
    def run(self, tmp_path, monkeypatch):
        path = tmp_path / 'TGTM.tuk.data.xml'
        path.write_text(LEXICON, encoding='utf-8')
        monkeypatch.setitem(routes._runs, 'lexrun', {'status': 'done', 'project': 'P',
                                                     'files': {'data': {'tuk': str(path)}}})
        monkeypatch.setattr(routes, '_lexicon_index_cache', {})
        return path

    def get(self, client, ids):
        return client.get('/api/lexicon_entry/lexrun', query_string={'ids': ids})

    def test_a_record_shows_every_field(self, client, run):
        r = self.get(client, 'tuk.1')
        assert r.status_code == 200
        page = ET.fromstring(r.get_data(), ET.HTMLParser(encoding='utf-8'))
        assert page.xpath("string(//b[@class='lex-hw'])") == '²əpta'
        assert page.xpath("string(//span[@class='lex-lg'])") == 'tuk'
        assert page.xpath("string(//span[@class='lex-id'])") == 'tuk.1'
        fields = dict(zip(page.xpath('//dt'), page.xpath('//dd')))
        shown = {dt.text.strip(): dd.text for dt, dd in fields.items()}
        assert shown['xcr 1'] == '²əpta ²tsʰje'
        assert shown['Sno'] == '11.B.1'
        assert shown['gl'] == 'decide' and shown['ngl'] == 'decide'
        assert page.xpath("//dt[normalize-space(text())='gl']/small")[0].text.strip('() ') == 'en'

    def test_a_sub_entry_is_shown_as_its_fields(self, client, run):
        run.write_text('<lexicon dialecte="tuk"><entry id="tuk.7"><hw headword="true">³a<xcr n="1">ah</xcr></hw>'
                       '<gl>x</gl><sub><hw>³a-<xcr n="1">toqi ah-rehq</xcr></hw><gl>nothing</gl></sub></entry></lexicon>',
                       encoding='utf-8')
        os.utime(run, (os.path.getmtime(run) + 9, os.path.getmtime(run) + 9))
        page = ET.fromstring(self.get(client, 'tuk.7').get_data(), ET.HTMLParser(encoding='utf-8'))
        sub = page.xpath("//div[contains(@class,'lex-sub')]")[0]
        lines = [' '.join(''.join(f.itertext()).split()) for f in sub.xpath("div[contains(@class,'lex-field')]")]
        assert lines == ['hw ³a- [[ toqi ah-rehq', 'gl nothing']

    def test_several_ids_and_an_unknown_one(self, client, run):
        page = ET.fromstring(self.get(client, 'tuk.1 tuk.2 tuk.99').get_data(),
                             ET.HTMLParser(encoding='utf-8'))
        assert page.xpath("//span[@class='lex-id']/text()") == ['tuk.1', 'tuk.2']
        assert 'No lexicon record tuk.99' in page.xpath("string(//div[contains(@class,'lex-missing')])")

    def test_unknown_run(self, client, run):
        assert client.get('/api/lexicon_entry/nope', query_string={'ids': 'tuk.1'}).status_code == 404

    def test_no_ids_gives_an_empty_card(self, client, run):
        assert 'class="lex-rec' not in self.get(client, '').get_data(as_text=True).replace('lex-recs', '')

    def test_the_number_of_ids_is_capped(self, client, run):
        many = ' '.join(f'tuk.{n}' for n in range(100))
        page = ET.fromstring(self.get(client, many).get_data(), ET.HTMLParser(encoding='utf-8'))
        assert len(page.xpath("//div[contains(concat(' ', @class, ' '), ' lex-rec ')]")) == routes.MAX_LEXICON_IDS

    def test_an_edited_lexicon_is_reread(self, client, run):
        assert 'perhaps' in self.get(client, 'tuk.2').get_data(as_text=True)
        run.write_text(LEXICON.replace('perhaps', 'maybe'), encoding='utf-8')
        os.utime(run, (os.path.getmtime(run) + 5, os.path.getmtime(run) + 5))
        assert 'maybe' in self.get(client, 'tuk.2').get_data(as_text=True)
