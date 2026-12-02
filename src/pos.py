"""Part-of-speech codes: the taxonomy (pos_taxonomy.toml) and the operations the gloss normalizer and matcher need.

A *token* is the normalized literal form of a gloss segment: ``ripen`` (no code) or ``ripen (v.)`` (base + canonical
spelling of a code).  See pos_taxonomy.toml for the rules and GLOSS_NORMALIZATION.md for the pipeline.
"""
import os
import re
try:
    import tomllib
except ImportError:                      # Python < 3.11
    import tomli as tomllib

TAXONOMY_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pos_taxonomy.toml')


def alias_key(s):
    """Spelling used to compare markers: lowercased, with dots, underscores and spaces removed."""
    return re.sub(r'[\s._]+', '', s.lower())


class Taxonomy:
    def __init__(self, path=TAXONOMY_PATH):
        with open(path, 'rb') as f:
            data = tomllib.load(f)
        self.canonical = {}                    # code -> canonical spelling ("v.t.")
        self.parent = {}                       # code -> parent code
        self.alias = {}                        # alias key -> code
        for code, d in data['codes'].items():
            self.canonical[code] = d['canonical']
            if d.get('parent'):
                self.parent[code] = d['parent']
            for a in [d['canonical']] + list(d.get('aliases', [])) + [code]:
                self.alias[alias_key(a)] = code
        for code, par in self.parent.items():
            if par not in self.canonical:
                raise ValueError(f'{path}: {code} has unknown parent {par}')
        sup = data.get('support', {})
        self.stative_keys = {alias_key(x) for x in sup.get('stative', [])}
        self.stative_words = {x.lower() for x in sup.get('stative', [])}
        self.bare_words = {x.lower() for x in sup.get('bare', [])}
        self.verb_words = {x.lower() for x in sup.get('verb', [])}
        self._ancestors = {c: self._chain(c) for c in self.canonical}
        spellings = sorted(self.canonical.values(), key=len, reverse=True)
        self.token_re = re.compile(r'^(?P<base>.*\S) \((?P<canon>' + '|'.join(re.escape(s) for s in spellings) + r')\)$')
        self._by_canonical = {v: k for k, v in self.canonical.items()}

    def _chain(self, code):
        out, c = [], self.parent.get(code)
        while c:
            out.append(c)
            c = self.parent.get(c)
        return tuple(out)

    def ancestors(self, code):
        return self._ancestors.get(code, ())


_T = None
def taxonomy():
    global _T
    if _T is None:
        _T = Taxonomy()
    return _T


def code_for(marker):
    """The code for a marker spelling ('v.t.', 'tr', 'to_'), or None."""
    return taxonomy().alias.get(alias_key(marker))


def is_stative(marker):
    return alias_key(marker) in taxonomy().stative_keys


def canonical(code):
    return taxonomy().canonical[code]


def make_token(base, code):
    return f'{base} ({canonical(code)})' if code else base


def split_token(token):
    """'ripen (v.)' -> ('ripen', 'v');  'ripen' -> ('ripen', None).  Anything that does not end in a canonical
    spelling is all base."""
    t = taxonomy()
    m = t.token_re.match(token)
    if m:
        return m.group('base'), t._by_canonical[m.group('canon')]
    return token, None


def covers(u, t):
    """True when code u accepts everything code t accepts: u is unmarked, equal to t, or an ancestor of t."""
    return u is None or u == t or u in taxonomy().ancestors(t)


def compatible(a, b):
    """Symmetric: the two codes can describe the same word (either is unmarked, equal, or one is an ancestor of the other)."""
    return a is None or b is None or a == b or covers(a, b) or covers(b, a)


def resolve(codes):
    """One code from several found in a segment: the most specific when the others are its ancestors ('v' and 'vt' -> 'vt');
    otherwise the nearest common ancestor ('vt' and 'vi' -> 'v'); None when the codes are unrelated ('n' and 'v')."""
    codes = [c for c in codes if c]
    if not codes:
        return None
    for x in codes:
        if all(covers(c, x) for c in codes):
            return x
    first = (codes[0],) + taxonomy().ancestors(codes[0])
    for c in first:
        if all(c == o or c in taxonomy().ancestors(o) for o in codes):
            return c
    return None
