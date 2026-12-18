"""REwww/routes.py – Flask Blueprint: all HTTP route handlers."""

import copy
import glob as _glob
import html as _html
import os
import re as _re
import sys
import threading
import time
import traceback
import uuid
from types import SimpleNamespace

import lxml.etree as ET
from flask import (Blueprint, abort, jsonify, render_template,
                   request, Response)

import browse
import browse_diff
import parse_failures
import xslt
import projects as proj_module
import runlog
import run_compare
import serialize
from utils import find_candidates, resolve_file, spec_display, spec_for_storage
import presets

from version import get_version

bp = Blueprint('main', __name__)


@bp.app_context_processor
def _inject_version():
    """Make {{ re_version }} available to every template (used in the footer)."""
    return {'re_version': get_version()}

# ── In-memory run store  { run_id -> run_info dict } ──────────────────────────
_runs: dict = {}
_runs_lock  = threading.Lock()


def _new_run_id() -> str:
    """A short random run id: 8 hex digits (about 4 billion values), enough
    for the runs one install makes. It appears in every API URL, so it is kept
    short. A value already used by a live run or by the history (runs.toml) is
    never reused. Only this format is supported: runs saved with the old
    full-UUID ids are not a concern."""
    while True:
        rid = uuid.uuid4().hex[:8]
        with _runs_lock:
            taken = rid in _runs
        if not taken and runlog.get_run(rid) is None:
            return rid


# ── PROJECTS_TOML path (set by app.py after import) ───────────────────────────
PROJECTS_TOML: str = ''


# ── Presets (see src/presets.py) ─────────────────────────────────────────────
# A preset is a run setup saved in the project (PROJECT.<name>.preset.toml):
# the table or tree of proto-languages, which languages, which lexicons. The
# Projects pane chooses one per project; a run only reads it, never writes it.

def _preset_summary(setup):
    """One line saying what a preset reconstructs (the dropdown's tooltip)."""
    parts = []
    if setup.tree:
        parts.append(setup.upstream_text())
    elif setup.table:
        parts.append(f'table {setup.table}')
    if setup.languages is not None:
        parts.append('languages: ' + ', '.join(setup.languages))
    if setup.lexicons:
        parts.append('lexicons: ' + ', '.join(f'{lg}={f}' for lg, f in setup.lexicons.items()))
    if setup.columns:
        parts.append('columns: ' + ', '.join(f'{lg}\u2192{src}' for lg, src in setup.columns.items()))
    return '; '.join(parts)


def _project_presets(path, name):
    """[{name, summary}] for the presets of a project, by name; a preset that
    cannot be read is listed with its error, so it is not silently missing."""
    out = []
    try:
        names = presets.preset_names(path, name)
    except Exception:
        return out
    for preset in names:
        try:
            setup = presets.read_preset(path, name, preset)
            out.append({'name': preset, 'summary': _preset_summary(setup),
                        # a run with it ignores the Recon choice
                        'fixes_table': bool(setup.table or setup.tree)})
        except Exception as exc:
            out.append({'name': preset, 'error': str(exc)})
    return out


def _setup_languages(setup_dict):
    """The languages a saved setup runs, in its tree's order ([] for no tree)."""
    tree = (setup_dict or {}).get('tree') or {}
    seen, ordered = set(), []
    for daughters in tree.values():
        for lg in daughters:
            if lg not in tree and lg not in seen:
                seen.add(lg)
                ordered.append(lg)
    return ordered


def _run_settings(read, project_path, project, params):
    """The settings of a run, as its saved parameters say: the table (recon),
    MEL and fuzzy file, and the setup a preset gave it."""
    setup = presets.RunSetup.from_dict(params.get('setup') or {})
    return read.read_settings(project_path, project, params.get('recon') or None,
                              mel_token=params.get('mel') or None,
                              fuzzy_token=params.get('fuzzy') or None,
                              setup=setup)


# ── Fuzzy annotation for ToC views ───────────────────────────────────────────

def _annotate_fuzzy(tree, fuzzy_path, fuzzy_cov_path=None):
    """Append <fuzz lang=… from=… to=… count=…/> children to matching <corr>
    elements in an lxml correspondence tree.

    Uses the coverage file (which carries actual usage counts per <from> rule)
    when available; falls back to the raw fuzzy file with count=0 for all rules.
    Both used (count>0) and defined-but-unused (count=0) rules are annotated so
    the XSLT can render distinct indicators for each.
    """
    # Choose source
    src = (fuzzy_cov_path if fuzzy_cov_path and os.path.isfile(fuzzy_cov_path)
           else fuzzy_path)
    if not src or not os.path.isfile(src):
        return tree

    try:
        fuz_root = ET.parse(src).getroot()
    except Exception:
        return tree

    # Build index: (lang, to_str) → {from_str: count}
    groups: dict = {}
    for item in fuz_root.iterfind('item'):
        lang   = item.get('dial', '')
        to_str = item.get('to',   '')
        if not lang or not to_str:
            continue
        for from_el in item.iterfind('from'):
            from_str = (from_el.text or '').strip()
            count    = int(from_el.get('uses', '0'))
            if from_str:
                groups.setdefault((lang, to_str), {})[from_str] = count

    if not groups:
        return tree

    # Annotate each <modern> element with <fuzz from count/> children —
    # one per from-form that maps to any of the cell's <seg> values.
    root = tree.getroot()
    for corr in root.iterfind('corr'):
        for modern in corr.iterfind('modern'):
            lang  = modern.get('dialecte', '')
            added: set = set()   # from_strs already appended to this <modern>
            for seg in modern.iterfind('seg'):
                to_str = (seg.text or '').strip()
                entries = groups.get((lang, to_str), {})
                # used (count>0) first, then unused, each group alphabetically
                for from_str, count in sorted(entries.items(),
                                              key=lambda kv: (0 if kv[1] > 0 else 1, kv[0])):
                    if from_str not in added:
                        added.add(from_str)
                        fuzz_el = ET.SubElement(modern, 'fuzz')
                        fuzz_el.set('to',    to_str)    # which seg this maps from
                        fuzz_el.set('from',  from_str)
                        fuzz_el.set('count', str(count))
    return tree


# ── Interactive process-pane HTML builder ────────────────────────────────────

def _reason_kinds(failure):
    """{reason: its kind} of every place of failure (a form's failure_whys,
    parse_failures.Failure; None: none known), the kind as sets.xml names it
    (parse_failures.kind_name), which the CSS class of its badge is."""
    if failure is None:
        return {}
    return {why.reason: parse_failures.kind_name(why)
            for whys in failure.every.values() for why in whys}


def _reason_class(kinds, reason):
    """The CSS class of reason's badge: fail-<its kind> (kinds: _reason_kinds)."""
    kind = kinds.get(reason) or ('more' if reason.startswith('…') else 'other')
    return f'fail-{kind}'


def _parse_steps_str(steps_str):
    """Parse a steps string like  'char1' c4 + 'char2' c146  into [(char, corrId), …].

    Returns a list (possibly empty) or None if the format is unrecognised.
    """
    if not steps_str:
        return []
    result = []
    for part in steps_str.split(' + '):
        part = part.strip()
        if part in ("''", '""', ''):
            continue
        m = _re.match(r"^'(.+)'\s+(c\d+)$", part)
        if m:
            result.append((m.group(1), m.group(2)))
        else:
            return None   # unrecognised
    return result


def _render_parse_success_tree(parse_rows, esc):
    """Render successful parses as a parse-tree table.

    parse_rows – list of (rcn, proto, syll, steps_list) where steps_list
                 is [(char, corrId), …] or [] when step data is absent.

    Columns = one per parse position, then proto and syll.
    Common prefixes are dimmed so branching points stand out.
    Returns an HTML string or '' when nothing can be rendered.
    """
    structured = []
    for rcn, proto, syll, steps in parse_rows:
        if steps is None:
            steps = []
        structured.append(dict(steps=steps, proto=proto, syll=syll, rcn=rcn))

    if not structured:
        return ''

    # Sort by step path so shared prefixes are adjacent
    structured.sort(key=lambda r: tuple(r['steps']))

    max_cols = max((len(r['steps']) for r in structured), default=0)
    if max_cols == 0:
        return ''

    html = [
        '<table class="table table-sm table-bordered process-tree-table">',
        '<thead class="thead-light"><tr>',
    ]
    for col in range(max_cols):
        html.append(f'<th class="process-tree-pos-hdr">pos&nbsp;{col}</th>')
    html.append('<th style="font-size:.72em">proto</th>')
    html.append('<th style="font-size:.72em">syll</th>')
    html.append('</tr></thead><tbody>')

    prev_steps = []
    for r in structured:
        cur_steps = r['steps']
        html.append('<tr>')
        for col in range(max_cols):
            if col < len(cur_steps):
                char, cid = cur_steps[col]
                shared = (
                    col < len(prev_steps) and
                    prev_steps[col] == cur_steps[col] and
                    prev_steps[:col] == cur_steps[:col]
                )
                if shared:
                    html.append(
                        f'<td class="process-tree-shared">'
                        f'<code>{esc(char)}</code> {esc(cid)}'
                        f'</td>'
                    )
                else:
                    html.append(
                        f'<td class="process-tree-step">'
                        f'<code>{esc(char)}</code>'
                        f' <a class="rcn-link" href="#"'
                        f' data-corr-id="{esc(cid)}">{esc(cid)}</a>'
                        f'</td>'
                    )
            else:
                html.append('<td></td>')

        html.append(f'<td style="font-size:.82em">*{esc(r["proto"])}</td>')
        if r['syll']:
            html.append(
                f'<td><span class="badge badge-secondary"'
                f' style="font-size:.7em">{esc(r["syll"])}</span></td>'
            )
        else:
            html.append('<td></td>')
        html.append('</tr>')
        prev_steps = cur_steps

    html.append('</tbody></table>')
    return '\n'.join(html)


def _render_tree_table(depth_reasons, esc, failure=None):
    """Build an HTML parse-tree table from all-depths failure data.

    Layout: one column per parse position (0 … max_depth), spreading left
    to right; one row per unique parse path.  The failing element is
    highlighted; cells that repeat the same prefix as the row above are
    shown in muted grey so the branching point is visually obvious.

    A reason is a tree row if it says something of the path it took
    (parse_failures.Why.says, from failure, the form's failure_whys): the
    path's steps, then the rows refused there with the text they would read
    (none if the word cannot end there). Other reasons (syllable canon,
    Panini, not found, etc.) are appended as full-width spanning rows
    below the tree rows.

    Returns an HTML string, or '' if there is nothing to render.
    """
    if not depth_reasons:
        return ''

    whys_of = {}       # reason -> the Whys it is told for
    for whys in (failure.every.values() if failure is not None else ()):
        for why in whys:
            whys_of.setdefault(why.reason, []).append(why)
    kinds = _reason_kinds(failure)

    parsed_rows = []   # structured context / word-final paths
    raw_rows    = []   # everything else (syllable, not-found, etc.)

    for pos in sorted(depth_reasons.keys()):
        for msg in depth_reasons[pos]:
            whys = whys_of.get(msg, [])
            if whys and whys[0].says:
                why = whys[0]
                refused = not why.at_end
                parsed_rows.append(dict(
                    pos=pos, raw=msg, steps=list(why.path), desc=why.says,
                    failing_ids=(list(dict.fromkeys(id_ for w in whys for id_, _ in w.rows))
                                 if refused else []),
                    failing_char=failure.text[why.start:why.end] if refused else None))
            else:
                raw_rows.append(dict(pos=pos, raw=msg))

    if not parsed_rows and not raw_rows:
        return ''

    # Sort parsed rows so paths with a common prefix appear adjacent,
    # producing a visually coherent left-to-right tree.
    parsed_rows.sort(key=lambda r: tuple(r['steps']))

    # Number of position columns = deepest path + 1 (for the failing column)
    max_cols = max(
        (len(r['steps']) + (1 if r['failing_ids'] or r['failing_char'] is not None else 0)
         for r in parsed_rows),
        default=0,
    )
    if max_cols == 0 and not raw_rows:
        return ''
    max_cols = max(max_cols, 1)

    html = [
        '<table class="table table-sm table-bordered process-tree-table">',
        '<thead class="thead-light"><tr>',
    ]
    for col in range(max_cols):
        html.append(
            f'<th class="process-tree-pos-hdr">pos&nbsp;{col}</th>'
        )
    html.append('<th style="font-size:.72em">Reason</th>')
    html.append('</tr></thead><tbody>')

    prev_steps = []
    for r in parsed_rows:
        cur_steps = r['steps']
        html.append('<tr>')

        for col in range(max_cols):
            if col < len(cur_steps):
                char, cid = cur_steps[col]
                # Dim the cell when this step is the same as the row above
                # AND the entire prefix up to col is identical (= shared path).
                shared = (
                    col < len(prev_steps) and
                    prev_steps[col] == cur_steps[col] and
                    prev_steps[:col] == cur_steps[:col]
                )
                if shared:
                    html.append(
                        f'<td class="process-tree-shared">'
                        f'<code>{esc(char)}</code>'
                        f' {esc(cid)}'
                        f'</td>'
                    )
                else:
                    html.append(
                        f'<td class="process-tree-step">'
                        f'<code>{esc(char)}</code>'
                        f' <a class="rcn-link" href="#"'
                        f' data-corr-id="{esc(cid)}">{esc(cid)}</a>'
                        f'</td>'
                    )

            elif col == len(cur_steps) and (r['failing_ids'] or
                                             r['failing_char'] is not None):
                # The failing element at this position
                ids_html = ', '.join(
                    f'<a class="rcn-link" href="#"'
                    f' data-corr-id="{esc(c)}">{esc(c)}</a>'
                    for c in r['failing_ids']
                )
                char_part = (f'&nbsp;<code>{esc(r["failing_char"])}</code>'
                             if r['failing_char'] else '')
                html.append(
                    f'<td class="process-tree-fail">'
                    f'{ids_html}{char_part}</td>'
                )
            else:
                html.append('<td></td>')

        cls = _reason_class(kinds, r['raw'])
        html.append(
            f'<td><span class="iso-badge iso-fail-reason {cls}"'
            f' style="font-size:.78em;white-space:normal">'
            f'{esc(r["desc"])}</span></td>'
        )
        html.append('</tr>')
        prev_steps = cur_steps

    # Flat rows for unstructured messages (syllable canon, Panini, etc.)
    for r in raw_rows:
        cls = _reason_class(kinds, r['raw'])
        html.append(
            f'<tr><td colspan="{max_cols + 1}">'
            f'<span class="iso-badge iso-fail-reason {cls}">'
            f'{esc(r["raw"])}</span></td></tr>'
        )

    html.append('</tbody></table>')
    return '\n'.join(html)


def _build_process_html(debug_notes, notes, failed_parses=None):
    """Build HTML for the Interactive Process pane.

    debug_notes / notes come from B.statistics.
    failed_parses is B.failures (list of ModernForm objects with .failure_reasons).
    Failure reasons are shown as a depth-grouped table beneath each failed form.
    """
    import html as _html
    esc = _html.escape

    # (language, glyphs) → all-depths {pos: [reasons]} for the full tree table.
    # Falls back to the deepest-only flat list when all_failure_reasons is absent.
    # The facts the reasons tell (parse_failures.Failure) draw the tree.
    # What is said of a failed form (its <why>, as the Failures tab says it)
    # goes over the tree.
    all_fail_map  = {}
    flat_fail_map = {}
    whys_map      = {}
    why_map       = {}
    for form in (failed_parses or []):
        key = (form.language, form.glyphs)
        if key not in all_fail_map:
            all_fail_map[key]  = getattr(form, 'all_failure_reasons', None) or {}
            flat_fail_map[key] = form.failure_reasons or []
            whys_map[key]      = getattr(form, 'failure_whys', None)
            why_map[key]       = serialize.why_element(form)

    def why_html(why, part):
        return xslt.xml_to_html_from_tree(ET.ElementTree(why), 'why2html.xsl',
                                          {'part': part}).strip()

    n_parsing = sum(1 for n in debug_notes if n.startswith('!Parsing '))
    parts = ['<div class="interactive-process-body">']
    if not n_parsing:
        parts.append('<p class="text-warning small">No per-form debug notes collected.</p>')

    # Mutable state accumulated across notes
    cur = {'lang': None, 'glyphs': None, 'gloss': None, 'parses': []}

    def flush():
        if cur['lang'] is None:
            return
        why = None if cur['parses'] else why_map.get((cur['lang'], cur['glyphs']))
        marked = why is not None and why.find('form[@of]') is not None
        label = (f'<strong>{esc(cur["lang"])}</strong> '
                 + (why_html(why, 'form') if marked else esc(cur["glyphs"])))
        if cur['gloss']:
            label += f' <em class="text-secondary">{esc(cur["gloss"])}</em>'
        parts.append(
            f'<div class="process-form-block">'
            f'<div class="process-form-label">{label}</div>'
        )
        if cur['parses']:
            # Separate successful parses (with step data) from failed attempts
            success_rows = [(rcn, proto, syll, steps)
                            for (rcn, proto, syll, success, steps) in cur['parses']
                            if success]
            failed_rows  = [(rcn, proto, syll)
                            for (rcn, proto, syll, success, steps) in cur['parses']
                            if not success]
            tree_html = _render_parse_success_tree(success_rows, esc)
            if tree_html:
                parts.append(tree_html)
            else:
                # Fallback: flat table (no step data available)
                parts.append(
                    '<table class="table table-sm table-bordered process-parse-table">'
                    '<thead class="thead-light"><tr>'
                    '<th style="width:30%">Reflex</th>'
                    '<th style="width:40%">rcn</th>'
                    '<th>Reconstruction</th>'
                    '</tr></thead><tbody>'
                )
                for (rcn, proto, syll, _steps) in success_rows:
                    recon = f'*{esc(proto)}'
                    if syll:
                        recon += (f' <span class="badge badge-secondary"'
                                  f' style="font-size:.7em">{esc(syll)}</span>')
                    parts.append(
                        f'<tr>'
                        f'<td>{esc(cur["glyphs"])}</td>'
                        f'<td><code style="font-size:.85em">{esc(rcn)}</code></td>'
                        f'<td>{recon}</td>'
                        f'</tr>'
                    )
                parts.append('</tbody></table>')
            # Failed attempts (xx notes) below the success tree, if any
            if failed_rows:
                parts.append(
                    '<table class="table table-sm table-bordered process-parse-table'
                    ' text-muted" style="margin-top:.25rem">'
                    '<thead class="thead-light"><tr>'
                    '<th colspan="3" style="font-size:.75em">Attempted but failed</th>'
                    '</tr><tr>'
                    '<th style="width:30%">Reflex</th>'
                    '<th style="width:40%">rcn</th>'
                    '<th>proto</th>'
                    '</tr></thead><tbody>'
                )
                for (rcn, proto, syll) in failed_rows:
                    recon = f'{esc(proto)}'
                    if syll:
                        recon += (f' <span class="badge badge-secondary"'
                                  f' style="font-size:.7em">{esc(syll)}</span>')
                    parts.append(
                        f'<tr>'
                        f'<td>{esc(cur["glyphs"])}</td>'
                        f'<td><code style="font-size:.85em">{esc(rcn)}</code></td>'
                        f'<td>{recon}</td>'
                        f'</tr>'
                    )
                parts.append('</tbody></table>')
        else:
            # No parses — render the parse-tree table.
            key        = (cur['lang'], cur['glyphs'])
            all_depths = all_fail_map.get(key, {})
            flat       = flat_fail_map.get(key, [])
            # Prefer the rich all-depths data; fall back to the deepest-only list
            reasons_by_depth = all_depths or ({0: flat} if flat else {})
            if why is not None:
                parts.append(why_html(why, 'explanation'))
            tree_html = _render_tree_table(reasons_by_depth, esc, whys_map.get(key))
            if tree_html:
                parts.append(tree_html)
            elif reasons_by_depth:
                # Fallback: simple flat list when tree rendering produces nothing
                parts.append(
                    '<table class="table table-sm table-bordered process-parse-table">'
                    '<thead class="thead-light"><tr><th>Reason</th></tr></thead><tbody>'
                )
                kinds = _reason_kinds(whys_map.get(key))
                for pos in sorted(reasons_by_depth.keys(), reverse=True):
                    for r in reasons_by_depth[pos]:
                        cls = _reason_class(kinds, r)
                        parts.append(
                            f'<tr><td>'
                            f'<span class="iso-badge iso-fail-reason {cls}">{esc(r)}</span>'
                            f'</td></tr>'
                        )
                parts.append('</tbody></table>')
        parts.append('</div>')
        cur['lang'] = None
        cur['parses'] = []

    for note in debug_notes:
        if note.startswith('!Parsing '):
            flush()
            form_str = note[len('!Parsing '):]
            if form_str.endswith('...'):
                form_str = form_str[:-3]
            tab_parts   = form_str.split('\t')
            lang_glyphs = tab_parts[0].strip()
            cur['gloss'] = tab_parts[1].strip() if len(tab_parts) > 1 else ''
            sp = lang_glyphs.find(' ')
            cur['lang']   = lang_glyphs[:sp]   if sp > 0 else lang_glyphs
            cur['glyphs'] = lang_glyphs[sp+1:] if sp > 0 else ''
            cur['parses'] = []

        elif note.startswith(' *'):
            content = note[2:]
            # Steps breakdown appended after a tab: "proto - rcn syll\tstep_str"
            steps_str = None
            if '\t' in content:
                content, steps_str = content.split('\t', 1)
            if ' - ' in content:
                proto, rest = content.split(' - ', 1)
                toks = rest.rsplit(None, 1)
                rcn  = toks[0].strip() if len(toks) == 2 else rest.strip()
                syll = toks[1]          if len(toks) == 2 else ''
                steps = _parse_steps_str(steps_str) if steps_str else []
                cur['parses'].append((rcn, proto, syll, True, steps))

        elif note.startswith(' xx '):
            content = note[4:]
            if ' - ' in content:
                proto, rest = content.split(' - ', 1)
                toks = rest.rsplit(None, 1)
                rcn  = toks[0].strip() if len(toks) == 2 else rest.strip()
                syll = toks[1]          if len(toks) == 2 else ''
                cur['parses'].append((rcn, proto, syll, False, None))

    flush()

    # ── Summary notes ──────────────────────────────────────────────────────────
    if notes:
        parts.append(
            '<hr class="my-2">'
            '<div class="process-summary">'
            '<strong class="small">Summary</strong>'
            '<ul class="list-unstyled small mt-1 mb-0">'
        )
        for n in notes:
            parts.append(f'<li>{esc(n)}</li>')
        parts.append('</ul></div>')

    parts.append('</div>')
    return '\n'.join(parts)


# ── Main page ──────────────────────────────────────────────────────────────────

@bp.route('/')
def index():
    all_projects = proj_module.projects
    project_data = {}
    for name, path in all_projects.items():
        if not os.path.isdir(path):
            continue
        project_data[name] = {
            'path':               path,
            'recons':             find_candidates(path, 'correspondences.xml', name),
            'mels':               find_candidates(path, 'mel.xml', name),
            'fuzzies':            find_candidates(path, 'fuz.xml', name),
            'presets':            _project_presets(path, name),
        }
    history_counts = {name: runlog.count_runs(name) for name in project_data}
    return render_template('index.html',
                           project_data=project_data,
                           history_counts=history_counts)


# ── Project file-list refresh ──────────────────────────────────────────────────

@bp.route('/api/projects')
def api_projects():
    """Return current project file candidates as JSON (used by the Refresh button)."""
    proj_module.projects = proj_module.get_dirs('projects')
    data = {}
    for name, path in proj_module.projects.items():
        if not os.path.isdir(path):
            continue
        data[name] = {
            'path':               path,
            'recons':             find_candidates(path, 'correspondences.xml', name),
            'mels':               find_candidates(path, 'mel.xml', name),
            'fuzzies':            find_candidates(path, 'fuz.xml', name),
            'history_count':      runlog.count_runs(name),
            'presets':            _project_presets(path, name),
        }
    return jsonify(data)


# ── Presets: what the New Preset dialog offers, and saving one ─────────────────

def _clean_setup(data):
    """A RunSetup from the dialog's JSON, empty parts dropped (a preset that
    leaves a part out means "the default": read_preset says what is missing)."""
    def strs(values):
        return [str(v) for v in values or []]

    tree = {str(p): strs(d) for p, d in (data.get('tree') or {}).items() if p}
    tables = {str(k): str(v) for k, v in (data.get('tables') or {}).items() if k and v}
    return presets.RunSetup(
        languages=strs(data['languages']) if data.get('languages') is not None else None,
        lexicons={str(k): str(v) for k, v in (data.get('lexicons') or {}).items() if k and v},
        table=(data.get('table') or None),
        tree=tree or None,
        tables={k: v for k, v in tables.items() if k in tree},
        columns={str(k): str(v) for k, v in (data.get('columns') or {}).items() if k and v})


@bp.route('/api/preset_options/<project>')
def api_preset_options(project):
    """What a preset of the project can be made of: its tables, its languages
    and each language's lexicons (the one named after it first)."""
    if project not in proj_module.projects:
        return jsonify(error=f'Unknown project: {project}'), 404
    path = proj_module.projects[project]
    try:
        lexicons = presets.project_lexicons(path, project)
        # the lexicon named after a language, which a run reads unless a preset says otherwise
        own = {}
        for lg in lexicons:
            f = resolve_file(path, project, lg, '.data.xml')
            own[lg] = os.path.basename(f) if f else None
        return jsonify(languages=list(lexicons), lexicons=lexicons, own=own,
                       tables=sorted(presets.project_tables(path, project)),
                       existing=[p['name'] for p in _project_presets(path, project)])
    except Exception as exc:
        return jsonify(error=str(exc)), 500


def _preset_file(path, project, name):
    """The file of an existing preset of the project, or None."""
    if presets.check_name(name) or name not in presets.preset_names(path, project):
        return None
    return resolve_file(path, project, name, presets.SUFFIX)


def _write_checked(path, project, name, setup, previous=None):
    """Write setup as the preset name and read it back as a run would; if that
    fails, the file is as it was (previous: its bytes; None: there was none).
    Returns the reason, or None if all is well."""
    filename = presets.write_preset(path, project, name, setup)
    try:
        presets.read_preset(path, project, name)
    except Exception as exc:
        if previous is None:
            os.remove(filename)
        else:
            with open(filename, 'wb') as f:
                f.write(previous)
        return str(exc)
    return None


@bp.route('/api/presets/<project>', methods=['POST'])
def api_save_preset(project):
    """Save a new preset, PROJECT.<name>.preset.toml. An existing name is
    refused (PUT changes a preset), and a setup that read_preset rejects is
    not kept."""
    if project not in proj_module.projects:
        return jsonify(error=f'Unknown project: {project}'), 404
    path = proj_module.projects[project]
    body = request.get_json(force=True) or {}
    name = (body.get('name') or '').strip()
    problem = presets.check_name(name)
    if problem:
        return jsonify(error=problem), 400
    if os.path.exists(presets.preset_path(path, project, name)) or name in presets.preset_names(path, project):
        return jsonify(error=f'There is already a preset called {name}.'), 409
    try:
        setup = _clean_setup(body.get('setup') or {})
    except Exception as exc:
        return jsonify(error=f'Could not read the setup: {exc}'), 400
    why = _write_checked(path, project, name, setup)
    if why:
        return jsonify(error=why), 400
    return jsonify(ok=True, name=name, presets=_project_presets(path, project))


@bp.route('/api/presets/<project>/<name>', methods=['GET', 'PUT', 'DELETE'])
def api_preset(project, name):
    """One existing preset: GET its setup (for the dialog), PUT a new setup
    over it (overwritten in place; kept as it was if the new one is invalid),
    DELETE it."""
    if project not in proj_module.projects:
        return jsonify(error=f'Unknown project: {project}'), 404
    path = proj_module.projects[project]
    filename = _preset_file(path, project, name)
    if filename is None:
        return jsonify(error=f'There is no preset called {name}.'), 404

    if request.method == 'GET':
        try:
            setup = presets.read_preset(path, project, name)
        except Exception as exc:
            return jsonify(error=str(exc)), 400
        return jsonify(name=name, setup=setup.as_dict())

    if request.method == 'DELETE':
        os.remove(filename)
        return jsonify(ok=True, presets=_project_presets(path, project))

    # PUT: only a file PROJECT.<name>.preset.toml can be written back in place
    if os.path.abspath(filename) != os.path.abspath(presets.preset_path(path, project, name)):
        return jsonify(error=f'{os.path.basename(filename)} is not named '
                             f'{project}.{name}{presets.SUFFIX}, so it cannot be changed here.'), 409
    body = request.get_json(force=True) or {}
    try:
        setup = _clean_setup(body.get('setup') or {})
    except Exception as exc:
        return jsonify(error=f'Could not read the setup: {exc}'), 400
    with open(filename, 'rb') as f:
        previous = f.read()
    why = _write_checked(path, project, name, setup, previous)
    if why:
        return jsonify(error=why), 400
    return jsonify(ok=True, name=name, presets=_project_presets(path, project))


# ── Start an upstream run ──────────────────────────────────────────────────────

@bp.route('/api/run', methods=['POST'])
def api_run():
    """Start an upstream run.  Returns { run_id, run_name }."""
    import RE, read, serialize, load_hooks, wordwise

    body               = request.get_json(force=True)
    project            = body.get('project')
    recon              = body.get('recon') or None
    mel                = body.get('mel')   or None
    fuzzy              = body.get('fuzzy') or None
    preset             = body.get('preset') or None

    if project not in proj_module.projects:
        return jsonify(error=f'Unknown project: {project}'), 400

    project_path = proj_module.projects[project]

    # A preset says what the run reconstructs: where it names a table or a tree,
    # the Recon choice is ignored (read_settings would otherwise prefer it).
    setup = None
    if preset:
        try:
            setup = presets.read_preset(project_path, project, preset)
        except Exception as exc:
            return jsonify(error=f'Preset {preset}: {exc}'), 400
        if setup.table or setup.tree:
            recon = None
    run_name     = time.strftime('%Y%m%d-%H%M%S')
    run_id       = _new_run_id()

    run_info = {
        'id':       run_id,
        'project':  project,
        'run_name': run_name,
        'status':   'running',
        'log':      [],
        'files':    {},
        'error':    None,
    }
    with _runs_lock:
        _runs[run_id] = run_info

    def do_run():
        log = run_info['log']

        class _Tee:
            def __init__(self, orig):
                self._orig = orig
            def write(self, s):
                if s.strip():
                    log.append(s.rstrip())
                return self._orig.write(s)
            def flush(self):
                self._orig.flush()

        old_stdout = sys.stdout
        sys.stdout = _Tee(old_stdout)
        try:
            runs_dir = os.path.join(project_path, 'runs')
            os.makedirs(runs_dir, exist_ok=True)

            load_hooks.load_hook(project_path)
            settings = read.read_settings(
                project_path, project, recon,
                mel_token=mel, fuzzy_token=fuzzy, setup=setup)

            run_info['run_params'] = {
                'recon': recon, 'mel': mel, 'fuzzy': fuzzy,
                'preset': preset or '', 'setup': setup.as_dict() if setup else {},
            }

            # Attach syllable_canon to settings so it is available for
            # logging and serialize_stats.  ProjectSettings doesn't hold it;
            # we read the upstream-target correspondences file to get it.
            try:
                _recon_path = os.path.join(
                    settings.directory_path,
                    settings.proto_languages[settings.upstream_target])
                _params = read.read_correspondence_file(
                    _recon_path, settings.upstream_target,
                    None, None)
                settings.syllable_canon = _params.syllable_canon
            except Exception:
                pass

            try:
                sc = settings.syllable_canon
                run_info['context_match_type'] = sc.context_match_type
                run_info['spec'] = spec_for_storage(sc)
                print(f'context_match_type: {sc.context_match_type}')
                print(f'spec (supra_segmentals): {run_info["spec"]}')
            except Exception:
                pass

            B = RE.upstream(settings, only_with_mel=True)

            _isolates_dict = RE.extract_isolates(B)
            B.isolates_dict = _isolates_dict
            B.isolates = sorted(
                _isolates_dict.keys(), key=lambda x: x.language)
            B.failures = sorted(
                B.statistics.failed_parses, key=lambda x: x.language)

            # Annotate each isolate form with a human-readable reason string
            # so the serializer can write a <reason> element into sets.xml.
            #
            # Three independent facts are concatenated:
            #
            # 1. Set membership (raw, pre-MEL groupings):
            #    "Found in a set"    — rcn shared by forms from >1 language
            #    "Not found in a set" — rcn is unique to one language
            #
            #    We must include BOTH real-set protoforms (B.forms) AND
            #    singleton protoforms (B.statistics.singleton_support) when
            #    building the raw groupings, because two isolates from
            #    different languages with the same rcn together constitute a
            #    raw set even though MEL filtering left them both as singletons.
            #
            # 2. MEL matching:
            #    "Matched a MEL"  — the form's singleton reconstruction is
            #                       associated with a real MEL (glosses != [])
            #    "No MEL found"   — no MEL entry was matched
            #
            # 3. Semantic exclusion (only when 1 AND 2 are both positive):
            #    "Excluded by semantics" — form was in a raw multi-language
            #    set AND matched a MEL, but the MEL group it fell into had
            #    only one language, so semantics split it off from the set.

            # Build: rcn → set of languages across ALL reconstructions
            # (real sets + singletons = the full raw grouping before MEL).
            _raw_rcn_langs = {}
            for _pf in B.forms:
                _rcn_str = RE.correspondences_as_ids(_pf.correspondences).strip()
                for _af in _pf.attested_support:
                    _raw_rcn_langs.setdefault(_rcn_str, set()).add(_af.language)
            for (_corr, _sf, _att, _mel) in B.statistics.singleton_support:
                if isinstance(_corr, wordwise.Phrase):
                    # a phrase's readings kept word by word: those another
                    # language has too are reconstructions of their own
                    continue
                _rcn_str = RE.correspondences_as_ids(_corr).strip()
                for _af in _att:
                    _raw_rcn_langs.setdefault(_rcn_str, set()).add(_af.language)

            for _form, _proto_forms in _isolates_dict.items():
                _reasons = []
                _has_mel = any(
                    pf.mel and getattr(pf.mel, 'glosses', None)
                    for pf in _proto_forms)
                _found_in_set = bool(_proto_forms) and any(
                    len(_raw_rcn_langs.get(
                        RE.correspondences_as_ids(pf.correspondences).strip(),
                        set())) > 1
                    for pf in _proto_forms)

                # 1. Set membership
                _reasons.append('Found in a set' if _found_in_set
                                 else 'Not found in a set')
                # 2. MEL matching
                _reasons.append('Matched a MEL' if _has_mel
                                 else 'No MEL found')
                # 3. Semantic exclusion (only when both 1 and 2 hold)
                if _found_in_set and _has_mel:
                    _reasons.append('Excluded by semantics')

                _form._isolate_reason = ', '.join(_reasons)

            sets_xml = os.path.join(
                runs_dir, f'{project}.{run_name}.sets.xml')
            intermediate_pls = [pl for pl in settings.proto_languages if pl != settings.upstream_target]
            all_languages = intermediate_pls + list(settings.attested.keys())
            B.mel_used = getattr(settings, 'mel_filename', None) is not None
            RE.dump_xml_sets(
                B, all_languages,
                sets_xml, True)

            # Unique cognate sets = deduplicated by supporting_forms, matching
            # what create_xml_sets actually writes (merging multi-reconstruction sets).
            unique_sfs  = {pf.supporting_forms for pf in B.forms}
            unique_sets = len(unique_sfs)
            total_reflexes = sum(len(sf) for sf in unique_sfs)
            B.statistics.add_stat('isolates', len(B.isolates))
            B.statistics.add_stat('failure',  len(B.failures))
            B.statistics.add_stat('sets',     unique_sets)
            B.statistics.add_stat('reflexes', total_reflexes)

            # Enrich per-language stats with isolates and in-sets counts.
            # Build fast lookup dicts before touching language_stats.
            _iso_by_lang = {}
            for _f in B.isolates:
                _iso_by_lang[_f.language] = _iso_by_lang.get(_f.language, 0) + 1
            _in_sets_by_lang = {}
            for _sf in unique_sfs:
                for _f in _sf:
                    _in_sets_by_lang[_f.language] = _in_sets_by_lang.get(_f.language, 0) + 1
            for _lang, _ls in B.statistics.language_stats.items():
                _iso  = _iso_by_lang.get(_lang, 0)
                _in_s = _in_sets_by_lang.get(_lang, 0)
                # Rebuild in desired column order: forms | failures | isolates | in_sets | reconstructions
                B.statistics.language_stats[_lang] = {
                    'forms':           _ls.get('forms', 0),
                    'no_parses':       _ls.get('no_parses', 0),
                    'isolates':        _iso,
                    'in_sets':         _in_s,
                    'reconstructions': _ls.get('reconstructions', 0),
                }

            stats_xml = os.path.join(
                runs_dir,
                f'{project}.{run_name}.upstream.statistics.xml')

            args_ns = SimpleNamespace(
                run=run_name, project=project, project_path=project_path,
                recon=recon, mel=mel, fuzzy=fuzzy, preset=preset,
                only_with_mel=True)
            serialize.serialize_stats(
                B.statistics, settings, args_ns, stats_xml)

            mel_path   = getattr(settings, 'mel_filename',   None)
            fuzzy_path = getattr(settings, 'fuzzy_filename', None)

            coverage_xml = None
            if mel_path and os.path.isfile(mel_path):
                import coverage as re_coverage
                # Reuses the mels/attested_lexicons/associated_mels_table
                # already computed for this run (stashed on B.statistics by
                # RE.upstream) -- no re-read, no re-normalizing, and
                # the annotated per-MEL/per-language table is assembled here
                # once rather than rebuilt on every Coverage-tab request.
                cov_stats = re_coverage.build_coverage_statistics(
                    B.statistics.mels, B.statistics.attested_lexicons,
                    B.statistics.associated_mels_table, all_languages, B)
                coverage_xml = os.path.join(
                    runs_dir, f'{project}.{run_name}.coverage.xml')
                serialize.serialize_stats(cov_stats, settings, args_ns, coverage_xml)

            mel_lex_xml = None
            if mel_path and os.path.isfile(mel_path):
                mel_lex_xml = os.path.join(
                    runs_dir, f'{project}.{run_name}.mel_lexicon.xml')
                serialize.serialize_mel_lexicon_annotated(
                        B.statistics.mels,
                        B.statistics.attested_lexicons,
                        B.statistics.associated_mels_table,
                        all_languages,
                        mel_path,
                        mel_lex_xml)

            fuzzy_cov_xml = None
            if fuzzy_path and os.path.isfile(fuzzy_path):
                fuzzy_cov_xml = os.path.join(
                    runs_dir, f'{project}.{run_name}.fuzzy_cov.xml')
                serialize.serialize_fuzzy_coverage(
                    fuzzy_path, B.statistics.fuzzy_usage, fuzzy_cov_xml)

            # ── Write run log to disk ─────────────────────────────────────
            log_txt = os.path.join(
                runs_dir, f'{project}.{run_name}.log.txt')
            try:
                with open(log_txt, 'w', encoding='utf-8') as fh:
                    fh.write('\n'.join(run_info['log']))
            except OSError:
                log_txt = None

            run_info['files'] = {
                'sets':     sets_xml,
                'stats':    stats_xml,
                'log':      log_txt,
                'recon':    list(settings.proto_languages.values()),
                'data':     {lg: os.path.join(settings.directory_path, p)
                             for lg, p in settings.attested.items()},
                'mel':      mel_path     if mel_path     and os.path.isfile(mel_path)     else None,
                'fuzzy':     fuzzy_path    if fuzzy_path    and os.path.isfile(fuzzy_path)    else None,
                'fuzzy_cov': fuzzy_cov_xml if fuzzy_cov_xml and os.path.isfile(fuzzy_cov_xml) else None,
                'coverage':  coverage_xml  if coverage_xml  and os.path.isfile(coverage_xml)  else None,
                'mel_lexicon': mel_lex_xml  if mel_lex_xml  and os.path.isfile(mel_lex_xml)  else None,
            }
            # the sets XML has the families above the word (its table has a morphology)
            run_info['has_families'] = bool(getattr(B.statistics, 'families', None))
            run_info['status'] = 'done'

            # ── Persist to runs.toml ──────────────────────────────────────
            try:
                runlog.append_run({
                    'run_id':       run_id,
                    'project':      project,
                    'run_name':     run_name,
                    'sets':         unique_sets,
                    'isolates':     len(B.isolates),
                    'failures':     len(B.failures),
                    'has_coverage': bool(run_info['files'].get('coverage')),
                    'has_families': run_info['has_families'],
                    'params': {
                        'recon':              recon    or '',
                        'mel':                mel      or '',
                        'fuzzy':              fuzzy    or '',
                        'preset':             preset   or '',
                        'setup':              setup.as_dict() if setup else {},
                        'context_match_type': run_info.get('context_match_type', ''),
                        'spec':               run_info.get('spec', ''),
                    },
                    'files': {
                        'sets':     sets_xml  or '',
                        'stats':    stats_xml or '',
                        'log':      log_txt   or '',
                        'mel':       run_info['files'].get('mel')       or '',
                        'fuzzy':     run_info['files'].get('fuzzy')     or '',
                        'fuzzy_cov': run_info['files'].get('fuzzy_cov') or '',
                        'coverage':    run_info['files'].get('coverage')    or '',
                        'mel_lexicon': run_info['files'].get('mel_lexicon') or '',
                        'recon':       run_info['files'].get('recon')       or [],
                        'data':      dict(run_info['files'].get('data') or {}),
                    },
                })
            except Exception:
                pass  # log errors must not abort the run

        except Exception:
            run_info['error']  = traceback.format_exc()
            run_info['status'] = 'error'
        finally:
            sys.stdout = old_stdout

    threading.Thread(target=do_run, daemon=True).start()
    return jsonify(
        run_id   = run_id,
        run_name = run_name,
        recon    = recon,
        mel      = mel,
        fuzzy    = fuzzy,
        preset   = preset,
    )


# ── Poll run status ────────────────────────────────────────────────────────────

@bp.route('/api/poll/<run_id>')
def api_poll(run_id):
    with _runs_lock:
        r = _runs.get(run_id)
    if r is None:
        return jsonify(error='unknown run'), 404
    done = r['status'] == 'done'
    return jsonify(
        status              = r['status'],
        log                 = r['log'],
        error               = r['error'],
        has_mel             = bool(r['files'].get('mel'))      if done else None,
        has_fuzzy           = bool(r['files'].get('fuzzy'))    if done else None,
        has_coverage        = bool(r['files'].get('coverage')) if done else None,
        has_families        = bool(r.get('has_families'))      if done else None,
        context_match_type  = r.get('context_match_type', '') if done else None,
        spec                = r.get('spec', '')               if done else None,
    )


# ── Lexicon language list ──────────────────────────────────────────────────────

@bp.route('/api/lexicon_langs/<run_id>')
def api_lexicon_langs(run_id):
    """Return the sorted list of languages available for a completed run."""
    with _runs_lock:
        r = _runs.get(run_id)
    if r is None:
        return jsonify(error='unknown run'), 404
    languages = sorted(r['files'].get('data', {}).keys())
    return jsonify(languages=languages)


# ── Lexicon records, for the hover on forms ───────────────────────────────────
#
# Pills and reflexes carry only the id of the lexicon entry behind them
# (data-lex); the record itself is fetched when the pointer rests on one, so
# the pages stay small. Each lexicon file is parsed once and indexed by entry
# id until the file changes.

_lexicon_index_cache = {}    # path -> (mtime, {entry id: <entry> element})
MAX_LEXICON_IDS = 12         # per request: a pill stands for a handful at most


def _lexicon_index(path):
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return {}
    cached = _lexicon_index_cache.get(path)
    if cached and cached[0] == mtime:
        return cached[1]
    index = {}
    try:
        for entry in ET.parse(path).getroot().iter('entry'):
            if entry.get('id'):
                index[entry.get('id')] = entry
    except (OSError, ET.XMLSyntaxError):
        return {}
    _lexicon_index_cache[path] = (mtime, index)
    return index


@bp.route('/api/lexicon_entry/<run_id>')
def api_lexicon_entry(run_id):
    """The lexicon record(s) with the given entry ids (?ids=tuk.1061 tuk.1066),
    as an HTML card. Looks in the lexicons the run was made from."""
    with _runs_lock:
        r = _runs.get(run_id)
    if r is None:
        return '<p class="text-danger">Run not found.</p>', 404
    ids = request.args.get('ids', '').split()[:MAX_LEXICON_IDS]
    data = r['files'].get('data') or {}
    root = ET.Element('lexicon')
    for entry_id in ids:
        # ids are <language>.<number>: look in that language's lexicon first
        prefix = entry_id.split('.')[0]
        order = sorted(data, key=lambda lg: lg != prefix)
        for lg in order:
            entry = _lexicon_index(data[lg]).get(entry_id)
            if entry is not None:
                copy_ = copy.deepcopy(entry)
                copy_.set('lg', lg)
                root.append(copy_)
                break
        else:
            ET.SubElement(root, 'missing', attrib={'id': entry_id})
    return xslt.xml_to_html_from_tree(ET.ElementTree(root), 'lexentry2html.xsl')


def _stats_tree_with_overlap(stats_path, sets_path):
    """Parse a run's statistics XML. Runs made before overlap statistics were
    recorded have no <overlap> element; make it from the run's sets.xml so the
    Stats pane shows it for them too."""
    tree = ET.parse(stats_path)
    root = tree.getroot()
    if root.find('overlap') is None and sets_path and os.path.isfile(sets_path):
        try:
            import overlaps
            import serialize
            serialize.add_overlap_element(root, overlaps.metrics_from_xml(sets_path))
        except Exception:
            traceback.print_exc()
    return tree


# ── Overlapping cognate sets ───────────────────────────────────────────────────

_overlap_cache = {}     # sets.xml path -> (mtime, view model)
_overlap_lock = threading.Lock()


def _overlap_model(sets_path):
    """The overlap view model for a sets.xml, cached until the file changes."""
    import overlaps
    mtime = os.path.getmtime(sets_path)
    with _overlap_lock:
        cached = _overlap_cache.get(sets_path)
        if cached and cached[0] == mtime:
            return cached[1]
    model = overlaps.view_model(sets_path)
    with _overlap_lock:
        _overlap_cache[sets_path] = (mtime, model)
    return model


@bp.route('/api/overlaps/<run_id>')
def api_overlaps(run_id):
    """The overlapping cognate sets of a completed run, as JSON for the
    Overlaps tab (see overlaps.view_model)."""
    with _runs_lock:
        r = _runs.get(run_id)
    if r is None:
        return jsonify(error='unknown run'), 404
    if r['status'] != 'done':
        return jsonify(error='run not complete'), 409
    sets_path = r['files'].get('sets')
    if not sets_path or not os.path.isfile(sets_path):
        return jsonify(error='no sets file'), 404
    try:
        return jsonify(_overlap_model(sets_path))
    except Exception as exc:
        traceback.print_exc()
        return jsonify(error=f'could not read the sets: {exc}'), 500


_EULER_LINES_MAX = 5000      # lines of words in one Euler diagram request, at most


def _euler_request(data):
    """(n, zones, labels) for overlaps.euler_layout from the JSON of an
    Euler diagram request; ValueError if it is not one."""
    import math
    import overlaps

    def size(value):
        value = float(value)
        if not (math.isfinite(value) and 0 <= value < 10_000):
            raise ValueError(value)
        return value

    if not isinstance(data, dict) or not isinstance(data.get('zones'), dict):
        raise ValueError('not an Euler diagram request')
    n = data.get('n')
    if not isinstance(n, int) or not 2 <= n <= overlaps.EULER_MAX:
        raise ValueError(f'n: 2 to {overlaps.EULER_MAX}')
    zones, lines = {}, 0
    for mask, widths in data['zones'].items():
        mask = int(mask)
        if not 0 < mask < 1 << n or not isinstance(widths, list):
            raise ValueError(f'zone {mask}')
        lines += len(widths)
        if lines > _EULER_LINES_MAX:
            raise ValueError('too many lines')
        if widths:
            zones[mask] = [size(w) for w in widths]
    labels = data.get('labels')
    if not isinstance(labels, list) or len(labels) != n:
        raise ValueError('a label size per set')
    labels = [(size(w), size(h)) for w, h in labels]
    return n, zones, labels


@bp.route('/api/overlaps/euler', methods=['POST'])
def api_overlaps_euler():
    """The Euler diagram of 2 to overlaps.EULER_MAX sets for the Overlaps
    tab (overlaps.euler_layout), from JSON {n, zones: {mask: [the widths of
    its lines of words]}, labels: [[width, height] of each set's name]},
    measured as the page draws them."""
    import overlaps
    try:
        n, zones, labels = _euler_request(request.get_json(silent=True))
    except (TypeError, ValueError) as exc:
        return jsonify(error=f'bad request: {exc}'), 400
    layout = overlaps.euler_layout(n, zones, labels)
    if layout is None:
        return jsonify(error='no reflexes to draw'), 422
    return jsonify(layout)


# ── Merging overlapping cognate sets ───────────────────────────────────────────
# The decisions are kept in PROJECT.merges.xml (see src/merges.py) and take
# effect the next time the project is run.

def _merge_context(run_id):
    """(run, sets.xml path, decisions path) for a finished run, or an error
    response as a 2-tuple (response, status)."""
    import merges
    with _runs_lock:
        r = _runs.get(run_id)
    if r is None:
        return None, (jsonify(error='unknown run'), 404)
    sets_path = r.get('files', {}).get('sets')
    project = r.get('project')
    if r.get('status') != 'done' or not sets_path or not os.path.isfile(sets_path):
        return None, (jsonify(error='run not complete'), 409)
    if project not in proj_module.projects:
        return None, (jsonify(error='unknown project'), 404)
    return (r, sets_path, merges.merges_path(proj_module.projects[project], project)), None


@bp.route('/api/overlaps/<run_id>/merge', methods=['POST'])
def api_overlaps_merge(run_id):
    """Record a decision to merge the given sets (by their ids in the run's
    sets.xml). Body: {sets: [ids], mel: optional MEL id to file the set under,
    note: optional}."""
    import merges
    ctx, error = _merge_context(run_id)
    if error:
        return error
    _, sets_path, path = ctx
    body = request.get_json(force=True, silent=True) or {}
    ids = body.get('sets')
    if (not isinstance(ids, list) or len(set(map(str, ids))) < 2
            or not all(isinstance(i, str) for i in ids)):
        return jsonify(error='give at least two distinct set ids'), 400
    ids = list(dict.fromkeys(ids))
    try:
        parts = merges.parts_from_sets_xml(sets_path, ids)
    except KeyError as exc:
        return jsonify(error=f'no such set: {exc.args[0]}'), 400
    mel = body.get('mel') or ''
    if mel and mel not in {p.mel for p in parts}:
        return jsonify(error='the MEL must be one of the sets\' MELs'), 400
    before = {m.id for m in merges.read_merges(path)}
    merge = merges.add_merge(path, parts, mel, str(body.get('note') or ''))
    return jsonify(id=merge.id, file=os.path.basename(path), existed=merge.id in before)


@bp.route('/api/overlaps/<run_id>/merges')
def api_overlaps_merges(run_id):
    """The project's merge decisions, each with its status for this run:
    applied (the run's sets carry it), pending (made after the run) or
    stale (the run did not find its sets)."""
    import merges
    import overlaps
    ctx, error = _merge_context(run_id)
    if error:
        return error
    _, sets_path, path = ctx
    _, _, details = overlaps.read_sets_xml(sets_path)
    applied = {d['merged']['id'] for d in details['sets'] if d['merged']}
    newer = os.path.isfile(path) and os.path.getmtime(path) > os.path.getmtime(sets_path)
    out = []
    for merge in merges.read_merges(path):
        status = 'applied' if merge.id in applied else ('pending' if newer else 'stale')
        out.append({'id': merge.id, 'mel': merge.mel, 'note': merge.note, 'status': status,
                    'parts': [{'mel': part.mel, 'recons': list(part.recons),
                               'reflexes': [{'lg': lg, 'lx': lx, 'gl': gl}
                                            for lg, lx, gl in sorted(part.reflexes)]}
                              for part in merge.parts]})
    return jsonify(file=os.path.basename(path), merges=out)


@bp.route('/api/overlaps/<run_id>/merges/<merge_id>', methods=['DELETE'])
def api_overlaps_unmerge(run_id, merge_id):
    """Forget a merge decision (it stops applying at the next run)."""
    import merges
    ctx, error = _merge_context(run_id)
    if error:
        return error
    if not merges.remove_merge(ctx[2], merge_id):
        return jsonify(error='no such merge'), 404
    return jsonify(removed=merge_id)


# ── Tab content ────────────────────────────────────────────────────────────────

@bp.route('/api/tab/<run_id>/<tab>')
def api_tab(run_id, tab):
    with _runs_lock:
        r = _runs.get(run_id)
    if r is None:
        return '<p class="text-danger">Run not found.</p>', 404
    if r['status'] != 'done':
        return '<p class="text-muted">Run not complete.</p>'

    mode  = request.args.get('mode', 'paragraph')
    files = r['files']

    if tab == 'sets':
        ss = 'sets2html.xsl' if mode == 'paragraph' else 'sets2tabular.xsl'
        lazy = request.args.get('lazy', '0')
        params = {'lazy': lazy} if lazy == '1' else None
        return xslt.xml_to_html(files['sets'], ss, params)

    if tab == 'families':
        # one level of the families above the word in the run's sets XML
        # (?level=root; none, the coarsest)
        sets_file = files.get('sets')
        if not sets_file or not os.path.isfile(sets_file):
            return '<p class="text-muted">No sets file found.</p>'
        level = request.args.get('level', '')
        return xslt.xml_to_html(sets_file, 'families2html.xsl',
                                {'level': level} if level else None)

    if tab in ('isolates', 'failures'):
        sets_file = files.get('sets')
        if not sets_file or not os.path.isfile(sets_file):
            return '<p class="text-muted">No sets file found.</p>'
        ss = 'isolates2html.xsl' if tab == 'isolates' else 'failures2html.xsl'
        return xslt.xml_to_html(sets_file, ss)

    if tab == 'stats':
        return xslt.xml_to_html_from_tree(
            _stats_tree_with_overlap(files['stats'], files.get('sets')),
            'stats2html.xsl')

    if tab == 'parameters':
        recon_files = files.get('recon', [])
        if not recon_files:
            return '<p class="text-muted">No correspondences files.</p>'

        if mode == 'freq':
            stats_file = files.get('stats')
            if not stats_file or not os.path.isfile(stats_file):
                return '<p class="text-muted">No statistics file found — run the project first.</p>'
            annotated = xslt.compute_corr_freq(stats_file, recon_files[0])
            if annotated is None:
                return ('<p class="text-muted">This run did not record usage counts for '
                        'this table of correspondences (runs made before counts were '
                        'recorded, or a table the run did not use). Re-run the project '
                        'to see them.</p>')
            fuz_path_f = files.get('fuzzy')
            if fuz_path_f and os.path.isfile(fuz_path_f):
                _annotate_fuzzy(annotated, fuz_path_f, files.get('fuzzy_cov'))
            html = xslt.xml_to_html_from_tree(annotated, 'toc2html-freq.xsl')
            fuz_path = files.get('fuzzy')
            if fuz_path and os.path.isfile(fuz_path):
                fuz_cov = files.get('fuzzy_cov')
                view_path = fuz_cov if fuz_cov and os.path.isfile(fuz_cov) else fuz_path
                fuzzy_html = xslt.xml_to_html(view_path, 'fuzzy2html.xsl')
                html += (
                    '<button type="button" class="params-sec-hdr collapsed"'
                    ' data-bs-toggle="collapse" data-bs-target="#params-fuzzy-sec"'
                    ' aria-expanded="false">Fuzzy</button>'
                    '<div class="collapse" id="params-fuzzy-sec">' + fuzzy_html + '</div>'
                )
            return html

        if mode == 'edit':
            recon_file = recon_files[0]
            label = os.path.basename(recon_file)
            note = ''
            if len(recon_files) > 1:
                note = (
                    f'<p class="alert alert-info py-1 px-2 small mb-2">'
                    f'<i class="fas fa-info-circle mr-1"></i>'
                    f'Editing <strong>{label}</strong> '
                    f'(1 of {len(recon_files)} files). '
                    f'Save and re-run to edit others.</p>'
                )
            html = xslt.xml_to_html(recon_file, 'toc2html-edit.xsl')
            return f'{note}<div data-recon-file="{recon_file}">{html}</div>'

        fuz_path_v = files.get('fuzzy')
        use_subpanes = request.args.get('subpanes') and len(recon_files) > 1
        # the Research pane (it asks for subpanes) shows the ToC section open
        toc_params = {'toc-open': '1'} if request.args.get('subpanes') else None

        if use_subpanes:
            # Bootstrap tab per correspondences file (used in the Research pane)
            nav_items, pane_items = [], []
            for i, recon_file in enumerate(recon_files):
                label    = _html.escape(os.path.basename(recon_file))
                pane_id  = f'research-corr-pane-{i}'
                active   = 'active' if i == 0 else ''
                show     = 'show'   if i == 0 else ''
                selected = 'true'   if i == 0 else 'false'
                nav_items.append(
                    f'<li class="nav-item" role="presentation">'
                    f'<button class="nav-link {active}" id="research-corr-tab-{i}"'
                    f' data-bs-toggle="tab" data-bs-target="#{pane_id}"'
                    f' type="button" role="tab" aria-selected="{selected}">'
                    f'{label}</button></li>'
                )
                recon_tree = ET.parse(recon_file)
                if fuz_path_v and os.path.isfile(fuz_path_v):
                    _annotate_fuzzy(recon_tree, fuz_path_v, files.get('fuzzy_cov'))
                pane_html = xslt.xml_to_html_from_tree(recon_tree, 'toc2html-view.xsl', toc_params)
                pane_items.append(
                    f'<div class="tab-pane fade {show} {active}" id="{pane_id}"'
                    f' role="tabpanel" aria-labelledby="research-corr-tab-{i}">'
                    f'{pane_html}</div>'
                )
            result = (
                '<ul class="nav nav-tabs params-corr-tabs mb-2" role="tablist">'
                + ''.join(nav_items) + '</ul>'
                + '<div class="tab-content">' + ''.join(pane_items) + '</div>'
            )
            fuz_path = files.get('fuzzy')
            if fuz_path and os.path.isfile(fuz_path):
                fuz_cov   = files.get('fuzzy_cov')
                view_path = fuz_cov if fuz_cov and os.path.isfile(fuz_cov) else fuz_path
                fuzzy_html = xslt.xml_to_html(view_path, 'fuzzy2html.xsl')
                result += (
                    '<button type="button" class="params-sec-hdr collapsed"'
                    ' data-bs-toggle="collapse" data-bs-target="#params-fuzzy-sec"'
                    ' aria-expanded="false">Fuzzy</button>'
                    '<div class="collapse" id="params-fuzzy-sec">' + fuzzy_html + '</div>'
                )
            return result

        parts = []
        for recon_file in recon_files:
            if len(recon_files) > 1:
                label = os.path.basename(recon_file)
                parts.append(f'<h5 class="mt-3 border-bottom pb-1">{label}</h5>')
            recon_tree = ET.parse(recon_file)
            if fuz_path_v and os.path.isfile(fuz_path_v):
                _annotate_fuzzy(recon_tree, fuz_path_v, files.get('fuzzy_cov'))
            parts.append(xslt.xml_to_html_from_tree(recon_tree, 'toc2html-view.xsl', toc_params))
        fuz_path = files.get('fuzzy')
        if fuz_path and os.path.isfile(fuz_path):
            fuz_cov = files.get('fuzzy_cov')
            view_path = fuz_cov if fuz_cov and os.path.isfile(fuz_cov) else fuz_path
            fuzzy_html = xslt.xml_to_html(view_path, 'fuzzy2html.xsl')
            parts.append(
                '<button type="button" class="params-sec-hdr collapsed"'
                ' data-bs-toggle="collapse" data-bs-target="#params-fuzzy-sec"'
                ' aria-expanded="false">Fuzzy</button>'
                '<div class="collapse" id="params-fuzzy-sec">' + fuzzy_html + '</div>'
            )
        return '\n'.join(parts)

    if tab == 'lexicons':
        ss = 'lexicon2html.xsl' if mode == 'paragraph' else 'lexicon2table.xsl'
        data_files = files.get('data', {})
        lang = request.args.get('lang')
        if lang:
            path = data_files.get(lang)
            if not path:
                return f'<p class="text-danger">Language not found: {lang}</p>', 404
            return xslt.xml_to_html(path, ss)
        # fallback: all languages at once (backward compat)
        parts = []
        for lg, path in sorted(data_files.items()):
            parts.append(f'<h5 class="mt-3 mb-1 border-bottom pb-1">{lg}</h5>')
            parts.append(xslt.xml_to_html(path, ss))
        return '\n'.join(parts) or '<p class="text-muted">No lexicons.</p>'

    if tab == 'mel':
        mel_path = files.get('mel')
        if not mel_path:
            return '<p class="text-muted">No MEL file selected.</p>'
        mel_basename = os.path.basename(mel_path)
        if mode == 'edit':
            html = xslt.xml_to_html(mel_path, 'mel2html-edit.xsl',
                                    params={'mel_filename': mel_basename})
            return f'<div data-mel-file="{mel_path}">{html}</div>'
        mel_lex_path = files.get('mel_lexicon')
        if mel_lex_path and os.path.isfile(mel_lex_path):
            return xslt.xml_to_html(mel_lex_path, 'coverage2html.xsl')
        return xslt.xml_to_html(mel_path, 'mel2html.xsl',
                                params={'mel_filename': mel_basename})

    if tab == 'fuzzy':
        fuz_path = files.get('fuzzy')
        if not fuz_path:
            return '<p class="text-muted">No Fuzzy file selected.</p>'
        if mode == 'edit':
            html = xslt.xml_to_html(fuz_path, 'fuzzy2html-edit.xsl')
            return f'<div data-fuz-file="{fuz_path}">{html}</div>'
        fuz_cov_path = files.get('fuzzy_cov')
        view_path = fuz_cov_path if fuz_cov_path and os.path.isfile(fuz_cov_path) else fuz_path
        return xslt.xml_to_html(view_path, 'fuzzy2html.xsl')

    if tab == 'coverage':
        cov_path = files.get('coverage')
        if not cov_path or not os.path.isfile(cov_path):
            return '<p class="text-muted">No coverage report — run with a MEL selected.</p>'
        # coverage.xml is fully self-contained (languages + annotated
        # per-MEL/per-language/status table) as of the run that produced it
        # -- no per-request re-derivation needed.
        return xslt.xml_to_html(cov_path, 'coverage2html.xsl')

    if tab == 'slots':
        import slot_analysis
        import xml.etree.ElementTree as _ET
        try:
            sa_path = files.get('slot_analysis')
            if not sa_path or not os.path.isfile(sa_path):
                recon_files = files.get('recon', [])
                if not recon_files:
                    return '<p class="text-muted">No correspondences file — cannot run slot analysis.</p>'
                lang_lex   = files.get('data') or {}
                project    = r.get('project', '')
                fuzzy_path = files.get('fuzzy')
                fuzzy_tok  = ''
                if fuzzy_path:
                    fb = os.path.basename(fuzzy_path)
                    fuzzy_tok = fb.replace(f'{project}.', '', 1).replace('.fuz.xml', '').replace('.xml', '')
                toc_name = os.path.basename(recon_files[0])
                toc_name = toc_name.replace(f'{project}.', '', 1).replace('.correspondences.xml', '')
                # For upstream projects there is one ToC file per proto-language; each
                # only covers the daughter languages in its own <corr> rows.  Analyse
                # each language with the ToC that knows about it.
                all_results = []
                for recon_path in recon_files:
                    toc_langs = {
                        m.attrib['dialecte']
                        for c in _ET.parse(recon_path).iterfind('corr')
                        for m in c.iterfind('modern')
                        if m.attrib.get('dialecte')
                    }
                    covered = {lg: p for lg, p in lang_lex.items() if lg in toc_langs}
                    if covered:
                        all_results += slot_analysis.analyze_project(
                            recon_path, covered, fuzzy_path=fuzzy_path)
                runs_dir = os.path.dirname(files.get('sets', ''))
                if not runs_dir:
                    runs_dir = os.path.join(proj_module.projects.get(project, ''), 'runs')
                sa_path  = os.path.join(runs_dir, f'{project}.{r["run_name"]}.slot-analysis.xml')
                slot_analysis.write_xml(all_results, sa_path, project=project, toc=toc_name, fuzzy=fuzzy_tok)
                with _runs_lock:
                    files['slot_analysis'] = sa_path
            return xslt.xml_to_html(sa_path, 'slot-analysis2html.xsl')
        except Exception as _e:
            import traceback as _tb
            return f'<pre class="text-danger">Slot analysis error:\n{_tb.format_exc()}</pre>'

    return '<p class="text-danger">Unknown tab.</p>', 400


# ── Raw XML (for edit mode) ────────────────────────────────────────────────────

# ── Browse pane ────────────────────────────────────────────────────────────────
# Browses the XML files in the project directory of a loaded run (see
# browse.py). Files are always named by bare file name and checked against the
# project directory, never taken as paths.

BROWSE_PROJECT_PREFIX = 'project:'


def _browse_project(bkey):
    """(project name, project directory) for a Browse key, or (None, None).

    The key is a loaded run's id, or 'project:<name>' to browse a project that
    has no run loaded (the Browse button on the Projects page)."""
    if bkey.startswith(BROWSE_PROJECT_PREFIX):
        project = bkey[len(BROWSE_PROJECT_PREFIX):]
    else:
        with _runs_lock:
            r = _runs.get(bkey)
        if r is None:
            return None, None
        project = r['project']
    path = proj_module.projects.get(project)
    if not path or not os.path.isdir(path):
        return (project, None) if project in proj_module.projects else (None, None)
    return project, path


@bp.route('/api/browse/<bkey>/files')
def api_browse_files(bkey):
    """The project's XML files, grouped and ordered by type."""
    project, path = _browse_project(bkey)
    if path is None:
        return jsonify(error='Run or project not found.'), 404
    return jsonify(project=project, files=browse.list_files(path))


@bp.route('/api/browse/<bkey>/render')
def api_browse_render(bkey):
    """One project file rendered with the standard stylesheet for its type
    (?file=<name>&view=<view key>)."""
    project, path = _browse_project(bkey)
    if path is None:
        return '<p class="text-danger">Run or project not found.</p>', 404
    full = browse.resolve(path, request.args.get('file', ''))
    if full is None:
        return '<p class="text-danger">No such file in this project.</p>', 404
    return browse.render(full, request.args.get('view'))


def _browse_diff_target(bkey):
    """(full path, type key) of the ?file= of a loaded run, or raises DiffError."""
    project, path = _browse_project(bkey)
    if path is None:
        raise browse_diff.DiffError('Run or project not found.')
    full = browse.resolve(path, request.args.get('file', ''))
    if full is None:
        raise browse_diff.DiffError('No such file in this project.')
    return full, browse.classify(full)[0]


@bp.route('/api/browse/<bkey>/commits')
def api_browse_commits(bkey):
    """Commits that touched a project file, newest first (?file=<name>)."""
    try:
        full, key = _browse_diff_target(bkey)
        if browse_diff.status(key) != 'ready':
            raise browse_diff.DiffError('Diff is not available for this kind of file.')
        return jsonify(commits=browse_diff.commits(full))
    except browse_diff.DiffError as exc:
        return jsonify(error=str(exc)), 200


@bp.route('/api/browse/<bkey>/diff')
def api_browse_diff(bkey):
    """The file compared with an earlier commit of it (?file=<name>&commit=<sha>)
    or with another file of the same type in the project
    (?file=<name>&other=<name>), as annotated HTML."""
    try:
        full, key = _browse_diff_target(bkey)
        other = request.args.get('other')
        if not other:
            return browse_diff.render_diff(full, key, request.args.get('commit', ''))
        _project, path = _browse_project(bkey)
        other_full = browse.resolve(path, other)
        if other_full is None:
            raise browse_diff.DiffError('No such file in this project.')
        if browse.classify(other_full)[0] != key:
            raise browse_diff.DiffError('The two files are not the same kind of file.')
        return browse_diff.render_diff_files(full, other_full, key)
    except browse_diff.DiffError as exc:
        return f'<p class="text-danger">{_html.escape(str(exc))}</p>'


@bp.route('/api/browse/<bkey>/edit')
def api_browse_edit(bkey):
    """The edit form for one project file of an editable type (?file=<name>)."""
    _project, path = _browse_project(bkey)
    if path is None:
        return '<p class="text-danger">Run or project not found.</p>', 404
    full = browse.resolve(path, request.args.get('file', ''))
    if full is None:
        return '<p class="text-danger">No such file in this project.</p>', 404
    form = browse.render_edit(full)
    if form is None:
        return '<p class="text-danger">This kind of file cannot be edited here.</p>', 400
    return form


@bp.route('/api/browse/<bkey>/save', methods=['POST'])
def api_browse_save(bkey):
    """Save one project file of an editable type from its edit-form fields
    (?file=<name>; JSON body {fields, dialects}). Which builder runs depends on
    the type of the file on disk, not on anything the client says."""
    _project, path = _browse_project(bkey)
    if path is None:
        return jsonify(error='Run or project not found.'), 404
    full = browse.resolve(path, request.args.get('file', ''))
    if full is None:
        return jsonify(error='No such file in this project.'), 404
    key = browse.classify(full)[0]
    if key not in browse.EDITORS:
        return jsonify(error='This kind of file cannot be edited here.'), 400

    body   = request.get_json(force=True)
    fields = body.get('fields', {})
    try:
        if key == 'toc':
            xml_bytes = _build_toc_xml(full, fields, body.get('dialects', []))
        elif key == 'mel':
            xml_bytes = _build_mel_xml(fields)
        else:
            xml_bytes = _build_fuz_xml(fields)
    except Exception as exc:
        return jsonify(error=f'Could not read original: {exc}'), 500
    err = _write_xml_file(full, xml_bytes)
    if err:
        return err

    # A loaded run whose own fuzzy file was just saved has a stale coverage copy.
    with _runs_lock:
        r = _runs.get(bkey)
    run_fuzzy = r['files'].get('fuzzy') if r is not None else None
    if (key == 'fuzzy' and run_fuzzy and os.path.isfile(run_fuzzy)
            and os.path.samefile(run_fuzzy, full)):
        _drop_stale_fuzzy_cov(r)
    return jsonify(ok=True, saved_to=os.path.basename(full))


@bp.route('/api/raw/<run_id>/<tab>')
def api_raw(run_id, tab):
    with _runs_lock:
        r = _runs.get(run_id)
    if r is None:
        abort(404)
    files = r['files']
    path  = None
    if tab == 'parameters' and files.get('recon'):
        path = files['recon'][0]
    elif tab == 'mel':
        path = files.get('mel')
    elif tab == 'fuzzy':
        path = files.get('fuzzy')
    if not path or not os.path.isfile(path):
        abort(404)
    with open(path, 'r', encoding='utf-8') as fh:
        return Response(fh.read(), mimetype='text/plain; charset=utf-8')


# ── Save edited XML ────────────────────────────────────────────────────────────

@bp.route('/api/save/<run_id>/<tab>', methods=['POST'])
def api_save(run_id, tab):
    with _runs_lock:
        r = _runs.get(run_id)
    if r is None:
        return jsonify(error='Unknown run'), 404

    files = r['files']
    path  = None
    if tab == 'parameters' and files.get('recon'):
        path = files['recon'][0]
    elif tab == 'mel':
        path = files.get('mel')
    elif tab == 'fuzzy':
        path = files.get('fuzzy')
    if not path:
        return jsonify(error='No file mapped to this tab'), 400

    xml_text = request.get_data(as_text=True)
    try:
        ET.fromstring(xml_text.encode('utf-8'))
    except ET.XMLSyntaxError as exc:
        return jsonify(error=f'XML not well-formed: {exc}'), 422

    with open(path, 'w', encoding='utf-8') as fh:
        fh.write(xml_text)
    return jsonify(ok=True, saved_to=path)


# ── Save correspondences from XSLT edit form ──────────────────────────────────

def _write_xml_file(path, xml_bytes):
    """Write bytes to path. None on success, else an error response."""
    try:
        with open(path, 'wb') as fh:
            fh.write(xml_bytes)
    except OSError as exc:
        return jsonify(error=f'Could not write file: {exc}'), 500
    return None


def _build_toc_xml(file_path, fields, dialects):
    """Bytes of a correspondences file rebuilt from the edit-form fields. What
    the form does not edit (createdat, protolanguage, morphology) is kept from
    the file at file_path. Raises if that file cannot be read."""
    orig_root = ET.parse(file_path).getroot()

    new_root = ET.Element('tableOfCorr')

    createdat = orig_root.find('createdat')
    if createdat is not None:
        new_root.append(copy.deepcopy(createdat))

    params_el = ET.SubElement(new_root, 'parameters')
    n = 1
    while f'class-{n}-name' in fields:
        cls_el = ET.SubElement(params_el, 'class')
        cls_el.set('name',  fields.get(f'class-{n}-name',  ''))
        cls_el.set('value', fields.get(f'class-{n}-value', ''))
        n += 1
    if 'canon' in fields:
        ET.SubElement(params_el, 'canon').set('value', fields['canon'])
    if 'context_match_type' in fields:
        ET.SubElement(params_el, 'context_match_type').set(
            'value', fields['context_match_type'])
    if 'spec' in fields:
        ET.SubElement(params_el, 'spec').set('value', fields['spec'])

    if not dialects:
        seen: set = set()
        for k in fields:
            m = _re.match(r'^cell-r1-c-(.+)$', k)
            if m and m.group(1) not in seen:
                dialects.append(m.group(1))
                seen.add(m.group(1))

    row = 1
    while f'r{row}-proto' in fields or f'r{row}-num' in fields:
        corr_el = ET.SubElement(new_root, 'corr')
        corr_el.set('num', fields.get(f'r{row}-num', str(row)))

        proto_el = ET.SubElement(corr_el, 'proto')
        proto_el.text = fields.get(f'r{row}-proto', '')
        syll  = fields.get(f'r{row}-syll',  '')
        left  = fields.get(f'r{row}-left',  '')
        right = fields.get(f'r{row}-right', '')
        if syll:  proto_el.set('syll',     syll)
        if left:  proto_el.set('contextL', left)
        if right: proto_el.set('contextR', right)

        for d in dialects:
            cell_val  = fields.get(f'cell-r{row}-c-{d}', '')
            modern_el = ET.SubElement(corr_el, 'modern')
            modern_el.set('dialecte', d)
            segs = [s.strip() for s in cell_val.split(',') if s.strip()]
            if segs:
                for seg_text in segs:
                    seg_el = ET.SubElement(modern_el, 'seg')
                    if seg_text.startswith('='):
                        seg_el.set('statut', 'doute')
                        seg_el.text = seg_text[1:]
                    else:
                        seg_el.text = seg_text
            else:
                ET.SubElement(modern_el, 'seg')
        row += 1

    rule_n = 1
    while f'rule-{rule_n}-input' in fields:
        rule_el = ET.SubElement(new_root, 'rule')
        num_v  = fields.get(f'rule-{rule_n}-num',   str(rule_n))
        stage  = fields.get(f'rule-{rule_n}-stage',  '')
        if num_v: rule_el.set('num',   num_v)
        if stage: rule_el.set('stage', stage)

        inp_el = ET.SubElement(rule_el, 'input')
        inp_el.text = fields.get(f'rule-{rule_n}-input', '')
        cl = fields.get(f'rule-{rule_n}-contextL', '')
        cr = fields.get(f'rule-{rule_n}-contextR', '')
        if cl: inp_el.set('contextL', cl)
        if cr: inp_el.set('contextR', cr)

        out_el = ET.SubElement(rule_el, 'outcome')
        out_el.text = fields.get(f'rule-{rule_n}-output', '')
        langs = fields.get(f'rule-{rule_n}-languages', '')
        if langs: out_el.set('languages', langs)
        rule_n += 1

    quirk_n = 1
    while f'quirk-{quirk_n}-lg' in fields:
        quirk_el = ET.SubElement(new_root, 'quirk')
        quirk_el.set('id', fields.get(f'quirk-{quirk_n}-id', '') or f'x{quirk_n}')

        ET.SubElement(quirk_el, 'source_id').text = fields.get(f'quirk-{quirk_n}-source_id', '')
        ET.SubElement(quirk_el, 'lg').text = fields.get(f'quirk-{quirk_n}-lg', '')
        ET.SubElement(quirk_el, 'lx').text = fields.get(f'quirk-{quirk_n}-lx', '')
        ET.SubElement(quirk_el, 'gl').text = fields.get(f'quirk-{quirk_n}-gl', '')
        ET.SubElement(quirk_el, 'alternative').text = fields.get(f'quirk-{quirk_n}-alternative', '')
        quirk_type = fields.get(f'quirk-{quirk_n}-type', '').strip()
        if quirk_type:
            ET.SubElement(quirk_el, 'type').text = quirk_type
        ET.SubElement(quirk_el, 'analysis_slot').text = fields.get(f'quirk-{quirk_n}-analysis_slot', '')
        ET.SubElement(quirk_el, 'analysis_value').text = fields.get(f'quirk-{quirk_n}-analysis_value', '')
        note_text = fields.get(f'quirk-{quirk_n}-note', '')
        if note_text:
            ET.SubElement(quirk_el, 'note').text = note_text
        quirk_n += 1

    # not edited here: kept as they were
    for tag in ('protolanguage', 'morphology'):
        for el in orig_root.findall(tag):
            new_root.append(copy.deepcopy(el))

    return ET.tostring(new_root, encoding='utf-8', xml_declaration=True)


@bp.route('/api/save_toc/<run_id>', methods=['POST'])
def api_save_toc(run_id):
    """Reconstruct a correspondences XML file from the XSLT edit form fields."""
    with _runs_lock:
        r = _runs.get(run_id)
    if r is None:
        return jsonify(error='Unknown run'), 404

    body      = request.get_json(force=True)
    fields    = body.get('fields',   {})
    dialects  = body.get('dialects', [])
    file_path = body.get('file_path', '')

    recon_files = r['files'].get('recon', [])
    if file_path not in recon_files:
        return jsonify(error='Unknown or unauthorised file path'), 400

    try:
        xml_bytes = _build_toc_xml(file_path, fields, dialects)
    except Exception as exc:
        return jsonify(error=f'Could not read original: {exc}'), 500
    err = _write_xml_file(file_path, xml_bytes)
    if err:
        return err
    return jsonify(ok=True, saved_to=os.path.basename(file_path))


# ── Save MEL from XSLT edit form ──────────────────────────────────────────────

def _build_mel_xml(fields):
    """Bytes of a MEL file built from the edit-form fields."""
    new_root = ET.Element('semantics')
    n = 1
    while f'mel-{n}-id' in fields:
        mel_el = ET.SubElement(new_root, 'mel')
        mel_el.set('id', fields.get(f'mel-{n}-id', ''))
        for g in [g.strip() for g in fields.get(f'mel-{n}-glosses', '').split(',') if g.strip()]:
            ET.SubElement(mel_el, 'gl').text = g
        n += 1
    return ET.tostring(new_root, encoding='utf-8', xml_declaration=True)


@bp.route('/api/save_mel/<run_id>', methods=['POST'])
def api_save_mel(run_id):
    """Reconstruct a MEL XML file from the XSLT edit form fields."""
    with _runs_lock:
        r = _runs.get(run_id)
    if r is None:
        return jsonify(error='Unknown run'), 404

    body      = request.get_json(force=True)
    fields    = body.get('fields',   {})
    file_path = body.get('file_path', '')

    if file_path != r['files'].get('mel'):
        return jsonify(error='Unknown or unauthorised file path'), 400

    err = _write_xml_file(file_path, _build_mel_xml(fields))
    if err:
        return err
    return jsonify(ok=True, saved_to=os.path.basename(file_path))


# ── Save Fuzzy from XSLT edit form ────────────────────────────────────────────

def _build_fuz_xml(fields):
    """Bytes of a fuzzy file built from the edit-form fields."""
    new_root = ET.Element('fuzzy')
    n = 1
    while f'item-{n}-dial' in fields:
        item_el = ET.SubElement(new_root, 'item')
        item_el.set('dial', fields.get(f'item-{n}-dial', ''))
        item_el.set('to',   fields.get(f'item-{n}-to',   ''))
        for f_val in [v.strip() for v in fields.get(f'item-{n}-from', '').split(',') if v.strip()]:
            ET.SubElement(item_el, 'from').text = f_val
        n += 1
    return ET.tostring(new_root, pretty_print=True,
                       encoding='utf-8', xml_declaration=True)


def _drop_stale_fuzzy_cov(r):
    """The coverage-annotated copy (fuzzy_cov) of a run reflects usage counts
    from the last run against the OLD fuzzy rules. Remove it from the run's
    file map so the view re-renders from the freshly-saved fuzzy file instead."""
    with _runs_lock:
        stale_cov = r['files'].pop('fuzzy_cov', None)
    if stale_cov and os.path.isfile(stale_cov):
        try:
            os.remove(stale_cov)
        except OSError:
            pass   # best effort


@bp.route('/api/save_fuz/<run_id>', methods=['POST'])
def api_save_fuz(run_id):
    """Reconstruct a fuzzy XML file from the XSLT edit form fields."""
    with _runs_lock:
        r = _runs.get(run_id)
    if r is None:
        return jsonify(error='Unknown run'), 404

    body      = request.get_json(force=True)
    fields    = body.get('fields',   {})
    file_path = body.get('file_path', '')

    if file_path != r['files'].get('fuzzy'):
        return jsonify(error='Unknown or unauthorised file path'), 400

    err = _write_xml_file(file_path, _build_fuz_xml(fields))
    if err:
        return err
    _drop_stale_fuzzy_cov(r)
    return jsonify(ok=True, saved_to=os.path.basename(file_path))


# ── Run history ───────────────────────────────────────────────────────────────

@bp.route('/api/history/<project>')
def api_history(project):
    """Return run-log entries for a project, newest first."""
    return jsonify(runs=runlog.get_runs(project))


@bp.route('/api/load_run', methods=['POST'])
def api_load_run():
    """Load a historical run into _runs and return its metadata."""
    body   = request.get_json(force=True)
    run_id = body.get('run_id', '')
    if not run_id:
        return jsonify(error='Missing run_id'), 400

    # Already live in memory?
    with _runs_lock:
        existing = _runs.get(run_id)
    if existing and existing['status'] == 'done':
        r      = existing
        record = runlog.get_run(run_id) or {}
        if 'run_params' not in r:
            r['run_params'] = record.get('params', {})
    else:
        record = runlog.get_run(run_id)
        if not record:
            return jsonify(error='Run not found in history'), 404
        f = record.get('files', {})
        log_path  = f.get('log', '')
        log_lines = []
        if log_path and os.path.isfile(log_path):
            try:
                with open(log_path, encoding='utf-8') as fh:
                    log_lines = fh.read().splitlines()
            except OSError:
                pass
        data = f.get('data') or {}
        # Resolve fuzzy_cov: use stored path if present, else derive from
        # the sets filename (handles records written before this was persisted).
        fuzzy_cov = f.get('fuzzy_cov') or None
        if not fuzzy_cov:
            sets_path = f.get('sets') or ''
            if sets_path.endswith('.sets.xml'):
                candidate = sets_path[:-len('.sets.xml')] + '.fuzzy_cov.xml'
                if os.path.isfile(candidate):
                    fuzzy_cov = candidate
        # Same for the annotated MEL (mel_lexicon.xml): without it the MEL
        # pane falls back to the plain mel2html.xsl list.
        mel_lexicon = f.get('mel_lexicon') or None
        if not mel_lexicon:
            sets_path = f.get('sets') or ''
            if sets_path.endswith('.sets.xml'):
                candidate = sets_path[:-len('.sets.xml')] + '.mel_lexicon.xml'
                if os.path.isfile(candidate):
                    mel_lexicon = candidate
        r = {
            'id':         run_id,
            'project':    record['project'],
            'run_name':   record['run_name'],
            'status':     'done',
            'log':        log_lines,
            'error':      None,
            'run_params': record.get('params', {}),
            'has_families': bool(record.get('has_families')),
            'files': {
                'sets':        f.get('sets')     or None,
                'stats':       f.get('stats')    or None,
                'log':         log_path          or None,
                'recon':       f.get('recon')    or [],
                'data':        data,
                'mel':         f.get('mel')      or None,
                'fuzzy':       f.get('fuzzy')    or None,
                'fuzzy_cov':   fuzzy_cov,
                'coverage':    f.get('coverage') or None,
                'mel_lexicon': mel_lexicon,
            },
        }
        with _runs_lock:
            _runs[run_id] = r

    files    = r['files']
    log_lines = r.get('log', [])
    return jsonify(
        run_id       = run_id,
        run_name     = r['run_name'],
        project      = r['project'],
        params       = record.get('params', {}),
        log          = log_lines,
        has_mel      = bool(files.get('mel')      and os.path.isfile(files['mel'])),
        has_fuzzy    = bool(files.get('fuzzy')    and os.path.isfile(files['fuzzy'])),
        has_coverage = bool(files.get('coverage') and os.path.isfile(files['coverage'])),
        has_families = bool(r.get('has_families')
                            and files.get('sets') and os.path.isfile(files['sets'])),
    )


@bp.route('/api/compare_runs', methods=['POST'])
def api_compare_runs():
    """Compare two runs (same project); save a .compare.xml and return HTML."""
    body = request.get_json(force=True)
    id_a = body.get('run_id_a', '')
    id_b = body.get('run_id_b', '')

    def _get_record(run_id):
        rec = runlog.get_run(run_id)
        if rec:
            return rec
        with _runs_lock:
            r = _runs.get(run_id)
        if r and r['status'] == 'done':
            files = r['files']
            return {
                'run_id':   run_id,
                'run_name': r.get('run_name', ''),
                'project':  r.get('project', ''),
                'sets': 0, 'isolates': 0, 'failures': 0,
                'params': {
                    'context_match_type': r.get('context_match_type', ''),
                    'spec':               r.get('spec', ''),
                },
                'files': {
                    'sets':     files.get('sets')     or '',
                    'coverage': files.get('coverage') or '',
                },
            }
        return None

    rec_a = _get_record(id_a)
    rec_b = _get_record(id_b)

    if not rec_a or not rec_b:
        return '<p class="text-danger">One or both runs not found.</p>'
    if rec_a.get('project') != rec_b.get('project'):
        return '<p class="text-warning">Comparison requires runs from the same project.</p>'

    project = rec_a['project']

    # Build the <compare> XML element tree
    compare_root = run_compare.build_compare_xml(rec_a, rec_b)

    # Save to a named file in the project's runs/ directory
    compare_path = None
    if project in proj_module.projects:
        runs_dir = os.path.join(proj_module.projects[project], 'runs')
        os.makedirs(runs_dir, exist_ok=True)
        name_a   = rec_a.get('run_name', id_a)
        name_b   = rec_b.get('run_name', id_b)
        fname    = f'{project}.{name_a}-vs-{name_b}.compare.xml'
        compare_path = os.path.join(runs_dir, fname)
        try:
            ET.ElementTree(compare_root).write(
                compare_path, encoding='utf-8',
                xml_declaration=True, pretty_print=True)
        except OSError:
            compare_path = None

    # Render via XSLT
    if compare_path and os.path.isfile(compare_path):
        return xslt.xml_to_html(compare_path, 'compare2html.xsl')

    # Fallback: transform the in-memory tree (no persistence)
    return xslt.xml_to_html_from_tree(
        ET.ElementTree(compare_root), 'compare2html.xsl')


def _run_output_files(record):
    """Paths of the files a run wrote, which deleting the run removes: the
    sets, statistics, log and coverage files, the fuzzy usage and annotated
    MEL files, and any .compare.xml file that names the run. Input files (MEL,
    fuzzy, correspondences, lexicons) are never included."""
    files = record.get('files', {})
    project, run_name = record.get('project', ''), record.get('run_name', '')
    paths = [files.get(key, '') for key in ('sets', 'stats', 'log', 'coverage')]
    # these two are named for the run; check, since a record can point anywhere
    own = f'{project}.{run_name}.' if project and run_name else None
    for key in ('fuzzy_cov', 'mel_lexicon'):
        path = files.get(key, '')
        if path and own and os.path.basename(path).startswith(own):
            paths.append(path)
    # compare files are written next to the run's output, named for both runs
    sets_path = files.get('sets', '')
    if sets_path and own:
        runs_dir = os.path.dirname(sets_path)
        compare = f'{_glob.escape(project)}.{{}}-vs-{{}}.compare.xml'
        paths += _glob.glob(os.path.join(runs_dir, compare.format(_glob.escape(run_name), '*')))
        paths += _glob.glob(os.path.join(runs_dir, compare.format('*', _glob.escape(run_name))))
    return sorted({path for path in paths if path and os.path.isfile(path)})


@bp.route('/api/delete_run', methods=['POST'])
def api_delete_run():
    """Delete a run record from the log and remove its output files."""
    body   = request.get_json(force=True)
    run_id = body.get('run_id', '')
    if not run_id:
        return jsonify(error='Missing run_id'), 400

    record = runlog.delete_run(run_id)
    if not record:
        return jsonify(error='Run not found'), 404

    # Evict from in-memory store too
    with _runs_lock:
        _runs.pop(run_id, None)

    # Delete everything the run wrote (not the input mel/fuzzy/recon files).
    deleted, errors = [], []
    for path in _run_output_files(record):
        try:
            os.remove(path)
            deleted.append(os.path.basename(path))
        except OSError as exc:
            errors.append(str(exc))

    return jsonify(
        ok            = True,
        deleted       = deleted,
        errors        = errors,
        history_count = runlog.count_runs(record.get('project', '')),
    )


# ── Save projects.toml ────────────────────────────────────────────────────────

@bp.route('/api/save_projects', methods=['POST'])
def api_save_projects():
    """Rewrite projects.toml from a JSON list of {name, path} objects."""
    body     = request.get_json(force=True)
    projects = body.get('projects', [])

    lines   = ['# projects configuration\n']
    invalid = []
    repo_root      = os.path.dirname(PROJECTS_TOML)
    local_projects = os.path.normpath(os.path.join(repo_root, 'projects'))
    for entry in projects:
        name = str(entry.get('name', '')).strip()
        path = str(entry.get('path', '')).strip()
        if not name:
            continue
        resolved = path if os.path.isabs(path) else os.path.normpath(
            os.path.join(repo_root, path))
        if not os.path.isdir(resolved):
            invalid.append({'name': name, 'path': path, 'resolved': resolved})
        # Write local projects/ entries as relative paths; keep others as-is
        if os.path.normpath(resolved).startswith(local_projects + os.sep) or \
                os.path.normpath(resolved) == local_projects:
            rel = os.path.relpath(resolved, repo_root).replace('\\', '/')
            escaped = rel.replace('"', '\\"')
        else:
            escaped = path.replace('\\', '\\\\').replace('"', '\\"')
        # Always use a quoted TOML key so names with dots, spaces, etc. are
        # stored literally.  "x.y" = "..." is a quoted key (value "x.y"),
        # whereas x.y = "..." is a dotted key (nested table), which tomllib
        # would return as {'x': {'y': '...'}} — breaking the name lookup.
        escaped_name = name.replace('\\', '\\\\').replace('"', '\\"')
        lines.append(f'"{escaped_name}" = "{escaped}"\n')

    if invalid:
        return jsonify(
            error='Some paths do not point to existing directories',
            invalid=invalid
        ), 400

    try:
        with open(PROJECTS_TOML, 'w', encoding='utf-8') as fh:
            fh.writelines(lines)
    except OSError as exc:
        return jsonify(error=f'Could not write projects.toml: {exc}'), 500

    proj_module.projects = proj_module.get_dirs('projects')
    return jsonify(ok=True)


# ── Interactive pane — language list ──────────────────────────────────────────

@bp.route('/api/interactive_langs/<run_id>')
def api_interactive_langs(run_id):
    """Return attested language list for the Interactive pane, in upstream order."""
    with _runs_lock:
        r = _runs.get(run_id)
    if r is None or r['status'] != 'done':
        return jsonify(error='Run not found'), 404

    attested_set = set(r['files'].get('data', {}).keys())
    run_params   = r.get('run_params', {})

    # The languages the run's tree names, in its order; any other attested
    # language follows, by name.
    seen    = set()
    ordered = [lg for lg in _setup_languages(run_params.get('setup'))
               if lg in attested_set and lg not in seen and not seen.add(lg)]
    ordered += sorted(attested_set - set(ordered))

    return jsonify(languages=ordered)


# ── Interactive pane — load forms from an existing set ───────────────────────

@bp.route('/api/run/<run_id>/set_forms')
def api_set_forms(run_id):
    """Return {language, reflex, gloss} forms for one cognate set in a completed run."""
    import xml.etree.ElementTree as ET
    set_num = request.args.get('num', '').strip()
    if not set_num:
        return jsonify(error='num parameter required'), 400
    with _runs_lock:
        r = _runs.get(run_id)
    if r is None or r.get('status') != 'done':
        return jsonify(error='Run not found or not complete'), 404
    sets_path = (r.get('files') or {}).get('sets', '')
    if not sets_path or not os.path.exists(sets_path):
        return jsonify(error='Sets file not found'), 404
    try:
        root = ET.parse(sets_path).getroot()
        target = None
        for s in root.iterfind('.//sets/set'):
            if (s.findtext('id') or '').strip() == set_num:
                target = s
                break
        if target is None:
            return jsonify(error=f'Set {set_num!r} not found'), 404
        forms = []
        for rfx in target.iterfind('.//rfx'):
            lg = (rfx.findtext('lg') or '').strip()
            lx = (rfx.findtext('lx') or '').strip()
            gl = (rfx.findtext('gl') or '').strip()
            if lg and lx:
                forms.append({'language': lg, 'reflex': lx, 'gloss': gl})
        return jsonify(forms=forms)
    except Exception as exc:
        return jsonify(error=str(exc)), 500


# ── Interactive pane — run ────────────────────────────────────────────────────

@bp.route('/api/interactive_run', methods=['POST'])
def api_interactive_run():
    """Run the Upstream process on a user-supplied set of reflexes and glosses."""
    import RE, read as re_read, load_hooks
    import unicodedata

    body       = request.get_json(force=True)
    run_id     = body.get('run_id')
    forms_data = body.get('forms', [])   # [{language, reflex, gloss}, ...]

    with _runs_lock:
        r = _runs.get(run_id)
    if r is None or r['status'] != 'done':
        return jsonify(error='Base run not found or not complete'), 400

    project = r['project']
    if project not in proj_module.projects:
        return jsonify(error=f'Project not found: {project}'), 400
    project_path = proj_module.projects[project]

    run_params   = r.get('run_params', {})

    try:
        load_hooks.load_hook(project_path)
        settings = _run_settings(re_read, project_path, project, run_params)
    except Exception as exc:
        return jsonify(error=f'Could not read settings: {exc}'), 500

    # Apply the same Unicode normalisation that read_attested_lexicons would use
    ctx = getattr(settings, 'context_match_type', None)
    norm = (lambda s: unicodedata.normalize('NFD', s)) if ctx == 'glyphs' \
           else (lambda s: unicodedata.normalize('NFC', s))

    # Build attested lexicons from user-supplied form data
    attested_by_lang = {}
    for item in forms_data:
        lang   = item.get('language', '').strip()
        reflex = item.get('reflex',   '').strip()
        gloss  = item.get('gloss',    '').strip()
        if lang and reflex and lang in settings.attested:
            attested_by_lang.setdefault(lang, []).append(
                RE.ModernForm(lang, norm(reflex), gloss, ''))

    if not attested_by_lang:
        return jsonify(error='No valid forms entered (check languages match the run)'), 400

    # Provide empty lexicons for all expected attested languages so upstream_tree
    # can reach every leaf — languages with no forms will simply produce no reconstructions.
    attested_lexicons = {
        lang: RE.Lexicon(lang, attested_by_lang.get(lang, []), [])
        for lang in settings.attested
    }

    old_debug  = RE.Debug.debug
    RE.Debug.debug = True

    old_stdout = sys.stdout
    class _Tee:
        def __init__(self, orig): self._orig = orig
        def write(self, s):
            return self._orig.write(s)
        def flush(self): self._orig.flush()
    sys.stdout = _Tee(old_stdout)

    try:
        B = RE.upstream(settings, attested_lexicons, only_with_mel=False)

        # Mirror the post-processing done in do_run so serialize_sets has everything it needs
        _isolates_dict = RE.extract_isolates(B)
        B.isolates_dict = _isolates_dict
        B.isolates = sorted(_isolates_dict.keys(), key=lambda x: x.language)
        B.failures = sorted(B.statistics.failed_parses, key=lambda x: x.language)

        # Serialize sets to a uniquely-named file (not added to run history)
        run_name  = time.strftime('%Y%m%d-%H%M%S')
        runs_dir  = os.path.join(project_path, 'runs')
        os.makedirs(runs_dir, exist_ok=True)
        sets_xml  = os.path.join(runs_dir,
                                 f'{project}.interactive.{run_name}.sets.xml')
        inter_pls = [pl for pl in settings.proto_languages
                     if pl != settings.upstream_target]
        all_langs = inter_pls + list(settings.attested.keys())
        B.mel_used = getattr(settings, 'mel_filename', None) is not None
        RE.dump_xml_sets(B, all_langs, sets_xml, True)

        sets_html    = xslt.xml_to_html(sets_xml, 'sets2html.xsl')
        print(f'Interactive: {len(B.statistics.debug_notes)} debug notes, '
              f'{len(B.statistics.notes)} summary notes, '
              f'{len(B.failures)} failures')
        process_html = _build_process_html(
            B.statistics.debug_notes, B.statistics.notes, B.failures)

    except Exception:
        return jsonify(error=traceback.format_exc()), 500
    finally:
        RE.Debug.debug = old_debug
        sys.stdout      = old_stdout

    return jsonify(process_html=process_html, sets_html=sets_html)
