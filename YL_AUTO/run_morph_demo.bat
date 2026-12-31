@echo off
chcp 65001 >nul
REM ============================================================================
REM  Morphing demo (v28.3) : template hex mesh -> 5 design variants -> Abaqus -> table
REM  How to start (any of these):
REM    1) double-click : uses morph_template.inp in this folder, or finds
REM       auto_out\...RHS_BUSHING_NR...\run\..._mesh.inp here or in D:\YL_AUTO,
REM       otherwise asks you to drag the template INP into the window
REM    2) drag a template INP file onto this .bat
REM    3) run_morph_demo.bat  path\to\template.inp
REM  output : morph_demo\      (variant meshes, morph_report.txt, pictures)
REM           auto_out_morph\  (Abaqus results, qc_report.md, morph_table.csv)
REM  swaging 0 only (quick). For all swaging values remove "--swage 0" below.
REM ============================================================================
cd /d "%~dp0"
set "TPL=%~1"
if defined TPL goto :have
if exist "%~dp0morph_template.inp" set "TPL=%~dp0morph_template.inp"
if defined TPL goto :have
for /f "delims=" %%F in ('dir /b /s "%~dp0auto_out\*_mesh.inp" 2^>nul ^| findstr /i "RHS_BUSHING_NR"') do set "TPL=%%F"
if defined TPL goto :have
for /f "delims=" %%F in ('dir /b /s "D:\YL_AUTO\auto_out\*_mesh.inp" 2^>nul ^| findstr /i "RHS_BUSHING_NR"') do set "TPL=%%F"
if defined TPL goto :have
echo.
echo  Template INP was not found automatically.
echo  Drag the template INP file into THIS window (or type its full path), then press Enter.
echo.
set /p "TPL=Template INP: "
if not defined TPL goto :nofile
set "TPL=%TPL:"=%"
:have
if not exist "%TPL%" goto :nofile
echo.
echo ===== template : "%TPL%"
echo ===== 1/3 morphing
python morph_mesh.py "%TPL%" morph_demo --demo
if errorlevel 1 goto :fail
echo ===== 2/3 analysis : Abaqus (swaging 0, X/Y/Z). Progress: auto_out_morph\progress.txt  (do not close this window)
python run_pipeline.py config_abaqus.json --models morph_demo --work auto_out_morph --swage 0
echo ===== 3/3 table
python morph_table.py morph_demo auto_out_morph
echo.
echo ===== finished : morph_demo\morph_overview.png , auto_out_morph\morph_table.csv , auto_out_morph\qc_report.md
pause
exit /b 0
:nofile
echo.
echo ===== template INP not found: "%TPL%"
pause
exit /b 1
:fail
echo ===== morphing failed (see messages above)
pause
exit /b 1
