# Cadence desktop previews

[Download the desktop preview](https://github.com/blakeforcier/cadence/releases/tag/v0.2.0-preview.2)

These are test builds for Windows x64 and macOS 14 or later. Each archive includes its own Python runtime and Whisper Base English model. Dictation works offline immediately. The builds lack publisher signatures and Apple notarization, so your computer may block them or show a warning.

| Computer | Archive in `dist/` | Launch |
| --- | --- | --- |
| Windows x64 | `Cadence-Windows-x64-preview2.zip` | Extract the whole folder, then open **Cadence.exe**. Keep the files together. |
| Apple silicon Mac | `Cadence-Mac-Apple-Silicon-preview2.zip` | Unzip, move **Cadence.app** into Applications, then open it. |
| Intel Mac | `Cadence-Mac-Intel-preview2.zip` | Use the same steps as for Apple silicon. |

## Shortcuts and updates

Click the shortcut under **Start dictation** or open **Settings → Shortcuts**. Click **Record keys**, press the shortcut you want, then click **Apply**. Esc cancels capture. You can also type a shortcut or choose a preset. Choose **Off** to release it. Each computer remembers its own choice.

On Mac, choose **Right Option** (⌥) to use the key beside the right Command key. Remove that binding from other dictation apps first. macOS lets several apps observe the same modifier. Cadence checks modifier state only while this shortcut is enabled. Use Left Option for typing and shortcuts.

On Windows, choose **Right Alt** to dedicate that key to dictation. Release any conflicting binding in other dictation apps first. Use Left Alt for normal shortcuts. Windows keyboards with AltGr may send Ctrl with Right Alt, in which case Cadence leaves it to the keyboard layout. Only this preset uses a Windows keyboard hook. It filters for Right Alt and does not store keystrokes.

Under **Settings → Shortcuts → Recording mode**, choose **Tap or hold** to use either gesture. A quick tap starts hands-free recording and a second tap finishes it. Holding the key for at least 0.32 seconds finishes on release. Choose **Tap to start and stop** to ignore press duration, or **Hold to talk only** to finish on every release.

Use one key with any combination of supported modifiers. Letters, digits, punctuation, arrows, navigation keys, number-pad keys and extended function keys are supported. Mac key names use physical US keyboard positions. Other modifier-only shortcuts and some hardware or system-reserved keys are unavailable. Windows reserves F12. If global registration fails, the previous key stays active. Shortcuts used only inside other apps can still be overridden. Cadence asks before taking over an ordinary typing key.

Preview 2 is the first version with automatic updates. Quit the old app from the tray or menu bar before replacing the whole app or extracted folder. The app checks GitHub on launch and every 30 minutes while running. Choose **Check now** to check immediately. Uncheck **Automatic updates** to stop background checks. App updates are verified and saved locally. They load the next time Cadence starts. Cadence can restart automatically while hidden and idle with an empty draft. An open editor or a nonempty draft delays the change until a restart. After the first automatic update, you can also click **Restart to update** with an empty draft. Native runtime, launcher and model upgrades need a new download.

## Get the new features

Launch Preview 2, click **Check now**, then quit from the tray or menu bar and reopen Cadence after the update downloads. Look for **Settings** beside the Cadence logo. In the redesigned editor, **Check now** is under **Settings → Updates**. The original Preview 2 archive contains the earlier UI until the first signed update loads.

In **Settings → Models**, install either or both optional downloads. Cadence verifies each download before installing it on this computer.

| Download | What it adds |
| --- | --- |
| Writing model (about 2.5 GB plus llama.cpp) | Local Qwen cleanup, voice editing, tone and personal instructions, Polish, Shorten and List |
| Multilingual speech (about 574 MB) | Enable **Detect spoken language** in Dictation to use Whisper large v3 turbo. Leave it off for faster English transcription. |

The English model still works with no downloads. On Windows, multilingual recognition can take tens of seconds on CPU. Local interim captions for this mode are opt-in to avoid delaying final results. Model downloads contact GitHub and Hugging Face. Drafts, selected text and personal style rules stay local. The writing model uses a temporary llama.cpp process on the loopback interface. Its first edit may take several seconds.

## Try dictation

1. Use **Settings → Dictation → Test mic** to check your input level without sending audio for transcription. Click **Record** in the editor to dictate. Select some text and click **Voice edit** to give an instruction such as “Change Friday to Thursday.”
2. Focus a document. Hold your shortcut to talk, or tap once to start and again to finish. With the default **F10**, Mac keyboards with media keys may need **Fn + F10**. Allow Cadence under **System Settings → Privacy & Security → Accessibility** on Mac for paste and supported field information.
3. The pill shows the provider icon, tone and timer. On Windows and Mac, the destination app’s icon appears when available. Click the tone icon to change tone or emoji level for this recording. Use the checkmark to finish or × to cancel. **Esc** closes the choices or cancels a recording. The live preview expands upward, then follows your latest words. Choose 2, 4, 6 or 10 lines in **Settings → Overlay**. This limit only affects the preview. Each recording is limited to three minutes.
4. Use **Undo**, **Redo**, **Full transcript** or **Voice edit** on the 15-second toolbar. You can also select text in a supported app and dictate an edit or give a follow-up command like “Make it shorter.” Review cards let you insert, copy, open the editor or discard. A new recording moves a pending review into the editor. Click **Recent** in the editor's draft bar to view, copy, insert or clear the last 20 completed dictations saved locally on this computer.
5. In **Settings → Overlay**, choose a recording accent color and keep **Match app accent** enabled to theme the Cadence editor and settings windows to match.
6. Closing the editor keeps Cadence in the Windows tray or Mac menu bar. From there you can start, finish and cancel dictation, open settings or **Quit**. Enable sign-in startup under **Settings → Dictation** to start in the tray or menu bar. If you enabled startup in an older version and want to hide the editor at sign-in, turn it off and back on once. This page also controls paste. The copy-only shortcut is under **Shortcuts**.

## Writing styles

Choose **Settings → Writing styles → Default style** for all destinations. You can override it for the Cadence editor, an application (Windows executable such as `chrome.exe`, Mac bundle ID such as `com.google.Chrome`) or an exact Chrome hostname like `mail.google.com` or `messages.google.com`. Select **Add**, choose the tone and emoji level and optionally add instructions. **Try style** previews sample text locally.

While recording, open the tone icon, choose a tone and emoji level, and turn on **Remember across apps**. **Done** closes the picker and keeps recording. Cadence saves the pair immediately on this computer, even if you later cancel the recording. It uses those choices for future dictations until you change them or turn the switch off. Personal instructions still come from the destination. Switching off keeps the current recording’s choices and restores your usual styles for the next one.

You can also start with a saved style in **Settings → Writing styles**. Select it, then check **Remember tone and emojis across apps**. For separate choices per destination, select **Remember choices separately for each app or Chrome site**. The two memory options are mutually exclusive. Leave both off for one-time changes.

Website rules take precedence over app rules. When site rules or per-site memory are enabled, Cadence checks the active Chrome address through accessibility services and uses only the hostname for matching. If unavailable, the app or default style applies. Cleanup must be enabled for styles. Emoji levels depend on context and may produce no emoji.

### Choose where to insert dictation

With automatic paste enabled, open **Settings → Shortcuts → Insert dictation** on each computer.

| Mode | What happens when you switch windows |
| --- | --- |
| **Review on switch** (default) | Keep the starting style and review the result if another window has focus. When available, **Insert here** uses the newly focused field and **Original** returns to the first window. |
| **Follow cursor** | The pill follows the active app and previews its tone. The field focused when you stop determines the style for the entire message. Chrome tabs can each use a different website rule. |
| **Original window** | Look at other windows while speaking. Cadence asks the system to bring back your starting window when you stop and keeps its writing style. |

The two automatic modes require a supported text field and a verifiable cursor position. Cadence rechecks the window, field and cursor before pasting. If the app cannot report the position, the operating system blocks focus, or the cursor moves, review the text instead. Voice edits stay with the original text. The editor and copy-only shortcut keep their own behavior. For Unreal Editor 5.9 on Windows, install the optional [Cadence Focus plugin](../integrations/unreal/CadenceFocus) so Cadence can verify the embedded AI Assistant input box.

### Faster Gemini Live dictation

**Finalizing…** means Cadence is waiting for the final transcript. **Styling…** means the on-device writing model is processing it. Two options in **Settings → Dictation** are on by default.

- **Quick Light emojis in Gemini Live** keeps Gemini’s cleaned wording when you use **As spoken** with **Light** and no personal instructions. It uses local cues such as thanks or congratulations to add an emoji. Turn it off for the writing model’s more contextual choices.
- **Prepare richer styles while speaking in Gemini Live** loads the local editor and processes the instructions during speech. The final transcript and your latest style choices still determine the rewrite. Short recordings may finish before preparation is complete. Turn this off to reduce CPU and memory use while recording.

## Processing

Click the provider badge or open **Settings → Processing**. **On device** is the default. Cloud options send audio and vocabulary to Google, may incur charges and use separate sign-ins per computer. If a request fails Cadence tries on-device recognition. See [provider details and privacy](../README.md#what-goes-to-google).

- **Gemini Live** streams while you speak. Install Google Cloud CLI, restart Cadence, enter a billing-enabled project ID, choose US or EU and click **Sign in**. Credentials use a separate configuration in `%LOCALAPPDATA%\Cadence\google-cloud` or `~/Library/Application Support/Cadence/google-cloud`. Cadence refreshes access automatically. If Google requires a new sign-in, choose **Reconnect** in **Settings → Processing** to keep your project and region. **Sign out** revokes access. Canceling cannot retract streamed audio.
- **Antigravity** uses a separately installed Google Antigravity CLI. Run `agy login` first. The CLI must support audio over ACP and may retain conversation history.
- **Gemini API** uses a key saved in Windows Credential Manager or macOS Keychain. Save or remove the key from the provider controls.

## Platform limits

- Automatic paste temporarily uses the clipboard. By default Cadence restores the previous plain text, image or file list unless you copy something new. It keeps one format in memory, so rich formatting and alternate formats can be lost. Unsupported data, Windows cut operations and images or file lists over 32 MiB go to review. Clipboard history and third-party managers can retain pasted text. Review results before sending. Moving focus or changing tabs during processing can prevent insertion. Disable automatic paste to keep results in the editor.
- Multiline prompts paste automatically when Cadence verifies the same supported text field before and after dictation. Multiline prompts in recognized terminals and unverified fields still need review. The review card or editor explains why insertion paused.
- Field matching, selections and Chrome detection depend on the app's accessibility support. Some editors, protected or elevated windows and older Windows controls expose limited information. Avoid sensitive fields. In-place replacements select and verify short single-line passages up to 512 UTF-16 units. A failed check may leave text highlighted.
- Media pause uses Windows system media sessions. On Mac it supports already-authorized Music and Spotify instances only. Browser playback on Mac is unsupported. Apps without usable controls may keep playing. Windows checks session state periodically and may miss a quick manual playback change.
- Settings stay on the current device. Save drafts before quitting. The previews lack publisher signing and Apple notarization. Code updates use a separate Ed25519 signature.

## Build on Linux

Use Python 3.12 through uv (tested with 0.14.0), system PortAudio, and the `zip` utility. From the repository root, run the following commands.

```sh
uv venv -p 3.12 .runtime/port/.venv
. .runtime/port/.venv/bin/activate
uv pip install -r desktop/requirements.txt ziglang==0.14.1 pillow
python -m unittest desktop.test_desktop desktop.test_updates
python desktop/build.py
python desktop/verify.py
```

Pass one or more of `Windows-x64`, `Mac-Apple-Silicon` and `Mac-Intel` to build a subset. The verifier expects all three. It checks archive integrity, included app files, model bytes, launcher and platform plugin presence, Mac architectures and common indicators of accidental local data inclusion. It writes `dist/Cadence-preview2-SHA256.txt`. These checks cannot confirm functionality on the target computers.
