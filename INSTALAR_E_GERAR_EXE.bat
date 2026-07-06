@echo off
chcp 65001 > nul
title LOIN-Checker — Instalador

echo.
echo  ╔══════════════════════════════════════════════════╗
echo  ║        LOIN-Checker — Instalador                ║
echo  ║        ISO/DIS 7817-3:2026                      ║
echo  ╚══════════════════════════════════════════════════╝
echo.

:: Verifica se Python está instalado
python --version > nul 2>&1
if errorlevel 1 (
    echo  [ERRO] Python não encontrado.
    echo  Acesse https://python.org/downloads e instale o Python.
    echo  Durante a instalação, marque: "Add Python to PATH"
    pause
    exit /b 1
)

echo  [1/4] Instalando ifcopenshell...
pip install ifcopenshell --quiet
if errorlevel 1 (
    echo  [ERRO] Falha ao instalar ifcopenshell.
    pause
    exit /b 1
)
echo        OK.

echo  [2/4] Instalando pyinstaller...
pip install pyinstaller --quiet
if errorlevel 1 (
    echo  [ERRO] Falha ao instalar pyinstaller.
    pause
    exit /b 1
)
echo        OK.

echo  [3/4] Gerando executavel LOIN-Checker.exe...
echo        (pode demorar 1 a 2 minutos — aguarde)
echo.

pyinstaller --onefile --windowed ^
    --name "LOIN-Checker" ^
    --add-data "loin_checker.py;." ^
    loin_checker_gui.py

if errorlevel 1 (
    echo.
    echo  [ERRO] Falha ao gerar o executavel.
    pause
    exit /b 1
)

echo.
echo  [4/4] Copiando executavel para a pasta atual...
copy /Y "dist\LOIN-Checker.exe" "LOIN-Checker.exe" > nul

echo.
echo  ╔══════════════════════════════════════════════════╗
echo  ║  PRONTO! Executavel gerado com sucesso.         ║
echo  ║                                                  ║
echo  ║  Arquivo: LOIN-Checker.exe                      ║
echo  ║                                                  ║
echo  ║  Para usar em outro computador:                  ║
echo  ║    - Copie apenas LOIN-Checker.exe               ║
echo  ║    - Não precisa instalar Python                 ║
echo  ║    - Não precisa instalar nada                   ║
echo  ╚══════════════════════════════════════════════════╝
echo.
pause
