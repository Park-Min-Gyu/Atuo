@echo off
chcp 65001 >nul
REM ============================================================================
REM  HEX automation (double-click this file)
REM    1. put CAD files (.stp) in the "models" folder
REM    2. double-click run_hex.bat
REM    CAD -> 2 mm hex mesh -> INNER / OUTER / LOAD_RP -> Abaqus -> ODB -> report
REM
REM  Element type : C3D8RH (config_abaqus.json, mesh.hex_elem_type)
REM  Results      : auto_out\MODEL_Ep2p0\   (sets picture : mesh\MODEL_SETS.png)
REM  Models that are already finished are not run again.
REM
REM  Options (type in a command window) :
REM    run_hex.bat --only MODEL_NAME                    one model only
REM    run_hex.bat --stage mesh                         mesh + sets only, no Abaqus
REM    run_hex.bat --elem C3D8 --work auto_out_C3D8     same meshes with C3D8 elements
REM ============================================================================
cd /d "%~dp0"
if not exist auto_out mkdir auto_out
python check_env.py config_abaqus.json > auto_out\check_env.txt 2>&1
type auto_out\check_env.txt
python run_pipeline.py config_abaqus.json --hex --remesh-hex %*
python collect_logs.py config_abaqus.json
echo.
echo ===== finished. result table : auto_out\progress.txt   log : auto_out\pipeline_log.txt =====
pause
