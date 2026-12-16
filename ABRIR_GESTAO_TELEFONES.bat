@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0INICIAR_GESTAO_TELEFONES.ps1"
echo.
echo O inicializador foi encerrado. As janelas do backend e frontend devem permanecer abertas.
pause
endlocal
