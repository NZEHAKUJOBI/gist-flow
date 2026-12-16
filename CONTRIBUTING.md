# Contributing to Gist Flow

Bug reports, fixes and small focused features are welcome. For anything large, please open an
issue first so the approach can be agreed before you spend time on it.

## Set-up

Windows 10 or 11 and Python 3.12.

```bat
py -3.12 -m venv venv
venv\Scripts\python.exe -m pip install -r requirements-dev.txt
venv\Scripts\python.exe app.py
```

Running from source uses the same data folder as the built program (`Documents\Gist Flow`), and
only one copy runs at a time: starting a second one brings the first to the front.

## Tests

```bat
venv\Scripts\python.exe -m pytest tests
```

| File | What it covers |
|---|---|
| `tests/test_voice_commands.py`, `tests/test_voice_messy.py` | Date, time and command parsing; applying commands to data; the task functions in `projects.py` |
| `tests/test_importer.py` | The recordings finder and duration reading, against a temporary folder tree |
| `tests/test_ai.py` | `ai.py` with stand-in clients: requests, errors, key handling, provider choice |
| `tests/test_ai_sdk.py` | `ai.py` through the real Anthropic and Google SDKs with an in-memory transport |
| `tests/test_desktop.py` | The Projects page and import dialog driven with synthetic clicks, and the self-test. Marked `desktop`: needs a real Windows session and briefly opens a window. Skipped when `CI` is set. |

Rules the tests keep, and new tests must keep too:

- **No network.** `tests/conftest.py` makes any attempt to open a connection fail the test.
- **No API keys.** Key environment variables are removed for every test; key storage is replaced
  with an in-memory store.
- **No personal files.** Nothing reads or writes the real `Documents` folder. Use `tmp_path`.
- **Generic sample data.** No real names, companies or transcripts.

CI (`.github/workflows/tests.yml`) runs `pytest tests -m "not desktop"` on `windows-latest`.

After a build, check the program with `"dist\Gist Flow\Gist Flow.exe" --selftest result.json`
(`rebuild.cmd` does this for you).

## Code layout

| File | Contents |
|---|---|
| `app.py` | The main window and everything that ties the app together: `Recorder` and `MeetingRecorder` (audio), `Hotkey` (global shortcut), `Pill` (the small bar), `Job` (one file to transcribe), `App` (pages, settings, transcription worker, tray), `selftest()` and `main()` |
| `theme.py` | Colours, spacing, fonts and the line icons. No app logic. |
| `projects.py` | Project and task data functions (`add_task`, `find_task`, `filter_tasks`, ...) and the `ProjectsPage` widgets |
| `voice_commands.py` | Turning spoken text into commands (`parse`) and carrying them out (`apply`). No Tk code. |
| `importer.py` | Finding recordings on the PC (`find_recordings`, `probe_duration`) and the `ImportDialog` |
| `ai.py` | Optional AI: providers, key storage, `summarize`, `extract_tasks`, `ask`, and the `AISettings` panel |
| `Gist Flow.spec`, `rebuild.cmd` | The PyInstaller build |

Conventions: data lives in two dictionaries, `app.cfg` (settings, saved with `_save_prefs()`) and
`app.data` (everything the user creates, saved with `save_data()`). Slow work runs on a worker
thread and reports back by putting a tuple on `app.events`; `App._pump` calls the matching
`_on_<kind>` method on the Tk thread. Do not call Tk from a worker thread.

## How to...

### Add a page

1. Add a row to `App.NAV` in `app.py`: `(key, sidebar label, icon name, builder method name)`.
2. Write the builder, `def _page_<name>(self, page)`. It receives an empty frame; start with
   `self._title(page, "Title", "One line of explanation")` and use the existing helpers
   (`_card`, `_primary`, `_ghost`, `_quiet`) so the page matches the others.
3. For a larger page, put the widgets in their own module as a class that takes `(app, parent)`,
   the way `projects.ProjectsPage` and `ai.AISettings` do, and create it from the builder.

### Add an icon

Icons are drawn in code, in `theme._icon_mask`, on a 24-unit grid.

1. Add the name to `ICON_NAMES` in `theme.py`.
2. Add an `if name == "<name>":` branch in `_icon_mask` that draws it with the local `line`
   helpers, following the neighbouring icons (same stroke width, round caps).
3. Use it with `icon_image("<name>", size, colour)` or the `icon=` argument of the button helpers.

If you change the app logo (`make_icon` in `app.py`), bump `LOGO_VERSION` in `theme.py` so saved
copies are redrawn, and regenerate `gistflow.ico` / `gistflow.png`.

### Add a voice command

All in `voice_commands.py`:

1. Add a pattern next to the other `_R_...` patterns (they are built with `_re(...)`).
2. Match it in `_parse_one` and return a command dictionary with an `"action"` key. Order matters:
   more specific patterns come first.
3. Carry the action out where the other actions are handled (see `apply`) and return a short
   confirmation sentence. Misses return a message; they do not raise.
4. If it deserves a place in the in-app examples, add a phrase to `HELP`. A test checks that every
   `HELP` phrase parses and applies.
5. Add cases to `tests/test_voice_commands.py`, including phrasings that must *not* trigger it.
   Dictated text that is not a command becomes a quick note, so false positives are the costly
   mistake.

### Add an AI provider or model

Models are the `MODELS` / `GEMINI_MODELS` tables at the top of `ai.py`. A provider needs an entry
in `_INFO`, a `_run_<provider>` function, an error translator, and tests in both AI test files.
Keys must only ever go through `set_key` / `get_key`.

## Pull requests

- Keep a change to one topic, and say what you tested.
- Add or update tests for behaviour you change, and a line in `CHANGELOG.md`.
- Do not commit `config.json`, `data.json`, recordings, transcripts, or anything containing a key.
- New dependencies need a licence compatible with MIT distribution and an entry in
  `THIRD_PARTY_NOTICES.md`.

By contributing you agree that your contribution is licensed under the MIT licence of this project.
