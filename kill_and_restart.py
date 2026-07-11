"""
Script para matar procesos Python del transcriptor y reiniciarlo
"""
import os
import sys
import subprocess
import time
import psutil

# Configurar encoding para Windows
if sys.platform == 'win32':
    import codecs
    sys.stdout = codecs.getwriter('utf-8')(sys.stdout.buffer, 'strict')
    sys.stderr = codecs.getwriter('utf-8')(sys.stderr.buffer, 'strict')

def kill_transcriptor_processes():
    """Busca y mata procesos de pythonw.exe que ejecuten el transcriptor"""
    killed_count = 0

    print("Buscando procesos del transcriptor...")

    for proc in psutil.process_iter(['pid', 'name', 'cmdline']):
        try:
            # Buscar procesos pythonw.exe o python.exe
            if proc.info['name'] in ['pythonw.exe', 'python.exe']:
                cmdline = proc.info['cmdline']
                if cmdline and any('transcriptor' in arg.lower() or 'transcriptor_service' in arg.lower() for arg in cmdline):
                    print(f"  -> Encontrado proceso PID {proc.info['pid']}: {' '.join(cmdline)}")
                    proc.kill()
                    killed_count += 1
                    print(f"  [OK] Proceso {proc.info['pid']} terminado")
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            pass

    if killed_count == 0:
        print("  [INFO] No se encontraron procesos del transcriptor en ejecucion")
    else:
        print(f"\n[OK] Se terminaron {killed_count} proceso(s)")
        time.sleep(2)  # Esperar a que se liberen recursos

    return killed_count

def start_transcriptor():
    """Inicia el transcriptor via service wrapper en segundo plano"""
    script_path = os.path.join(os.path.dirname(__file__), 'transcriptor_service.py')

    if not os.path.exists(script_path):
        print(f"[ERROR] No se encuentra {script_path}")
        return False

    print(f"\nIniciando transcriptor service desde: {script_path}")

    try:
        subprocess.Popen(['pythonw', script_path],
                        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0)
        print("[OK] Transcriptor service iniciado correctamente")
        print("\nPuedes verificar que esta corriendo en:")
        print("  - Bandeja del sistema (system tray)")
        print("  - Administrador de tareas -> pythonw.exe")
        return True
    except Exception as e:
        print(f"[ERROR] al iniciar transcriptor: {e}")
        return False

if __name__ == "__main__":
    print("=" * 60)
    print("KILL & RESTART - Voice Transcriptor")
    print("=" * 60)

    # Paso 1: Matar procesos existentes
    killed = kill_transcriptor_processes()

    # Paso 2: Iniciar nueva instancia
    if input("\nDeseas iniciar el transcriptor ahora? (S/n): ").lower() != 'n':
        start_transcriptor()
    else:
        print("\nOK, no se inicio el transcriptor.")

    print("\n" + "=" * 60)
    print("Presiona Enter para salir...")
    input()
