// GNOME caches this entry point for the login session. Each installed release
// has its own local module URIs so its imports, icons and CSS stay together.
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

export default class Cadence extends Extension {
    enable() {
        this._settings = this.getSettings();
        this._status = GLib.build_filenamev([GLib.get_user_runtime_dir(), 'cadence-active']);
        this._current = this.dir.get_child('current');
        this._watch = this._current.monitor_file(Gio.FileMonitorFlags.NONE, null);
        this._watch.connect('changed', () => this._load());
        this._load();
    }

    async _load() {
        const request = {};
        this._request = request;
        if (this._timer) {
            GLib.source_remove(this._timer);
            this._timer = 0;
        }
        try {
            const [, contents] = this._current.load_contents(null);
            const id = new TextDecoder().decode(contents).trim();
            if (!/^[a-f0-9]{64}$/.test(id))
                throw new Error('Invalid Cadence release identifier');
            if (this._active?.id === id)
                return;

            const dir = this.dir.get_child('releases').get_child(id);
            const {default: Dictation} = await import(dir.get_child('dictation.js').get_uri());
            if (this._request !== request)
                return;
            const next = {id, ui: new Dictation(), css: dir.get_child('stylesheet.css')};
            if (!this._active?.ui.busy) {
                this._swap(next);
                return;
            }
            // Keep the previous recording, review cards and clipboard restore intact.
            this._timer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 300, () => {
                if (this._active.ui.busy)
                    return GLib.SOURCE_CONTINUE;
                this._timer = 0;
                try {
                    this._swap(next);
                } catch (e) {
                    this._failed(e);
                }
                return GLib.SOURCE_REMOVE;
            });
        } catch (e) {
            if (this._request === request)
                this._failed(e);
        }
    }

    _swap(next) {
        const previous = this._active;
        const theme = St.ThemeContext.get_for_stage(global.stage).get_theme();
        theme.load_stylesheet(next.css);
        previous?.ui.disable();
        try {
            next.ui.enable(this._settings);
        } catch (e) {
            theme.unload_stylesheet(next.css);
            try {
                next.ui.disable();
            } finally {
                previous?.ui.enable(this._settings);
            }
            throw e;
        }
        if (previous)
            theme.unload_stylesheet(previous.css);
        this._active = next;
        try {
            GLib.file_set_contents(this._status, next.id);
        } catch (e) {
            console.warn(e);
        }
    }

    _failed(e) {
        console.error(e);
        Main.notify('Cadence', this._active
            ? 'Update failed. Keeping the previous version.'
            : 'Could not start dictation. Run the Cadence installer again.');
    }

    disable() {
        this._request = null;
        this._watch.cancel();
        if (this._timer) {
            GLib.source_remove(this._timer);
            this._timer = 0;
        }
        if (this._active) {
            this._active.ui.disable();
            St.ThemeContext.get_for_stage(global.stage).get_theme().unload_stylesheet(this._active.css);
            this._active = null;
            GLib.unlink(this._status);
        }
        this._settings = null;
    }
}
