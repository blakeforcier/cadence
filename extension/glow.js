import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';
import Pango from 'gi://Pango';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const assets = Gio.File.new_for_uri(import.meta.url).get_parent();
const antigravityIcon = new Gio.FileIcon({file: assets.get_child('antigravity.png')});
const liveIcon = new Gio.FileIcon({file: assets.get_child('gemini-live.svg')});
const colors = {listening: '#54e68e', working: '#ffbf63', error: '#ff7478'};

const accents = {green: colors.listening, blue: '#80adf5', lilac: '#c0a2ff', mint: '#73dec0', rose: '#ff9eb6', amber: '#ffca77'};

function control(title, icon, onClick, primary = false) {
    const button = new St.Button({
        accessible_name: title, can_focus: false, reactive: true, track_hover: true,
        style_class: primary ? 'cadence-control cadence-accept' : 'cadence-control',
        y_align: Clutter.ActorAlign.CENTER,
    });
    if (icon)
        button.set_child(new St.Icon({icon_name: icon, icon_size: 17}));
    else
        button.label = title;
    button.connect('clicked', onClick);
    return button;
}

function toneIcon(name) {
    const file = assets.get_child(`tone-${name.toLowerCase().replaceAll(' ', '-')}.svg`);
    return new Gio.FileIcon({file});
}

export class Glow {
    constructor(monitor, finish, edit, chooseStyle, app = null) {
        const {x, y, width, height} = monitor;
        this.root = new St.Widget({x, y, width, height, reactive: false});
        this.rim = new St.Widget({width, height, opacity: 128});
        this.root.add_child(this.rim);
        // Animate only narrow strips, keeping the middle of the display untouched.
        const depth = Math.max(14, Math.min(28, Math.round(height / 72)));
        this.edges = [
            ['top', 0, 0, width, depth],
            ['bottom', 0, height - depth, width, depth],
            ['left', 0, 0, depth, height],
            ['right', width - depth, 0, depth, height],
        ].map(([side, x, y, width, height]) => {
            const edge = new St.Widget({x, y, width, height, opacity: 0, reactive: false});
            this.root.add_child(edge);
            return {side, edge};
        });

        const anchor = new St.Widget({
            layout_manager: new Clutter.BinLayout(), width, height: 54, y: height - 103,
        });
        this.root.add_child(anchor);
        this.edit = edit;
        this.chooseStyle = chooseStyle;
        const previewAnchor = new St.Widget({
            layout_manager: new Clutter.BinLayout(), width, height: height - 112,
        });
        this.root.add_child(previewAnchor);
        const above = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL,
            style_class: 'cadence-above', y_expand: true, x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.END});
        previewAnchor.add_child(above);
        this.preview = new St.Label({style_class: 'cadence-preview', visible: false,
            x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.END});
        this.preview.clutter_text.line_wrap = true;
        this.preview.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
        this.preview.clutter_text.ellipsize = 0;
        above.add_child(this.preview);
        this.toneMenu = new St.BoxLayout({style_class: 'cadence-tone-menu', reactive: true,
            orientation: Clutter.Orientation.VERTICAL, visible: false, x_align: Clutter.ActorAlign.CENTER});
        above.add_child(this.toneMenu);
        this.pill = new St.Widget({
            layout_manager: new Clutter.BinLayout(), style_class: 'cadence-pill',
            x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER,
        });
        anchor.add_child(this.pill);
        // Animate the light behind the content. Buttons and text never move.
        this.sheen = new St.Widget({style_class: 'cadence-sheen', opacity: 0,
            x_expand: true, y_expand: true});
        this.sheen.set_pivot_point(0.5, 0.5);
        this.pill.add_child(this.sheen);
        const content = new St.BoxLayout({style_class: 'cadence-status',
            x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER});
        this.icon = new St.Icon({icon_size: 24, y_align: Clutter.ActorAlign.CENTER});
        this.tone = new St.Button({style_class: 'cadence-tone', can_focus: false,
            track_hover: true, y_align: Clutter.ActorAlign.CENTER});
        const toneContents = new St.BoxLayout({style_class: 'cadence-tone-icons'});
        this.toneIcon = new St.Icon({icon_size: 18});
        this.arrow = new St.Icon({icon_name: 'pan-up-symbolic', icon_size: 12});
        toneContents.add_child(this.toneIcon);
        toneContents.add_child(this.arrow);
        this.tone.set_child(toneContents);
        this.tone.connect('clicked', () => {
            if (!this.closeTones())
                this.openTones();
        });
        this.caption = new St.Label({y_align: Clutter.ActorAlign.CENTER});
        this.cancel = control('Cancel recording', 'window-close-symbolic', () => finish(true));
        this.accept = control('Finish recording', 'object-select-symbolic', () => finish(false), true);
        content.add_child(this.cancel);
        this.destination = new St.Bin({y_align: Clutter.ActorAlign.CENTER});
        this.setApp(app);
        content.add_child(this.destination);
        content.add_child(this.icon);
        content.add_child(this.tone);
        content.add_child(this.caption);
        content.add_child(this.accept);
        this.pill.add_child(content);
        Main.layoutManager.addTopChrome(this.root);
        this.level = this.target = 0;
        this.last = GLib.get_monotonic_time();
    }

    setApp(app) {
        if (this.app === app)
            return;
        this.app = app;
        this.destination.set_child(app ? app.create_icon_texture(20) : null);
        this.destination.visible = Boolean(app);
    }

    openTones() {
        if (!this.tone.reactive || !this.tone.visible)
            return;
        const {tones, tone, remember, emojis} = this.appearance;
        const title = remember === 'all' ? 'Tone for this and future dictations' :
            remember === 'site' ? 'Save style for this website' :
            remember === 'app' ? 'Save style for this app' : 'Style for this recording';
        this.toneMenu.add_child(new St.Label({text: title, style_class: 'cadence-tone-title'}));
        this.options = new Map();
        let row;
        for (const [index, name] of tones.entries()) {
            if (index % 2 === 0) {
                row = new St.BoxLayout({style_class: 'cadence-tone-row'});
                this.toneMenu.add_child(row);
            }
            const selected = name === tone;
            const option = new St.Button({style_class: 'cadence-tone-option', reactive: true, x_expand: true,
                can_focus: false, track_hover: true, checked: selected, accessible_name: name});
            const items = new St.BoxLayout({style_class: 'cadence-tone-items'});
            items.add_child(new St.Icon({gicon: toneIcon(name), icon_size: 18}));
            items.add_child(new St.Label({text: name, x_expand: true, y_align: Clutter.ActorAlign.CENTER}));
            items.add_child(new St.Icon({icon_name: 'object-select-symbolic', icon_size: 14,
                opacity: selected ? 255 : 0}));
            option.set_child(items);
            option.connect('clicked', () => {
                if (!selected || remember)
                    this.chooseStyle('tone', name);
            });
            row.add_child(option);
            this.options.set(name, option);
        }
        this.toneMenu.add_child(new St.Label({text: 'Emoji level', style_class: 'cadence-tone-title'}));
        const levels = new St.BoxLayout({style_class: 'cadence-tone-row'});
        this.emojiOptions = new Map();
        for (const level of ['As spoken', 'None', 'Light', 'Moderate', 'Expressive']) {
            const option = new St.Button({style_class: 'cadence-tone-option cadence-emoji-option',
                label: level, x_expand: true, reactive: true, can_focus: false, track_hover: true,
                checked: emojis === level, accessible_name: 'Emoji level, ' + level});
            option.connect('clicked', () => {
                if (level !== emojis || remember)
                    this.chooseStyle('emojis', level);
            });
            this.emojiOptions.set(level, option);
            levels.add_child(option);
        }
        this.toneMenu.add_child(levels);
        const footer = new St.BoxLayout({style_class: 'cadence-tone-row'});
        this.memory = new St.Button({style_class: 'cadence-tone-option cadence-emoji-option',
            reactive: true, can_focus: false, track_hover: true, x_expand: true,
            checked: remember === 'all', accessible_name: 'Remember across apps'});
        const memoryLabel = new St.BoxLayout({style_class: 'cadence-tone-items'});
        memoryLabel.add_child(new St.Icon({icon_size: 16, icon_name: remember === 'all'
            ? 'object-select-symbolic' : 'radio-symbolic'}));
        memoryLabel.add_child(new St.Label({text: 'Remember across apps'}));
        this.memory.set_child(memoryLabel);
        this.memory.connect('clicked', () => this.chooseStyle('carry', remember !== 'all'));
        this.done = control('Done', null, () => this.closeTones(), true);
        footer.add_child(this.memory);
        footer.add_child(this.done);
        this.toneMenu.add_child(footer);
        this.toneMenu.show();
        if (this.preview.visible)
            this.showPreview(this.previewText);
        this.arrow.icon_name = 'pan-down-symbolic';
        // Keep the application's text field focused. Never grab the keyboard.
        this.outside = global.stage.connect('captured-event', (_stage, event) => {
            if (event.type() === Clutter.EventType.BUTTON_PRESS || event.type() === Clutter.EventType.TOUCH_BEGIN) {
                const [x, y] = event.get_coords();
                const target = global.stage.get_actor_at_pos(Clutter.PickMode.REACTIVE, x, y);
                if (!target || (!this.toneMenu.contains(target) && !this.tone.contains(target)))
                    this.closeTones();
            }
            return Clutter.EVENT_PROPAGATE;
        });
    }

    closeTones() {
        if (!this.toneMenu.visible)
            return false;
        global.stage.disconnect(this.outside);
        this.toneMenu.hide();
        this.toneMenu.destroy_all_children();
        if (this.preview.visible)
            this.showPreview(this.previewText);
        this.options = null;
        this.emojiOptions = null;
        this.arrow.icon_name = 'pan-up-symbolic';
        return true;
    }

    showPreview(text) {
        if (this.state !== 'listening' || !text)
            return;
        this.previewText = text;
        const scale = St.ThemeContext.get_for_stage(global.stage).scale_factor;
        const menuHeight = this.toneMenu.visible ? this.toneMenu.get_preferred_height(-1)[1] : 0;
        const space = this.root.height - 112 - menuHeight - 44 * scale;
        const limit = Math.min(this.appearance?.captionLines ?? 6, Math.max(1, Math.floor(space / (24 * scale))));
        // Use the actual caption font and Pango's UTF-8 line boundaries.
        const message = text.trim().replace(/\s+/gu, ' ');
        const layout = this.preview.clutter_text.get_layout().copy();
        layout.set_width(440 * scale * Pango.SCALE);
        layout.set_wrap(Pango.WrapMode.WORD_CHAR);
        layout.set_ellipsize(Pango.EllipsizeMode.NONE);
        layout.set_text(message, -1);
        const start = layout.get_line_count() - limit;
        if (start > 0) {
            const offset = layout.get_line_readonly(start).start_index;
            this.preview.text = new TextDecoder().decode(new TextEncoder().encode(message).subarray(offset));
        } else {
            this.preview.text = message;
        }
        this.preview.visible = Boolean(message);
    }

    measure(level) {
        this.target = level;
        this.lastSample = GLib.get_monotonic_time();
    }

    show(state, provider, appearance = null) {
        if (this.state === state && this.provider === provider && this.appearance === appearance)
            return;
        const listening = state === 'listening';
        if (this.state !== state) {
            if (this.animate)
                GLib.source_remove(this.animate);
            this.animate = 0;
            this.level = this.target = this.edgeLevel = this.sheen.opacity = 0;
            if (listening) {
                this.start = this.last = this.lastSample = GLib.get_monotonic_time();
                this.animate = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 33, () => this.frame());
            }
        }
        this.cancel.visible = this.accept.visible = listening;
        const reopen = this.closeTones();
        this.tone.visible = listening && !this.edit;
        const name = appearance?.tone;
        const canChoose = Boolean(appearance?.tones?.includes(name));
        this.tone.reactive = this.arrow.visible = canChoose;
        this.tone.accessible_name = canChoose ? `Change tone, currently ${name}` : name ?? 'Checking tone';
        if (canChoose)
            this.toneIcon.gicon = toneIcon(name);
        else
            this.toneIcon.icon_name = name ? 'format-text-plaintext-symbolic' : 'view-more-horizontal-symbolic';
        if (!listening)
            this.preview.hide();
        this.state = state;
        this.provider = provider;
        this.appearance = appearance;
        if (reopen && listening && canChoose)
            this.openTones();
        const accent = Object.hasOwn(accents, appearance?.accent) ? appearance.accent : 'green';
        const tint = listening ? accents[accent] : state === 'error' ? colors.error : colors.working;
        // Wait for the recording's preferences before lighting the display.
        this.rim.visible = (!listening || appearance !== null) && appearance?.border !== false;
        this.rim.style = `border: 2px solid ${tint};`;
        const rgb = tint.slice(1).match(/../g).map(hex => parseInt(hex, 16)).join(', ');
        for (const {side, edge} of this.edges) {
            edge.visible = listening && this.rim.visible && appearance?.shimmer !== false;
            if (!edge.visible) {
                edge.opacity = 0;
                continue;
            }
            const vertical = side === 'top' || side === 'bottom';
            const reverse = side === 'bottom' || side === 'right';
            edge.style = `background-gradient-direction: ${vertical ? 'vertical' : 'horizontal'};
                background-gradient-start: rgba(${rgb}, ${reverse ? 0 : 0.5});
                background-gradient-end: rgba(${rgb}, ${reverse ? 0.5 : 0});`;
        }
        this.pill.style = `border-color: ${tint};`;
        this.sheen.style_class = `cadence-sheen ${accent}`;
        // Reserve the icon slot while the worker reads the selected provider.
        this.icon.opacity = provider || state === 'error' ? 255 : 0;
        if (state === 'error') {
            this.icon.icon_name = 'dialog-error-symbolic';
            this.icon.accessible_name = 'Error';
        } else if (provider === 'live') {
            this.icon.gicon = liveIcon;
            this.icon.accessible_name = 'Gemini Live';
        } else if (provider === 'antigravity') {
            this.icon.gicon = antigravityIcon;
            this.icon.accessible_name = 'Antigravity';
        } else {
            this.icon.icon_name = 'audio-input-microphone-symbolic';
            this.icon.accessible_name = provider ? 'Microphone' : '';
        }
        this.frame();
    }

    frame() {
        let text = this.state === 'error' ? 'Error' : this.state === 'styling' ? 'Styling…' : 'Finalizing…';
        if (this.state === 'listening') {
            const now = GLib.get_monotonic_time();
            const seconds = Math.floor((now - this.start) / 1e6);
            text = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
            // Let the light fade even if the capture stream stalls.
            if (now - this.lastSample > 160000)
                this.target = 0;
            const tau = this.target > this.level ? 0.075 : 0.19;
            const elapsed = (now - this.last) / 1e6;
            this.level += (this.target - this.level) * (1 - Math.exp(-elapsed / tau));
            this.last = now;
            const light = this.appearance?.shimmer === false ? 0 : this.level;
            this.sheen.opacity = Math.round(255 * light);
            // The larger area needs a gentler response than the pill.
            const edgeTau = light > this.edgeLevel ? 0.10 : 0.28;
            this.edgeLevel += (light - this.edgeLevel) * (1 - Math.exp(-elapsed / edgeTau));
            const opacity = Math.round(255 * this.edgeLevel);
            for (const {edge} of this.edges) {
                if (edge.visible)
                    edge.opacity = opacity;
            }
            // Expand symmetrically by up to six pixels regardless of label length.
            const extent = 12 * light;
            if (this.sheen.width && this.sheen.height)
                this.sheen.set_scale(1 + extent / this.sheen.width, 1 + extent / this.sheen.height);
        }
        if (this.edit && this.state !== 'error')
            text = this.state === 'listening' ? `Edit · ${text}` : 'Editing…';
        if (this.provider === 'gemini' && this.state !== 'error')
            text = `Gemini · ${text}`;
        if (this.caption.text !== text)
            this.caption.text = text;
        return GLib.SOURCE_CONTINUE;
    }

    destroy() {
        this.closeTones();
        if (this.animate)
            GLib.source_remove(this.animate);
        this.root.destroy();
    }
}

// Short-lived, non-focusable controls leave the original text field active.
export class ResultBar {
    constructor(monitor, actions) {
        this.root = new St.Widget({x: monitor.x, y: monitor.y + monitor.height - 103,
            width: monitor.width, height: 54, layout_manager: new Clutter.BinLayout()});
        const row = new St.BoxLayout({style_class: 'cadence-result',
            x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER});
        this.root.add_child(row);
        for (const [title, icon, callback, primary] of actions)
            row.add_child(control(title, icon, callback, primary));
        Main.layoutManager.addTopChrome(this.root);
    }

    destroy() {
        this.root.destroy();
    }
}
