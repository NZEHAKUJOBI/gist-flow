<p align="center"><img src="docs/logo.png" width="96" alt="Gist Flow logo"></p>

# Gist Flow

Offline voice dictation, meeting recording and transcription for Windows, with notes, a calendar
and a small project board you can drive by voice.

Hold a shortcut, speak, release: the words are typed into whatever app has the cursor. Speech
recognition runs on your own PC with [faster-whisper](https://github.com/SYSTRAN/faster-whisper);
there is no account and no audio is uploaded. AI summaries are optional and use your own Claude or
Gemini API key.

![The Projects page](docs/screenshots/projects.png)

## Features

- **Dictation in any app.** Push-to-talk or hands-free. The result is typed at the cursor (or only
  copied, if you prefer). Optional filler-word removal, three writing styles, "new line" and
  "new paragraph" as spoken commands, a personal dictionary for names, and text snippets.
- **Meeting recording.** Records your microphone and, optionally, what the computer is playing
  (the other people on a call) to an MP3 file, then transcribes it.
- **File transcription.** Drop in audio or video files (MP4, M4A, MP3, OGG, Opus, WAV and more).
  Transcripts are shown with optional timestamps and saved as `.txt` next to the original.
- **Recordings importer.** Finds recordings already on the PC (Sound Recorder, WhatsApp, Telegram,
  Zoom, Teams, OBS, Downloads, cloud-drive folders, USB drives) and queues the ones you tick.
- **Notes.** Pages with headings, bullets and to-do lines, plus quick notes saved by voice.
- **Calendar.** Events with a reminder shortly before a timed event.
- **Projects.** Tasks on a board or in a table, with due dates, priorities and assignees.
- **Voice commands.** Add tasks, events and notes, or change tasks, by saying what you want.
- **Choice of speech model.** Tiny to Large v3, including Distil Large v3 and Large v3 Turbo.
  Each model is downloaded once, the first time it is used.
- **Optional AI.** Summarise a transcript or note, and turn action items into tasks, with your own
  Anthropic (Claude) or Google (Gemini) key. Without a key, "Copy for Claude" copies the transcript
  with a ready-made request so you can paste it into a chat yourself.
- Light and dark mode, a tray icon, and an optional start with Windows.

| | |
|---|---|
| ![Home](docs/screenshots/home.png) | ![Meetings and files](docs/screenshots/meetings-and-files.png) |
| ![Notes](docs/screenshots/notes.png) | ![Calendar](docs/screenshots/calendar.png) |
| ![Settings](docs/screenshots/settings.png) | ![Projects, dark mode](docs/screenshots/projects-dark.png) |

The screenshots use made-up sample data.

## Requirements

- Windows 10 or 11 (64-bit)
- Python 3.12 (to run from source or build)
- A microphone
- Disk space for a speech model: about 75 MB (Tiny) to 3 GB (Large v3). The default, Small, is about 480 MB.
- An internet connection the first time each speech model is used, to download it

No GPU is needed. Everything runs on the CPU.

## Install and run from source

```bat
git clone https://github.com/NZEHAKUJOBI/gist-flow.git
cd gist-flow
py -3.12 -m venv venv
venv\Scripts\python.exe -m pip install -r requirements.txt
venv\Scripts\python.exe app.py
```

To check that everything needed is installed, without opening a window:

```bat
venv\Scripts\python.exe app.py --selftest selftest.json
```

This imports every module the app uses and writes one `ok`/`error` line per module to the JSON
file. The exit code is 0 when all of them loaded.

## Build the Windows program

```bat
venv\Scripts\python.exe -m pip install -r requirements-dev.txt
rebuild.cmd
```

`rebuild.cmd` runs PyInstaller with `Gist Flow.spec`, writes `dist\Gist Flow\Gist Flow.exe`
(a folder you can copy anywhere) and then runs the self-test on the result. Pass a folder to build
somewhere else: `rebuild.cmd D:\Apps` gives `D:\Apps\Gist Flow\Gist Flow.exe`. Close Gist Flow
before rebuilding over a copy that is running. The build is about 330 MB on disk; speech models are not
included and are downloaded on first use.

## Keyboard shortcuts

The dictation shortcut is **Ctrl + Win** by default; Settings also offers **Right Ctrl** and **F9**.

| Action | Keys |
|---|---|
| Dictate (push to talk) | Hold the shortcut, speak, release |
| Hands-free dictation | Shortcut + Space, or double-tap the shortcut; press the shortcut again to finish |
| Voice command or quick note | Shortcut + Alt |
| Cancel | Esc |
| Paste the last transcript again | Alt + Shift + Z |
| Save in the task editor | Ctrl + Enter (Esc closes it) |

Dictation stops by itself after 20 minutes.

## Voice commands

Hold the shortcut together with Alt and say what you want. If the words are a command it is carried
out and confirmed in the small bar at the bottom of the screen; anything else is saved as a quick
note. Examples (the same list is shown in the app):

- Add task send the report to Northwind, due Friday, high priority
- Create a task call the supplier tomorrow, assign to Ada
- Remind me to renew the domain in 3 days
- Mark send the report as done
- Move call the supplier to in progress
- Set the due date of the budget review to 18 December
- Make the budget review high priority
- Assign the site visit to Sam
- Delete the task old invoices
- Create a project called Website redesign
- Add meeting with Sarah tomorrow at 3 pm
- Schedule dentist on Friday at 14:30
- Note: ask the bank about the transfer limit
- Add task book flights, then mark it as high priority

Commands are matched with rules, not with an AI model, so they work offline.

The quick-add box on the Projects page understands a typed short form as well:
`Send the report due friday !high @ada`.

## Where your data is stored

| What | Where |
|---|---|
| Meeting recordings (MP3) and their transcripts | `Documents\Gist Flow\Meetings` |
| Settings | `Documents\Gist Flow\Settings\config.json` |
| History, notes, calendar, projects, dictionary, snippets | `Documents\Gist Flow\Settings\data.json` |
| Transcripts of files you add | a `.txt` file next to each original |
| Speech models | the Hugging Face cache in your user profile |
| AI keys | Windows Credential Manager, under "GistFlow" |

Both JSON files are plain text. To back up or move your data, copy the `Documents\Gist Flow` folder.

## Privacy

- **Transcription is local.** Audio is recorded and recognised on your PC. No audio leaves it.
- **Network use without AI** is limited to downloading a speech model from Hugging Face the first
  time that model is used.
- **AI is optional and off until you add a key.** Summaries and action items use your own Anthropic
  or Google API key, typed into Settings and kept in Windows Credential Manager. A key is never
  written to the settings files or to logs.
- **Only text you choose to summarise is sent**, and only to the provider you picked: the
  transcript or note you pressed "Summarise with AI" on, and nothing else. Audio is never sent.
  That provider's own terms then apply to that text.
- There is no telemetry, no analytics and no update check.
- "Copy for Claude" only copies text to the clipboard and opens a browser tab; you decide whether
  to paste it.

## Known limitations

- Windows only. The global shortcut, typing into other apps, system-sound capture and the tray icon
  use Windows APIs.
- CPU only. On a two-core laptop the Small model transcribes at very roughly six times real time
  with the Fast preset; larger models are slower. There is no GPU option in Settings yet.
- Recognition quality depends on the model, the microphone and the language. Names often need an
  entry in the Dictionary.
- No speaker labels: a meeting transcript does not say who spoke.
- Voice commands are in English.
- The calendar is local. It does not sync with Outlook, Google Calendar or any other service, and
  events do not repeat.
- Projects are single-user: assignees are just names, nothing is shared or synced.
- The .exe is not code-signed, so Windows SmartScreen may warn the first time it runs.
- There is no installer or automatic update.
- The desktop tests need a real Windows session and are skipped in CI.

## Roadmap

Ideas, not promises:

- GPU transcription where a supported card is present
- An installer and signed releases
- Speaker labels for meetings
- Repeating calendar events and calendar import/export (.ics)
- Export of notes and projects (Markdown, CSV)
- A locally run model as a third option for summaries
- Voice commands in more languages

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for set-up, tests and where things live in the code. Changes
are listed in [CHANGELOG.md](CHANGELOG.md).

## Acknowledgements

Gist Flow is built on faster-whisper, CTranslate2, CustomTkinter and the other libraries listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). The speech models are OpenAI's Whisper models and
their distilled variants, converted for CTranslate2.

The hold-to-talk dictation workflow is inspired by commercial dictation tools such as Wispr Flow.
Gist Flow is an independent project. It is not affiliated with, endorsed by or derived from any of
them, and shares no code with them. "Claude" and "Gemini" are trademarks of their owners and are
named only to say which services the optional AI feature can connect to.

## Licence

[MIT](LICENSE). Third-party components keep their own licences; see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
