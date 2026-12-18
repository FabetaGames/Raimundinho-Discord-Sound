@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"
title Raimundinho Discord Sound - preparando

if exist ".venv\Scripts\pythonw.exe" goto :dependencias

echo ============================================================
echo  Raimundinho Discord Sound - primeira instalacao
echo ============================================================
echo.
call :achar_python
if defined PY goto :criar_venv

echo Python nao encontrado. Instalando o Python 3.13 so para o seu usuario...
winget --version >nul 2>&1
if errorlevel 1 goto :python_site
winget install -e --id Python.Python.3.13 --scope user --silent --accept-package-agreements --accept-source-agreements
call :achar_python
if defined PY goto :criar_venv

:python_site
echo Baixando o instalador do Python em python.org...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Invoke-WebRequest -UseBasicParsing 'https://www.python.org/ftp/python/3.13.1/python-3.13.1-amd64.exe' -OutFile ([IO.Path]::Combine($env:TEMP,'python-instalador.exe'))"
if not exist "%TEMP%\python-instalador.exe" goto :falhou_python
"%TEMP%\python-instalador.exe" /quiet InstallAllUsers=0 PrependPath=1 Include_launcher=1 Include_tcltk=1 Include_pip=1
call :achar_python
if not defined PY goto :falhou_python

:criar_venv
echo Usando: %PY%
"%PY%" -m venv .venv
if errorlevel 1 goto :falhou_venv

:dependencias
fc /b requirements.txt ".venv\requirements.ok" >nul 2>&1
if not errorlevel 1 goto :abrir
echo.
echo Instalando os componentes do bot. Na primeira vez leva alguns minutos...
".venv\Scripts\python.exe" -m pip install --upgrade pip --disable-pip-version-check -q
".venv\Scripts\python.exe" -m pip install -r requirements.txt --disable-pip-version-check
if errorlevel 1 goto :falhou_pip
copy /y requirements.txt ".venv\requirements.ok" >nul

:abrir
if /i "%~1"=="--instalar" exit /b 0
start "" ".venv\Scripts\pythonw.exe" "%~dp0painel.pyw"
exit /b 0

:achar_python
set "PY="
for %%C in ("py -3.13" "py -3.12" "py -3.11" "py -3" "python") do call :testar %%C
if defined PY exit /b 0
for %%V in (313 312 311) do if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe"
exit /b 0

:testar
if defined PY exit /b 0
for /f "delims=" %%P in ('%~1 -c "import sys,tkinter;print(sys.executable) if sys.version_info>=(3,11) else exit(1)" 2^>nul') do set "PY=%%P"
exit /b 0

:falhou_python
echo.
echo Nao consegui instalar o Python automaticamente.
echo Instale o Python 3.13 em https://www.python.org/downloads/ e abra este arquivo de novo.
pause
exit /b 1

:falhou_venv
echo.
echo Nao consegui criar o ambiente do bot com: %PY%
pause
exit /b 1

:falhou_pip
echo.
echo A instalacao dos componentes falhou. Confira sua internet e abra este arquivo de novo.
pause
exit /b 1
