"""The run setup editor: which languages a run reads, and from which
lexicons (presets.RunSetup), as a list of the project's languages, each
with a box to tick and a menu of its lexicons, under a menu of the
project's presets. The project chooser shows it; a setup changed from its
preset can be saved as a preset, or used as it is (the chooser remembers
it in re_settings.toml). In the main window, RunSetupButton pops it up,
with the MEL and fuzzy files, to change what the project open runs."""
import gi
gi.require_version('Gtk', '3.0')
from gi.repository import GLib, Gtk

import presets
from gtk_common import Pane, make_clickable_button, show_message

DEFAULT_NAME = 'Default'     # the menu's name for no preset: all languages, their own lexicons


def setup_label(preset, changed):
    """How the status bar names a setup: 'BIG', 'BIG, changed', 'Default,
    changed', or None for the default as it is."""
    if not preset and not changed:
        return None
    return (preset or DEFAULT_NAME) + (', changed' if changed else '')


class RunSetupEditor(Gtk.Box):
    RUN, LANGUAGE, LEXICON, LEXICONS = range(4)    # columns of self.store

    def __init__(self, on_change=lambda: None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.on_change = on_change
        self.project_path = self.project_code = None
        self.own = {}               # language -> the lexicon named after it
        self.presets = {}           # name -> RunSetup
        self._loading = False
        self.after_dialog = lambda: None    # called when the Save as Preset dialog closes

        bar = Gtk.Box(spacing=6)
        bar.pack_start(Gtk.Label(label='Languages:'), False, False, 0)
        self.preset_combo = Gtk.ComboBoxText()
        self.preset_combo.set_tooltip_text(
            f'{DEFAULT_NAME} reads every language from its own lexicon, LANG.data.xml; '
            f'a preset (PROJECT.name.preset.toml) reads the languages and lexicons it lists')
        self.preset_combo.connect('changed', self._on_preset_chosen)
        bar.pack_start(self.preset_combo, False, False, 0)
        self.changed_label = Gtk.Label(xalign=0)
        bar.pack_start(self.changed_label, False, False, 0)
        self.save_as_button = make_clickable_button('Save as Preset…', lambda _: self._ask_name())
        self.save_button = make_clickable_button('Save', lambda _: self.save())
        self.save_button.set_no_show_all(True)     # shown only for a preset changed
        bar.pack_end(self.save_as_button, False, False, 0)
        bar.pack_end(self.save_button, False, False, 0)
        self.pack_start(bar, False, False, 0)

        # language, its lexicon, whether it is run, and a menu of its lexicons
        self.store = Gtk.ListStore(bool, str, str, Gtk.ListStore)
        self.view = Gtk.TreeView(model=self.store)
        run = Gtk.CellRendererToggle()
        run.connect('toggled', self._on_toggled)
        self.view.append_column(Gtk.TreeViewColumn('Run', run, active=self.RUN))
        self.view.append_column(Gtk.TreeViewColumn('Language', Gtk.CellRendererText(),
                                                   text=self.LANGUAGE))
        lexicon = Gtk.CellRendererCombo(editable=True, has_entry=False, text_column=0)
        lexicon.connect('changed', self._on_lexicon_chosen)
        column = Gtk.TreeViewColumn('Lexicon', lexicon, text=self.LEXICON, model=self.LEXICONS)
        column.set_expand(True)
        self.view.append_column(column)
        self.view.set_tooltip_text('Untick a language to leave it out of the run; '
                                   'click its lexicon to read another one of it')
        pane = Pane(vexpand=True, hexpand=True)
        pane.set_min_content_height(140)
        pane.add(self.view)
        self.pack_start(pane, True, True, 0)
        self._refresh()

    # --- loading ---------------------------------------------------------

    def load(self, project_path, project_code, preset=None, setup=None):
        """Show the project's languages as preset (a name, or None for the
        default) has them, or as setup (a RunSetup changed from it) has
        them if one is given. A preset that is gone is the default."""
        self.project_path, self.project_code = project_path, project_code
        self._loading = True
        try:
            lexicons = presets.project_lexicons(project_path, project_code)
            self.own = {lg: files[0] for lg, files in lexicons.items() if files}
            self.store.clear()
            for language, files in lexicons.items():
                menu = Gtk.ListStore(str)
                for f in files:
                    menu.append([f])
                self.store.append([True, language, files[0] if files else '', menu])
            self._read_presets()
            if preset not in self.presets:
                preset = None
            self._fill_combo(preset)
            self.apply(setup if setup is not None else self._preset_setup(preset))
        except Exception:
            # show nothing rather than the last project's languages
            self.project_path = self.project_code = None
            self.store.clear()
            self.presets = {}
            self._fill_combo(None)
            raise
        finally:
            self._loading = False
        self._refresh()

    def _read_presets(self):
        self.presets = {}
        for name in presets.preset_names(self.project_path, self.project_code):
            try:
                self.presets[name] = presets.read_preset(self.project_path, self.project_code, name)
            except Exception as e:      # listed, and opening the project will say why
                print(f'The preset {name} cannot be read: {e}')
                self.presets[name] = None

    def _fill_combo(self, select):
        self._loading, was = True, self._loading
        self.preset_combo.remove_all()
        self.preset_combo.append_text(DEFAULT_NAME)
        names = sorted(self.presets)
        for name in names:
            self.preset_combo.append_text(name)
        self.preset_combo.set_active(names.index(select) + 1 if select in names else 0)
        self._loading = was

    def _preset_setup(self, name):
        return (self.presets.get(name) if name else None) or presets.DEFAULT

    def apply(self, setup):
        """Tick and choose as setup says (a language it gives a lexicon
        the project does not have keeps its own)."""
        for row in self.store:
            language = row[self.LANGUAGE]
            row[self.RUN] = setup.languages is None or language in setup.languages
            files = [r[0] for r in row[self.LEXICONS]]
            wanted = setup.lexicons.get(language)
            row[self.LEXICON] = wanted if wanted in files else self.own.get(language, '')
        self._refresh()

    # --- what it says ----------------------------------------------------

    def preset(self):
        """The preset chosen, or None for the default."""
        text = self.preset_combo.get_active_text()
        return None if text in (None, DEFAULT_NAME) else text

    def setup(self):
        """The setup the rows show."""
        run = [row[self.LANGUAGE] for row in self.store if row[self.RUN]]
        languages = None if len(run) == len(self.store) else run
        lexicons = {row[self.LANGUAGE]: row[self.LEXICON] for row in self.store
                    if row[self.LEXICON] and row[self.LEXICON] != self.own.get(row[self.LANGUAGE])}
        return presets.RunSetup(languages, lexicons)

    def changed(self):
        """Whether the rows differ from the preset chosen."""
        return self.setup() != self._as_shown(self._preset_setup(self.preset()))

    def _as_shown(self, setup):
        """setup as the rows would show it: its languages that the project
        has, all of them as None, and only lexicons other than their own."""
        languages = setup.languages
        if languages is not None:
            languages = [row[self.LANGUAGE] for row in self.store if row[self.LANGUAGE] in languages]
            if len(languages) == len(self.store):
                languages = None
        lexicons = {lg: fn for lg, fn in setup.lexicons.items() if fn != self.own.get(lg)}
        return presets.RunSetup(languages, lexicons)

    # --- editing ---------------------------------------------------------

    def _on_preset_chosen(self, _combo):
        if not self._loading:
            self.apply(self._preset_setup(self.preset()))

    def _on_toggled(self, _cell, path):
        self.store[path][self.RUN] = not self.store[path][self.RUN]
        self._refresh()

    def _on_lexicon_chosen(self, _cell, path, chosen):
        menu = self.store[path][self.LEXICONS]
        self.store[path][self.LEXICON] = menu.get_value(chosen, 0)
        self._refresh()

    def _refresh(self):
        changed = bool(self.project_path) and self.changed()
        preset = self.preset()
        self.changed_label.set_markup('<i>changed</i>' if changed else '')
        self.save_button.set_visible(bool(changed and preset))
        self.save_button.set_label(f'Save to {preset}' if preset else 'Save')
        self.save_as_button.set_sensitive(bool(self.project_path))
        if not self._loading:
            self.on_change()

    # --- saving ----------------------------------------------------------

    def save(self):
        """Write the rows to the preset chosen."""
        if self.preset():
            self.save_as(self.preset())

    def save_as(self, name):
        """Write the rows as the preset name, and choose it. A preset of
        every language, each from its own lexicon, lists them, so that it
        says something (and a language added later is not in it)."""
        setup = self.setup()
        if setup == presets.DEFAULT:
            setup = presets.RunSetup([row[self.LANGUAGE] for row in self.store])
        presets.write_preset(self.project_path, self.project_code, name, setup)
        self._read_presets()
        self._fill_combo(name)
        self._refresh()

    def _ask_name(self):
        parent = self.get_toplevel()
        dialog = Gtk.Dialog(title='Save as Preset', transient_for=parent if parent.is_toplevel() else None,
                            modal=True)
        dialog.add_button('Cancel', Gtk.ResponseType.CANCEL)
        dialog.add_button('Save', Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        box = dialog.get_content_area()
        box.set_spacing(6)
        box.set_border_width(10)
        box.add(Gtk.Label(label=f'Saved as {self.project_code}.name.preset.toml in the project, '
                                f'for anyone who has it.', xalign=0))
        entry = Gtk.Entry(activates_default=True, placeholder_text='noOCS')
        if self.preset():
            entry.set_text(self.preset())
        box.add(entry)
        error = Gtk.Label(xalign=0)
        box.add(error)
        dialog.show_all()
        while dialog.run() == Gtk.ResponseType.OK:
            name = entry.get_text().strip()
            problem = presets.check_name(name)
            if problem is None and name in self.presets and name != self.preset():
                problem = f'There is a preset {name} already: choose it and click Save to change it.'
            if problem:
                error.set_markup(f'<span foreground="#c01c28">{problem}</span>')
                continue
            try:
                self.save_as(name)
            except OSError as e:
                show_message(dialog, 'The preset could not be saved.', str(e), Gtk.MessageType.ERROR)
                continue
            break
        dialog.destroy()
        self.after_dialog()


NONE = 'None'      # the MEL and fuzzy menus' name for none


def run_setup_label(preset, changed, mel, fuzzy):
    """How the run setup button names what a run uses: 'Languages: BIG,
    changed · MEL: hand · Fuzzy: none'."""
    return (f'Languages: {setup_label(preset, changed) or "all"} · '
            f'MEL: {mel or "none"} · Fuzzy: {fuzzy or "none"}')


class RunSetupButton(Gtk.MenuButton):
    """What the project open runs (run_setup_label). Clicked, it pops up
    menus of the project's MEL and fuzzy files above a RunSetupEditor, to
    change them there; Use These Settings calls apply(preset, setup, mel,
    fuzzy) (setup: a RunSetup, or None for the preset's; mel, fuzzy: names,
    or None), which changes them in the project and returns whether it
    did."""

    def __init__(self, apply):
        super().__init__()
        self.apply = apply
        self.current = None         # (project_path, project_code, preset, setup, mel, fuzzy) run now
        self._shown = None          # what the popover showed when popped up
        self.set_tooltip_text('What the next run uses: which languages, from which lexicons, '
                              'and the MEL and fuzzy file. Click to change them')
        content = Gtk.Box(spacing=4)
        self.label = Gtk.Label()
        content.pack_start(self.label, False, False, 0)
        content.pack_start(Gtk.Image.new_from_icon_name('pan-down-symbolic', Gtk.IconSize.BUTTON),
                           False, False, 0)
        content.show_all()
        self.add(content)

        # Not modal: a modal popover closes when a menu of its own (a
        # lexicon's, the presets') or the Save as Preset dialog opens. So
        # it closes with its buttons, or this one.
        self.popover = Gtk.Popover(modal=False)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=8)
        files = Gtk.Box(spacing=6)
        self.mel_combo, self.fuzzy_combo = Gtk.ComboBoxText(), Gtk.ComboBoxText()
        self.mel_combo.set_tooltip_text('With a MEL (a list of meanings grouping glosses), only '
                                        'forms whose glosses share a meaning go into a set')
        self.fuzzy_combo.set_tooltip_text('With a fuzzy file, each form is tried as it is and '
                                          'as fuzzied')
        for name, combo in (('MEL:', self.mel_combo), ('Fuzzy:', self.fuzzy_combo)):
            files.pack_start(Gtk.Label(label=name), False, False, 0)
            files.pack_start(combo, False, False, 0)
            combo.connect('changed', lambda _combo: self._update())
        box.pack_start(files, False, False, 0)
        self.editor = RunSetupEditor(on_change=self._update)
        self.editor.after_dialog = self.popover.popup
        box.pack_start(self.editor, True, True, 0)
        buttons = Gtk.Box(spacing=6)
        self.use_button = make_clickable_button('Use These Settings', lambda _: self._use())
        self.use_button.set_tooltip_text('Run with these in place of what is open. The tables '
                                         'stay as they are; the last run is kept, to compare '
                                         'the next with')
        buttons.pack_end(self.use_button, False, False, 0)
        buttons.pack_end(make_clickable_button('Cancel', lambda _: self.popover.popdown()),
                         False, False, 0)
        box.pack_start(buttons, False, False, 0)
        box.show_all()
        self.popover.add(box)
        self.popover.set_size_request(560, 420)
        self.popover.connect('show', self._on_show)
        self.set_popover(self.popover)
        self.set_current(None, None)

    def set_current(self, project_path, project_code, preset=None, setup=None, mel=None,
                    fuzzy=None):
        """The project open (None: none) and what it runs: preset (a name,
        or None for the default), setup (a RunSetup changed from it, or
        None), mel and fuzzy (names, or None)."""
        self.current = ((project_path, project_code, preset, setup, mel, fuzzy)
                        if project_path else None)
        self.label.set_text(run_setup_label(preset, setup is not None, mel, fuzzy)
                            if project_path else 'No project open')
        self.set_sensitive(self.current is not None)

    def _on_show(self, _popover):
        """Show what is run now, whatever was changed and not used before."""
        self._shown = None
        path, code, preset, setup, mel, fuzzy = self.current
        try:
            self.editor.load(path, code, preset, setup)
        except Exception as e:
            print(f'The languages cannot be listed: {e}')
        for combo, suffix, chosen in ((self.mel_combo, 'mel.xml', mel),
                                      (self.fuzzy_combo, 'fuz.xml', fuzzy)):
            combo.remove_all()
            combo.append_text(NONE)
            names = presets.find_candidates(path, suffix, code)
            for name in names:
                combo.append_text(name)
            combo.set_active(names.index(chosen) + 1 if chosen in names else 0)
        self._shown = self._choice()
        self._update()

    def _choice(self):
        """(preset, setup, mel, fuzzy) as the popover shows them."""
        def name(combo):
            text = combo.get_active_text()
            return None if text in (None, NONE) else text
        return (self.editor.preset(), self.editor.setup(),
                name(self.mel_combo), name(self.fuzzy_combo))

    def _update(self):
        if self._shown is not None:
            self.use_button.set_sensitive(self._choice() != self._shown)

    def _use(self):
        preset, setup, mel, fuzzy = self._choice()
        if not self.editor.changed():
            setup = None
        self.popover.popdown()
        # later: applying them makes the window's widgets again, this one too
        GLib.idle_add(lambda: self.apply(preset, setup, mel, fuzzy) and False)
