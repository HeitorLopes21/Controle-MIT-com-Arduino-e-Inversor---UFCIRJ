@echo off
rem Abre o painel da bancada. A ponte (ponte.py) roda escondida e se desliga
rem sozinha quando a aba do painel for fechada. Nao precisa abrir o Spyder.
cd /d "%~dp0"
set "PY="

rem 1) Python do Anaconda / Miniconda (normalmente vem junto com o Spyder)
for %%P in (
  "%USERPROFILE%\anaconda3\pythonw.exe"
  "%USERPROFILE%\Anaconda3\pythonw.exe"
  "%USERPROFILE%\miniconda3\pythonw.exe"
  "%LOCALAPPDATA%\anaconda3\pythonw.exe"
  "%LOCALAPPDATA%\miniconda3\pythonw.exe"
  "%ProgramData%\anaconda3\pythonw.exe"
  "%ProgramData%\Anaconda3\pythonw.exe"
  "%ProgramData%\miniconda3\pythonw.exe"
) do if not defined PY if exist %%P set "PY=%%~P"

rem 2) Spyder instalado sozinho (sem Anaconda)
if not defined PY for /d %%D in ("%LOCALAPPDATA%\spyder-*") do (
  if not defined PY if exist "%%~D\envs\spyder-runtime\pythonw.exe" set "PY=%%~D\envs\spyder-runtime\pythonw.exe"
)

rem 3) Python instalado do site python.org
if not defined PY for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
  if not defined PY if exist "%%~D\pythonw.exe" set "PY=%%~D\pythonw.exe"
)

rem 4) Qualquer Python no PATH
if not defined PY for /f "delims=" %%P in ('where pythonw 2^>nul') do if not defined PY set "PY=%%P"

if not defined PY (
  echo.
  echo  Nao encontrei o Python neste computador.
  echo  Abra o Spyder, digite no console:   import sys; print^(sys.executable^)
  echo  e me mande o caminho que aparecer.
  echo.
  pause
  exit /b
)

start "" "%PY%" "%~dp0ponte.py"
