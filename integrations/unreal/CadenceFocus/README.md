# Cadence Focus for Unreal Editor

This optional project plugin targets Unreal Editor 5.9 Preview 2 on Linux with XWayland. It lets Cadence verify a focused textarea or rich text box inside Epic’s AI Assistant. It does not accept dictation commands, read the clipboard or send text to Epic. Cadence uses Unreal’s normal Ctrl+V handling after checking the destination twice.

## Install from source

Close the editor, copy this folder into your project's `Plugins/CadenceFocus` directory, and build the editor target for your exact engine version. For a content-only project with an installed Linux engine, set `UE` to the engine's `Engine` folder and `PROJECT` to the absolute path of your `.uproject` file.

```sh
"$UE/Build/BatchFiles/Linux/Build.sh" UnrealEditor Linux Development -Project="$PROJECT" -NoHotReload -NoEngineChanges
```

Open the project and check that **Cadence Assistant Focus** is enabled under **Edit → Plugins**. In Cadence choose **Follow cursor**, click the Assistant message box and dictate. Check the draft before sending it. The plugin does not support general viewport input, sign-in screens, single-line fields or the Unreal console. If your engine version changes, rebuild the plugin. To remove it, close the editor and remove the project's `Plugins/CadenceFocus` directory.

## Focus check

The plugin accepts local same-user connections on a process-specific Linux abstract socket. Cadence checks the responding process ID and user ID. Unreal checks the focused Slate widget and Assistant page before requesting an opaque field and cursor identifier from the embedded browser. A different identifier, missing reply or timeout requires review. No transcript crosses this socket.
