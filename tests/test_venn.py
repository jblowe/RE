"""Tests for the diagram geometry in src/overlaps.py (venn_layout,
euler_layout, venn_mask_at, venn_regions, venn_place_lines, venn_arrange)
and set_tags, which REgtk's Overlapping Sets window and the web interface's
Overlaps tab both draw from: each region's reflexes are written in it, as
in Lowe and Mazaudon 1994."""

import json
import math

import lxml.etree as ET
import pytest

import overlaps


@pytest.mark.parametrize('n', range(2, overlaps.VENN_MAX + 1))
class TestLayout:
    def test_has_a_shape_per_set_and_every_region(self, n):
        layout = overlaps.venn_layout(n)
        assert layout['n'] == n
        assert len(layout['shapes']) == n
        assert [r['mask'] for r in layout['regions']] == list(range(1, 1 << n))
        for region in layout['regions']:
            assert region['sets'] == [i for i in range(n) if region['mask'] >> i & 1]

    def test_each_count_is_inside_exactly_its_region(self, n):
        layout = overlaps.venn_layout(n)
        for region in layout['regions']:
            assert overlaps.venn_mask_at(layout, region['x'], region['y']) == region['mask']

    def test_each_count_has_room_around_it(self, n):
        # a count is not drawn on a shape's edge: 6 units around it are in its region
        layout = overlaps.venn_layout(n)
        for region in layout['regions']:
            for a in range(0, 360, 45):
                x = region['x'] + 6 * math.cos(math.radians(a))
                y = region['y'] + 6 * math.sin(math.radians(a))
                assert overlaps.venn_mask_at(layout, x, y) == region['mask'], (region, a)

    def test_fits_its_box_with_names_outside_the_shapes(self, n):
        layout = overlaps.venn_layout(n)
        for shape in layout['shapes']:
            assert 0 <= shape['label_x'] <= layout['width'] and 0 <= shape['label_y'] <= layout['height']
            assert overlaps.venn_mask_at(layout, shape['label_x'], shape['label_y']) == 0
            assert shape['colour'] == overlaps.VENN_COLOURS[layout['shapes'].index(shape)]
        for region in layout['regions']:
            assert 0 <= region['x'] <= layout['width'] and 0 <= region['y'] <= layout['height']

    def test_spans_are_inside_their_region_and_through_its_centre(self, n):
        layout = overlaps.venn_layout(n)
        for region in layout['regions']:
            spans = region['spans']
            assert spans, region['mask']
            assert [y for y, _, _ in spans] == list(range(spans[0][0], spans[-1][0] + 1, layout['step']))
            for y, x0, x1 in spans:
                assert x0 < x1
                for x in (x0 + 0.5, (x0 + x1) / 2, x1 - 0.5):
                    assert overlaps.venn_mask_at(layout, x, y) == region['mask'], (region['mask'], y, x)
            middle = {y: (x0, x1) for y, x0, x1 in spans}[round(region['y'] / layout['step']) * layout['step']]
            assert middle[0] <= region['x'] <= middle[1]

    def test_lines_are_drawn_inside_their_region(self, n):
        layout = overlaps.venn_layout(n)
        for region in layout['regions']:
            for scale in (1, 2):
                widths = [40 + 9 * (k % 4) for k in range(12)]
                placed = overlaps.venn_place_lines(region, widths, lambda k: 50, scale)
                assert_inside(layout, region, placed, widths, scale)

    def test_is_a_copy(self, n):
        layout = overlaps.venn_layout(n)
        layout['shapes'][0]['cx'] = -1
        layout['regions'].clear()
        assert overlaps.venn_layout(n)['shapes'][0]['cx'] != -1
        assert overlaps.venn_layout(n)['regions']


def assert_inside(layout, region, placed, widths, scale, more=50):
    """Every line placed is in its region, whole, and the lines do not overlap."""
    half_line = overlaps.VENN_LINE / scale / 2
    ys = []
    for i, x, y in placed:
        if i is None and len(placed) == 1:
            continue                         # the count alone, at the centre
        half = (widths[i] if i is not None else more) / scale / 2
        for dx in (-half, 0, half):
            for dy in (-half_line + 0.5, 0, half_line - 0.5):
                assert overlaps.venn_mask_at(layout, x + dx, y + dy) == region['mask'], (region['mask'], i, dx, dy)
        ys.append(y)
    assert all(b - a >= 2 * half_line - 1e-9 for a, b in zip(ys, ys[1:]))


def test_lines_are_placed_in_order_round_the_centre():
    layout = overlaps.venn_layout(2)
    both = layout['regions'][2]                      # the lens
    placed = overlaps.venn_place_lines(both, [60, 60, 60], lambda k: 50)
    assert [i for i, _, _ in placed] == [0, 1, 2]
    middle = sum(y for _, _, y in placed) / 3
    assert abs(middle - both['y']) <= overlaps.VENN_LINE
    assert all(abs(x - both['x']) < 1 for _, x, _ in placed)


def test_too_many_lines_end_with_how_many_more():
    layout = overlaps.venn_layout(3)
    region = layout['regions'][2]                    # in sets 1 and 2 only: small
    placed = overlaps.venn_place_lines(region, [60] * 40, lambda k: 50)
    shown = [i for i, _, _ in placed if i is not None]
    assert placed[-1][0] is None and 1 <= len(shown) < 40
    assert shown == list(range(len(shown)))
    assert_inside(layout, region, placed, [60] * 40, 1)


def test_no_room_at_all_gives_the_count_at_the_centre():
    layout = overlaps.venn_layout(4)
    region = layout['regions'][2]                    # sets 1 and 2 only: a sliver
    placed = overlaps.venn_place_lines(region, [400, 400], lambda k: 400)
    assert placed == [(None, region['x'], region['y'])]
    assert overlaps.venn_place_lines(region, [], lambda k: 50) == []


def test_a_diagram_grows_as_little_as_its_words_need():
    layout = overlaps.venn_layout(3)
    few = {r['mask']: [50] for r in layout['regions']}
    assert overlaps.venn_arrange(layout, few, lambda k: 50)[0] == 1
    many = {r['mask']: [55] * 6 for r in layout['regions']}
    scale, placed = overlaps.venn_arrange(layout, many, lambda k: 50)
    assert 1 < scale < overlaps.VENN_SCALES[-1]
    assert all(None not in [i for i, _, _ in p] for p in placed.values())     # all fit there
    smaller = overlaps.VENN_SCALES[overlaps.VENN_SCALES.index(scale) - 1]
    assert any(None in [i for i, _, _ in overlaps.venn_place_lines(r, many[r['mask']], lambda k: 50, smaller)]
               for r in layout['regions'])


def test_a_diagram_that_cannot_fit_its_words_grows_all_it_can():
    layout = overlaps.venn_layout(4)
    crowded = {r['mask']: [55] * 30 for r in layout['regions']}
    scale, placed = overlaps.venn_arrange(layout, crowded, lambda k: 50)
    assert scale == overlaps.VENN_SCALES[-1]
    assert all(p[-1][0] is None for p in placed.values())
    assert overlaps.venn_arrange(layout, {}, lambda k: 50) == (1, {})


def test_rotation_is_clockwise_as_svg_and_cairo_draw_it():
    # set 0 of four leans 45 degrees clockwise (y down): its long axis runs from
    # top left to bottom right, so a point down-right of the centre is inside
    layout = overlaps.venn_layout(4)
    shape = layout['shapes'][0]
    reach = shape['rx'] * 0.9 / math.sqrt(2)
    inside = overlaps.venn_mask_at(layout, shape['cx'] + reach, shape['cy'] + reach)
    outside = overlaps.venn_mask_at(layout, shape['cx'] + reach, shape['cy'] - reach)
    assert inside & 1 and not outside & 1


def test_outside_every_shape_is_no_region():
    layout = overlaps.venn_layout(3)
    assert overlaps.venn_mask_at(layout, 0, 0) == 0
    assert overlaps.venn_mask_at(layout, layout['width'], layout['height']) == 0


def test_one_or_too_many_sets_is_an_error():
    for n in (1, overlaps.VENN_MAX + 1):
        with pytest.raises(ValueError):
            overlaps.venn_layout(n)


def test_regions_hold_the_keys_in_exactly_those_sets():
    regions = overlaps.venn_regions([{'a', 'b', 'c'}, {'c', 'd'}, ['b', 'c', 'e']])
    assert regions == {1: ['a'], 2: ['d'], 3: [], 4: ['e'], 5: ['b'], 6: [], 7: ['c']}


def test_regions_of_two_sets():
    assert overlaps.venn_regions([{'x'}, {'x', 'y'}]) == {1: [], 2: ['y'], 3: ['x']}


def test_layouts_carry_what_the_web_needs_to_place_the_words():
    # overlaps.js places the words as venn_place_lines does, from these
    for layout in (overlaps.venn_layout(3), overlaps.euler_layout(2, {1: [50], 3: [60], 2: [40]})):
        layout = json.loads(json.dumps(layout))
        assert (layout['text_size'], layout['line_height'], layout['text_min']) == \
            (overlaps.VENN_TEXT, overlaps.VENN_LINE, overlaps.VENN_TEXT_MIN)
        assert layout['scales'] == list(overlaps.VENN_SCALES) and layout['step'] == 2
        assert all(region['spans'] for region in layout['regions'])


# ── Euler diagrams ────────────────────────────────────────────────────────────

# A chain: set 0 alone, 0 and 1, 1 alone, 1 and 2 (set 2 is all in set 1)
CHAIN = {1: [60, 45], 3: [70, 50, 40], 2: [40], 6: [65]}


def regions_of(layout):
    return {r['mask']: r for r in layout['regions']}


def test_euler_draws_only_the_combinations_that_have_reflexes():
    layout = overlaps.euler_layout(3, CHAIN)
    assert layout['kind'] == 'euler' and layout['n'] == 3 and len(layout['shapes']) == 3
    assert sorted(regions_of(layout)) == sorted(CHAIN)          # none blank, none missing
    assert layout['missing'] == []
    for region in layout['regions']:
        assert overlaps.venn_mask_at(layout, region['x'], region['y']) == region['mask']
        assert region['sets'] == [i for i in range(3) if region['mask'] >> i & 1]
    for shape in layout['shapes']:
        assert shape['rx'] == shape['ry'] and shape['angle'] == 0


def test_euler_has_room_for_every_zones_words():
    layout = overlaps.euler_layout(3, CHAIN)
    scale, placed = overlaps.venn_arrange(layout, CHAIN, lambda k: 50)
    assert scale == 1
    for mask, widths in CHAIN.items():
        region = regions_of(layout)[mask]
        assert [i for i, _, _ in placed[mask]] == list(range(len(widths)))   # all of them, no "+N more"
        assert_inside(layout, region, placed[mask], widths, 1)


def test_euler_names_are_outside_the_circles_and_in_the_box():
    layout = overlaps.euler_layout(3, CHAIN, [(80, 18), (60, 18), (100, 36)])
    for shape in layout['shapes']:
        assert overlaps.venn_mask_at(layout, shape['label_x'], shape['label_y']) == 0
        assert 0 <= shape['label_x'] <= layout['width'] and 0 <= shape['label_y'] <= layout['height']
        assert 0 <= shape['cx'] - shape['rx'] and shape['cx'] + shape['rx'] <= layout['width']
        assert 0 <= shape['cy'] - shape['ry'] and shape['cy'] + shape['ry'] <= layout['height']


def test_sets_with_the_same_reflexes_share_a_circle():
    # sets 0 and 1 have the same zones: one circle, an outline each a little apart
    layout = overlaps.euler_layout(3, {3: [60], 7: [60], 4: [50]})
    a, b, c = layout['shapes']
    assert (a['cx'], a['cy']) == (b['cx'], b['cy']) and (a['cx'], a['cy']) != (c['cx'], c['cy'])
    assert abs(abs(a['rx'] - b['rx']) - overlaps._EULER_TWIN) < 0.02
    assert [s['colour'] for s in layout['shapes']] == list(overlaps.VENN_COLOURS[:3])
    # the thin ring between the two outlines is not a region of its own
    assert sorted(regions_of(layout)) == [3, 4, 7]


def test_euler_draws_more_than_four_sets():
    # a chain of seven sets, each sharing reflexes with the next
    zones = {1 << i: [50] for i in range(7)}
    zones.update({3 << i: [60] for i in range(6)})
    layout = overlaps.euler_layout(7, zones)
    assert layout['kind'] == 'euler' and len(layout['shapes']) == 7
    assert layout['missing'] == []
    drawn = regions_of(layout)
    assert set(zones) <= set(drawn)
    for mask in zones:
        assert overlaps.venn_mask_at(layout, drawn[mask]['x'], drawn[mask]['y']) == mask


def test_a_zone_that_cannot_be_drawn_gives_the_venn_diagram_up_to_four_sets(monkeypatch):
    monkeypatch.setattr(overlaps, '_euler_missing', lambda n, masks, state: masks[:1])
    overlaps._euler_layout.cache_clear()
    try:
        assert overlaps.euler_layout(3, CHAIN) == overlaps.venn_layout(3)
        five = overlaps.euler_layout(5, {1: [50], 3: [50], 6: [50], 12: [50], 24: [50]})
        assert five['kind'] == 'euler' and five['missing'] == [1]
        assert 1 not in regions_of(five)
    finally:
        overlaps._euler_layout.cache_clear()     # nothing laid out with the stand-in kept


def test_euler_layout_is_a_copy():
    layout = overlaps.euler_layout(3, CHAIN)
    layout['shapes'][0]['cx'] = -1
    layout['regions'].clear()
    again = overlaps.euler_layout(3, CHAIN)
    assert again['shapes'][0]['cx'] != -1 and again['regions']


def test_euler_layout_takes_masks_as_strings_and_leaves_out_empty_zones():
    # as the web sends them (JSON keys)
    assert overlaps.euler_layout(3, {str(m): ws for m, ws in CHAIN.items()} | {'4': []}) == \
        overlaps.euler_layout(3, CHAIN)


def test_euler_errors():
    for n in (1, overlaps.EULER_MAX + 1):
        with pytest.raises(ValueError):
            overlaps.euler_layout(n, {1: [50]})
    with pytest.raises(ValueError):
        overlaps.euler_layout(3, CHAIN, [(50, 18)])           # a label size per set


# ── telling sets with the same reconstruction apart ──────────────────────────

def one(names, ids):
    """Each set with one reconstruction."""
    return overlaps.set_tags(names, [[(name, seq)] for name, seq in zip(names, ids)])


def test_tags_are_the_correspondences_sets_of_the_same_name_differ_in():
    names = ['ˈkoda', 'ˈkoda', 'ˈmadre', 'nox']
    ids = [['c0', 'c13', 'c7', 'c10', 'c4'], ['c0', 'c13', 'c7', 'c23', 'c4'],
           ['c0', 'c17', 'c4'], ['c1', 'c2']]
    assert one(names, ids) == ['c10', 'c23', '', '']


def test_tags_of_three_sets_and_of_different_lengths():
    assert one(['a'] * 3, [['1', '2', '3'], ['1', '5', '3'], ['1', '2', '6']]) == ['2 3', '5 3', '2 6']
    assert one(['a', 'a'], [['1', '2'], ['1', '2', '3']]) == ['1 2', '1 2 3']


def test_tags_of_sets_that_do_not_differ_are_empty():
    assert one(['a', 'a'], [['1', '2'], ['1', '2']]) == ['', '']
    assert overlaps.set_tags([], []) == []


def test_tags_of_sets_with_several_reconstructions_are_those_not_all_have():
    # the same first reconstruction: what tells them apart is in the others
    recons = [[('ro', ['3', '183', '65']), ('ro', ['3', '185', '65'])],
              [('ro', ['3', '183', '65'])],
              [('ro', ['3', '183', '65']), ('rok', ['3', '183', '69'])]]
    assert overlaps.set_tags(['ro'] * 3, recons) == ['3 185 65', '', '*rok 3 183 69']
    same = [[('ro', ['1']), ('ro', ['2'])], [('ro', ['2']), ('ro', ['1'])]]
    assert overlaps.set_tags(['ro', 'ro'], same) == ['', '']


def test_view_model_tags_sets_with_the_same_reconstruction():
    rfx = lambda lg, lx, rid: f'<rfx><lg>{lg}</lg><lx>{lx}</lx><gl>g</gl><id>{rid}</id></rfx>'
    sset = lambda sid, pfm, rcn, members: (f'<set><id>{sid}</id><plg>p</plg><pfm>{pfm}</pfm><rcn>{rcn}</rcn>'
                                           f'<mel>g</mel><melid>m{sid}</melid><sf>{"".join(members)}</sf></set>')
    xml = ('<reconstruction><languages><lg>fr</lg><lg>es</lg></languages><sets>'
           + sset('1.0', 'ka', 'c1   c2', [rfx('fr', 'a', 'fr1'), rfx('es', 'b', 'es1')])
           + sset('2.0', 'ka', 'c1   c3', [rfx('fr', 'a', 'fr1'), rfx('es', 'c', 'es2')])
           + sset('3.0', 'ko', 'c4   c2', [rfx('fr', 'a', 'fr1'), rfx('es', 'd', 'es3')])
           + '</sets></reconstruction>')
    model = json.loads(json.dumps(overlaps.view_model(ET.fromstring(xml)), ensure_ascii=False))
    assert {s['id']: s['tag'] for s in model['sets']} == {'1.0': 'c2', '2.0': 'c3', '3.0': ''}
    assert 'venn' not in model                   # the web asks for its layouts (/api/overlaps/euler)
