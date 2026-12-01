@echo off
chcp 65001 >nul
REM ============================================================================
REM  Re-mesh auto-hex (GRID_HEX) meshes made by an older mesher revision (v28.4+)
REM  (aligned rows, rows follow the rim/edge lines, 1 mm at fillets: see hex_grid in config).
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
