@echo off
chcp 65001 >nul
REM ============================================================================
REM  Morphing demo (v28.2) : template hex mesh -> 5 design variants -> Abaqus -> table
REM  usage : drag a template INP file onto this .bat, or
REM          run_morph_demo.bat  path\to\template.inp
REM  template : run\<model>_mesh.inp (has INNER/OUTER sets, recommended) or mesh\<model>_hm.inp
REM  output   : morph_demo\        (variant meshes + morph_report.txt + pictures)
REM             auto_out_morph\    (Abaqus results, qc_report.md, morph_table.csv)
REM  swaging 0 only (quick). For all swaging values remove "--swage 0" below.
REM ============================================================================
cd /d %~dp0
if "%~1"=="" (
  echo.
  echo  Drag the template INP file onto run_morph_demo.bat
  echo  ^(e.g. auto_out\...RHS_BUSHING_NR...\run\...._mesh.inp^)
  echo.
  pause
  exit /b 1
)
echo ===== 1/3 morphing : "%~1"
python morph_mesh.py "%~1" morph_demo --demo
if errorlevel 1 goto :fail
echo ===== 2/3 analysis : Abaqus (swaging 0, X/Y/Z), progress in auto_out_morph\progress.txt
python run_pipeline.py config_abaqus.json --models morph_demo --work auto_out_morph --swage 0
echo ===== 3/3 table
python morph_table.py morph_demo auto_out_morph
echo.
echo ===== finished : morph_demo\morph_overview.png , auto_out_morph\morph_table.csv , auto_out_morph\qc_report.md
pause
exit /b 0
:fail
echo ===== morphing failed (see messages above)
pause
exit /b 1
