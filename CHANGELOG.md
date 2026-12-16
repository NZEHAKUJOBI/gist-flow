# Changelog

Notable changes to Gist Flow. The format follows [Keep a Changelog](https://keepachangelog.com/),
and versions follow [Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-12-16

First public release.

### Added
- Dictation into any Windows app with a global shortcut: push-to-talk, hands-free, cancel, and
  paste-last. Filler-word removal, writing styles, spoken "new line" / "new paragraph", a personal
  dictionary and snippets.
- Meeting recording to MP3 (microphone plus optional computer sound) with transcription.
- Transcription of audio and video files, with a queue, speed presets and optional timestamps.
- Recordings importer that finds existing recordings on the PC.
- Choice of Whisper-family speech models, Tiny to Large v3.
- Notes with simple formatting, and quick notes by voice.
- Calendar with reminders.
- Projects: board and table views, due dates, priorities, assignees, search and filters.
- Voice commands for tasks, events, notes and projects.
- Optional AI summaries and action items using the user's own Anthropic (Claude) or Google (Gemini)
  API key, stored in Windows Credential Manager.
- Light and dark mode, tray icon, optional start with Windows.
- `--selftest <file.json>` to check a source checkout or a built program.
- Test suite, PyInstaller build recipe and `rebuild.cmd`.
