"""The web's Interactive pane draws a failed form's reasons as a tree of the
paths, from the facts the parse kept (parse_failures.Why), whatever the
table's ids look like; sets.xml gives each reason its kind."""

import html

import lxml.etree as ET

import routes
import serialize
from .test_explain_failures import failed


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
