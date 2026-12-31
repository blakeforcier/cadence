# Cadence Focus for Unreal Editor

This optional project plugin targets Unreal Editor 5.9 on Linux (XWayland) and Windows (`Win64`). It lets Cadence verify a focused textarea or rich text box inside Epic’s AI Assistant. It does not accept dictation commands, read the clipboard or send text to Epic. Cadence uses Unreal’s normal Ctrl+V handling after checking the destination twice.

## Install from source

Close the editor, copy this folder into your project's `Plugins/CadenceFocus` directory, and build the editor target for your exact engine version. For a content-only project with an installed engine, set `UE` to the engine's `Engine` folder and `PROJECT` to the absolute path of your `.uproject` file.

On Linux:

```sh
"$UE/Build/BatchFiles/Linux/Build.sh" UnrealEditor Linux Development -Project="$PROJECT" -NoHotReload -NoEngineChanges
```

On Windows (PowerShell):

```powershell
& "$env:UE\Build\BatchFiles\Build.bat" UnrealEditor Win64 Development -Project="$env:PROJECT" -NoHotReload -NoEngineChanges
```

Open the project and check that **Cadence Assistant Focus** is enabled under **Edit → Plugins**. In Cadence choose **Follow cursor**, click the Assistant message box and dictate. Check the draft before sending it. The plugin does not support general viewport input, sign-in screens, single-line fields or the Unreal console. If your engine version changes, rebuild the plugin. To remove it, close the editor and remove the project's `Plugins/CadenceFocus` directory.

## Focus check

On Linux, the plugin accepts local same-user connections on a process-specific abstract socket and verifies peer UID/PID. On Windows, it creates a local same-user named pipe (`\\.\pipe\cadence-assistant-<pid>`, rejecting remote clients) and Cadence verifies the responding server PID via `GetNamedPipeServerProcessId`. Unreal checks the focused Slate widget and Assistant page before requesting an opaque field and cursor identifier from the embedded browser. A different identifier, missing reply or timeout requires review. No transcript crosses the socket or pipe.
