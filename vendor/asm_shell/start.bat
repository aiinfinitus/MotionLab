@echo off
title AnimatedSlidesMaker

echo Iniciando AnimatedSlidesMaker...
echo.

:: App principal
start "App Desktop" /min "venv\Scripts\python.exe" run.py

:: Aguarda 4s para o app subir
timeout /t 4 /nobreak >nul

:: Abre no navegador
start http://127.0.0.1:7860

echo.
echo App rodando: http://127.0.0.1:7860
echo.
echo Feche esta janela para PARAR o aplicativo.
echo.
pause
