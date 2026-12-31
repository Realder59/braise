@echo off
setlocal
title Installation de Braise
if /i "%PROCESSOR_ARCHITECTURE%"=="x86" if not defined PROCESSOR_ARCHITEW6432 goto bits
if /i "%PROCESSOR_ARCHITECTURE%"=="ARM64" echo   Ce PC a un processeur ARM : Braise n'est prevue que pour Intel et AMD, elle peut etre lente ou refuser.
if not exist "%~dp0Braise\python\python.exe" goto extraire
if not exist "%~dp0Braise\installer.py" goto extraire
"%~dp0Braise\python\python.exe" -B "%~dp0Braise\installer.py"
if errorlevel 1 goto rate
echo.
pause
exit /b 0

:bits
echo.
echo   Braise demande un Windows 64 bits.
goto rate

:extraire
echo.
echo   Il manque des fichiers a cote de cet installateur.
echo   Fais un clic droit sur Braise-Windows.zip, choisis "Extraire tout",
echo   puis lance "Installer Braise" depuis le dossier obtenu.

:rate
echo.
pause
exit /b 1
