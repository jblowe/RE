# rev2: detailed change report

*Prepared 2026-11-04 against `rev2-compare-rework` @ `3e3da5d`. Baseline: 2.0.0 = `main` @ `e3527a2`. Audience: RE collaborators. The one-page version is [rev2-summary.md](rev2-summary.md).*

## Contents

0. [Baseline and method](#0-baseline-and-method)
1. [Fuzzy](#1-fuzzy)
2. [MEL / semantics](#2-mel--semantics)
3. [Core (`RE.py`)](#3-core-repy)
4. [Reading and serializing](#4-reading-and-serializing)
5. [REgtk](#5-regtk)
6. [REwww](#6-rewww)
7. [Tests, packaging, deployment](#7-tests-packaging-deployment)
8. [The TGTM94SETS project](#8-the-tgtm94sets-project)
9. [Merge plan](#9-merge-plan)
10. [Known issues and open items](#10-known-issues-and-open-items)
- [Appendix: reproducing the 2.0.0 vs rev2 comparison](#appendix-reproducing-the-200-vs-rev2-comparison)

---

## 0. Baseline and method

- **"rev1" is 2.0.0.** The `rev1` branch was merged by PR #6 (2026-04-16) and deleted. Its tip (`54bbec6`) has a tree identical to `main` and to tag `2.0.0` (`e3527a2`), so "since rev1", "since 2.0.0" and "since `main`" all mean the same thing.
- **rev2 is 85 commits** past that point: `rev2` (61 commits) plus `rev2-compare-rework` (24 more). History is linear; `main` has not moved since it was merged.
- **Method.** The history and diffs were read area by area, the 2.0.0 and rev2 engines were run side by side on four projects (section 3), and the TGTM94SETS project was inspected directly (section 8). Numbers below were measured, not estimated, unless marked "about".

---

## 1. Fuzzy

**Applied to the ToC as well as the lexicons.**

- *Lexicon side.* As before, a form's glyphs are rewritten by the language's fuzzy rules using longest-match, left to right (`fuzzy_string`, now a module-level function).
- *ToC side (new).* `make_tokenizer(..., language=...)` builds the fuzzy mapping for the language being parsed, and `partition_correspondences(..., fuzzy_mapping)` indexes the **fuzzied variant** of each daughter segment of that language's column. If a segment is changed by fuzzying, it is indexed only under the fuzzied key. The proto column is never touched. The effect is that a fuzzied lexicon form can match a table that was written in unfuzzied terms.

**One form, not two.** In 2.0.0, a form changed by fuzzying was parsed twice, as the original and as the fuzzied form (and the fuzzied forms were appended to the lexicon's own list, `forms_to_parse += ...`, which also inflated form counts). Now (`f78e681`):

- if fuzzying changes a form, **only the fuzzied form** is parsed and counted;
- the original is kept on the `FuzzyForm` (and on a failed form as `form.fuzzied`) so that sets, isolates and failures can show both;
- quirky forms are still not fuzzied: the linguist writes the expected form in terms of the table.

**Downstream handling of fuzzied forms.**

- The MEL homophone rescue in `create_sets` compares **pre-fuzzy** surface forms, so two forms that merely coincide after fuzzying are not treated as homophones.
- `extract_isolates` keys isolates by the fuzzied form, so isolates carry both.
- The run log reports `N forms (X fuzzied, Y unfuzzied)` per language.

**Usage accounting.** `Lexicon.fuzzied_forms` now also returns a counter of which rules fired, keyed by `(language, from-string)`. `Statistics.fuzzy_usage` holds those counts, one per substitution made in the input forms (changed 2026-11-29; it first counted reflexes in cognate sets — see [`COUNTING.md`](../COUNTING.md)); it is written by `serialize_fuzzy_coverage` to `*.fuzzy_cov.xml` (each `<item>`/`<from>` carries a `uses` count). REwww's Fuzzy tab shows the counts. `fuzzy.xml` itself is now serialized consistently and pretty-printed (`931cc42`). Section 8 shows what this looks like on TGTM94SETS.

---

## 2. MEL / semantics

### 2.1 One table per run

The MEL file is read once (`RE.semantic_setup`), and a single gloss-to-MEL association table is compiled from it over the complete set of attested glosses (`mel.compile_associated_mels`, `0109cf4`). The same table serves every tree level, `create_sets`, and the coverage report. In 2.0.0 the MEL file was re-read for each proto-language node and the table rebuilt at each level, and it was built only from the glosses of plain `ModernForm`s, so the glosses of fuzzied and other derived forms were never indexed (`venir (hon.)` on a fuzzied form silently missed the MEL entry `venir`; `4a364c4`). The table is now built from every attested gloss. Each entry maps a gloss to `{MEL: set of that MEL's own synonym glosses that caused the match}`, which is what makes real per-synonym usage counts possible. REgtk rebuilds the table at every run, since glosses can be edited in its lexicon widgets.

### 2.2 MEL grouping is root-only (`7758374`)

`create_sets` splits a cognate set into one `ProtoForm` per MEL group. It was doing that at **every** tree level whenever a MEL was loaded, even though `only_with_mel` was already root-only, and a comment in `upstream_tree` said intermediate levels must pass reconstructions up undivided.

This was found when comparing two ROMANCE runs, with and without the revised MEL:

| | forms at PWR | PWR no-parses | failures in `sets.xml` |
|---|---:|---:|---:|
| no MEL | 10,677 | 3,494 | 3,555 |
| revised MEL, before the fix | 10,924 | 3,510 | 3,571 |
| revised MEL, after the fix | 10,677 | 3,494 | 3,555 |

All 16 extra failures were `PWR` forms. A phonological reconstruction at `PWR` was fragmented into several `ProtoForm`s with the same glyphs but smaller, disjoint support; when that shape did not compose further up the tree, each fragment counted as its own failure (14 forms failed only with the MEL loaded, and 2 were counted twice). With the fix, intermediate levels are MEL-agnostic. Root-level results still differ by MEL, as they should (with the revised MEL: 149 sets and 578 isolates; without: 155 and 570). Nothing downstream reads an intermediate `ProtoForm`'s own `.mel`: the coverage walk attributes intermediate nodes using the *root* set's MEL, and each level's `create_sets` derives MEL matches from `attested_support`.

### 2.3 Gloss normalization (`mel.normalize_gloss`)

**What 2.0.0 did.** Only *reflex* glosses were normalized (parentheticals, `*`, Lexware `|`, split on `/ , ; :`, leading `to`/`be`, plus each individual word); MEL glosses were compared verbatim, and comparison was exact and case-sensitive. A MEL gloss such as `badigeonner (avec terre)` therefore could not match the reflex `badigeonner`.

**What rev2 changes.** *Matching is now symmetric and case-insensitive:* MEL glosses go through the same normalization as reflex glosses, and all candidates are compared in lower case. In addition, NLTK supplies stopword lists and an interface to WordNet. WordNet already treats many English phrasal verbs as lexical entries of their own (`give_up`, `give_away` and `give_in` each have synsets distinct from `give`), which makes it a reliable arbiter of "is this really a phrasal verb". The pipeline now runs, in order (items marked **new** were added in rev2):

1. strip parenthetical or bracketed asides (`venir (hon.)` becomes `venir`);
2. strip the `*` marker;
3. Lexware `|` variants (`buffaloe|s` becomes both `buffaloes` and `buffaloe`);
4. **new:** strip a trailing support verb (`numb, be`, `fatigué, être`; `921e611`);
5. split on `/ , ; :` (never on spaces, so multi-word phrases survive), and **new:** strip a surrounding `?` or trailing `!`/`.`;
6. strip a leading `to` or `be`;
7. **new, phrasal-verb detection:** if the phrase's first word plus a later particle from a fixed list forms a real WordNet lemma, the pair becomes its own candidate and is dropped from the individual words (`give up the ship` yields `give up` and `ship`, not `give` and `up`);
8. offer the remaining individual words, **new:** minus stopwords;
9. deduplicate, preserving order (phrases first).

Notes:

- **Stopwords** are NLTK's English and French lists (French also drops `avoir` and `être`). The two lists share only nine entries, all elided-contraction fragments that are function words in both languages, so the union used when the language is unknown is low-risk.
- **Phrasal verbs** assume dictionary-style, verb-first glosses; a phrase like `backup plan` would be misread as `back up`. The particle list is English only.
- Phrases are never split on spaces (as in 2.0.0), so Latin binomials and compounds (`Ficus religiosa`, `Bermuda grass`) stay available as whole match candidates. The older normalizer in the separate RE.dev repository split on spaces and could not offer them.
- For comparison, `normalize_gloss_current` (the version just before stopwords and phrasal verbs were added) and `normalize_gloss_legacy` (a verbatim port of the RE.dev normalizer) are kept in `mel.py`. Nothing calls them, and three small scripts in `src/` (`generate_tgtm_gloss_lists.py`, `eval_normalize_gloss.py`, `compare_normalize_gloss.py`) exercise them on real glosses; they are not part of the pipeline. About half of the 13,297 distinct TGTM glosses (reflex and MEL) normalize identically under the legacy normalizer and the stopword/phrasal-verb one (measured before the 2026-07-14 support-verb change). Details and examples are in [`GLOSS_NORMALIZATION.md`](../GLOSS_NORMALIZATION.md).

### 2.4 `xml:lang`

- **Read:** `read.read_mel_file` captures each `<gl>`'s `xml:lang` into `Mel.gloss_langs`.
- **Carried and shown:** `coverage.py` and `serialize.py` pass it through to `<gl xml:lang="...">` in the coverage report, and the stylesheet renders it as a subscript beside the gloss, the same way `mel2html.xsl` already does for the raw MEL.
- **Used by the normalizer:** `normalize_gloss(gloss, lang)` chooses its stopword list from `lang` and attempts phrasal-verb detection only for English or unknown.
- **Not yet wired into matching.** `compile_associated_mels` and `_candidates_lower` call `normalize_gloss` without a language, so in an actual run matching uses the English + French union. Passing `Mel.gloss_langs.get(gloss)` through is the remaining step; the attested lexicons also carry no `xml:lang` yet.

### 2.5 Reflex glosses: `<ngl>` before `<gl>`

`read_lexicon` takes an entry's `<ngl>` (normalized gloss) when present and the `<gl>` otherwise; MEL files have no such distinction. So a lexicon entry with `<ngl>plant/transplant</ngl>` and `<gl>plant/transplant ((rice, millet))</gl>` contributes `plant/transplant` to the reflex glosses, while a MEL that carries the longer string as a synonym has it verbatim.

### 2.6 Coverage and the annotated MEL view

The coverage report (`coverage.py`, `serialize.py`, `coverage2html.xsl`) is now assembled in one pass from the finished run, using the same table the run used, rather than being re-derived afterwards:

- one row per MEL and one column per language (mesolanguages included), with each reflex shown as a set, isolate or failure badge;
- a **Protoform** column giving the root protoform(s) that landed under each MEL;
- per-gloss usage counts, with unused glosses and **unused MELs** (those with no reflex in any set, isolate or failure) highlighted;
- pseudo-MEL rows for glosses that matched no MEL;
- show/hide controls for glosses and reconstructions, and the `xml:lang` subscripts described above.

`49a825b` added an **annotated MEL lexicon view** (`*.mel_lexicon.xml`) and unified the coverage and MEL stylesheets; the two documents now share the root element `<mel_analysis>` (it was `<stats>`).

---

## 3. Core (`RE.py`)

### 3.1 What changed

`RE.py` is **+607 / −133** lines against 2.0.0. By category:

- **Failure diagnostics** (about a third of the change, almost all in `make_tokenizer`): when a form has no parse, the tokenizer records why, as the deepest dead ends and, separately, dead ends at every depth. The reason kinds are: constituent not found, context unmet (left or right, grouped by correspondence IDs), syllable structure not satisfied, word-final right context, Panini-blocked, and canon-pruned. Reasons are capped at 10 per form with a trailing "… and N more", and are used by the Failures table and the Interactive pane.
- **Fuzzy and quirks:** section 1, plus `Statistics.quirk_usage` (per quirk: seen, reconstructed) and `quirk_labels`.
- **MEL:** sections 2.1 and 2.2 (`create_sets`, `semantic_setup`).
- **Plumbing:** `context_match_type` and the raw `spec` string on `ProjectSettings` and `SyllableCanon`; one `upstream(settings, attested_lexicons=None, only_with_mel=False)` entry point replacing `batch_all_upstream` and `interactive_upstream`; debug notes accumulated across tree levels.
- **A checksum** (`b74ed11`): `batch_upstream` verifies that every form that parsed ends up in a set, an isolate or a failure, and prints a loud warning for any that did not.

Unchanged: `next_correspondence_map`, `filter_subsets`, and the logic that decides which parses the tokenizer accepts. Inside the `gen` recursion the additions are dead-end notes and a progress flag.

### 3.2 Verification that behavior is unchanged

The 2.0.0 and rev2 trees were exported and the same command run on both, with **no MEL, no fuzzy file and no quirks**, on four projects (a reproduction recipe is in the appendix). `keys.csv` is the complete list of form, reconstruction and correspondence path the tokenizer produced, before any set-building.

| Project | reconstruction rows | sets | isolates | failures |
|---|---|---:|---:|---:|
| DIS | 173, identical | 11 | 2 | 0 |
| POLYNESIAN | 399, identical | 38 | 9 | 0 |
| SLAVIC | 26,883, identical | 259 | 633 | 102 |
| ROMANCE (3 levels) | 26,556, identical, ignoring the printed derivation label | 155 | 570 | 3,555 (PWR 3,494, it 15, scn 46) |

"Identical" is after NFC normalization. Set, isolate and failure counts are `<set>`/`<rfx>` elements in `sets.xml`, and they match between the two engines. Set *membership* also matches, with one exception, which is a serialization difference (below).

**Differences found: all on the output side.**

1. **Printed set count.** 2.0.0's summary line is one too low (it printed 10, 37, 258 and 154 where `sets.xml` holds 11, 38, 259 and 155). Fixed in `99a0de7`.
2. **Quirk-flagged reflexes** were omitted from 2.0.0's `sets.xml`. On SLAVIC the `křidlo` set contains `rus kryló` (flagged, expected `kriló`); both engines group it identically and both text dumps show it, but only rev2's XML does. Fixed by `26cca1d`.
3. **Intermediate-level failures** were written with an empty `<lx>`: all 3,494 ROMANCE `PWR` failures. rev2 writes the proto-form.
4. **Unicode.** One ROMANCE failure (`scn pĩnt͡saɾi`) appears decomposed in 2.0.0's output and precomposed in rev2's (section 4).
5. **Representative derivation.** Which of several equivalent correspondence paths is printed for a set or intermediate form varies from run to run with the hash seed, **in both engines**; set membership does not. (Two runs of the same engine with different `PYTHONHASHSEED` differed in the printed path for 3 SLAVIC sets in 2.0.0 and 4 in rev2.) This predates rev2 and comes from how `pick_derivation` chooses among equivalents.

### 3.3 Cost: speed

The same inputs run roughly **2.5–3× slower** on rev2 (wall-clock, including interpreter start-up, no MEL or fuzzy; output identical):

| | 2.0.0 | rev2 |
|---|---:|---:|
| SLAVIC | 0.4–0.5 s | 1.1–1.6 s |
| ROMANCE (3 levels) | 1.0 s | 2.8–3.0 s |

A profile of the SLAVIC run points at the tokenizer's `gen` recursion (which now holds the dead-end bookkeeping) and `_format_left`, which builds the reason strings; the individual contributions were not isolated. The tracing is always on but only *used* for forms that fail. Recording reasons only on a second pass over failed forms should recover most of the time. This is not significant on current projects, so it has been left alone for now.

---

## 4. Reading and serializing

### 4.1 Reading

- **`context_match_type` and `spec`.** `read_correspondence_file` and `read_syllable_canon` accept a match-type override, and the `spec` (supra-segmentals) is accepted as a literal or as `U+nnnn` and preserved **verbatim** (`SyllableCanon.raw_spec`), so save-and-reload never rewrites what the user typed. `utils` gained `parse_spec_value`, `spec_display` and `spec_for_storage`.
- **Unicode normalization follows the match mode:** NFD for `glyphs`, NFC for `constituent`. It is applied to the ToC (segments, classes, canon regex, supra-segmentals, rules, quirks), to the fuzzy file, and to the attested lexicons. Previously everything was NFC. `utils` gained `nfd`.
- **`<parameters>`** must be present in a ToC (`aee0ec2`).
- **Glosses:** `ModernForm.gloss` is NFC-normalized; `<ngl>` takes precedence over `<gl>` (section 2.5); MEL `xml:lang` is captured (section 2.4).

### 4.2 Serializing

| Output | What is new in rev2 |
|---|---|
| `*.sets.xml` | quirk-flagged reflexes; `<reasons><reason>` under each failed form; the proto-form of intermediate-level failures; fuzzied forms carried with their originals; correct counts |
| `*.upstream.statistics.xml` | per-language forms, failures, isolates, in-sets and reconstructions; quirk usage |
| `*.coverage.xml` | rebuilt as the annotated per-MEL, per-language report; root `<mel_analysis>` |
| `*.mel_lexicon.xml` | new: the annotated MEL lexicon |
| `*.fuzzy_cov.xml` | new: fuzzy rule usage counts |
| `*.compare.xml` | run-to-run comparison, rendered through the new `compare2html.xsl` |

The one stylesheet-facing change that matters for anyone with their own tooling: the coverage and MEL-lexicon reports now use the root element `<mel_analysis>`.

---

## 5. REgtk

Changes are small (+62 / −19 lines):

- the footer shows project, ToC, MEL, fuzzy and the upstream specification;
- `context_match_type` and `spec` support, with the spec shown as a literal or `U+nnnn`;
- a fix to the rendering of the set diff;
- adaptation to the one-table-per-run MEL change (the table is rebuilt at each run because glosses can be edited in the widgets).

REgtk is not covered by the automated tests.

---

## 6. REwww

**New panes**

- **Research**: parameters (with fuzzy embedded) on top, stats alongside, and sets full width below, so one run can be studied without switching tabs.
- **Interactive**: runs the upstream process on a set of reflexes and glosses you supply, using the settings of a completed run, and shows the parse as a table, including why a form fails at every depth. Ids elsewhere in the app are clickable and fill it in. Endpoints: `/api/interactive_run`, `/api/interactive_langs/<run_id>`, `/api/run/<run_id>/set_forms`.

**Reworked panes** (all present in 2.0.0)

- **Sets:** tabular and paragraph views; gloss show/hide; isolates and failures load on demand and display their failure reasons (new stylesheets `isolates2html.xsl`, `failures2html.xsl`, `sets-isolates-failures.xsl`).
- **Coverage** and the annotated **MEL** view (section 2.6).
- **Compare:** set-level diff of two runs, rendered through the new `compare2html.xsl`, with totals.
- **Lexicons:** one pane per language (`/api/lexicon_langs/<run_id>`).
- **Parameters, MEL, Fuzzy:** view, Freq and edit modes. The ToC editor now handles rules and quirks, and the stats view reports quirk usage (`3e3da5d`). The Fuzzy tab shows usage counts.
- **Projects:** run history, load and delete a previous run, project reordering, and a persisted run log.

**Tab bar.** The panes are now in two groups with a spacer between them: Projects, Research, Interactive, Coverage, Compare, Stats | Parameters, Sets, Lexicons, MEL, Fuzzy, Log (Compare and the conditional tabs appear only when they apply).

`REwww/README.md` has not yet caught up (section 10).

---

## 7. Tests, packaging, deployment

**Tests.** A pytest suite under `tests/` (configured in `pytest.ini` and `pyproject.toml`) covers the core modules (`test_re_core.py`: spec parsing, syllable canon, ToC reading, correspondence partitioning, MEL homophone filtering, `xml:lang`), the Flask routes against an isolated run log (`test_rewww_routes.py`), and XSLT rendering (`test_xslt.py`, including the `xml:lang` rendering). Run it with `python3 -m pytest tests/`. A `slow` marker is reserved for full reconstructions. REgtk is not covered.

**Dependencies.** `nltk` is now in both `requirements.txt` files. Its corpora are a separate download: `python3 -m nltk.downloader stopwords wordnet omw-1.4` (documented in `src/README.md` and `REwww/README.md`, and added to `installer/setup-packages.sh` for Windows).

**mod_wsgi.** `app.wsgi` predates rev2. It now also sets `NLTK_DATA` explicitly, next to `PATH`, because a daemon process spawned by Apache does not reliably resolve `$HOME` even when it runs as the intended user. `src/README.md` has a short "Deploying under Apache/mod_wsgi" section.

**Per-machine files.** `projects.toml` is no longer tracked (`1cdb019`); copy `projects.toml.example` and edit the paths. The run log (`runs.toml`) is likewise local.

**Versioning.** `pyproject.toml` configures commitizen (semver, `scm` provider, `VERSION` and `CHANGELOG.md`). Existing tags: `2.0.0` (on `main`) and `2.0.1-rc1` (on the rev2 line).

---

## 8. The TGTM94SETS project

Location: `RE-Tamangish-files/TGTM94SETS` (data repo).

**Lexicons** (`TGTM.<lg>.data.xml`): 8 languages, 3,074 entries, none carrying `<ngl>`.

| lg | entries | fuzzied (2026-10-15 run) | no parse |
|---|---:|---:|---:|
| gha | 401 | 11 | 0 |
| mar | 279 | 263 | 7 |
| pra | 277 | 89 | 0 |
| ris | 619 | 10 | 1 |
| sahu | 462 | **0** | 5 |
| syang | 238 | 214 | 4 |
| tag | 383 | 76 | 1 |
| tuk | 415 | 27 | 0 |
| **total** | **3,074** | **690** | **18** |

**Tables of correspondences.** `TGTM94SETS.C794-rev1.correspondences.xml` (the table used by recent runs): 209 correspondences, 5 classes, no rules, no quirks, `context_match_type="glyphs"`. Siblings: `C794` (209 correspondences, no rules) and `C794DEM` (adds 10 rules). *The `-rev1` here is revision 1 of the table and has nothing to do with the code line "rev1".*

**Fuzzy** (`TGTM.fuzzy.fuz.xml`): 104 classes covering 259 source strings, by language: syang 35, mar 33, pra 12, tag 8, tuk 7, gha 5, ris 3, sah 1 (see the issue below).

**MELs.**

| file | MELs | glosses | `xml:lang` |
|---|---:|---:|---:|
| `TGTM.hand.mel.xml` | 673 | 2,502 | 0 |
| `TGTM94SETS.clics.mel.xml` | 2,132 | 2,632 | 0 |
| `TGTM94SETS.wordnet.mel.xml` | 2,081 | 5,018 | 0 |

(The `xml:lang`-tagged MELs are in the separate `TGTM` project, e.g. `TGTM.hand-extended-v4.mel.xml`.)

**Legacy sets.** `SETS0111-SRT` is a plain-text list of sets from the earlier, pre-rev2 work: a numbered line with the proto-form(s) and reconstruction number(s), followed by one tab-indented line per reflex (language, form, gloss). `generate_sets.sh` converts it with a chain of perl substitutions into the same sets XML the engine writes (`SETS0111-SRT.sets.xml`). The counts below come from the converted XML, and the number of set headings and reflex lines in the raw text file agrees with them (1,015 and 3,655).

| measure | value |
|---|---:|
| sets | 1,015 |
| sets with more than one proto-form (`<multi>`) | 335 (1,229 proto-forms in those sets) |
| distinct proto-form strings | 1,391 |
| reflexes in sets | 3,655 |
| reflexes per set | 2 to 12, mean 3.6 |
| languages per set | 2 to 8, mean 3.4 |

By language, reflexes in sets: ris 638, tag 545, sahu 491, tuk 488, gha 472, mar 383, pra 325, syang 313. Sets by size: 2 reflexes, 379; 3, 235; 4, 152; 5, 84; 6, 72; 7, 40; 8, 34; 9, 12; and a few larger ones, up to 12.

- Every set has at least 2 reflexes, so the file records sets only: there are no isolates or failures to compare with the engine's counts.
- For scale, the latest rev2 run (below) has 1,016 sets, 38 isolates and 18 failures. The two set counts are close, but this is a comparison of totals, not a check that the sets agree.
- The script renames the language `pra` to `man` in the XML (and in its `<languages>` list), while the reflex ids keep the `pra.` prefix and the TGTM94SETS lexicon is `pra`. Anything that compares the legacy sets with an engine run by language code will need to map `man` back to `pra`.
- The header's `<createdat>` (2019-09-01) is hard-coded in `generate_sets.sh`; it is not the date of the conversion.

**Runs.** The `runs/` folder holds 29 completed runs (2026-06-07 to 2026-10-15, each with `sets.xml`, statistics and log), 31 outputs from the Interactive pane, and 5 compare reports. The runs recorded in the local run log, all with `C794-rev1`, the hand MEL, the fuzzy file and glyph matching:

| run | sets | isolates | failures |
|---|---:|---:|---:|
| 2026-07-13 (five runs while tuning) | 1,018–1,024 | 39–41 | 19 |
| 2026-08-16 | 1,016 | 38 | 19 |
| 2026-10-15 (latest) | 1,016 | 38 | 18 |

**Data issues found.**

- **`sah` vs `sahu`.** The fuzzy file has `<item dial="sah" to="ui"><from>wi</from></item>`, but the language is `sahu`. Rules match on the exact language code, so this rule can never fire: the fuzzy-coverage report shows `uses="0"` for it, and `sahu` is the only language with no fuzzied forms. Almost certainly a typo for `sahu`.
- **Uncommitted edits.** In the data repo's working tree, the TGTM94SETS fuzzy file, hand MEL and the `C794` and `C794-rev1` tables have uncommitted modifications (and `TGTM94SETS.master.parameters.xml` is deleted), so the files recent runs used are not all in a commit.

---

## 9. Merge plan

1. **Merge `rev2-compare-rework` into `rev2`.** `rev2` is an ancestor of `rev2-compare-rework` (it is `rev2` plus 24 commits), so this is a fast-forward.
2. **`rev2` becomes the branch merged upstream into `main`**, as `rev1` was (PR #6, tag 2.0.0). `main` (`e3527a2`) is an ancestor of `rev2`, so no conflicts are possible; a trial merge (`git merge-tree`) reports clean for all three legs: `main` ← `rev2-compare-rework`, `rev2` ← `rev2-compare-rework`, and `main` ← `rev2`. It is a large merge (85 commits), but `main` then carries rev1 and rev2 as two successive merges.
3. **A new branch and/or release tag follows.** Tag `2.0.1-rc1` already marks a point on the rev2 line. The release number is still to be decided, as is whether the currently untracked `VERSION` file (it reads `2.0.1-rc1`, and `pyproject.toml` lists it as a commitizen version file) will be tracked.

---

## 10. Known issues and open items

1. **Speed.** About 2.5–3× slower on identical input, from always-on failure tracing (section 3.3). Not significant yet.
2. **Language not passed to matching.** Per-gloss `xml:lang` is read and displayed but not yet used when matching; matching uses the English + French union (section 2.4).
3. **`sah` / `sahu`.** One fuzzy rule is dead (section 8).
4. **Data repo state.** Recent TGTM94SETS edits are uncommitted (section 8).
5. **`REwww/README.md`** describes only the original tabs (Projects, Log, Sets, Stats, Parameters, Lexicons, MEL, Fuzzy). It does not mention the Research, Interactive, Coverage or Compare panes, nor the endpoints `/api/interactive_run`, `/api/interactive_langs/<run_id>`, `/api/run/<run_id>/set_forms`, `/api/lexicon_langs/<run_id>`, `/api/history/<project>`, `/api/load_run`, `/api/compare_runs` and `/api/delete_run`.
6. **French and phrasal verbs.** Phrasal-verb detection is English only (no French particle list); French support verbs are handled as stopwords and as a trailing-position strip, and `_strip_particles` still strips only English `to` and `be`.
7. **Derivation noise.** The representative derivation printed for a set varies by run (section 3.2), as it did in 2.0.0.
8. **Release number and `VERSION`** (section 9).
9. **REgtk** has no automated tests.

---

## Appendix: reproducing the 2.0.0 vs rev2 comparison

```bash
# export both trees (no repo changes)
mkdir -p /tmp/rev1 /tmp/rev2
git archive main                | tar -x -C /tmp/rev1      # 2.0.0
git archive rev2-compare-rework | tar -x -C /tmp/rev2

# two setup differences between the exports
cp /tmp/rev2/projects.toml.example /tmp/rev2/projects.toml   # not tracked on rev2
cp /tmp/rev1/projects/POLYNESIAN/POLYNESIAN.correspondences.xml \
   /tmp/rev1/projects/POLYNESIAN/POLYNESIAN.standard.correspondences.xml   # renamed on rev2

# the same invocation on both (no --mel, no fuzzy)
for t in rev1 rev2; do
  ( cd /tmp/$t/src && python3 REcli.py upstream SLAVIC -t standard --run eq )
done
# ROMANCE needs the tree:  -u "PIWR: PWR, it, scn; PWR: PIR, fr; PIR: es, pt, oldpt;"
```

Outputs land in `projects/<P>/` on 2.0.0 and `projects/<P>/runs/` on rev2. Compare the `keys.csv` files, normalizing Unicode and ignoring the derivation label that intermediate-level rows carry:

```python
import re, unicodedata

def rows(path):
    lines = open(path, encoding='utf-8').read().split('\n')
    cut = lines.index('***failures')
    nfc = lambda s: unicodedata.normalize('NFC', s)
    keep = [nfc(l) for l in lines[1:cut] if l]
    # intermediate-level rows carry a derivation label that varies run to run
    return sorted(re.sub(r' = [^\t]*', '', l) if l.startswith(('PWR ', 'PIR ')) else l
                  for l in keep)

print(rows('/tmp/rev1/projects/SLAVIC/SLAVIC.eq.keys.csv') ==
      rows('/tmp/rev2/projects/SLAVIC/runs/SLAVIC.eq.keys.csv'))
```

To compare sets, isolates and failures, parse each `sets.xml` and compare the multiset of reflexes per `<set>` (ignoring the printed `<rcn>`), and the `<rfx>` lists under `isolates` and `failures`.
