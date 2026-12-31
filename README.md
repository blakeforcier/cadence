<div align="center">
  <img src="cadence.svg" width="76" alt="">
  <h1>Cadence</h1>
  <p><strong>Voice dictation for Ubuntu, right where you type.</strong><br>
  Hold <kbd>F10</kbd> to talk, or tap to start and stop. Works offline after setup.</p>
  <p>
    <a href="https://github.com/blakeforcier/cadence/releases/download/v0.2.0-preview.2/cadence-setup_0.2.0.preview2_amd64.deb"><strong>Download for Ubuntu 26.04 LTS ↓</strong></a>
    &nbsp; · &nbsp; <a href="#install-on-ubuntu">Install</a>
    &nbsp; · &nbsp; <a href="#see-cadence-in-action">More demos</a>
    &nbsp; · &nbsp; <a href="#limits-and-privacy">Privacy</a>
  </p>
</div>

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/media/dictation.png">
    <img src="docs/media/dictation.gif" alt="Cadence previews a dictated reply, inserts Friday at 10, then switches between the full transcript and the corrected message." width="800">
  </picture>
</p>
<p align="center"><em>“Let’s meet at the coffee shop on Thursday. Actually, make that Friday at ten.”</em><br>
Cadence keeps Friday. Choose <strong>Full transcript</strong> to see both dates.</p>

**Windows and Mac** · [Download the desktop preview](https://github.com/blakeforcier/cadence/releases/tag/v0.2.0-preview.2) · [Setup and supported features](desktop/README.md). Update Preview 2 and open **Settings → Models** for local voice editing, writing styles and multilingual speech. The demos show Ubuntu.

## Install on Ubuntu

**Requirements** · Ubuntu 26.04 LTS with GNOME 50, an Intel or AMD 64-bit processor, internet for setup and 5 GB free.

1. [Download Cadence Setup](https://github.com/blakeforcier/cadence/releases/download/v0.2.0-preview.2/cadence-setup_0.2.0.preview2_amd64.deb), open the `.deb` with **App Center** and click **Install**.
2. Press the **Super** key, search for **Cadence Setup**, open it and click **Install Cadence**. Setup downloads about 3.4 GB and checks the model files. You can resume interrupted model downloads.
3. Click **Open Cadence** to try the editor. **Sign out of Ubuntu and back in once** to activate F10 and the top-bar icon. You can close the editor and still use F10.

If the file opens in Archive Manager, right-click it and choose **Open With → App Center**. Alternatively, run `sudo apt install ~/Downloads/cadence-setup_0.2.0.preview2_amd64.deb` and continue with step 2. The [release page](https://github.com/blakeforcier/cadence/releases/tag/v0.2.0-preview.2) includes a SHA-256 checksum.

Cadence is an independent GTK 4 app inspired by [Google Rambler](https://support.google.com/googlebook/answer/18429213?hl=en-IN) and [Michler Labs’ desktop dictation app](https://michlerlabs.com/posts/rambler). It uses Whisper and Qwen locally. Setup includes Google Cloud CLI for optional Gemini Live support. [Cloud processing](#choose-how-cadence-processes-recordings) stays off until you enable it.

## See Cadence in action

These clips show Cadence running on Ubuntu with synthetic speech and local processing. The reply field is a sample app. Pauses are shortened for the demos.

### Switch tone while you talk

Click the tone icon next to the timer and pick **Personal**. Choose an **Emoji level**, then click **Done** to keep recording. The heart shows which tone is active. Turn on [Remember across apps](#writing-styles) to use both choices next time.

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/media/tone-picker.png">
    <img src="docs/media/tone-picker.gif" alt="The recording pill opens six tone options. Personal gets a checkmark and a heart replaces the speech bubble." width="550">
  </picture>
</p>

### Change one detail by voice

In the [draft editor](#edit-a-draft), press <kbd>Ctrl</kbd> + <kbd>E</kbd> and say “Change Friday to Saturday.” The rest of the invitation stays the same.

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/media/voice-edit.png">
    <img src="docs/media/voice-edit.gif" alt="The editor waveform responds to a voice command. Cadence changes Friday to Saturday in the draft." width="620">
  </picture>
</p>

### Set your writing style and recording colors

Give Gmail a professional tone and keep Messages casual. Choose the color of the recording pill, adjust the glow or hide the live transcript. Select either screenshot to enlarge it.

<p align="center">
  <a href="docs/media/writing-styles.png"><img src="docs/media/writing-styles.png" alt="Writing styles for Gmail with Professional tone, no emojis and personal instructions" width="49%"></a>
  <a href="docs/media/overlay.png"><img src="docs/media/overlay.png" alt="Overlay settings with a green recording pill, six colors and switches for shimmer, border and live transcript" width="49%"></a>
</p>

## Dictate at the cursor

1. Put the cursor in a text field. Hold **F10**, speak, then release. For hands-free recording, tap **F10** once to start and again to finish.
2. The pill shows the destination app icon when available, the speech provider, tone and timer. A thin green line marks the active display while recording. The edges and the timer pill brighten gently as you speak and fade during pauses. The animation follows microphone volume without changing the recorded audio. Click ✓ to finish or × to cancel. After you finish, **Finalizing…** means Cadence is waiting for the transcript. **Styling…** means the local writing model is rewriting it. Red signals an error. **Esc** cancels while recording. Clips shorter than half a second are discarded.
3. Check the result and send it yourself. You can start another recording while the previous one is processing. Cadence processes recordings in order.

### Choose where dictation goes

On Ubuntu, open **Settings → Shortcuts → Insert dictation**.

| Mode | When you switch windows while speaking |
| --- | --- |
| **Follow cursor** | Use the field and writing style of the app or website where you stop. The pill updates as you switch. |
| **Original window** | Return to the starting window when you stop and insert at the original cursor. You can look through notes in other windows while speaking. |
| **Review on switch** | Show a review card if you finish in another window. This is the default for new installations. |

Cadence checks the destination again before inserting. If the original prompt has changed, the window has closed or the destination cannot be verified, the card lets you **Copy** or **Discard** the result. When available, use **Insert here** for the current field or **Original** to return to the starting window. If only the starting window is available, choose **Insert**.

For the ChatGPT desktop app on Ubuntu under XWayland, **Follow cursor** and **Original window** use local accessibility information to check the focused message box, cursor position and text length without reading the prompt. Leave the cursor in the box until the paste completes. A selection, changed cursor or unavailable field triggers review.

For Unreal Editor 5.9 on Linux, the optional [Cadence Focus plugin](integrations/unreal/CadenceFocus) checks the active message box in Epic’s embedded AI Assistant. With **Follow cursor**, focus the Assistant input before stopping. If Cadence cannot verify the box, it shows the review card. Cadence never presses Enter.

Voice edits stay with the original text. **Original window** and **Review on switch** keep the writing style from where you started. Multiline prompts insert automatically in supported fields. Multiline terminal input and incomplete cleanup still require review.

## Ubuntu top bar

Cadence runs in GNOME while the **Cadence Dictation** extension is enabled. You can close the editor and still use F10. The background helper waits for a recording command with the microphone off.

Click the green waveform on the right of the top bar to open Cadence or its **Settings**. To dictate without the keyboard, focus a text field, choose **Start Dictation**, then use **Finish Dictation** or **Cancel Recording**. The icon changes to a red microphone during desktop recording and amber dots during processing. This menu controls desktop dictation. The editor has its own recording controls.

## Settings

Click the gear in Cadence or press **Ctrl+,**. Changes save automatically. Press **Esc** to return to the editor.

- **Dictation** lets you adjust cleanup and language detection. English is the default. Click **Test mic** to see your input level for up to ten seconds. Leaving the page stops the test. Test audio stays in memory and is discarded without transcription.
- **Quick Light emojis in Gemini Live** keeps Gemini’s cleaned wording with **As spoken**, **Light** and no personal instructions. It adds emojis using simple local cues such as thanks or congratulations. Turn this off for a full rewrite.
- **Prepare richer styles while speaking in Gemini Live** starts the local writing model during speech and prepares the instructions. Short recordings can finish before it is ready. Turn this off to save memory and processing power during recording. Both speed options are on by default under **Settings → Dictation**.
- **Pause media while recording** is on by default under **Settings → Dictation**. Cadence pauses playing music or videos through Ubuntu’s MPRIS media controls. When recording ends or is canceled, it resumes only players it paused that still report the same paused track. The mic test leaves playback alone. Sites and apps without media controls may keep playing.
- **Writing styles** sets the tone, emoji level and personal instructions for new dictation. Choose a default or customize an app or website.
- **Processing** selects Gemini Live, on-device models, Antigravity or the Gemini API. The provider badge in the editor opens this page directly.
- **Overlay** previews the recording pill. Choose one of six accent colors and let the live transcript grow to 2, 4, 6 or 10 lines. Turn off **Voice shimmer** for a steady border and pill, or turn off **Screen border** to keep just the pill. These choices apply to subsequent desktop recordings.
- **Shortcuts → Recording mode** defaults to **Tap or hold**. Choose **Tap to start and stop** for hands-free recording regardless of press duration, or **Hold to talk only** to finish on every release.
- **Shortcuts** lets you choose a preset, turn off the shortcut, or set your own. Click **Record keys**, press your combination, then click **Apply**. You can also type a shortcut such as `Ctrl+Alt+Shift+K`, `Super+PageDown` or `F13`. Press Esc to cancel capture. Cadence asks the active GNOME extension to check availability before switching. App-specific shortcuts may still be overridden. A bare typing key requires a second confirmation.
- **Vocabulary** guides cleanup. Type a name or term and press **Enter**, or paste several separated by commas. Click a saved term to remove it. Check spelling before sending.

### Writing styles

Open **Settings → Writing styles**. Use **Default style** for all apps, or choose **Add app** and search for an installed app. Each app starts with a copy of the default. Select it in the dropdown to change it later. The trash button returns that app to the default.

**Change tone while talking.** Tap F10 to record hands-free, then click the icon with the small arrow beside the timer. The checkmark shows the active tone. Choose a tone or an emoji level to apply it to the entire recording. Recording and live captions continue while the menu is open. Press **Esc** to close the menu, then **Esc** again to cancel recording. By default, the choice lasts for this recording only. Changing a tone keeps your emoji level and personal instructions.

Turn on **Remember across apps** in the pill to use the current tone and emoji level for future dictations on this computer. The pair saves immediately, even if you cancel. Personal instructions still come from the destination. Turn the switch off to restore your usual rules on the next recording.

In **Settings → Writing styles**, select a saved style and enable **Remember tone and emojis across apps** to start with that pair. Alternatively, choose **Remember separately for each app or website** to save changes from the pill to the app or exact Chrome website shown by the current style. In **Follow cursor**, moving to another destination loads its own choices. If Cadence can’t identify the destination, those changes apply to one recording. Only one memory option can be on at a time. Turning both off stops new saves and keeps your existing app and website rules.

Chrome may briefly show an ellipsis while Cadence checks the website rule. Tone selection is available for new dictation with **Clean up dictation** on. Explicit voice edits still show **Edit**. Click the tone icon in **Settings → Overlay** to open **Writing styles** and change a saved preference.

- Choose **As spoken**, **Formal**, **Professional**, **Casual**, **Personal** or **Concise**. Personal aims for a warm, conversational voice. Use **Personal instructions** to describe your own habits, such as “Keep my contractions and avoid exclamation points.” Cadence does not learn from other messages.
- For **Emoji level**, **As spoken** keeps the normal transcription behavior and **None** removes emojis. **Light** adds an occasional emoji, **Moderate** suits friendly messages, and **Expressive** uses more where appropriate. The level guides frequency based on the message and its length. Set it under **Default style** to use it everywhere without a more specific rule. Old counts migrate automatically to Light (1), Moderate (2–3) or Expressive (4–5).
- Enter sample text and click **Try style** to preview it locally. Check any important details before sending.

**Chrome websites** · Choose **Add site** and select **Gmail** (`mail.google.com`) or **Google Messages** (`messages.google.com`), or paste another website address. Each website starts with a copy of the Chrome style or the default. Change its tone, emojis and personal instructions independently. Matching uses the exact hostname across accounts and tabs. A different subdomain needs its own rule. Removing a website rule restores the browser style.

When you have website rules or **Remember separately for each app or website** is on, Cadence checks Chrome’s active web document locally through Ubuntu’s AT-SPI accessibility interface when you start new dictation and checks the hostname again before returning the result. With **Follow cursor**, Cadence also checks when you enter Chrome, about once a second while recording in Chrome, and when you stop. No browser extension is needed. Only the hostname is used for matching. Paths, queries and page contents are excluded from the rules. If the site cannot be identified, the browser style applies, then the default. If an identified site changes or becomes unavailable while processing, Cadence shows the result for review. Keep the cursor in the same field until insertion.

For example, start speaking in a code editor and finish in Gmail with **Follow cursor**. Cadence applies your Gmail rule to the entire message. Without one, it uses the Chrome rule, then the default. Unrecognized windows and the clipboard shortcut use the default. The editor uses the Cadence app rule when configured. Styles require **Dictation → Clean up dictation** and apply to the final message. Live captions, explicit voice edits and the original transcript remain independent.

Style preferences are saved locally. Cadence applies them with the on-device editor, including for Gemini Live. The selected provider still receives its usual transcription inputs. App IDs, website names, sample messages and personal instructions stay on the computer. Cloud dictation can take a little longer when a rewrite is requested. The initial **As spoken** settings add no extra model call.

## Preview, undo and edit with F10

**Live preview** grows upward above the timer, then follows your latest words. The line limit only affects the preview. Gemini Live displays Google’s interim captions. In other modes Whisper runs locally on the most recent ten seconds, starting after about 1.5 seconds of speech and refreshing about every two seconds when the computer is ready. The final result can differ. It is on by default. Turn it off in **Settings → Overlay → Live transcript** to save processing power or keep words off screen until you finish.

**After insertion**, the toolbar stays available for 15 seconds. Choose **Undo** to remove the insertion or restore an edited selection. **Redo** reapplies it. After undoing new dictation, click the microphone to try again. **Full transcript** and **Cleaned text** switch between versions when cleanup changed the wording of new dictation. The microphone on a completed result starts a voice edit. Click × to dismiss the toolbar.

**Select words** in a supported field, then use F10 to say the replacement or describe a change. Try “Change blue to green.” Without a selection, the next F10 recording can continue your message while the toolbar is visible. Clear English instructions such as “Make it shorter” and “Add a sushi emoji” edit the last insertion. Use the toolbar microphone for other instructions. With cleanup on, you can also finish a new dictation by asking for a tone change, paragraphs, a list or emoji in the same recording.

Cadence uses GNOME's text input information when the app provides it. The selected passage and recent text are edited locally. To replace a previous insertion, Cadence temporarily selects it with Shift+Left and checks the app's reported selection before committing the new text. If the check fails, the selection may remain highlighted. Keep the cursor still during an edit. In-place actions work best in native Wayland text fields with short, single-line insertions (up to 512 UTF-16 units). For longer results, terminals and apps without usable text context, look for **Copy text** or **Copy transcript** and use the app's own undo. The Cadence editor also supports longer passages.

## Choose how Cadence processes recordings

Open **Cadence → Settings → Processing** or click the provider badge. Your choice applies to the editor, F10 and the clipboard shortcut. The header names the selected provider. In Gemini Live mode, the F10 pill shows a white version of [Google’s three-bar Live icon](https://support.google.com/gemini/answer/15274899?hl=en) beside the timer. Other modes show the Antigravity logo, the Gemini API label or a microphone for local processing. Choose **Use** next to **On device** to return to offline dictation.

<p align="center">
  <a href="docs/media/processing.png"><img src="docs/media/processing.png" alt="Processing settings with On device active and optional Gemini Live, Antigravity and Gemini API providers" width="650"></a>
</p>

### Gemini Live with Google Cloud OAuth

Open **Settings → Processing → Gemini Live → Set up**. This optional provider uses [Gemini Transcribe Live 1](https://docs.cloud.google.com/gemini/platform/models/gemini/transcribe-1) directly over an [OAuth-authenticated WebSocket](https://docs.cloud.google.com/gemini/platform/models/live-api/start-manage-session). It needs its own Google Cloud authorization and a billing-enabled Cloud project. Google Cloud charges can apply independently of any consumer subscription.

1. Choose **Sign in with Google**. The bundled Google Cloud CLI opens your browser for consent to the Google Cloud platform scope. This scope grants access across Cloud resources your account can access. Cadence only uses it to open Live sessions. Complete sign-in in your browser. Never paste login codes or credentials into Cadence.
2. [Create a Google Cloud project](https://console.cloud.google.com/projectcreate) or choose one you control. In the same project, [link billing](https://console.cloud.google.com/billing) and [enable the Gemini platform API](https://console.cloud.google.com/apis/library/aiplatform.googleapis.com) (formerly Vertex AI). Your account needs permission to use that project and run the model.
3. Enter the project **ID**, select the US or EU [processing region](https://docs.cloud.google.com/gemini/platform/resources/locations), then choose **Verify & use**. The connection test sends no microphone data or vocabulary. Cadence only switches providers after verification.

Each recording has its own session. After the first half-second, Cadence sends buffered and incoming audio in small chunks. **Esc** stops the stream and discards the result but cannot retract sent audio. Turning off **Live transcript** hides previews and leaves streaming enabled. Choose **On device** to keep audio local.

**Clean up dictation** uses Smart transcription for a single formatted result. In Live mode there is no separate raw version to restore after cleanup. Turn cleanup off for verbatim transcription. Selected text stays local. Cadence transcribes the spoken edit instruction in verbatim mode and applies it locally.

The official CLI keeps its [Application Default Credentials](https://docs.cloud.google.com/sdk/gcloud/reference/auth/application-default/login) in a Cadence-only profile under `~/.config/cadence-dictation/google-cloud`. Cadence keeps access tokens in memory and refreshes them automatically, including after sleep. If [Google requires a new sign-in](https://docs.cloud.google.com/docs/authentication/reauthentication), choose **Reconnect** under **Settings → Processing → Gemini Live**. Your project and region stay saved. **Sign out of Live** revokes this profile and returns to on-device processing if Live was selected. No API key or Antigravity credentials are used for this provider.

### Antigravity with Google sign-in

Choose **Use** next to **Antigravity**. Cadence checks the Google sign-in managed by Google's [Antigravity CLI](https://antigravity.google/docs/ide/extensions/acp/). No API key is needed. If the CLI asks you to sign in, run `agy login` in Terminal, then try again. Run `agy update` for audio support. Cadence looks for `agy` on the desktop PATH and in `~/.local/bin`. Tested with CLI 1.6.1 and Gemini Helium.

To reduce the wait after you finish, Cadence starts preparing Antigravity while you speak when the queue is empty. It sends no audio, spelling hints or prompt until you finish. Cancelling discards the recording even when the CLI has already connected. Each clip uses a separate [Agent Client Protocol session](https://antigravity.google/docs/ide/extensions/acp/) in an empty temporary directory. Cadence runs the official CLI with sandboxing enabled, declines tool permission requests and leaves OAuth credentials to the CLI. Antigravity usage limits apply and Antigravity may retain conversation history. Switching providers leaves your Antigravity sign-in and history intact.

### Gemini API with a key

Paste a [Gemini API key from Google AI Studio](https://aistudio.google.com/apikey) into the masked field and choose **Use** next to **Gemini API** or **Save key** if it is already active. Cadence saves the key in your login keyring. Leave the field blank to reuse a saved key. **Forget key** removes the credential and switches to local processing. The first request tests the key. [API charges and quotas](https://ai.google.dev/gemini-api/docs/pricing) can apply.

This option submits audio directly to the [Gemini audio API](https://ai.google.dev/gemini-api/docs/audio) and requests [stateless processing](https://ai.google.dev/gemini-api/docs/interactions) with `store=false`. Google's terms and data policies still apply.

### What goes to Google

Antigravity and Gemini API mode send finished WAV recordings, preferred spellings, language preference and transcription instructions. With cleanup enabled, Cadence requests a literal transcript and a polished version. In those two modes, press **Esc** during recording to discard a clip before upload. Gemini Live sends 16 kHz PCM while recording, plus the language, cleanup mode and preferred spellings.

Voice edits send the spoken instruction for transcription. The draft and selected text stay on the computer, where Qwen applies the edit. Text-only buttons run locally. If the sign-in, key, connection or request fails, Cadence tries local models. F10 shows a separate notice and uses the usual insertion checks for successful local results. Cadence never retries a failed request through the other cloud provider. Changing providers while an F10 recording is queued causes it to be processed locally if the new selection differs when processing begins.

## Edit a draft

Open **Cadence** from Applications. Press **Ctrl+Space** to start dictation and again to finish. Try saying “Can we meet Tuesday, actually make that Thursday, at ten?” Cadence processes speech when you finish or after three minutes. Each recording adds a paragraph. With text selected, Ctrl+Space edits that selection instead.

- **Esc** discards the current recording.
- **Ctrl+Z** restores the raw transcript when available or undoes an edit. Use **Ctrl+Shift+Z** to redo.
- **Voice edit** or **Ctrl+E** starts a spoken instruction. Try “Replace Thursday with Friday” or “Make this sound more friendly.” Press **Finish**. Select text first to restrict an edit to that passage. Without a selection the edit applies to the whole draft.
- **Polish**, **Shorten**, and **List** also work on pasted text.
- **Copy** or **Ctrl+Shift+C** copies the whole draft. Paste into another app with **Ctrl+V**.

For a separate copy-only workflow, turn on **Clipboard shortcut** in **Settings → Shortcuts**. Press **Ctrl+Super+Space** anywhere to open Cadence and record. Press again to copy just that recording and minimize the window. Paste into the desired field. The shortcut is off by default. It adds one GNOME custom shortcut and leaves other shortcuts in place. If the combination is taken, change it in Ubuntu Keyboard settings.

## Limits and privacy

- Review edits, especially names, dates and numbers. Models can mishear speech or change meaning. Use a shorter selection if a draft exceeds the editor's input limit.
- Cadence uses Ubuntu's default microphone. Check **Settings → Sound → Input** if the live meter stays flat.
- On-device mode keeps audio, drafts and prompts local. Cadence keeps no recording or draft history on disk. Copy text you want to keep **before closing the window**. Other apps, including clipboard managers, may retain copied text.
- The extension tracks windows, not individual fields, browser tabs or terminal panes. Keep the cursor in the intended field. It skips password fields identified by GNOME. Avoid dictating sensitive data into unrecognized fields.
- The extension uses native Wayland text input where available. Otherwise it temporarily puts the result on the clipboard and presses Ctrl+V (Ctrl+Shift+V for recognized terminals). It never sends Enter. If you haven't copied anything else, Cadence restores the previous plain text, a supported image (PNG, JPEG, WebP, GIF or BMP), or a standard file URI list. Cadence keeps one format in memory, so rich formatting or alternate formats may be lost. Special file-manager operations such as Cut, unsupported image types, and image or file-list transfers over 32 MiB or 1.5 seconds go to review.
- The extension starts a local helper while enabled. The helper captures audio only when you start a recording. The helper stops when the extension is disabled.

## Install or update

Starting with preview 2, a successful push to `main` publishes a signed app update. Ubuntu checks at login and about every 30 minutes using a user timer. The overlay waits for dictation and review to finish. Reopen the editor for updated editor controls. Turn this off under **Settings → Dictation → Automatic updates**. Run `systemctl --user start cadence-update.service` to trigger an enabled check immediately. Check the log with `journalctl --user -u cadence-update.service`.

[Windows and Mac](desktop/README.md) check while running. All three systems keep their own shortcut and settings. The updater checks an Ed25519 signature before installing code. It sends no audio or settings to GitHub. Updates to bundled runtimes, launchers, the desktop updater itself or models require a fresh installer. Versions before preview 2 need a one-time upgrade.

**Using the Ubuntu package** · Install the latest [Cadence Setup release](https://github.com/blakeforcier/cadence/releases/tag/v0.2.0-preview.2), close the editor after saving your draft, then run **Cadence Setup → Update**. Each desktop account runs setup separately. Existing models are verified and reused. The package installs the setup app and its dependencies. The setup app installs Cadence in your home folder.

**From source** · Install the prerequisites below and run the following as your regular desktop user.

```sh
git clone https://github.com/blakeforcier/cadence.git
cd cadence
./install.sh
```

For routine changes run `./update.py` from this checkout. This local command installs the editor and publishes the F10 overlay, styles, icons and Python helper together. It needs no network connection or model downloads. Once the GNOME loader is active, it picks up each update automatically. In-progress recordings, text insertion and review cards finish first. If the editor is open, save any drafts you need and reopen it to pick up editor changes.

The first upgrade from the original extension needs one sign-out and sign-in. Future changes to the small GNOME entry point, extension metadata or settings schema may also need a new session because [GNOME caches extension code](https://gjs.guide/extensions/development/debugging.html#reloading-extensions).

For an existing installation without Live dependencies, run `./install-live.sh` followed by `./update.py`. The full installer includes the private copy of Google Cloud CLI and the Python WebSocket client. No global CLI profile or shell configuration changes are required.

For a full install or to refresh local dependencies, run `./install.sh` in the project directory as your normal user. First install downloads about 3.4 GB. The script extracts Ubuntu packages into `.runtime`, checks the model hashes and installs a standalone copy under `~/.local/share/cadence-dictation` with an Applications launcher. The model files are hard-linked when possible. The installed app works offline and can run after the source directory is removed.

The installer expects the Ubuntu Universe repository, GCC, curl, GTK 4, GStreamer and Python GObject bindings. For a minimal desktop missing dependencies, install the prerequisites first.

```sh
sudo apt install gcc libc6-dev gir1.2-atspi-2.0 gir1.2-secret-1 gnome-keyring curl python3-cryptography python3-gi gir1.2-gtk-4.0 gir1.2-gst-plugins-base-1.0 gstreamer1.0-pulseaudio gstreamer1.0-plugins-base libvulkan1 libsdl2-2.0-0 libgomp1
```

After installation run `./cadence.py` from the checkout for development. Use `CADENCE_CPU=1 ./cadence.py` to force CPU inference with the app closed. By default the inference tools try Vulkan and retry failed runs on CPU. They exit after each task. No local server runs between recordings.

### Uninstall

Sign out of Gemini Live to revoke its Google authorization. If you saved an API key, select **Forget key** to remove it from the login keyring. Save your drafts and close the app. Run `/usr/lib/cadence-setup/uninstall.sh` as your regular desktop user, or `./uninstall.sh` from the source checkout. This removes your installed app, models, launcher, preferences, shortcut and GNOME extension. Then remove **Cadence Setup** in App Center if installed. Removing only the package leaves your per-user installation in place. A source checkout keeps its own ignored `.runtime` cache.

## Tests

To run unit tests before installing Cadence, use Ubuntu 26.04 with the prerequisites above and `python3-websockets`. The full installer already includes a private copy of this package. Unit tests use simulated audio and services and do not require model downloads or Google credentials.


Run `python3 -m unittest discover -s tests` for the engine, API and worker tests. After installation, `tests/desktop.sh` runs the desktop tests with Xvfb, ffmpeg and espeak-ng. The tests use sample audio from the Ubuntu whisper.cpp package and a synthetic voice command. They use a private D-Bus session and memory-backed GNOME settings. They never record a physical microphone. Run `tests/wayland.sh` for the end-to-end GNOME Shell 50 test. It launches a disposable headless Wayland session, plays sample audio into the worker and verifies the shimmer and insertion into a GTK window. Repeat with `CADENCE_TEST_ANTIGRAVITY=1 tests/wayland.sh` or `CADENCE_TEST_GEMINI=1 tests/wayland.sh` for simulated cloud results. Run `CADENCE_TEST_LIVE=1 tests/wayland.sh` to check simulated streaming previews, insertion and the rendered glow on all four screen edges. The Gemini API run uses the top-bar menu to start, cancel and finish dictation, and checks the mint accent with the border and shimmer disabled. The Antigravity run checks the glow with quiet speech, installs an update during dictation and checks that the next F10 press uses the new overlay and helper in the same session. Run `CADENCE_TEST_EDITS=1 tests/wayland.sh` to test the local preview, transcript switch, undo, redo, follow-up, selection editing and stale cursor protection. With Google Chrome installed, `CADENCE_TEST_SITES=1 tests/wayland.sh` saves and recalls separate tones for two local websites with matching page titles in a disposable browser profile. Run `CADENCE_TEST_TONE=1 tests/wayland.sh` to exercise the tone picker with a virtual pointer and simulated Live captions. Run `tests/keyring.sh` to exercise storing, replacing and removing a dummy credential in a private keyring. The automated tests use simulated cloud clients and send no audio to Google.

Use `CADENCE_TEST_CLIPBOARD=image tests/wayland.sh` to test multiline paste and PNG restoration without native text input. Replace `image` with `files` to verify file lists or `race` to check that a newer copy wins. These checks use an isolated GNOME clipboard.

Run `CADENCE_TEST_SITES=follow tests/wayland.sh` to start in a test editor, move into Chrome, switch between two sites with identical page titles, and check the final tone, emoji level and personal instructions.

With Google Chrome and XWayland installed, run `CADENCE_TEST_CHATGPT=paste tests/wayland.sh` to verify a single multiline paste and clipboard image restoration in a local ChatGPT-style editor. Use `switch` to verify that moving to another box after stopping requires review.

For the T3 Code prompt checks, run `CADENCE_TEST_T3=start tests/wayland.sh`. Use `finish` or `stale` for missing or stale surrounding text at insertion. Use `switch` for two empty editors, `away` for a different window, `return` for switching back and `here` for the **Insert here** action. With cursor following enabled, `follow` and `follow-switch` test switching windows and fields during recording, `late` tests switching after stop, and `unverified` checks that an unknown destination requires review. Use `original` or `original-app` to test returning from two reference windows, and `original-changed` or `original-closed` to check review when the original cursor moves or the window closes. These tests use disposable GTK windows. The T3 cases use the T3 Code application ID.

## Components

- [Whisper large-v3-turbo Q5](https://huggingface.co/ggerganov/whisper.cpp) with Ubuntu's whisper.cpp
- [Qwen3 4B Instruct 2507 Q4_K_M](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF) with Ubuntu's llama.cpp
- The small C helper registers the user-local ggml backends for the two inference processes. It leaves the system library configuration untouched.
