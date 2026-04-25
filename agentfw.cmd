@echo off
setlocal
REM Windows helper: same as `python -m agent_framework %*` without adding pip Scripts to PATH.
where python >nul 2>&1
if errorlevel 1 (
  echo python not found on PATH >&2
  exit /b 9009
)
python -m agent_framework %*
