        // This file runs only in a private GNOME session, with prerecorded audio.
        const later = (ms, fn) => GLib.timeout_add(0, ms, () => {
            fn();
            return GLib.SOURCE_REMOVE;
        });
        const tap = () => {
            const key = state => this._keyboard.notify_keyval(GLib.get_monotonic_time(),
                Clutter.KEY_F10, state);
            key(Clutter.KeyState.PRESSED);
            later(85, () => key(Clutter.KeyState.RELEASED));
        };
        const click = name => {
            const buttons = this._bar.root.get_first_child().get_children();
            const btn = buttons.find(b => b.accessible_name === name);
            if (!btn)
                throw new Error(`Missing button ${name}`);
            btn.emit('clicked', 1);
        };
        later(1000, () => Main.overview.hide());
        later(1700, tap);
        later(7100, () => {
            if (this._glow.preview.visible && this._glow.preview.text)
                console.log('Cadence local preview verified');
            this._glow.accept.emit('clicked', 1);
        });
        later(7800, () => click('Full transcript'));
        later(8150, () => click('Cleaned text'));
        later(8500, () => click('Undo'));
        later(8850, () => click('Redo'));
        later(9400, tap);
        later(10500, tap);
        later(11000, () => {
            // Move left past the period and select “Monday” in the GTK view.
            const key = (symbol, down) => this._keyboard.notify_keyval(GLib.get_monotonic_time(),
                symbol, down ? Clutter.KeyState.PRESSED : Clutter.KeyState.RELEASED);
            key(Clutter.KEY_Left, true);
            key(Clutter.KEY_Left, false);
            key(Clutter.KEY_Shift_L, true);
            for (let i = 0; i < 6; i++) {
                key(Clutter.KEY_Left, true);
                key(Clutter.KEY_Left, false);
            }
            key(Clutter.KEY_Shift_L, false);
        });
        later(11500, () => {
            if (field()?.selected === 'Monday')
                console.log('Cadence selection verified');
            tap();
        });
        later(12600, () => {
            if (!this._glow.tone.visible && !this._glow.toneMenu.visible && this._glow.caption.text.startsWith('Edit'))
                console.log('Cadence edit label verified');
            tap();
        });
        later(13400, () => click('Undo'));
        later(13800, () => click('Redo'));
        later(14400, () => click('Undo')); // cursor has since moved
        later(14900, () => {
            if (!this._bar && !this._recent)
                console.log('Cadence stale action rejected');
        });
