@echo off
rem Builds "Gist Flow\Gist Flow.exe" from the source in this folder. Close Gist Flow first.
rem   rebuild.cmd              -> dist\Gist Flow\Gist Flow.exe
rem   rebuild.cmd D:\Apps     -> D:\Apps\Gist Flow\Gist Flow.exe
cd /d "%~dp0"
set "OUT=%~1"
if "%OUT%"=="" set "OUT=%~dp0dist"
venv\Scripts\pyinstaller.exe --noconfirm --distpath "%OUT%" --workpath "%~dp0build" "Gist Flow.spec"
if errorlevel 1 goto failed
"%OUT%\Gist Flow\Gist Flow.exe" --selftest "%~dp0build\selftest.json"
if errorlevel 1 goto failed
echo Built and self-tested: %OUT%\Gist Flow\Gist Flow.exe
goto end
:failed
echo Build or self-test FAILED. See the messages above and build\selftest.json.
:end
pause
