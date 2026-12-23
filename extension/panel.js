import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import * as Util from 'resource:///org/gnome/shell/misc/util.js';

const wave = new Gio.FileIcon({
    file: Gio.File.new_for_uri(import.meta.url).get_parent().get_child('panel-wave.svg'),
});

function openEditor(...args) {
    const path = GLib.build_filenamev([GLib.get_user_data_dir(), 'cadence-dictation', 'cadence.py']);
    Util.spawn(['/usr/bin/python3', path, ...args]);
}

export class CadencePanel {
    constructor(settings, hotkey, start, finish) {
        this.button = new PanelMenu.Button(0.5, 'Cadence');
        this.icon = new St.Icon({style_class: 'system-status-icon', icon_size: 19});
        this.button.add_child(this.icon);
        const {menu} = this.button;
        const header = new PopupMenu.PopupBaseMenuItem({reactive: false, can_focus: false});
        header.add_style_class_name('cadence-panel-header');
        header.add_child(new St.Label({text: 'Cadence', style_class: 'cadence-panel-title'}));
        this.status = new St.Label({x_expand: true, x_align: Clutter.ActorAlign.END,
            y_align: Clutter.ActorAlign.CENTER, style_class: 'cadence-panel-status'});
        header.add_child(this.status);
        menu.addMenuItem(header);
        menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        this.record = menu.addAction('Start Dictation', () => {
            if (this.listening)
                finish(false);
            else
                start();
        }, 'audio-input-microphone-symbolic');
        this.cancel = menu.addAction('Cancel Recording', () => finish(true), 'window-close-symbolic');
        menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        menu.addAction('Open Cadence', () => openEditor(), 'document-edit-symbolic');
        menu.addAction('Settings…', () => openEditor('--settings'), 'preferences-system-symbolic');
        menu.connect('open-state-changed', (_, open) => {
            if (open) {
                const [key] = settings.get_strv(hotkey);
                this.shortcut = (key || '').replaceAll('<Control>', 'Ctrl+').replace(/<([^>]+)>/g, '$1+').replace(/\+([a-z])$/, part => part.toUpperCase());
                this.updateStatus();
            }
        });
        this.update(false, false);
        Main.panel.addToStatusArea('cadence', this.button, 0, 'right');
    }

    update(listening, working) {
        if (this.listening === listening && this.working === working)
            return;
        this.listening = listening;
        this.working = working;
        if (listening || working)
            this.icon.icon_name = listening ? 'audio-input-microphone-symbolic' : 'content-loading-symbolic';
        else
            this.icon.gicon = wave;
        this.icon.style = listening ? 'color: #ff8187;' : working ? 'color: #ffca77;' : 'color: #54e68e;';
        this.record.label.text = listening ? 'Finish Dictation' : 'Start Dictation';
        this.record.setIcon(listening ? 'object-select-symbolic' : 'audio-input-microphone-symbolic');
        this.cancel.visible = listening;
        this.updateStatus();
    }

    updateStatus() {
        const state = this.listening ? 'Listening' : this.working ? 'Processing…' : 'Ready';
        this.status.text = this.shortcut ? `${state} · ${this.shortcut}` : state;
        this.button.accessible_name = `Cadence, ${this.status.text}`;
    }

    destroy() {
        this.button.destroy();
    }
}
