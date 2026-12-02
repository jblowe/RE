#!/usr/bin/env python3
"""
Filter a MEL file to the glosses covered by a project's lexicons, then
eliminate MELs that are proper subsets of other MELs.

Usage:
    python filter_mel.py <project_dir> <input_mel.xml> <output_mel.xml>

Arguments:
    project_dir     — directory containing *.data.xml lexicon files
    input_mel.xml   — MEL file to filter (e.g. produced by evosem_to_mel.py)
    output_mel.xml  — path for the filtered output MEL file

Steps:
    1. Load every *.data.xml in project_dir and collect all glosses.
    2. Build the full set of 'reachable' gloss strings by running
       normalize_gloss() over every lexicon gloss (same matching logic
       used by the coverage command).
    3. For each MEL, keep only the <gl> entries that appear in the
       reachable set.  Drop MELs that become empty.
    4. Eliminate MELs whose remaining gloss set is a subset of (or equal to)
       another MEL's gloss set; of equal MELs, only the first is kept
       (mirrors RE's filter_subsets step).
    5. Write the surviving MELs to the output file, preserving original ids.
"""

import sys
import os
import collections

# Make sure sibling modules (read, mel, RE, utils) are importable when the
# script is run from any working directory.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import read
import RE
from mel import normalize_gloss, split_pos, pos_compatible


# ---------------------------------------------------------------------------
# Gloss collection
# ---------------------------------------------------------------------------

def collect_lexicon_glosses(project_dir):
    """Return a set of every gloss string in *.data.xml files under project_dir."""
    glosses = set()
    data_files = sorted(f for f in os.listdir(project_dir) if f.endswith('.data.xml'))
    if not data_files:
        raise FileNotFoundError(f"No *.data.xml files found in {project_dir}")
    for fname in data_files:
        lexicon = read.read_lexicon(os.path.join(project_dir, fname))
        for form in lexicon.forms:
            if form.gloss:
                glosses.add(form.gloss)
    return glosses, data_files


class Reachable(set):
    """The strings a MEL gloss can match, plus (by_base) the POS codes seen for each base string: a MEL gloss 'ripen' is
    reachable from a lexicon gloss 'to ripen' (token 'ripen (v.)'), and 'ripen (v.)' from a lexicon gloss 'ripen'."""
    def __init__(self):
        super().__init__()
        self.by_base = collections.defaultdict(set)

    def add_token(self, token):
        self.add(token)
        base, code = split_pos(token)
        self.by_base[base].add(code)

    def matches(self, gloss):
        if gloss in self:
            return True
        base, code = split_pos(gloss)
        return any(pos_compatible(code, c) for c in self.by_base.get(base, ()))


def build_reachable_set(lexicon_glosses):
    """Expand lexicon glosses through normalize_gloss() to get every string
    that a MEL gloss could legitimately match against.  This mirrors what
    compile_associated_mels does (POS codes included, see pos_taxonomy.toml)."""
    reachable = Reachable()
    for gloss in lexicon_glosses:
        reachable.add_token(gloss)            # exact match always counts
        for token in normalize_gloss(gloss):
            reachable.add_token(token)
    return reachable


# ---------------------------------------------------------------------------
# MEL filtering
# ---------------------------------------------------------------------------

def intersect_mel_glosses(mels, reachable):
    """Return MELs with only the glosses present in *reachable*, dropping
    MELs that become empty."""
    result = []
    for m in mels:
        kept = [g for g in m.glosses if reachable.matches(g)]
        if kept:
            result.append(RE.mel.Mel(kept, m.id))
    return result


# ---------------------------------------------------------------------------
# Subset elimination
# ---------------------------------------------------------------------------

def filter_mel_subsets(mels):
    """Remove any MEL whose gloss set is a subset (including equal) of another
    MEL's gloss set.  When two MELs have identical gloss sets, only the first
    one encountered is kept.  Uses size-partitioning to reduce comparisons."""

    # Attach frozensets once for efficiency
    indexed = [(m, frozenset(m.glosses)) for m in mels]

    # Step 1: deduplicate equal gloss sets — keep first occurrence of each.
    seen_sets = {}   # frozenset -> first mel id that claimed it
    losers = set()   # mel ids to discard
    for m, fs in indexed:
        if fs in seen_sets:
            losers.add(m.id)
        else:
            seen_sets[fs] = m.id

    # Step 2: eliminate proper subsets using size-partitioned comparison.
    # Work only on survivors from step 1.
    survivors_indexed = [(m, fs) for m, fs in indexed if m.id not in losers]

    by_size = collections.defaultdict(list)
    for m, fs in survivors_indexed:
        by_size[len(fs)].append((m, fs))

    sizes = sorted(by_size.keys())

    for i, size in enumerate(sizes[:-1]):   # the largest bucket never loses
        for m, fs in by_size[size]:
            if m.id in losers:
                continue
            for larger_size in sizes[i + 1:]:
                for m2, fs2 in by_size[larger_size]:
                    if m2.id not in losers and fs < fs2:   # proper subset
                        losers.add(m.id)
                        break
                if m.id in losers:
                    break

    survivors = [m for m, _ in indexed if m.id not in losers]
    return survivors, losers


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

def write_mel_file(mels, output_path):
    def esc(text):
        return (text
                .replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
                .replace('"', "&quot;"))

    lines = ['<?xml version="1.0" encoding="utf-8"?>', "<semantics>"]
    for m in mels:
        lines.append(f'  <mel id="{esc(m.id)}">')
        for gl in m.glosses:
            lines.append(f"    <gl>{esc(gl)}</gl>")
        lines.append("  </mel>")
    lines.append("</semantics>")

    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    if len(sys.argv) != 4:
        print(f"Usage: {sys.argv[0]} <project_dir> <input_mel.xml> <output_mel.xml>",
              file=sys.stderr)
        sys.exit(1)

    project_dir, input_mel, output_mel = sys.argv[1], sys.argv[2], sys.argv[3]

    # --- 1. Load lexicons ---
    print("Loading lexicons …")
    lexicon_glosses, data_files = collect_lexicon_glosses(project_dir)
    print(f"  {len(data_files)} lexicon file(s), {len(lexicon_glosses)} distinct glosses")

    # --- 2. Build reachable set via normalize_gloss ---
    reachable = build_reachable_set(lexicon_glosses)
    print(f"  {len(reachable)} reachable gloss strings after normalization")

    # --- 3. Load MEL ---
    mels_in = read.read_mel_file(input_mel)
    glosses_in = sum(len(m.glosses) for m in mels_in)
    print(f"\nInput MEL: {len(mels_in)} MELs, {glosses_in} glosses total")

    # --- 4. Intersect ---
    mels_intersected = intersect_mel_glosses(mels_in, reachable)
    glosses_intersected = sum(len(m.glosses) for m in mels_intersected)
    dropped_empty = len(mels_in) - len(mels_intersected)
    print(f"\nAfter intersection with lexicon glosses:")
    print(f"  {len(mels_intersected)} MELs kept  ({dropped_empty} dropped as empty)")
    print(f"  {glosses_intersected} glosses kept  "
          f"({glosses_in - glosses_intersected} dropped as unmatched)")

    # --- 5. Subset elimination ---
    mels_final, losers = filter_mel_subsets(mels_intersected)
    glosses_final = sum(len(m.glosses) for m in mels_final)
    print(f"\nAfter subset elimination:")
    print(f"  {len(mels_final)} MELs kept  ({len(losers)} subsets removed)")
    print(f"  {glosses_final} glosses in output")

    # --- 6. Write output ---
    write_mel_file(mels_final, output_mel)
    print(f"\nWrote {output_mel}")


if __name__ == "__main__":
    main()
