"""A reconstruction tree -- the 'upstream' setting, or a preset's [tree] --
as nodes, for the run setup editor (gtk_presets) and presets.

The setting says which proto-language is reconstructed from which
daughters, e.g. for ROMANCE

    PIWR: PWR, it, scn; PWR: PIR, fr; PIR: es, pt, oldpt

which is the tree

    PIWR
    +-- PWR
    |   +-- PIR
    |   |   +-- es, pt, oldpt
    |   +-- fr
    +-- it
    +-- scn

The text is what read.read_settings reads (with read.parse_upstream). The
first proto-language in it is the target, the one reconstructed last, so
format() writes the top of the tree first.
"""
import collections
from dataclasses import dataclass, field
from typing import List

import read
from new_project import check_name


@dataclass
class Node:
    name: str
    proto: bool = False          # a proto-language, reconstructed from its daughters
    daughters: List['Node'] = field(default_factory=list)


def parse(text: str) -> List[Node]:
    """The top-level nodes of the tree in text; [] for no tree. The first is
    the target; any proto-language not under it follows it."""
    text = (text or '').strip()
    if not text:
        return []
    try:
        graph = read.parse_upstream(text)
    except ValueError:
        raise ValueError(f'Could not read "{text}": expected '
                         f'PROTO: daughter, daughter; PROTO: ...')
    graph = {proto: [d for d in daughters if d] for proto, daughters in graph.items()}
    expanded = set()

    def node(name):
        if name in graph and name not in expanded:
            expanded.add(name)
            return Node(name, True, [node(d) for d in graph[name]])
        return Node(name, name in graph)

    daughters = {d for ds in graph.values() for d in ds}
    first, *others = graph
    tops = [node(first)]
    tops += [node(p) for p in others if p not in expanded and p not in daughters]
    tops += [node(p) for p in others if p not in expanded]   # e.g. in a cycle
    return tops


def format(nodes: List[Node]) -> str:
    """The upstream text for the tree: each proto-language with its daughters,
    the top first."""
    parts = []

    def visit(node):
        if node.proto:
            parts.append(f'{node.name}: {", ".join(d.name for d in node.daughters)}')
            for daughter in node.daughters:
                visit(daughter)
    for node in nodes:
        visit(node)
    return '; '.join(parts)


def walk(nodes: List[Node]):
    for node in nodes:
        yield node
        yield from walk(node.daughters)


def languages(nodes: List[Node]) -> List[str]:
    """The attested languages in the tree (its leaves), in tree order."""
    return [node.name for node in walk(nodes) if not node.proto]


def problems(nodes: List[Node], attested=None) -> List[str]:
    """Why the tree cannot be used; [] if it can (an empty tree is fine: it
    means no tree). attested: the languages that have lexicons, if known."""
    if not nodes:
        return []
    found = []
    if len(nodes) > 1:
        found.append(f'Only one language can be at the top of the tree; '
                     f'there are {len(nodes)}: {", ".join(n.name for n in nodes)}.')
    if not nodes[0].proto:
        found.append(f'The top of the tree must be a proto-language, not {nodes[0].name}.')
    counts = collections.Counter(node.name for node in walk(nodes))
    for name, count in counts.items():
        if count > 1:
            found.append(f'{name} is in the tree {count} times.')
    for node in walk(nodes):
        if node.proto:
            problem = check_name(node.name, 'Proto-language name')
            if problem:
                found.append(problem)
            if not node.daughters:
                found.append(f'Proto-language {node.name} has no daughters.')
        elif attested is not None and node.name not in attested:
            found.append(f'{node.name} has no lexicon in this project.')
    return found
