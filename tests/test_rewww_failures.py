"""The web's Interactive pane draws a failed form's reasons as a tree of the
paths, from the facts the parse kept (parse_failures.Why), whatever the
table's ids look like; sets.xml gives each reason its kind, and says why the
form has no parse as REgtk's popover does (explain_failures), which the
Failures tab and the Interactive pane show."""

import html
import os

import lxml.etree as ET
import pytest

import routes
import serialize
import xslt
from .test_explain_failures import failed


@pytest.fixture(autouse=True)
def _styles(repo_root):
    xslt.STYLES_DIR = os.path.join(repo_root, 'styles')


def tree(form, rows=()):
    failure = failed(form, rows)
    return routes._render_tree_table(failure.all_failure_reasons, html.escape,
                                     failure.failure_whys)


def link(id_):
    return f'<a class="rcn-link" href="#" data-corr-id="{id_}">{id_}</a>'


def test_a_refused_row_is_drawn_after_the_path_that_reached_it():
    drawn = tree('paqa', [('q', 'i_', 'C', 'q', 'q')])          # q after i only
    assert (f'<td class="process-tree-step"><code>p</code> {link("p")}</td>\n'
            f'<td class="process-tree-step"><code>a</code> {link("a")}</td>\n'
            f'<td class="process-tree-fail">{link("q")}&nbsp;<code>q</code></td>\n'
            '<td><span class="iso-badge iso-fail-reason fail-left-context"') in drawn
    assert '>left context i fails</span>' in drawn


def test_a_word_that_cannot_end_is_its_path_and_why():
    drawn = tree('pax', [('T', '_a', 'C', 't', 'x')])           # T before a only
    assert (f'<td class="process-tree-step"><code>x</code> {link("T")}</td>\n'
            '<td><span class="iso-badge iso-fail-reason fail-word-final"') in drawn
    assert 'process-tree-fail' not in drawn


def test_a_reason_with_no_path_to_draw_spans_the_table():
    drawn = tree('apa')
    assert ('<tr><td colspan="2"><span class="iso-badge iso-fail-reason fail-syllable-canon">'
            'Syllable canon: all paths pruned') in drawn


def test_sets_xml_gives_each_reason_its_kind():
    root = ET.Element('failures')
    serialize.add_entry(root, failed('paqa', [('q', 'i_', 'C', 'q', 'q')]), 1)
    (reason,) = root.findall('rfx/reasons/reason')
    assert (reason.get('kind'), reason.text) == (
        'left-context', "'p' p + 'a' a + q 'q' + 'a' : left context i fails")


def failures_tab(form):
    root = ET.Element('sets')
    serialize.add_entry(ET.SubElement(root, 'failures'), form, 1)
    return xslt.xml_to_html_from_tree(ET.ElementTree(root), 'failures2html.xsl'), root


def test_sets_xml_says_why_as_the_popover_does():
    _, root = failures_tab(failed('paqa', [('q', 'i_', 'C', 'q', 'q')]))
    (why,) = root.findall('failures/rfx/why')
    assert dict(why.find('form').attrib) == {'before': 'pa', 'seg': 'q', 'rest': 'a', 'of': 'lx'}
    assert ET.tostring(why.find('head'), encoding='unicode') == (
        '<head>The parse stopped at <seg>q</seg>: no row may read it here.</head>')
    assert [(row.get('id'), row.text) for row in why.iter('row')] == [('q', 'q *q')]
    assert [(chip.text, chip.get('ids')) for chip in why.iter('chip')] == [('p', 'p'), ('a', 'a')]


def test_the_failures_tab_marks_the_segment_and_says_why():
    drawn, _ = failures_tab(failed('paqa', [('q', 'i_', 'C', 'q', 'q')]))
    assert 'title="Load in Interactive tab">pa<span class="fail-seg">q</span><span class="fail-rest">a</span></span>' in drawn
    assert ('<details class="fail-why"><summary>The parse stopped at <span class="fail-seg">q</span>: '
            'no row may read it here.</summary>') in drawn
    assert '<div><a class="rcn-link" href="#" data-corr-id="q">q *q</a></div>' in drawn
    assert '<span class="iso-badge iso-fail-reason fail-left-context">' in drawn   # the reasons too


def test_a_form_rules_changed_is_said_as_parsed():
    form = failed('paqa', [('q', 'i_', 'C', 'q', 'q')])
    form.glyphs = 'baqa'                        # as written, before the rules
    drawn, root = failures_tab(form)
    assert root.find('failures/rfx/why/form').get('of') is None
    assert 'title="Load in Interactive tab">baqa</span>' in drawn
    assert ('Parsed as pa<span class="fail-seg">q</span><span class="fail-rest">a</span>, '
            'after the rules') in drawn


def test_the_interactive_pane_says_why_over_the_tree():
    form = failed('paqa', [('q', 'i_', 'C', 'q', 'q')])
    drawn = routes._build_process_html(['!Parsing x paqa\tgloss'], [], [form])
    assert ('<div class="process-form-label"><strong>x</strong> '
            'pa<span class="fail-seg">q</span><span class="fail-rest">a</span>') in drawn
    said = drawn.index('<div class="fail-explanation">')
    assert drawn.index('The parse stopped at', said) < drawn.index('process-tree-table')
    assert 'Read so far' not in drawn                # the tree shows it
