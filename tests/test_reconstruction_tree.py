"""reconstruction_tree: the upstream setting as a tree, for REgtk's tree editor."""
import pytest

import read
import reconstruction_tree as tree
from reconstruction_tree import Node

ROMANCE = 'PIWR: PWR, it, scn; PWR: PIR, fr; PIR: es, pt, oldpt'
ROMANCE_LANGUAGES = ['es', 'fr', 'it', 'oldpt', 'pt', 'scn']


def shape(nodes):
    return [(n.name, shape(n.daughters)) if n.proto else n.name for n in nodes]


def test_parse_romance():
    assert shape(tree.parse(ROMANCE)) == [
        ('PIWR', [('PWR', [('PIR', ['es', 'pt', 'oldpt']), 'fr']), 'it', 'scn'])]


def test_format_round_trips_and_puts_the_target_first():
    assert tree.format(tree.parse(ROMANCE)) == ROMANCE
    # read_settings takes the first proto-language as the target
    assert next(iter(read.parse_upstream(tree.format(tree.parse(ROMANCE))))) == 'PIWR'
    # written in another order, the text still comes back top first
    assert tree.format(tree.parse('PIWR: PWR, it; PWR: fr, es')) == 'PIWR: PWR, it; PWR: fr, es'


def test_no_tree():
    assert tree.parse('') == [] and tree.parse('  ') == []
    assert tree.format([]) == ''
    assert tree.problems([], ROMANCE_LANGUAGES) == []


def test_unreadable_text():
    with pytest.raises(ValueError, match='expected'):
        tree.parse('PIWR PWR it')


def test_proto_languages_not_under_the_target_follow_it():
    assert shape(tree.parse('A: x; B: y')) == [('A', ['x']), ('B', ['y'])]


def test_languages():
    assert tree.languages(tree.parse(ROMANCE)) == ['es', 'pt', 'oldpt', 'fr', 'it', 'scn']


def test_a_good_tree_has_no_problems():
    assert tree.problems(tree.parse(ROMANCE), ROMANCE_LANGUAGES) == []
    assert tree.problems([Node('P', True, [Node('es'), Node('fr')])], ROMANCE_LANGUAGES) == []


def test_problems():
    def problems(nodes):
        return ' | '.join(tree.problems(nodes, ROMANCE_LANGUAGES))
    assert 'Only one language can be at the top' in problems(
        [Node('A', True, [Node('es')]), Node('B', True, [Node('fr')])])
    assert 'must be a proto-language' in problems([Node('es')])
    assert 'in the tree 2 times' in problems([Node('A', True, [Node('es'), Node('es')])])
    assert 'B has no daughters' in problems([Node('A', True, [Node('B', True), Node('es')])])
    assert 'xx has no lexicon' in problems([Node('A', True, [Node('xx')])])
    assert 'no dots or spaces' in problems([Node('Proto Romance', True, [Node('es')])])
