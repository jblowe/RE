"""Before Batch All Upstream (REgtk): the rows of the run's tables whose ∅
reflexes may make a parse go on forever (RE.endless_in), in a dialog that
links to each and asks whether to run anyway."""

import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, GLib

import RE

RUN_ANYWAY = 1
MOST = 3            # chains named for a language; the others are counted


def endless_findings(parameter_tree, tree, languages):
    """[(proto_language, language, chains)]: each table of the run with
    each language it parses (tree: proto-language -> its daughters; of
    those, languages and the proto-languages below) whose parse may never
    end, and its chains (RE.endless_chains)."""
    found = []
    for proto, params in parameter_tree.items():
        daughters = [d for d in tree.get(proto, ()) if d in languages or d in tree]
        for language, chains in RE.endless_in(params, daughters).items():
            found.append((proto, language, chains))
    return found


def why(chain, round_, language):
    """Why a chain may go on, as the dialog says: 'These rows are ∅ in y,
    … *he, *hehe, *hehehe, …'."""
    turn = ''.join(c.proto_form for c in chain)
    so = ', '.join('*' + turn * n for n in (1, 2, 3))
    if len(chain) == 1:
        return (f'This row is ∅ in {language}, so it takes no text, and can follow itself at one '
                f'place forever: {so}, … No context or blocking row stops it, and the syllable '
                f'canon allows {round_} {round_} …')
    return (f'These rows are ∅ in {language}, so they take no text, and can take turns at one '
            f'place forever: {so}, … No context or blocking row stops them, and the syllable '
            f'canon allows {round_} {round_} …')


def endless_dialog(parent, findings, show_row):
    """The dialog: for each language whose parse may never end, why, and
    its rows as links (a row clicked is shown by show_row(proto_language,
    correspondence), and the dialog answers Cancel); Run anyway, and
    Cancel, the default."""
    dialog = Gtk.MessageDialog(transient_for=parent, modal=True,
                               message_type=Gtk.MessageType.WARNING,
                               buttons=Gtk.ButtonsType.NONE, text='This run may never end')
    dialog.set_title('Batch All Upstream')
    area = dialog.get_message_area()
    esc = GLib.markup_escape_text
    rows = []                         # (proto_language, correspondence), by link

    def link(proto, c):
        rows.append((proto, c))
        return f'<a href="{len(rows) - 1}"><tt>{esc(f"{c.id} *{c.proto_form}")}</tt></a>'

    def on_link(_label, uri):
        dialog.response(Gtk.ResponseType.CANCEL)
        show_row(*rows[int(uri)])
        return True

    def label(markup, dim=False, framed=False):
        widget = Gtk.Label(xalign=0, wrap=True, max_width_chars=64)
        widget.set_markup(f'<span alpha="70%">{markup}</span>' if dim else markup)
        widget.connect('activate-link', on_link)
        if framed:
            frame = Gtk.Frame()
            widget.set_margin_start(8)
            widget.set_margin_end(8)
            widget.set_margin_top(4)
            widget.set_margin_bottom(4)
            frame.add(widget)
            area.pack_start(frame, False, False, 0)
        else:
            area.pack_start(widget, False, False, 0)
        return widget

    for proto, language, chains in findings:
        for n, (chain, round_) in enumerate(chains[:MOST]):
            lead = f'Parsing <b>{esc(language)}</b> may never end. ' if n == 0 else ''
            label(lead + esc(why(chain, round_, language)))
            label(f'<span alpha="70%">{esc(language)}</span>   '
                  + ', '.join(link(proto, c) for c in chain), framed=True)
        if len(chains) > MOST:
            label(f'and {len(chains) - MOST} more such in {esc(language)}', dim=True)
    label('Click a row to show it in the correspondences (the run is not started). A context '
          'on one of them, or a row that blocks it, stops the chain.', dim=True)
    label('Run anyway: if the chain does end, the run is as usual; if not, it fails, naming '
          'these rows.', dim=True)
    dialog.add_button('Run anyway', RUN_ANYWAY)
    cancel = dialog.add_button('Cancel', Gtk.ResponseType.CANCEL)
    cancel.get_style_context().add_class('suggested-action')
    dialog.set_default_response(Gtk.ResponseType.CANCEL)
    area.show_all()
    return dialog


def ask_to_run(parent, findings, show_row):
    """Whether to run anyway (see endless_dialog)."""
    dialog = endless_dialog(parent, findings, show_row)
    answer = dialog.run()
    dialog.destroy()
    return answer == RUN_ANYWAY
