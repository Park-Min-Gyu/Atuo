@echo off
chcp 65001 >nul
REM ============================================================================
REM  Mesh + INNER / OUTER / LOAD_RP only. Abaqus is NOT started.
REM  Meshes made by an older mesher (v28, v29) are rebuilt with v30.
REM  Look at auto_out\MODEL_Ep2p0\mesh\MODEL_SETS.png or open MODEL_hm.inp in HyperMesh,
REM  then run run_hex.bat for the analysis.
REM  One model only :  remesh_hex.bat --only MODEL_NAME
REM ============================================================================
cd /d "%~dp0"
python run_pipeline.py config_abaqus.json --hex --stage mesh --remesh-hex %*
echo.
echo ===== finished. new meshes : auto_out\MODEL_Ep2p0\mesh\  (log : auto_out\pipeline_log.txt) =====
pause
