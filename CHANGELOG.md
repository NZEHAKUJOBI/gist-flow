# Changelog

Notable changes to Gist Flow. The format follows [Keep a Changelog](https://keepachangelog.com/),
and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Fixed
- Stop now takes effect at once in the file queue, including while a recording is still being
  read or the speech engine is in the middle of a batch. Before, it was only noticed between
  pieces of transcribed text.
- "Clear finished" is now "Clear all": it stops anything in progress and empties the queue.
  Transcripts already saved as .txt files are kept.
- Memory: speech models are released when idle (the files model about 20 seconds after the queue
  finishes, the dictation model after 5 idle minutes) instead of staying loaded for as long as the
  app is open. A new setting, "Keep the dictation model in memory", keeps the old behaviour for
  dictation.
- Speech models already on disk now load without contacting huggingface.co. Before, every load
  checked online for updates, which added seconds and failed without internet. Only a model that
  has never been downloaded goes online, and the status then says "Downloading" instead of the
  old "first use downloads it" shown on every load.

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
