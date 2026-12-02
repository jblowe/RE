# How the counts are made

Several REwww views show counts: the subscripts after glosses and segments,
the `uses` column of the table of correspondences, the numbers in the Fuzzy
tab, and the summary tables of the Coverage report. They do not all count the
same thing. This note says what each pane counts, how, and why a number in one
pane can differ from the "same" number in another.

*Examples are from a run of the TGTM94SETS project (table `C794-rev1`, hand
MEL, fuzzy file, glyph matching) made on 2026-11-16, unless they say otherwise.*

## The rule

| pane | what is counted |
|---|---|
| **MEL** | entries in the **lexicons as a whole** (and the glosses of the MEL itself) |
| **Coverage** | **reflexes in cognate sets**, and only those |
| **Parameters** (table of correspondences, classes) | **reflexes in cognate sets** |
| **Fuzzy** | **substitutions made in the input forms**, whether or not the form ends up in a set |

Three of the panes count in cognate sets; the Fuzzy pane counts the input.
Four terms are used throughout:

- A **reflex** is an attested form (or, at an intermediate level of the tree,
  an intermediate proto-form) that directly supports a set.
- A **cognate set** is identified by its supporting forms. Isolates and
  failures are not sets, so they are never counted by the two "in cognate
  sets" panes (Coverage and Parameters).
- A set can have several **derivations** (several proto-forms, or several
  correspondence sequences, for the same support); `sets.xml` shows them as
  `<multi>`. A derivation is not a set: it never multiplies a count.
- A reflex counts **once for each set it belongs to**, and at most once per
  item in that set, however many times it uses the item within the word or
  however many derivations the set has. A reflex that belongs to three sets
  (it is homophonous, polysemous, or matched by several MELs) counts three
  times.

## MEL pane: the lexicons as a whole

`serialize.serialize_mel_lexicon_annotated` (in
[`src/serialize.py`](src/serialize.py)) walks every entry of every attested
lexicon. For each entry it looks the entry's gloss up in the run's association
table and, for every MEL gloss ("synonym") that caused the match
(`mel.matched_synonyms`), adds 1. So the subscript after a MEL gloss is the
number of lexicon entries matched through it, whether or not those entries
ended up in a set, an isolate or a failure, and an entry counts once even when
it is a duplicate of another. A gloss with no entries is shown as unused.

The KWIC view in this pane carries no counts.

## Coverage pane: reflexes in cognate sets

[`coverage.build_annotated_coverage`](src/coverage.py) walks the finished
run's sets. For each reflex in a set it takes the set's MEL (or, when a set has
no single MEL, the MELs matched by the reflex's own gloss) and adds 1 for each
synonym that matched the reflex's gloss. The key is (set, MEL, synonym,
reflex), so derivations of one set count once, and a reflex in two sets counts
twice.

`build_coverage_statistics` then derives from those counts everything the
report shows as a number:

- the subscripts after MEL glosses;
- which MELs and glosses are *unused*: a MEL or gloss is unused when no reflex
  in any set matched it (an isolate or failure that matched it does not make it
  used);
- the *Summary* and *Coverage by language* tables, where `forms` is the number
  of distinct reflexes in at least one set, `input_glosses` the number of
  distinct glosses among them, and `matched`/`not_matched` how many of those
  glosses match some MEL.

One list is still lexicon-wide: **Unmatched glosses by language** lists glosses
in the lexicons that match no MEL, whether or not the entry is in a set. Its
heading says so. (It is what tells you which glosses a MEL is missing.)

## Parameters pane: the table of correspondences, classes and fuzzy rules

These counts are made by the engine, while it holds the sets, and written to the
run's statistics file as `<toc_usage>`. REwww only reads them back; it never
recounts from `sets.xml`. Runs made before this was added have no
`<toc_usage>`, and the view says so instead of showing guesses.

### How a reflex's use of the table is recovered

A set's derivation is a sequence of correspondences. Every supporting form was
parsed with exactly that sequence, so which correspondences a reflex used is
known. What the parse does not record is *which variant* ("seg") of each cell
matched. `RE.align_parse` recovers that by walking the sequence over the
reflex's glyphs the way the tokenizer matched them: the form actually parsed
(the fuzzied form, a quirk's alternative, or the stage-0 form after rules), the
table's daughter tokens fuzzied by the same rules, and zero-width `∅`
correspondences. If several segmentations fit, longer tokens win, and an
unfuzzied token beats a fuzzied one that gives the same string. The segment is
identified by its position in the cell, so the count does not depend on how
the glyphs are normalized. A reflex that cannot be aligned (it should not
happen; the run says so if it does) still counts for its correspondences but
not for a segment.

`RE.tally_set_usage` then counts, per level of the tree:

| item | counts |
|---|---|
| `uses` of a row | reflexes whose derivation uses that correspondence |
| a language's cell | of those, reflexes of that language |
| a segment | of those, reflexes where that variant matched |
| a class member | the sum of the `uses` of the rows whose proto-form is that member |

For a tree with several levels, the sets are walked downward: the reflexes of a
root set are counted against the root's table, and each intermediate proto-form
in the set is a reflex of the level below it and is counted against that
level's table. An intermediate proto-form that is not in a root set is not
counted.

### How it is drawn

On every counted value in the table of correspondences, the classes and the
fuzzy sources:

- **0** is drawn red (white on red);
- **1** is drawn light red, with no number;
- **2 or more** is drawn plain, with the number as a gray subscript.

(The earlier view drew the subscript only after fuzzy sources and class
members, never after segments; that is why counts seemed to come and go.)

## Examples

**1. One reflex, found in the table.** The set `*Aki` is derived with
correspondences `c1 c100 c5`. Its syang reflex `⁵⁵ki` ("excréments") is
fuzzied to `˥ki` before parsing. Aligned, it is `˥` = the third variant of
syang's cell in `c1`, `k` = `c100`'s first, `i` = `c5`'s first. So this one
reflex adds 1 to row `c1`, to the syang cell of `c1`, to that syang segment
`˥`, and (once) to the fuzzy rule that turned `⁵⁵` into `˥`. The tuk reflex
`ᴴki` in the same set matches `c1`'s second tuk variant, so it adds to the tuk
cell of `c1` and to that segment instead.

**2. The Fuzzy tab counts substitutions in the input.** The rule that
rewrites mar `⁵⁵` fires on 12 forms in the mar lexicon, once each, and the
Fuzzy tab shows **12** for it. A rule that fires twice in one form counts
twice. It does not matter whether the fuzzied form then parses or is in a set:
a rule whose target is not in the table (pra `ʃ` → `SJ` in TGTM) still shows
how often it fired, and the forms it spoiled are in Failures. A rule shows 0
only if it never fired in the lexicon (or its language is not in the table, or
its `dial` does not match a language's name). (Until 2026-11-29 the tab counted
set memberships instead, so a rule could show 0 for forms that were present.)

**3. The same gloss, two panes.** The MEL pane shows 33 lexicon entries matched
through the gloss `faire` of MEL `m315`; the Coverage pane shows **6**, because
only six memberships of sets credited to `m315` involve those entries (the
others are isolates, failures, or in sets credited to another MEL). The
neighbouring MEL `m331`, `faire des petites dépenses`, also has 33 in the MEL
pane, because its normalized words include `faire`, but only 1 in Coverage.

**4. Matching is symmetric.** A reflex matches a MEL gloss when their
normalized candidates overlap in either direction (see
[GLOSS_NORMALIZATION.md](GLOSS_NORMALIZATION.md)). With a MEL holding both
`rice` and `cooked rice`, the reflex `rice` matches the synonym `cooked rice`
(whose words include `rice`) and the reflex `cooked rice` matches the synonym
`rice`. Each reflex therefore counts under **both** synonyms, so the two
subscripts can be equal even if the lexicon has more of one gloss than the
other. Likewise the same literal gloss in two MELs (`light fire` in `m49` and
`m568`) shows 21 under each in the MEL pane, because the same 21 entries match
both; Coverage shows 0 and 1, counting only what ended up in sets credited to
each.

**5. What "unused" means.** Over the lexicons as a whole, 16 of the 673 MELs
and 264 of their 2,026 glosses were never matched. Counting only reflexes in
sets, **94** MELs and **353** glosses are unused: a MEL whose only matching
entries are isolates or failures is unused in the Coverage report, and used in
the MEL pane.

## Things to keep in mind

- All counts of "reflexes in sets" are per set membership, so they can exceed
  the number of entries in a lexicon (examples 2 and 3).
- Segment counts are exact for a given alignment. When two segmentations of a
  word fit the same sequence of correspondences the choice between them is
  arbitrary (longest token first); the counts for the cell are unaffected.
- The Coverage report's per-language `forms` is the number of *distinct*
  reflexes in at least one set, while the per-gloss subscripts count
  memberships, so the first can be smaller than the sum of the second.
- When two MELs give a set the same support and the same reconstruction string,
  the engine keeps it once and credits it to the MEL with the lowest id (by
  string comparison). Coverage counts it there only. (This used to depend on
  the order candidate sets were produced in, so the Coverage counts changed from
  run to run; `pick_derivation` now breaks the tie on the MEL id.)
- Rules (the `Rules` section) are not counted.

## Where it lives

| piece | where |
|---|---|
| counting reflexes in sets, ToC rows/cells/segs | `RE.tally_set_usage`, `RE.align_parse` in [`src/RE.py`](src/RE.py) |
| counting fuzzy substitutions in the input | `Lexicon.fuzzied_forms` (called by `project_back`; `upstream_tree` sums the levels into `Statistics.fuzzy_usage`), written by `serialize.serialize_fuzzy_coverage` |
| writing `<toc_usage>` | `serialize.serialize_stats` in [`src/serialize.py`](src/serialize.py) |
| stamping counts onto the table for display | `compute_corr_freq` in [`REwww/xslt.py`](REwww/xslt.py) |
| drawing 0 / 1 / 2+ | [`styles/toc2html-freq.xsl`](styles/toc2html-freq.xsl) |
| Coverage counts | [`src/coverage.py`](src/coverage.py) |
| MEL pane counts and KWIC data | `serialize.serialize_mel_lexicon_annotated`; KWIC in [`styles/coverage2html.xsl`](styles/coverage2html.xsl) |
| tests | [`tests/test_counts.py`](tests/test_counts.py) |
