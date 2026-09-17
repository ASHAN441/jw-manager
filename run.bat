@echo off
setlocal
set "PY=C:\Users\ashan\AppData\Local\Programs\Python\Python313\python.exe"
if exist "%PY%" (
    "%PY%" "%~dp0run.py"
) else (
    python "%~dp0run.py"
)
endlocal
