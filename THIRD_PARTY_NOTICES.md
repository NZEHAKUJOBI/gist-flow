# Third-party notices

Gist Flow itself is under the MIT licence (see `LICENSE`). It depends on the packages below, which
keep their own licences. The licence column is what each package declares in its installed
metadata for the pinned version (`License-Expression`, `License` field or trove classifier); check
the package itself for the full text and for the licences of anything it bundles.

## Runtime dependencies

| Package | Version | Declared licence | Project |
|---|---|---|---|
| customtkinter | 6.0.0 | MIT (classifier); the `License` field of this version reads "Creative Commons Zero v1.0 Universal" | https://customtkinter.tomschimansky.com |
| tkinterdnd2 | 0.7.0 | MIT | https://github.com/Eliav2/tkinterdnd2 |
| pillow | 13.0.0 | MIT-CMU | https://github.com/python-pillow/Pillow |
| pystray | 0.19.5 | LGPL-3.0 | https://github.com/moses-palmer/pystray |
| pynput | 1.8.2 | LGPL-3.0 | https://github.com/moses-palmer/pynput |
| pyperclip | 1.11.0 | BSD | https://github.com/asweigart/pyperclip |
| faster-whisper | 1.2.1 | MIT | https://github.com/SYSTRAN/faster-whisper |
| ctranslate2 | 4.9.3 | MIT | https://opennmt.net |
| onnxruntime | 1.32.0 | MIT | https://onnxruntime.ai |
| av (PyAV) | 19.1.0 | BSD-3-Clause | https://github.com/PyAV-Org/PyAV |
| numpy | 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | https://numpy.org |
| huggingface_hub | 2.8.0 | Apache-2.0 | https://github.com/huggingface/huggingface_hub |
| tokenizers | 0.23.3 | Apache-2.0 | https://github.com/huggingface/tokenizers |
| tqdm | 4.70.2 | MPL-2.0 AND MIT | https://tqdm.github.io |
| sounddevice | 0.5.6 | MIT | https://python-sounddevice.readthedocs.io |
| soundfile | 0.14.0 | BSD-3-Clause | https://github.com/bastibe/python-soundfile |
| SoundCard | 0.4.6 | BSD-3-Clause | https://github.com/bastibe/SoundCard |
| anthropic | 2.22.0 | Apache-2.0 | https://github.com/anthropics/anthropic-sdk-python |
| google-genai | 3.11.1 | Apache-2.0 | https://github.com/googleapis/python-genai |
| google-auth | 2.63.7 | Apache-2.0 | https://github.com/googleapis/google-cloud-python |
| httpx2 | 2.18.1 | BSD-3-Clause | https://github.com/pydantic/httpx2 |
| pydantic | 2.14.4 | MIT | https://github.com/pydantic/pydantic |
| requests | 2.34.2 | Apache-2.0 | https://requests.readthedocs.io |
| certifi | 2026.11.20 | MPL-2.0 | https://github.com/certifi/python-certifi |
| keyring | 25.7.0 | MIT | https://github.com/jaraco/keyring |
| pywin32-ctypes | 0.2.3 | BSD-3-Clause | https://github.com/enthought/pywin32-ctypes |
| darkdetect | 0.8.0 | BSD-3-Clause | https://github.com/albertosottile/darkdetect |

Other packages are installed as dependencies of these. `pip-licenses` or
`python -m pip show <name>` lists them all for your environment.

## Build and test tools (not part of the program)

| Package | Version | Declared licence |
|---|---|---|
| pyinstaller | 6.22.3 | GPL-2.0-or-later with a special exception that allows distributing programs built with it under any licence |
| pytest | 9.2.0 | MIT |

## Things to know if you redistribute a built copy

A PyInstaller build contains the packages above and native libraries that some of them bundle.
This list was not produced by a legal review; treat it as a starting point.

- **pystray and pynput are LGPL-3.0.** The one-folder build keeps them as separate, replaceable
  files and this project's source is public, which is the usual way to meet the LGPL's relinking
  requirement. Keep it a one-folder build, or review the terms, before changing how they are packed.
- **PyAV wheels bundle FFmpeg libraries**, and **soundfile bundles libsndfile** (with the codecs it
  uses for MP3, FLAC, Ogg and Opus) and **sounddevice bundles PortAudio**. Those libraries have
  their own licences (LGPL or GPL for FFmpeg depending on how the wheel was built, LGPL for
  libsndfile, MIT for PortAudio). Their licence files ship inside the wheels.
- **Python** itself and **Tcl/Tk** are included in the build under the PSF licence and the Tcl/Tk
  licence.
- **Speech models are not included.** They are downloaded by the user from Hugging Face on first
  use. The Whisper models are published by OpenAI under the MIT licence; converted and distilled
  variants are published by their own authors, each with its own model card and licence.
- The optional AI feature calls Anthropic's and Google's APIs under the terms the user accepted
  with their own key.
