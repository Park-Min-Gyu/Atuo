@echo off
chcp 65001 >nul
REM ============================================================================
REM  [v28.4] Re-mesh old auto-hex (GRID_HEX) meshes with the new section mesher
REM  (end faces / sections come out in aligned rows like a mapped mesh).
REM  Only meshes are rebuilt here, Abaqus is NOT started.
REM  After checking the new meshes in HyperMesh (auto_out\MODEL_Ep2p0\mesh\MODEL_hm.inp),
REM  run run_all.bat as usual: models whose mesh changed are analysed again.
REM  One model only :  remesh_hex.bat --only MODEL_NAME
REM ============================================================================
cd /d "%~dp0"
python run_pipeline.py config_abaqus.json --stage mesh --remesh-hex %*
echo.
echo ===== finished. new meshes : auto_out\MODEL_Ep2p0\mesh\  (log : auto_out\pipeline_log.txt) =====
pause
