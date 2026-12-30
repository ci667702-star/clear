@echo off
set "PY=pythonw"
where pyw >nul 2>nul && set "PY=pyw -3"
start "" %PY% "%~dp0cleaner_gui.py" %*
