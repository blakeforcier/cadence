        // Test-only code inserted into a disposable GNOME session.
        const later = (ms, callback) => GLib.timeout_add(0, ms, () => {
            callback();
            return GLib.SOURCE_REMOVE;
        });
        const key = (symbol, pressed) => this._keyboard.notify_keyval(GLib.get_monotonic_time(),
            symbol, pressed ? Clutter.KeyState.PRESSED : Clutter.KeyState.RELEASED);
        const tap = symbol => {
            key(symbol, true);
            later(80, () => key(symbol, false));
        };
        const updated = false;
        const handle = this._message.bind(this);
        const chat = GLib.getenv('CADENCE_TEST_CHATGPT');
        if (chat) {
            const path = name => GLib.build_filenamev([GLib.get_home_dir(), name]);
            const data = Gio.File.new_for_path(path('image.png')).load_bytes(null)[0];
            const cb = St.Clipboard.get_default();
            later(2400, () => cb.set_content(CLIP, 'image/png', data));
            later(8400, () => {
                const title = global.display.focus_window?.get_title();
                const ok = chat === 'switch'
                    ? title === 'Switched' && this._card && this._cards[0].warning.includes('ChatGPT')
                    : title === 'Pasted once' && !this._card;
                cb.get_content(CLIP, 'image/png', (_cb, bytes) => {
                    if (ok && bytes?.equal(data))
                        GLib.file_set_contents(path('success'), '1');
                });
            });
        }
        // Corrupt only the Shell cache. Mutter still has the actual editor
        // snapshot and can supply it on request, as on a Wayland IM reset.
        const t3 = GLib.getenv('CADENCE_TEST_T3');
        if (t3) {
            const im = Main.inputMethod;
            if (t3.startsWith('original')) {
                const finish = this._finish.bind(this);
                this._finish = discard => {
                    if (!discard && global.display.focus_window?.get_title() === 'Reference 1')
                        GLib.file_set_contents(GLib.build_filenamev([GLib.get_home_dir(), 'stopped-away']), '1');
                    finish(discard);
                };
            }
            // At stop the second editor cannot supply a verified snapshot.
            if (t3 === 'unverified')
                this._destination = () => null;
            const stale = text => {
                im._surroundingText = text;
                im._surroundingTextCursor = im._surroundingTextAnchor = text?.length ?? null;
            };
            const begin = this._begin.bind(this);
            this._begin = edit => {
                if (t3 === 'start')
                    stale(null);
                begin(edit);
            };
            const insert = this._insert.bind(this);
            this._insert = job => {
                if (t3 === 'return' && job.moved)
                    GLib.file_set_contents(GLib.build_filenamev([GLib.get_home_dir(), 'returned']), '1');
                if (t3 === 'start')
                    im.request_surrounding();
                if (t3 === 'finish' || t3 === 'stale')
                    stale(t3 === 'finish' ? null : 'old value');
                insert(job);
            };
            const review = this._review.bind(this);
            this._review = job => {
                review(job);
                if (this._card && (t3 === 'switch' && job.warning?.includes('prompt or cursor') ||
                    t3 === 'unverified' && job.warning?.includes('when recording stopped') ||
                    ['away', 'late', 'original-changed', 'original-closed'].includes(t3) && job.moved))
                    GLib.file_set_contents(GLib.build_filenamev([GLib.get_home_dir(), 'reviewed-switch']), '1');
                if (this._card && t3 === 'here') {
                    const button = this._card.get_last_child().get_first_child();
                    if (button.label === 'Insert here')
                        later(100, () => button.emit('clicked', 1));
                }
            };
        }
        let peak = 0;
        let maxExpansion = 0;
        let verified = false;
        // Inspect the rendered gradients too. Correct actor opacity alone
        // doesn't guarantee that GNOME painted all four sides.
        const captureEdges = async name => {
            const path = GLib.build_filenamev([GLib.get_home_dir(), name + '.png']);
            const stream = Gio.File.new_for_path(path).create(Gio.FileCreateFlags.NONE, null);
            try {
                await new Shell.Screenshot().screenshot_area(0, 0, 1280, 720, stream);
            } finally {
                stream.close(null);
            }
        };
        const checkEdges = GLib.getenv('CADENCE_TEST_LIVE');
        if (checkEdges)
            later(3550, () => captureEdges('idle'));
        let captured = false;
        this._message = msg => {
            if (msg.kind === 'result' && chat === 'switch') {
                later(250, () => tap(Clutter.KEY_Tab));
                later(850, () => handle(msg));
                return;
            }
            if (msg.kind === 'result' && t3 === 'late') {
                GLib.file_set_contents(GLib.build_filenamev([GLib.get_home_dir(), 'finishing']), '1');
                later(900, () => handle(msg));
                return;
            }
            if (GLib.getenv('CADENCE_TEST_FALLBACK') && msg.kind === 'fallback')
                console.log('Cadence fallback notice verified');
            handle(msg);
            const glow = this._glow;
            if (GLib.getenv('CADENCE_TEST_TONE') && msg.kind === 'working' && glow.caption.text === 'Finalizing…')
                console.log('Cadence finalization verified');
            if (GLib.getenv('CADENCE_TEST_TONE') && msg.kind === 'styling' && glow.caption.text === 'Styling…')
                console.log('Cadence styling verified');
            if (GLib.getenv('CADENCE_TEST_LIVE') && msg.id === 2 && msg.kind === 'preview' &&
                glow.preview.visible && glow.preview.text === 'Live sample' &&
                glow.tone.visible && glow.tone.reactive &&
                glow.toneIcon.gicon?.get_file?.().get_basename() === 'tone-as-spoken.svg' &&
                glow.icon.gicon?.get_file?.().get_basename() === 'gemini-live.svg' &&
                glow.icon.opacity === 255 && glow.icon.accessible_name === 'Gemini Live' &&
                /^\d+:\d{2}$/.test(glow.caption.text)) {
                console.log('Cadence streaming preview verified');
                if (t3)
                    GLib.file_set_contents(GLib.build_filenamev([GLib.get_home_dir(), 'preview-ready']), '1');
                const sample = 'Bonjour 🌏 世界 '.repeat(160) + 'Final words.';
                glow.showPreview(sample);
                if (glow.preview.text.length < sample.length && sample.endsWith(glow.preview.text) &&
                    glow.preview.text.endsWith('Final words.'))
                    console.log('Cadence long caption verified');
                glow.showPreview(msg.text);
            }
            if (GLib.getenv('CADENCE_TEST_ANTIGRAVITY') && msg.kind === 'level' &&
                this._active === msg.id && msg.id === 2 && !this._marked) {
                this._marked = true;
                if (!updated)
                    GLib.file_set_contents(GLib.build_filenamev([GLib.get_home_dir(), 'recording']), '1');
                else if (glow.testVersion === 2)
                    console.log('Cadence live update verified');
            }
            if (!glow || msg.kind !== 'level' || this._active !== msg.id)
                return;
            if (checkEdges && !captured && msg.id === 2 && glow.edgeLevel > 0.35) {
                captured = true;
                captureEdges('speaking');
            }
            if (verified)
                return;
            const opacity = glow.sheen.opacity;
            peak = Math.max(peak, opacity);
            const expansion = glow.sheen.height * (glow.sheen.scale_y - 1);
            maxExpansion = Math.max(maxExpansion, expansion);
            if (GLib.getenv('CADENCE_TEST_GEMINI') && glow.level > 0.25 && !peak && !maxExpansion &&
                !glow.rim.visible && glow.edges.every(({edge}) => !edge.visible && !edge.opacity) &&
                glow.pill.style.includes('#73dec0') && glow.caption.text.includes('Gemini')) {
                verified = true;
                console.log('Cadence custom overlay verified');
            }
            const logo = !GLib.getenv('CADENCE_TEST_ANTIGRAVITY') ||
                (glow.icon.gicon?.get_file?.().get_basename() === 'antigravity.png' &&
                    !glow.caption.text.includes('Antigravity'));
            if (logo && glow.icon.opacity === 255 &&
                glow.pill.style.includes('#54e68e') && glow.rim.style.includes('#54e68e') &&
                peak > 55 && peak - opacity > 12 && maxExpansion > 2 && maxExpansion <= 12.01 &&
                maxExpansion - expansion > 0.5 && glow.caption.text.includes(':')) {
                verified = true;
                console.log('Cadence shimmer verified');
            }
        };
        later(1500, () => Main.overview.hide());
        if (GLib.getenv('CADENCE_TEST_TONE')) {
            const pointer = global.stage.context.get_backend().get_default_seat()
                .create_virtual_device(Clutter.InputDeviceType.POINTER_DEVICE);
            // Move off the virtual display's hot corner before hiding the overview.
            later(800, () => pointer.notify_absolute_motion(GLib.get_monotonic_time(), 550, 300));
            const click = actor => {
                const [x, y] = actor.get_transformed_position();
                const [w, h] = actor.get_transformed_size();
                pointer.notify_absolute_motion(GLib.get_monotonic_time(), x + w / 2, y + h / 2);
                later(60, () => pointer.notify_button(GLib.get_monotonic_time(), 1, Clutter.ButtonState.PRESSED));
                later(130, () => pointer.notify_button(GLib.get_monotonic_time(), 1, Clutter.ButtonState.RELEASED));
            };
            later(2500, () => tap(Clutter.KEY_F10));
            later(3000, () => click(this._glow.tone));
            later(3550, () => {
                if (this._glow.toneMenu.visible && !Main.overview.visible)
                    console.log('Cadence first tone click verified');
                tap(Clutter.KEY_Escape);
            });
            later(3870, () => {
                if (this._active && !this._glow.toneMenu.visible)
                    console.log('Cadence dismissed tone menu');
                click(this._glow.tone);
            });
            later(4870, () => {
                const glow = this._glow;
                if (glow.appearance.remember === 'app' && glow.options.size === 6 && glow.options.get('As spoken').checked &&
                    glow.emojiOptions.get('None').checked &&
                    glow.preview.visible && glow.preview.text === 'Live sample' &&
                    glow.preview.get_transformed_position()[1] + glow.preview.height <= glow.toneMenu.get_transformed_position()[1])
                    console.log('Cadence tone choices verified');
                click(glow.options.get('Personal'));
            });
            later(5600, () => {
                const glow = this._glow;
                if (glow.toneMenu.visible && glow.toneIcon.gicon.get_file().get_basename() === 'tone-personal.svg' &&
                    glow.caption.text.startsWith('0:03') && !this._jobs.get(this._active).moved)
                    console.log('Cadence live tone change verified');
            });
            later(6150, () => click(this._glow.emojiOptions.get('Moderate')));
            later(6430, () => click(this._glow.memory));
            later(6750, () => {
                const glow = this._glow;
                if (glow.toneMenu.visible && glow.appearance.emojis === 'Moderate' && glow.memory.checked)
                    console.log('Cadence emoji level verified');
                click(glow.done);
            });
            later(7100, () => click(this._glow.accept));
            return;
        }
        if (GLib.getenv('CADENCE_TEST_SITES')) {
            if (GLib.getenv('CADENCE_TEST_SITES') === 'follow') {
                let browser;
                later(2050, () => { browser = global.display.focus_window; });
                later(3600, () => {
                    if (global.display.focus_window?.get_wm_class() === 'com.t3tools.T3Code')
                        console.log('Cadence started outside Chrome');
                    key(Clutter.KEY_F10, true);
                });
                later(4500, () => Main.activateWindow(browser));
                const check = (tone, emojis) => {
                    const glow = this._glow;
                    if (glow?.app === Shell.WindowTracker.get_default().get_window_app(browser) &&
                        glow.appearance.tone === tone && glow.appearance.emojis === emojis)
                        console.log('Cadence recording tone verified', tone);
                };
                later(5750, () => check('Formal', 'None'));
                later(5950, () => {
                    key(Clutter.KEY_Control_L, true);
                    tap(Clutter.KEY_Tab);
                    later(140, () => key(Clutter.KEY_Control_L, false));
                });
                later(7850, () => check('Personal', 'Moderate'));
                later(8100, () => key(Clutter.KEY_F10, false));
                return;
            }
            const choose = name => {
                tap(Clutter.KEY_F10);
                later(1100, () => {
                    const glow = this._glow;
                    if (glow.appearance.tone === 'As spoken' && glow.appearance.remember === 'site') {
                        glow.openTones();
                        glow.options.get(name).emit('clicked', 1);
                        glow.closeTones();
                    }
                });
                later(1450, () => tap(Clutter.KEY_Escape));
            };
            const record = expected => {
                const win = global.display.focus_window;
                console.log('Site target', win.get_pid(), Shell.WindowTracker.get_default().get_window_app(win)?.get_id());
                key(Clutter.KEY_F10, true);
                later(1400, () => {
                    const glow = this._glow;
                    if (glow?.tone.visible && glow.appearance.remember === 'site' &&
                        glow.toneIcon.gicon?.get_file?.().get_basename() === `tone-${expected.toLowerCase()}.svg` && glow.caption.text === '0:01')
                        console.log('Cadence recording tone verified', expected);
                });
                later(2100, () => key(Clutter.KEY_F10, false));
            };
            later(3500, () => choose('Formal'));
            later(5500, () => record('Formal'));
            later(8600, () => {
                key(Clutter.KEY_Control_L, true);
                tap(Clutter.KEY_Tab);
                later(140, () => key(Clutter.KEY_Control_L, false));
            });
            later(9600, () => choose('Personal'));
            later(11600, () => record('Personal'));
            return;
        }
        if (GLib.getenv('CADENCE_TEST_GEMINI')) {
            const panel = Main.panel.statusArea.cadence;
            const open = () => panel.menu.open();
            const click = title => {
                const item = panel.menu._getMenuItems().find(i => i.visible && i.label?.text === title);
                if (!item || !panel.menu.isOpen)
                    throw new Error(`Missing top-bar action ${title}`);
                item.activate(null);
            };
            later(2200, open);
            later(2500, () => click('Start Dictation'));
            later(3100, open);
            later(3400, () => click('Cancel Recording'));
            later(3800, () => {
                if (!this._active && !this._jobs.size && panel.accessible_name.includes('Ready'))
                    console.log('Cadence panel cancellation verified');
                open();
            });
            later(4100, () => click('Start Dictation'));
            later(6100, open);
            later(6400, () => {
                if (this._active === 2 && panel.accessible_name.includes('Listening'))
                    console.log('Cadence panel recording verified');
                click('Finish Dictation');
            });
        } else {
            later(2600, () => tap(Clutter.KEY_F10));
            later(3300, () => tap(Clutter.KEY_Escape));
            later(3900, () => key(Clutter.KEY_F10, true));
            later(6400, () => key(Clutter.KEY_F10, false));
        }
