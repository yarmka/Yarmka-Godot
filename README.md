# Yarmka-Godot

Custom Godot **4.8-stable** for Android. The repo holds only a patch script + a build workflow, and the source is fetched from upstream at build time.

## What changed
- **PiP**: closing the Picture-in-Picture window no longer calls `finish()`, so the game stays alive.
- **Background run**: engine loop is not paused/focus-out'd and the render thread is not stopped on pause/stop (`YarmkaConfig.KEEP_RUNNING_IN_BACKGROUND`). A foreground service + partial wake lock (`YarmkaKeepAliveService`) stops Android from freezing the process.
- **Faster import**: ASTC encoder preset MEDIUM -> FAST.
- **Perf**: `production=yes` (LTO + speed) builds, arm64 only.

## Build
Actions -> "Build Yarmka Godot (Android)" -> Run workflow. Download from the run's Artifacts:
`yarmka-android-editor` (editor APK) and `yarmka-android-templates` (export templates).

## Known limits (untested!)
- Android destroys the rendering surface in the background, so logic/audio/network keep running but nothing is drawn until you return (except in PiP).
- The foreground service shows a permanent notification and drains more battery.
- The first run may need small fixes; send me the failed log.
