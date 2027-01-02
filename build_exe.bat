@echo off
REM ============================================
REM  DOI-Wallet-iX - Windows EXE Build
REM  (c) 2026 Ottmar Neuburger, WEBanizer AG
REM ============================================

echo.
echo  ============================================
echo   DOI-Wallet-iX - EXE Build
echo  ============================================
echo.

REM -- Schritt 1: Python pruefen --
echo  [1/5] Python pruefen...
python --version >nul 2>&1
if errorlevel 1 (
    echo  [FEHLER] Python nicht gefunden!
    echo  Bitte Python 3.14 (64 Bit) installieren: https://python.org
    pause
    exit /b 1
)
python --version

REM -- Schritt 2: Venv --
echo  [2/5] Virtuelle Umgebung...
if not exist "venv\Scripts\python.exe" (
    echo  Erstelle neues venv...
    python -m venv venv
    if errorlevel 1 goto :pipfehler
)
set "VPY=venv\Scripts\python.exe"

REM -- Schritt 3: Abhaengigkeiten, genau die geprueften Versionen --
echo  [3/5] Abhaengigkeiten installieren...
"%VPY%" -m pip install --require-hashes --only-binary :all: -r requirements-lock.txt -q
if errorlevel 1 goto :pipfehler

REM -- Schritt 4: Bereinigen --
echo  [4/5] Cache bereinigen...
if exist "build\wallet_gui" rmdir /s /q "build\wallet_gui"
REM WICHTIG: Nie den ganzen Ordner "dist" loeschen - dort koennen Wallet-Dateien
REM (wallet-*.dat) und die eigene config.yaml liegen. Nur die alte EXE entfernen.
if exist "dist\DOI-Wallet-iX.exe" del /f /q "dist\DOI-Wallet-iX.exe"
if exist "dist\DOI-Wallet-iX.exe" (
    echo  [FEHLER] dist\DOI-Wallet-iX.exe laesst sich nicht ersetzen.
    echo  Laeuft das Wallet noch? Bitte schliessen und neu starten.
    pause
    exit /b 1
)

REM -- Schritt 5: Build --
echo  [5/5] EXE erstellen (2-5 Minuten)...
echo.
"%VPY%" -m PyInstaller wallet_gui.spec --clean --noconfirm
if errorlevel 1 goto :baufehler

echo.
if exist "dist\DOI-Wallet-iX.exe" (
    echo  ============================================
    echo   ERFOLG!
    echo  ============================================
    echo.
    echo   EXE: dist\DOI-Wallet-iX.exe
    echo.
    REM WICHTIG: Niemals die echte config.yaml ausliefern - sie enthaelt API-Keys!
    if exist "config\config.example.yaml" (
        if not exist "dist\config" mkdir "dist\config"
        copy "config\config.example.yaml" "dist\config\" >nul
        echo   Beispiel-Config kopiert nach dist\config\
    )
    echo  ============================================
) else (
    goto :baufehler
)

echo.
pause
exit /b 0

:pipfehler
echo  [FEHLER] Die Bibliotheken lassen sich nicht installieren.
echo  Gebraucht werden Python 3.14 (64 Bit) und eine Internetverbindung.
pause
exit /b 1

:baufehler
echo  [FEHLER] Build fehlgeschlagen, siehe Meldungen oben.
pause
exit /b 1
