"""
Wrapper que ejecuta transcriptor5.py y lo reinicia automaticamente si se cuelga o crashea.
Uso: python transcriptor_service.py
      pythonw transcriptor_service.py  (sin ventana)
"""
import subprocess
import sys
import os
import time
import logging
import logging.handlers

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
TRANSCRIPTOR = os.path.join(SCRIPT_DIR, "transcriptor5.py")
LOG_FILE = os.path.join(SCRIPT_DIR, "service.log")
MAX_RESTARTS = 10
RESTART_COOLDOWN = 5  # segundos entre reinicios
CRASH_WINDOW = 600    # si crashea MAX_RESTARTS veces en este periodo, detenerse

# Log con rotacion
handler = logging.handlers.RotatingFileHandler(
    LOG_FILE, maxBytes=2 * 1024 * 1024, backupCount=1, encoding='utf-8'
)
handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
logger = logging.getLogger("service")
logger.setLevel(logging.INFO)
logger.addHandler(handler)


def run():
    crash_times = []

    while True:
        logger.info(f"Iniciando transcriptor: {TRANSCRIPTOR}")
        start_time = time.time()

        try:
            process = subprocess.Popen(
                [sys.executable, TRANSCRIPTOR],
                cwd=SCRIPT_DIR,
            )
            exit_code = process.wait()
            elapsed = time.time() - start_time

            logger.info(f"Transcriptor termino con codigo {exit_code} despues de {elapsed:.0f}s")

        except Exception as e:
            logger.error(f"Error ejecutando transcriptor: {e}")
            exit_code = -1
            elapsed = 0

        # Registrar crash
        now = time.time()
        crash_times.append(now)

        # Limpiar crashes viejos (fuera de la ventana)
        crash_times = [t for t in crash_times if now - t < CRASH_WINDOW]

        if len(crash_times) >= MAX_RESTARTS:
            logger.error(
                f"Transcriptor crasheo {MAX_RESTARTS} veces en {CRASH_WINDOW}s. "
                f"Deteniendo servicio. Revisa app.log para diagnosticar."
            )
            break

        # Si corrio mas de 5 minutos, reiniciar inmediatamente
        # Si crasheo rapido, esperar un poco
        if elapsed < 30:
            wait = RESTART_COOLDOWN * len(crash_times)
            logger.warning(f"Crash rapido ({elapsed:.0f}s). Esperando {wait}s antes de reiniciar...")
            time.sleep(wait)
        else:
            logger.info(f"Reiniciando en {RESTART_COOLDOWN}s...")
            time.sleep(RESTART_COOLDOWN)


if __name__ == "__main__":
    run()
