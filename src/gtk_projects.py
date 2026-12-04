"""REgtk's project dialogs: the project chooser (File > Open Project), and
from it New Project, Import Project and the reconstruction tree editor.
new_project and import_project do the work on disk; the chooser remembers
each project's last choices in re_settings.toml."""
import itertools
import os
try:
    import tomllib
except ImportError:
    import tomli as tomllib

import tomli_w
import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, GLib, Pango

import import_project
import new_project
import projects
from utils import find_candidates
from gtk_common import (Pane, Sheet, choose_file, commit_on_focus_out, make_clickable_button,
                        make_labeled_entry, plural, problem_markup, show_message,
                        wrapped_label, ALL_FILES)
from gtk_presets import RunSetupEditor
from gtk_reconstruction_tree import ReconstructionTreeDialog
import presets

# Per-project UI settings (recon/mel/fuzzy/preset/upstream), saved
# next to projects.toml as re_settings.toml so they survive restarts. They
# are the person's, not the project's: a preset is saved in the project, for
# anyone who has it, but which one this person uses, and how they changed
# it, is kept here (setup: the languages and lexicons, when they are not the
# preset's).

_SETTINGS_FILE = os.path.normpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 're_settings.toml'))

def _load_ui_settings() -> dict:
    try:
        with open(_SETTINGS_FILE, 'rb') as f:
            return tomllib.load(f)
    except Exception:
        return {}

def _save_ui_settings(data: dict) -> None:
    try:
        with open(_SETTINGS_FILE, 'wb') as f:
            tomli_w.dump(data, f)
    except Exception as e:
        print(f'Could not save UI settings: {e}')

def load_project_ui_settings(project: str) -> dict:
    """A project's last choices; 'setup', if there, a presets.RunSetup."""
    saved = dict(_load_ui_settings().get(project, {}))
    if isinstance(saved.get('setup'), dict):
        saved['setup'] = presets.RunSetup.from_dict(saved['setup'])
    else:
        saved.pop('setup', None)
    return saved

def save_project_ui_settings(project: str, recon, mel, fuzzy, upstream, preset=None,
                             setup=None):
    """setup: the languages and lexicons chosen, a presets.RunSetup, when
    they are not the preset's (None: the preset's)."""
    data = _load_ui_settings()
    # TOML doesn't support null; store None as empty string, restore on load
    data[project] = {
        'recon':    recon    or '',
        'mel':      mel      or '',
        'fuzzy':    fuzzy    or '',
        'preset':   preset   or '',
        'upstream': upstream or '',
    }
    if setup is not None:
        data[project]['setup'] = setup.as_dict()
    _save_ui_settings(data)
class ProjectManagerDialog(Gtk.Dialog):
    """Dialog to choose a project."""
    def __init__(self, parent):
        Gtk.Dialog.__init__(self, title="Select Project", parent=parent, flags=0)
        self.set_default_size(640, 620)

        self.add_button(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL)
        self.add_button("Open", Gtk.ResponseType.OK)

        content = self.get_content_area()
        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=10)
        content.add(vbox)

        # Top explanatory label, and the way to make a new project
        top = Gtk.Box(spacing=8)
        label = Gtk.Label(label="Choose a project to open, start a new one, "
                                "or import one you already have:")
        label.set_halign(Gtk.Align.START)
        top.pack_start(label, True, True, 0)
        top.pack_end(make_clickable_button("Import Project…", self.on_import_project),
                     False, False, 0)
        top.pack_end(make_clickable_button("New Project…", self.on_new_project),
                     False, False, 0)
        vbox.pack_start(top, False, False, 0)

        # Tree/List of projects
        self.store = Gtk.ListStore(str)  # project_name
        self.tree = Gtk.TreeView(model=self.store)
        renderer = Gtk.CellRendererText()
        column = Gtk.TreeViewColumn("Project", renderer, text=0)
        self.tree.append_column(column)

        scroller = Gtk.ScrolledWindow()
        scroller.set_vexpand(True)
        scroller.add(self.tree)
        vbox.pack_start(scroller, True, True, 0)

        # Controls: mel/fuzzy/recon
        controls = Gtk.Box(spacing=8)
        self.mel_combo = Gtk.ComboBoxText()
        controls.pack_start(make_labeled_entry(self.mel_combo, 'mel:'), False, False, 0)

        self.recon_combo = Gtk.ComboBoxText()
        controls.pack_start(make_labeled_entry(self.recon_combo, 'recon:'), False, False, 0)

        self.fuzzy_combo = Gtk.ComboBoxText()
        controls.pack_start(make_labeled_entry(self.fuzzy_combo, 'fuzzy:'), False, False, 0)

        vbox.pack_start(controls, False, False, 0)

        # which languages a run reads, and from which lexicons: a preset
        # (PROJECT.<name>.preset.toml), or the default, changed or not
        self.setup_editor = RunSetupEditor()
        vbox.pack_start(self.setup_editor, True, True, 0)

        # Upstream parameter (optional free-form string)
        self.upstream_entry = Gtk.Entry()
        self.upstream_entry.set_hexpand(True)
        self.upstream_entry.set_placeholder_text(
            'blank for one proto-language; click Tree… to reconstruct in stages')
        upstream_row = make_labeled_entry(self.upstream_entry, 'upstream:')
        upstream_row.pack_end(make_clickable_button('Tree…', self.on_edit_tree),
                              False, False, 0)
        vbox.pack_start(upstream_row, False, False, 0)

        # Update mel/recon choices when a project is selected
        self.tree.get_selection().connect("changed", self.on_project_selection_changed)

        self.fill_projects()
        self.show_all()

    def fill_projects(self, select=None):
        """List the registered projects and select *select* (default: the
        first one)."""
        self.store.clear()
        for name in projects.projects or {}:
            row = self.store.append([name])
            if name == select:
                self.tree.set_cursor(self.store.get_path(row))
        if select is None and len(self.store) > 0:
            self.tree.set_cursor(self.store.get_path(self.store.get_iter_first()))

    def on_edit_tree(self, _button):
        """Edit the upstream setting as a tree."""
        selected = self.get_selected()
        if selected is None:
            return
        project = selected['project']
        dialog = ReconstructionTreeDialog(self, project, projects.projects[project],
                                          self.upstream_entry.get_text(),
                                          selected['recon'])
        if dialog.run() == Gtk.ResponseType.OK:
            self.upstream_entry.set_text(dialog.upstream())
        dialog.destroy()

    def on_new_project(self, _button):
        NewProjectAssistant(self, on_created=self.on_project_created)

    def on_project_created(self, name):
        """Select the project just made and open it."""
        self.fill_projects(select=name)
        self.response(Gtk.ResponseType.OK)

    def on_import_project(self, _button):
        """Add projects already on disk to the list, and select the first."""
        names = ImportProjectDialog(self).run_for_names()
        if names:
            self.fill_projects(select=names[0])

    def on_project_selection_changed(self, selection):
        model, iter_ = selection.get_selected()
        if iter_ is None:
            return
        project = model.get_value(iter_, 0)
        self.mel_combo.remove_all()
        self.recon_combo.remove_all()
        self.fuzzy_combo.remove_all()
        try:
            recons = find_candidates(projects.projects[project], 'correspondences.xml', project)
            mels = find_candidates(projects.projects[project], 'mel.xml', project)
            fuzzies = find_candidates(projects.projects[project], 'fuz.xml', project)
            self.mel_combo.append_text('N/A')
            for mel in mels:
                self.mel_combo.append_text(mel)
            self.recon_combo.append_text('N/A')
            for recon in recons:
                self.recon_combo.append_text(recon)
            self.fuzzy_combo.append_text('N/A')
            for fuzzy in fuzzies:
                self.fuzzy_combo.append_text(fuzzy)
            # Defaults (overridden below if saved settings exist)
            self.mel_combo.set_active(0)                      # default N/A
            self.recon_combo.set_active(1 if recons else 0)   # default first recon if present
            self.fuzzy_combo.set_active(0)                    # default N/A
            self.upstream_entry.set_text('')
            # Restore last-used settings for this project
            saved = load_project_ui_settings(project)
            if saved.get('recon') and saved['recon'] in recons:
                self.recon_combo.set_active(recons.index(saved['recon']) + 1)
            if saved.get('mel') and saved['mel'] in mels:
                self.mel_combo.set_active(mels.index(saved['mel']) + 1)
            if saved.get('fuzzy') and saved['fuzzy'] in fuzzies:
                self.fuzzy_combo.set_active(fuzzies.index(saved['fuzzy']) + 1)
            self.setup_editor.load(projects.projects[project], project,
                                   saved.get('preset') or None, saved.get('setup'))
            if saved.get('upstream'):
                self.upstream_entry.set_text(saved['upstream'])
        except Exception as e:
            print("Could not parse mel/recon/fuzzy options from", project, e)


    def get_selected(self):
        sel = self.tree.get_selection()
        model, iter_ = sel.get_selected()
        if iter_ is None:
            return None
        project = model.get_value(iter_, 0)
        # read controls; 'N/A' selection resolves to None
        def combo_value(combo):
            t = combo.get_active_text()
            return None if (t is None or t == 'N/A') else t
        upstream_text = self.upstream_entry.get_text().strip()
        return {
            'project':  project,
            'mel':      combo_value(self.mel_combo),
            'recon':    combo_value(self.recon_combo),
            'fuzzy':    combo_value(self.fuzzy_combo),
            'preset':   self.setup_editor.preset(),
            # the languages and lexicons, if they are not the preset's
            'setup':    self.setup_editor.setup() if self.setup_editor.changed() else None,
            'upstream': upstream_text if upstream_text else None,
        }

_TABLE_PATTERNS = ['*.csv', '*.tsv', '*.tab', '*.txt']
LEXICON_FILES = [('Lexicons (*.xml, *.csv, *.tsv, *.txt)', ['*.xml'] + _TABLE_PATTERNS),
                 ('RE lexicons (*.xml)', ['*.xml']),
                 ('Tables of forms and glosses (*.csv, *.tsv, *.txt)', _TABLE_PATTERNS),
                 ALL_FILES]

# ---------------------------------------------------------------------------
# New Project assistant: a guided way to make a project, started from the
# project chooser. It asks for a name and the lexicons, then
# new_project.create_project writes the files and the projects.toml entry.
# ---------------------------------------------------------------------------

class _NewLanguage:
    """A language in the assistant: its lexicon's entries, shown in a Sheet
    (editable unless the lexicon is an XML file to be copied as it is)."""
    def __init__(self, source, stack_name, on_change):
        self.source_file = source.source_file
        self.stack_name = stack_name
        self.store = Gtk.ListStore(str, str)
        for form, gloss in source.entries:
            self.store.append([form, gloss])
        editable = self.source_file is None
        self.widget = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                              margin_start=8)
        if self.source_file:
            note = (f'Copied as it is from <tt>{GLib.markup_escape_text(self.source_file)}</tt>, '
                    f'keeping all its fields. You can edit its entries once the project is open.')
        else:
            note = ('Click <b>Add</b> for a new entry, type its form, press Tab and '
                    'type its gloss. <b>Delete</b> removes the selected entry.')
        self.widget.pack_start(wrapped_label(note), False, False, 0)
        self.sheet = Sheet(['Form', 'Gloss'], self.store, source.code,
                           on_change=lambda: None, editable=editable)
        self.widget.pack_start(self.sheet, True, True, 0)
        for signal in ('row-changed', 'row-inserted', 'row-deleted'):
            self.store.connect(signal, lambda *_: on_change())

    def entries(self):
        return [(row[0] or '', row[1] or '') for row in self.store]

    def entry_count(self):
        return sum(1 for form, _ in self.entries() if form.strip())

class NewProjectAssistant(Gtk.Assistant):
    """Make a new project: its name and folder, then its lexicons, then a
    summary of what will be written. on_created(name) is called once the
    project exists."""
    # columns of self.languages
    CODE, ENTRIES, FROM, LANGUAGE = range(4)

    def __init__(self, parent, on_created):
        super().__init__(title="New Project", transient_for=parent, modal=True)
        self.set_default_size(900, 620)
        self.on_created = on_created
        self.created = None
        self._ids = itertools.count(1)
        self.name_page = self._build_name_page()
        self.languages_page = self._build_languages_page()
        self.confirm_page = self._build_confirm_page()
        self.connect('prepare', self._on_prepare)
        self.connect('apply', self._on_apply)
        self.connect('cancel', lambda assistant: assistant.destroy())
        self.connect('close', self._on_close)
        self.show_all()

    # -- page 1: name and folder ------------------------------------------

    def _build_name_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=12)
        page.pack_start(wrapped_label(
            '<b>Start a new project</b>\n\n'
            'A project holds the lexicons of the languages you are comparing '
            'and a table of the correspondences between their sounds. This '
            'assistant makes a folder for the project, puts the lexicons in '
            'it, starts an empty table of correspondences, and adds the '
            'project to <tt>projects.toml</tt> so it appears in the list of '
            'projects.'), False, False, 0)

        grid = Gtk.Grid(column_spacing=8, row_spacing=8)
        self.name_entry = Gtk.Entry(hexpand=True, placeholder_text='e.g. ROMANCE')
        self.location_button = Gtk.FileChooserButton(
            title='Choose the folder to put the project in',
            action=Gtk.FileChooserAction.SELECT_FOLDER)
        self.location_button.set_current_folder(
            os.path.dirname(new_project.default_directory('x')))
        grid.attach(Gtk.Label(label='Project name:', xalign=1), 0, 0, 1, 1)
        grid.attach(self.name_entry, 1, 0, 1, 1)
        grid.attach(Gtk.Label(label='Put it in:', xalign=1), 0, 1, 1, 1)
        grid.attach(self.location_button, 1, 1, 1, 1)
        page.pack_start(grid, False, False, 0)

        self.folder_label = wrapped_label()
        page.pack_start(self.folder_label, False, False, 0)
        self.name_problem = wrapped_label()
        page.pack_start(self.name_problem, False, False, 0)

        self.name_entry.connect('changed', lambda _: self._check_name_page())
        self.location_button.connect('selection-changed',
                                     lambda _: self._check_name_page())
        self.append_page(page)
        self.set_page_type(page, Gtk.AssistantPageType.INTRO)
        self.set_page_title(page, 'Name')
        return page

    def project_name(self):
        return self.name_entry.get_text().strip()

    def project_directory(self):
        location = (self.location_button.get_filename()
                    or os.path.dirname(new_project.default_directory('x')))
        return os.path.join(location, self.project_name())

    def _check_name_page(self):
        name = self.project_name()
        problem = new_project.check_project(name, self.project_directory())
        self.folder_label.set_markup(
            f'Its files will go in <tt>{GLib.markup_escape_text(self.project_directory())}</tt>'
            if name else '')
        self.name_problem.set_markup(problem_markup(problem if name else None))
        self.set_page_complete(self.name_page, problem is None)

    # -- page 2: lexicons ---------------------------------------------------

    def _build_languages_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=12)
        page.pack_start(wrapped_label(
            'Add a lexicon for each language you are comparing.\n'
            '• <b>Add Lexicon Files…</b> picks lexicons you already have: RE '
            'lexicons (<tt>.xml</tt>), or tables (<tt>.csv</tt>, <tt>.tsv</tt>) '
            'with the form in the first column and the gloss in the second. '
            'Pick several files to add several languages at once.\n'
            '• <b>New Language</b> lets you type a language’s entries yourself.\n'
            'A language’s code (e.g. <tt>es</tt>) names its lexicon file; '
            'double-click it to change it.'), False, False, 0)

        self.languages = Gtk.ListStore(str, int, str, object)
        self.languages_view = Gtk.TreeView(model=self.languages)
        code_cell = Gtk.CellRendererText(editable=True)
        code_cell.connect('edited', self._on_code_edited)
        commit_on_focus_out(code_cell, lambda path, text: self._on_code_edited(code_cell, path, text))
        self.code_column = Gtk.TreeViewColumn('Language', code_cell, text=self.CODE)
        self.languages_view.append_column(self.code_column)
        count_cell = Gtk.CellRendererText(xalign=1.0)
        self.languages_view.append_column(
            Gtk.TreeViewColumn('Entries', count_cell, text=self.ENTRIES))
        from_column = Gtk.TreeViewColumn('From', Gtk.CellRendererText(
            ellipsize=Pango.EllipsizeMode.MIDDLE), text=self.FROM)
        from_column.set_expand(True)
        self.languages_view.append_column(from_column)
        self.languages_view.get_selection().connect('changed', self._on_language_selected)

        languages_scroller = Pane(vexpand=True)
        languages_scroller.add(self.languages_view)
        buttons = Gtk.Box(spacing=4)
        buttons.add(make_clickable_button('Add Lexicon Files…', self._on_add_files))
        buttons.add(make_clickable_button('New Language', self._on_new_language))
        buttons.add(make_clickable_button('Remove', self._on_remove_language))
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        left.pack_start(languages_scroller, True, True, 0)
        left.pack_start(buttons, False, False, 0)

        self.entries_stack = Gtk.Stack()
        self.entries_stack.add_named(
            wrapped_label('<i>Add a language to see its entries here.</i>'), 'none')

        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        paned.pack1(left, resize=True, shrink=False)
        paned.pack2(self.entries_stack, resize=True, shrink=False)
        paned.set_position(380)
        page.pack_start(paned, True, True, 0)

        self.languages_problem = wrapped_label()
        page.pack_start(self.languages_problem, False, False, 0)

        self.append_page(page)
        self.set_page_type(page, Gtk.AssistantPageType.CONTENT)
        self.set_page_title(page, 'Lexicons')
        return page

    def _add_language(self, source, origin):
        language = _NewLanguage(source, f'language{next(self._ids)}',
                                self._check_languages_page)
        self.entries_stack.add_named(language.widget, language.stack_name)
        language.widget.show_all()
        row = self.languages.append([source.code, language.entry_count(),
                                     origin, language])
        self.languages_view.get_selection().select_iter(row)
        self._check_languages_page()
        return row

    lexicon_folder = os.path.expanduser('~')   # where Add Lexicon Files… opens

    def _on_add_files(self, _button):
        filenames = choose_file(self, 'Add Lexicon Files', Gtk.FileChooserAction.OPEN,
                                NewProjectAssistant.lexicon_folder, LEXICON_FILES,
                                multiple=True) or []
        if filenames:
            NewProjectAssistant.lexicon_folder = os.path.dirname(filenames[0])
        problems = []
        for filename in filenames:
            try:
                source = new_project.read_lexicon_file(filename)
            except (ValueError, OSError, UnicodeDecodeError) as e:
                problems.append(f'{os.path.basename(filename)}: {e}')
                continue
            self._add_language(source, os.path.basename(filename))
        if problems:
            show_message(self, 'Some files could not be read.', '\n\n'.join(problems),
                         Gtk.MessageType.WARNING)

    def _on_new_language(self, _button):
        codes = {row[self.CODE] for row in self.languages}
        n = 1
        while f'lang{n}' in codes:
            n += 1
        row = self._add_language(new_project.LanguageSource(f'lang{n}'), 'typed in')
        # let the user name it right away
        self.languages_view.grab_focus()
        self.languages_view.set_cursor(self.languages.get_path(row),
                                       self.code_column, True)

    def _on_remove_language(self, _button):
        model, row = self.languages_view.get_selection().get_selected()
        if row is None:
            return
        self.entries_stack.remove(model[row][self.LANGUAGE].widget)
        model.remove(row)
        self._check_languages_page()

    def _on_code_edited(self, _cell, path, text):
        self.languages[path][self.CODE] = text.strip()
        self._check_languages_page()

    def _on_language_selected(self, selection):
        model, row = selection.get_selected()
        self.entries_stack.set_visible_child_name(
            model[row][self.LANGUAGE].stack_name if row else 'none')

    def language_sources(self):
        return [new_project.LanguageSource(row[self.CODE],
                                           row[self.LANGUAGE].entries(),
                                           row[self.LANGUAGE].source_file)
                for row in self.languages]

    def _check_languages_page(self):
        for row in self.languages:
            count = row[self.LANGUAGE].entry_count()
            if row[self.ENTRIES] != count:
                row[self.ENTRIES] = count
        problem = new_project.check_languages(self.language_sources())
        self.languages_problem.set_markup(problem_markup(problem))
        self.set_page_complete(self.languages_page, problem is None)

    # -- page 3: summary ----------------------------------------------------

    def _build_confirm_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=12)
        self.summary_label = wrapped_label()
        page.pack_start(self.summary_label, False, False, 0)
        self.append_page(page)
        self.set_page_type(page, Gtk.AssistantPageType.CONFIRM)
        self.set_page_title(page, 'Create')
        self.set_page_complete(page, True)
        return page

    def summary_markup(self):
        esc = GLib.markup_escape_text
        name = self.project_name()
        lines = [f'<b>{esc(name)}</b> will be made in '
                 f'<tt>{esc(self.project_directory())}</tt>, with these files:', '']
        for source in self.language_sources():
            if source.source_file:
                how = f'copied from {esc(os.path.basename(source.source_file))}'
            else:
                how = plural(sum(1 for form, _ in source.entries if form.strip()),
                              'entry', 'entries')
            lines.append(f'  • <tt>{esc(new_project.lexicon_filename(name, source.code))}</tt>'
                         f' — {how}')
        lines.append(f'  • <tt>{esc(new_project.correspondences_filename(name))}</tt>'
                     f' — an empty table of correspondences')
        lines += ['', 'and it will be added to <tt>projects.toml</tt>.', '',
                  'Click <b>Apply</b> to make the project and open it. Then add '
                  'correspondences, set the syllable canon (it starts as the '
                  f'placeholder <tt>{esc(new_project.PLACEHOLDER_CANON)}</tt>), '
                  'and click <b>Batch All Upstream</b>.']
        return '\n'.join(lines)

    # -- signals ------------------------------------------------------------

    def _on_prepare(self, _assistant, page):
        if page is self.name_page:
            self._check_name_page()
        elif page is self.languages_page:
            self._check_languages_page()
        elif page is self.confirm_page:
            self.summary_label.set_markup(self.summary_markup())

    def _on_apply(self, _assistant):
        try:
            new_project.create_project(self.project_name(),
                                       self.project_directory(),
                                       self.language_sources())
            self.created = self.project_name()
        except Exception as e:
            show_message(self, 'The project could not be made.', str(e),
                         Gtk.MessageType.ERROR)

    def _on_close(self, _assistant):
        # 'close' follows 'apply'; if making the project failed, stay open so
        # the user can fix the problem and apply again
        if self.created:
            self.destroy()
            self.on_created(self.created)

# ---------------------------------------------------------------------------
# Import Project: add a project folder already on disk, or every project in a
# folder of them, to projects.toml. import_project finds and adds them.
# ---------------------------------------------------------------------------

def _found_markup(found):
    """What the Import Project dialog says it found in a project folder."""
    esc = GLib.markup_escape_text
    if found.registered_as:
        return f'<i>already in the list, as {esc(found.registered_as)}</i>'
    languages = found.languages
    shown = ', '.join(languages[:6]) + (', …' if len(languages) > 6 else '')
    parts = [f'{plural(len(languages), "lexicon")} ({esc(shown)})']
    if found.tables:
        parts.append(f'{plural(len(found.tables), "table")} of correspondences')
    else:
        parts.append('<i>no table of correspondences: an empty one will be added</i>')
    if found.mels:
        parts.append(plural(len(found.mels), 'MEL'))
    return ' · '.join(parts)

class ImportProjectDialog(Gtk.Dialog):
    """Add projects already on disk to the list of projects.
    run_for_names() returns the names of those added."""
    # columns of self.store
    ADD, NAME, FOUND, FOLDER, AVAILABLE = range(5)
    last_folder = os.path.dirname(new_project.repo_root())

    def __init__(self, parent):
        super().__init__(title='Import Project', transient_for=parent, modal=True)
        self.set_default_size(860, 440)
        self.add_button(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL)
        self.add_button('Add to Projects', Gtk.ResponseType.OK)
        self.set_default_response(Gtk.ResponseType.OK)

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=12)
        self.get_content_area().pack_start(vbox, True, True, 0)
        vbox.pack_start(wrapped_label(
            'Choose the folder of a project you already have, or a folder holding '
            'several projects, to add it to the list of projects. Its files stay '
            'where they are: only its name and folder are written to '
            '<tt>projects.toml</tt>.'), False, False, 0)

        row = Gtk.Box(spacing=8)
        row.pack_start(Gtk.Label(label='Folder:'), False, False, 0)
        self.folder_entry = Gtk.Entry(
            hexpand=True, placeholder_text='click Choose…, or type or paste a path')
        self.folder_entry.set_activates_default(True)
        self.folder_entry.connect('changed', lambda _: self.show_folder())
        row.pack_start(self.folder_entry, True, True, 0)
        row.pack_start(make_clickable_button('Choose…', self.on_choose), False, False, 0)
        vbox.pack_start(row, False, False, 0)

        self.store = Gtk.ListStore(bool, str, str, str, bool)
        self.view = Gtk.TreeView(model=self.store)
        toggle = Gtk.CellRendererToggle()
        toggle.connect('toggled', self.on_toggled)
        self.view.append_column(Gtk.TreeViewColumn(
            'Add', toggle, active=self.ADD, activatable=self.AVAILABLE,
            sensitive=self.AVAILABLE))
        name = Gtk.CellRendererText()
        name.connect('edited', self.on_name_edited)
        commit_on_focus_out(name, lambda path, text: self.on_name_edited(name, path, text))
        self.view.append_column(Gtk.TreeViewColumn(
            'Name', name, text=self.NAME, editable=self.AVAILABLE,
            sensitive=self.AVAILABLE))
        found = Gtk.CellRendererText(wrap_mode=Pango.WrapMode.WORD, wrap_width=380)
        self.view.append_column(Gtk.TreeViewColumn(
            'Found', found, markup=self.FOUND, sensitive=self.AVAILABLE))
        folder = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.START)
        column = Gtk.TreeViewColumn('Folder', folder, text=self.FOLDER,
                                    sensitive=self.AVAILABLE)
        column.set_expand(True)
        self.view.append_column(column)
        self.view.set_tooltip_text('Click a name to change it. Untick a project '
                                   'to leave it out.')
        scroller = Gtk.ScrolledWindow(vexpand=True)
        scroller.add(self.view)
        vbox.pack_start(scroller, True, True, 0)

        self.message = wrapped_label()
        vbox.pack_start(self.message, False, False, 0)
        self.shown_folder = None
        self.show_all()
        self.refresh()

    def show_folder(self):
        """List the projects in the folder typed or chosen."""
        folder = os.path.expanduser(self.folder_entry.get_text().strip())
        if folder == self.shown_folder:
            return
        self.shown_folder = folder
        self.store.clear()
        if folder and os.path.isdir(folder):
            for found in import_project.find_projects(folder):
                available = found.registered_as is None
                self.store.append([available, found.name, _found_markup(found),
                                   found.directory, available])
        self.refresh()

    def chosen(self):
        """The (name, folder) of each project ticked."""
        return [(row[self.NAME].strip(), row[self.FOLDER])
                for row in self.store if row[self.ADD]]

    def refresh(self):
        esc = GLib.markup_escape_text
        folder, chosen, problem = self.shown_folder, self.chosen(), None
        if not folder:
            markup = ''
        elif not os.path.isdir(folder):
            markup = f'There is no folder <tt>{esc(folder)}</tt>.'
        elif len(self.store) == 0:
            markup = (f'There are no projects in <tt>{esc(folder)}</tt> or in the '
                      f'folders in it. A project’s folder holds its lexicons, files '
                      f'named <tt>NAME.&lt;language&gt;.data.xml</tt>; '
                      f'<b>New Project…</b> makes a project from lexicons in other files.')
        elif chosen:
            problem = import_project.check_import(chosen)
            markup = problem_markup(problem) if problem else (
                f'<b>Add to Projects</b> will add '
                f'{esc(", ".join(name for name, _ in chosen))}.')
        elif not any(row[self.AVAILABLE] for row in self.store):
            markup = 'Everything here is in the list of projects already.'
        else:
            markup = 'Tick the projects to add.'
        self.message.set_markup(markup)
        self.set_response_sensitive(Gtk.ResponseType.OK,
                                    bool(chosen) and problem is None)

    def on_toggled(self, _renderer, path):
        self.store[path][self.ADD] = not self.store[path][self.ADD]
        self.refresh()

    def on_name_edited(self, _renderer, path, text):
        self.store[path][self.NAME] = text.strip()
        self.refresh()

    def on_choose(self, _button):
        shown = self.shown_folder
        folder = choose_file(self, 'Choose a Project Folder',
                             Gtk.FileChooserAction.SELECT_FOLDER,
                             shown if shown and os.path.isdir(shown)
                             else ImportProjectDialog.last_folder)
        if folder:
            ImportProjectDialog.last_folder = os.path.dirname(folder)
            self.folder_entry.set_text(folder)

    def run_for_names(self):
        """Run the dialog and add the projects ticked; their names, or [] if
        cancelled."""
        names = []
        while self.run() == Gtk.ResponseType.OK:
            chosen = self.chosen()
            try:
                import_project.import_projects(chosen)
            except Exception as e:
                self.message.set_markup(problem_markup(f'Could not add them: {e}'))
                continue
            names = [name for name, _ in chosen]
            break
        self.destroy()
        return names
