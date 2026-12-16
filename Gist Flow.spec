# -*- mode: python ; coding: utf-8 -*-
# PyInstaller build recipe for Gist Flow (one-folder build). Run it through rebuild.cmd, or:
#   venv\Scripts\pyinstaller.exe --noconfirm "Gist Flow.spec"
# Afterwards check the result with:  "dist\Gist Flow\Gist Flow.exe" --selftest result.json
from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules


def no_tests(name):
    """Leave the test suites that some packages ship out of the bundle."""
    return ".tests" not in name and ".testing" not in name and not name.endswith(".conftest")


datas = []
binaries = []
hiddenimports = [
    'pystray._win32', 'pynput.keyboard._win32', 'pynput.mouse._win32', 'winsound',
    # Key storage: ai.py names the Windows backend directly because keyring's own discovery
    # reads package metadata, which a frozen build does not have.
    'keyring.backends.Windows', 'win32ctypes.core', 'win32ctypes.core.ctypes',
    'win32ctypes.pywin32.win32cred', 'win32ctypes.pywin32.pywintypes',
    # Google's SDK lives in the "google" namespace package, which PyInstaller cannot walk from
    # the top, so its parts are listed here.
    'google.auth', 'google.auth.exceptions', 'google.auth.transport.requests',
]
hiddenimports += collect_submodules('google.genai', filter=no_tests)
hiddenimports += collect_submodules('anthropic', filter=no_tests)
datas += collect_data_files('faster_whisper')
for package in ('customtkinter', 'tkinterdnd2', 'ctranslate2', 'onnxruntime',
                '_sounddevice_data', '_soundfile_data', 'soundcard'):
    found = collect_all(package)
    datas += found[0]; binaries += found[1]; hiddenimports += found[2]


a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['matplotlib', 'pytest', '_pytest', 'IPython', 'numpy.tests'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Gist Flow',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['gistflow.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='Gist Flow',
)
