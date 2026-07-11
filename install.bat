@echo off
setlocal
REM ============================================================
REM  Instalador del Transcriptor de Voz
REM  - Crea un entorno virtual de Python (.venv)
REM  - Instala las dependencias (con soporte GPU si hay NVIDIA)
REM  - Crea tu glosario personal a partir de la plantilla
REM  - Deja el programa iniciando junto con Windows (opcional)
REM ============================================================
cd /d "%~dp0"
echo.
echo  === Transcriptor de Voz - Instalador ===
echo.

REM --- 1. Verificar Python ---
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] No se encontro Python. Instala Python 3.10+ desde:
    echo         https://www.python.org/downloads/
    echo         y marca la opcion "Add Python to PATH".
    pause
    exit /b 1
)
for /f "tokens=2" %%v in ('python --version') do echo [OK] Python %%v encontrado

REM --- 2. Verificar ffmpeg ---
ffmpeg -version >nul 2>&1
if errorlevel 1 (
    echo [AVISO] No se encontro ffmpeg. Es necesario para procesar el audio.
    echo         Instalalo con:  winget install ffmpeg
    echo         y vuelve a ejecutar este instalador.
    pause
    exit /b 1
)
echo [OK] ffmpeg encontrado

REM --- 3. Entorno virtual ---
if not exist ".venv" (
    echo [...] Creando entorno virtual...
    python -m venv .venv
)
call .venv\Scripts\activate.bat

REM --- 4. Dependencias (torch con CUDA si hay GPU NVIDIA) ---
echo [...] Instalando dependencias (puede tardar varios minutos)...
python -m pip install --upgrade pip >nul
where nvidia-smi >nul 2>&1
if errorlevel 1 (
    echo [INFO] Sin GPU NVIDIA detectada: se instala torch para CPU.
    pip install torch
) else (
    echo [OK] GPU NVIDIA detectada: se instala torch con CUDA.
    pip install torch --index-url https://download.pytorch.org/whl/cu124
)
pip install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Fallo la instalacion de dependencias. Revisa tu conexion.
    pause
    exit /b 1
)

REM --- 5. Glosario personal ---
if not exist "glosario.py" (
    copy glosario_ejemplo.py glosario.py >nul
    echo [OK] Creado glosario.py desde la plantilla. Editalo con tus terminos.
)

REM --- 6. Autoinicio con Windows (opcional) ---
set /p AUTOSTART="Quieres que inicie automaticamente con Windows? (S/n): "
if /i not "%AUTOSTART%"=="n" (
    powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Startup')+'\Transcriptor de Voz.lnk'); $s.TargetPath='%~dp0iniciar_transcriptor.bat'; $s.WorkingDirectory='%~dp0'; $s.WindowStyle=7; $s.Save()"
    echo [OK] Acceso directo creado en la carpeta de Inicio.
)

echo.
echo  === Instalacion completa ===
echo  La primera vez descargara el modelo Whisper (~1.6 GB).
echo  Atajos:  Ctrl+Alt+A = grabar   Ctrl+Alt+D = detener y pegar
echo.
set /p LAUNCH="Iniciar el transcriptor ahora? (S/n): "
if /i not "%LAUNCH%"=="n" (
    start /min .venv\Scripts\pythonw.exe transcriptor_service.py
    echo [OK] Corriendo. Busca el circulo rojo en la bandeja del sistema.
)
pause
