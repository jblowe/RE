"""REgtk's Isolates pane shows an isolate's first reconstructions, then a
row that shows ten more when clicked, made only then (RE.Reconstructions);
when another run starts, it lets them go and only says how many more."""

import types

import pytest

gi = pytest.importorskip('gi')
gi.require_version('Gtk', '3.0')

import RE
import REgtk

IDS = [f'{n:02}' for n in range(25)]


def pane():
    """The pane, with an isolate of 25 reconstructions as a run gives them."""
    pata = RE.ModernForm('x', 'pata', 'to pat', 'x.1')
    statistics = types.SimpleNamespace(singleton_support=[
        ((RE.Correspondence(id_, (None, None), ['V'], id_, {'x': [id_]}),),
         frozenset([pata]), frozenset([pata]), None) for id_ in IDS])
    lexicon = types.SimpleNamespace(forms=[], statistics=statistics, language='P')
    widget = REgtk.IsolatesWidget()
    widget.populate(RE.extract_isolates(lexicon, REgtk.IsolatesWidget.SHOWN + 1))
    return widget


def under(widget):
    (isolate,) = widget.store
    return [(row[0].split(' ')[1] if row[0].startswith('P *') else row[0], row[4] is not None)
            for row in isolate.iterchildren()]


def last(widget):
    (isolate,) = widget.store
    return list(isolate.iterchildren())[-1].path


def test_a_click_shows_ten_more_till_none_are_left():
    widget = pane()
    assert under(widget) == [(f'*{id_}', False) for id_ in IDS[:11]] + [
        ('Show 10 more  (14 not shown)', True)]
    assert widget.show_more(last(widget))
    assert under(widget)[-3:] == [('*19', False), ('*20', False), ('Show 4 more', True)]
    assert widget.show_more(last(widget))
    assert under(widget) == [(f'*{id_}', False) for id_ in IDS]
    assert not widget.show_more(last(widget))          # (a reconstruction's row)


def test_another_run_lets_them_go():
    widget = pane()
    widget.let_go()
    assert under(widget)[-1] == ('… 14 more', False)
    assert not widget.show_more(last(widget))
