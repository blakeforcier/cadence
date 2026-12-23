# Cadence desktop previews

[Download the desktop preview](https://github.com/blakeforcier/cadence/releases/tag/v0.2.0-preview.1)

These are test builds for Windows x64 and macOS 14 or later. Each archive includes its own Python runtime and Whisper Base English model. Dictation works offline immediately. The builds lack publisher signatures and Apple notarization, so your computer may block them or show a warning.

| Computer | Archive in `dist/` | Launch |
| --- | --- | --- |
| Windows x64 | `Cadence-Windows-x64-preview.zip` | Extract the whole folder, then open **Cadence.exe**. Keep the files together. |
| Apple silicon Mac | `Cadence-Mac-Apple-Silicon-preview.zip` | Unzip, move **Cadence.app** into Applications, then open it. |
| Intel Mac | `Cadence-Mac-Intel-preview.zip` | Use the same steps as for Apple silicon. |

## Try dictation

1. Click **Record**, allow microphone access, say a sentence and click **Stop**. Your text should appear in the editor. The first transcription loads the model.
2. Open a blank document and put the cursor where you want the words. Hold **F10**, speak, then release. Alternatively, tap **F10** to start and tap again to stop. On a Mac keyboard with media keys, use **Fn + F10**. On macOS, allow Cadence under **System Settings → Privacy & Security → Accessibility** for automatic paste.
3. Look for the green border, timer and voice level on the display under your pointer. Recordings stop after two minutes. Closing the editor leaves Cadence available in the system tray or menu bar. Use its **Quit** command to exit.

Automatic paste replaces the clipboard and leaves the transcript there. Cadence checks the foreground window before pasting. Moving to another field in the same window can still change where text lands. Some apps may reject simulated paste. Disable automatic paste to keep results in the editor and use **Copy text** manually. Cadence keeps the latest draft in memory and saves preferences locally.

## Optional Gemini Live

Install Google Cloud CLI separately, restart Cadence, choose **Gemini Live**, enter your Cloud project ID, choose US or EU and click **Sign in**. Use a project with the same API access as the Ubuntu version. Authorize each machine separately. Cadence uses a separate Google Cloud configuration in `%LOCALAPPDATA%\Cadence\google-cloud` or `~/Library/Application Support/Cadence/google-cloud`. Use **Sign out** to revoke the credentials.

This mode streams audio to Google and may incur Google Cloud charges. Cancel stops further processing, but audio already streamed has left the device. If the stream fails, Cadence tries local transcription. Select **On device** to keep new recordings local.

## Scope and testing

The desktop previews cover core English dictation. They do not include Ubuntu's Qwen cleanup, voice edits, per-app or website writing styles, emoji levels, automatic media pause, Antigravity or startup integration. Hardware testing on Windows and macOS is still needed, particularly microphone permissions, shortcuts, paste, multiple displays and Google sign-in.

## Build on Linux

Use Python 3.12 through uv (tested with 0.14.0), system PortAudio, and the `zip` utility. From the repository root, run the following commands.

```sh
uv venv -p 3.12 .runtime/port/.venv
. .runtime/port/.venv/bin/activate
uv pip install -r desktop/requirements.txt ziglang==0.14.1 pillow
python -m unittest desktop.test_desktop
python desktop/build.py
python desktop/verify.py
```

Pass one or more of `Windows-x64`, `Mac-Apple-Silicon` and `Mac-Intel` to build a subset. The verifier expects all three. It checks archive integrity, included app files, model bytes, launcher and platform plugin presence, Mac architectures and common indicators of accidental local data inclusion. It writes `dist/Cadence-preview-SHA256.txt`. These checks cannot confirm functionality on the target computers.
