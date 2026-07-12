import os
import sys
import threading
import asyncio
import time
import logging
import logging.handlers
import subprocess

# En Windows, pydub y transformers lanzan ffmpeg como subproceso y cada
# llamada abre una ventana de consola que parpadea. Parchear Popen para
# que TODO subproceso nazca sin ventana.
if os.name == 'nt':
    _OriginalPopen = subprocess.Popen

    class _NoWindowPopen(_OriginalPopen):
        def __init__(self, *args, **kwargs):
            kwargs['creationflags'] = kwargs.get('creationflags', 0) | subprocess.CREATE_NO_WINDOW
            super().__init__(*args, **kwargs)

    subprocess.Popen = _NoWindowPopen
import pyautogui
import pyperclip
import sounddevice as sd
import numpy as np
from scipy.io.wavfile import write
from pydub import AudioSegment
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from PIL import Image, ImageDraw
from hotkeys_win import GlobalHotkeys, MOD_CONTROL, MOD_ALT
import torch
import pystray
from plyer import notification

# glosario.py es personal (clientes, nombres propios) y no viene en el repo;
# si no existe se usa la plantilla generica.
try:
    from glosario import GLOSSARY, normalize_text, build_whisper_prompt
except ImportError:
    from glosario_ejemplo import GLOSSARY, normalize_text, build_whisper_prompt

# --- LOGGING CON ROTACION ---
LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'app.log')
log_handler = logging.handlers.RotatingFileHandler(
    LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=2, encoding='utf-8'
)
log_handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[log_handler, logging.StreamHandler(sys.stdout)]
)


class VoiceAssistant:
    def __init__(self, overlay=None):
        self.overlay = overlay
        self.recording = False
        self.audio_thread = None
        self.lock = threading.Lock()
        self.base_dir = os.path.dirname(os.path.abspath(__file__))
        self.audio_filename_wav = os.path.join(self.base_dir, "temp_audio.wav")
        self.audio_filename_mp3 = os.path.join(self.base_dir, "temp_audio.mp3")
        self.frames = []
        self.stream = None
        self.sample_rate = 44100
        self.executor = ThreadPoolExecutor(max_workers=2)
        # Ejecutor dedicado para Whisper: permite timeout duro (si se cuelga,
        # se descarta este ejecutor y se crea uno nuevo)
        self.whisper_executor = ThreadPoolExecutor(max_workers=1)
        # Guardado de audio: evita doble guardado entre el hilo de audio y el de stop
        self.save_lock = threading.Lock()
        self._audio_finalized = True
        # Timestamp de inicio de transcripcion (para detectar estado atascado)
        self.processing_since = None

        # Estado
        self.tray_icon = None
        self.is_running = True
        self.consecutive_cuda_errors = 0
        self.total_transcriptions = 0
        self.failed_transcriptions = 0

        # Evento para sincronizar fin de grabacion
        self.recording_done_event = threading.Event()
        self.recording_done_event.set()  # Empieza como "listo"

        # Configuracion del modelo Whisper
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        print(f"Device set to use {self.device}")
        if torch.cuda.is_available():
            print(f"CUDA disponible. GPU: {torch.cuda.get_device_name(0)}")
        else:
            print("CUDA no disponible, usando CPU")

        self._init_whisper()

        # Setup tray icon
        self.setup_tray_icon()

        # Start watchdog
        self.start_system_watchdog()

    def _init_whisper(self):
        """Inicializa o reinicializa el pipeline de Whisper."""
        self.whisper_prompt_ids = None
        try:
            # Limpiar CUDA si hay problemas previos
            if self.device == "cuda":
                torch.cuda.empty_cache()
                torch.cuda.synchronize()

            from transformers import pipeline as hf_pipeline
            self.whisper_pipeline = hf_pipeline(
                "automatic-speech-recognition",
                model="openai/whisper-large-v3-turbo",
                device=0 if self.device == "cuda" else -1,
                return_timestamps=True
            )
            self.consecutive_cuda_errors = 0
            logging.info(f"Whisper inicializado en {self.device}")
        except Exception as e:
            logging.error(f"Error inicializando Whisper en {self.device}: {e}")
            if self.device == "cuda":
                logging.warning("Fallback a CPU para Whisper")
                self.device = "cpu"
                from transformers import pipeline as hf_pipeline
                self.whisper_pipeline = hf_pipeline(
                    "automatic-speech-recognition",
                    model="openai/whisper-large-v3-turbo",
                    device=-1,
                    return_timestamps=True
                )

        # Construir prompt_ids para sesgar el vocabulario (nombres propios/jerga).
        # Es opcional: si algo falla, se transcribe sin sesgo (no rompe nada).
        try:
            prompt_text = build_whisper_prompt(GLOSSARY)
            self.whisper_prompt_ids = self.whisper_pipeline.tokenizer.get_prompt_ids(
                prompt_text, return_tensors="pt"
            ).to(self.whisper_pipeline.model.device)
            logging.info("Prompt de glosario cargado para sesgar a Whisper")
        except Exception as e:
            logging.warning(f"No se pudo cargar el prompt de glosario (se sigue sin sesgo): {e}")
            self.whisper_prompt_ids = None

    def _overlay(self, method, *args):
        """Llama un metodo del widget overlay. Un fallo del widget nunca rompe nada."""
        if not self.overlay:
            return
        try:
            getattr(self.overlay, method)(*args)
        except Exception as e:
            logging.debug(f"Overlay error en {method}: {e}")

    def create_icon(self, color="red"):
        image = Image.new('RGBA', (64, 64), (255, 255, 255, 0))
        draw = ImageDraw.Draw(image)

        if color == "red":
            draw.ellipse([8, 8, 56, 56], fill=(220, 50, 50, 255), outline=(180, 30, 30, 255), width=3)
        elif color == "green":
            draw.ellipse([8, 8, 56, 56], fill=(50, 220, 50, 255), outline=(30, 180, 30, 255), width=3)
            draw.rectangle([28, 20, 36, 35], fill=(255, 255, 255, 255))
            draw.ellipse([26, 35, 38, 44], fill=(255, 255, 255, 255))
            draw.line([(32, 44), (32, 50)], fill=(255, 255, 255, 255), width=2)
        elif color == "yellow":
            draw.ellipse([8, 8, 56, 56], fill=(220, 200, 50, 255), outline=(180, 160, 30, 255), width=3)

        return image

    def setup_tray_icon(self):
        menu = pystray.Menu(
            pystray.MenuItem("Iniciar/Detener Grabacion", self.toggle_recording),
            pystray.MenuItem("Estado", self.show_status),
            pystray.MenuItem("Configuracion", self.show_config),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Reiniciar programa", self.restart_application),
            pystray.MenuItem("Salir", self.quit_application)
        )

        icon = self.create_icon("red")
        self.tray_icon = pystray.Icon("VoiceTranscriptor", icon, "Voice Transcriptor", menu)

        self.tray_thread = threading.Thread(target=self.tray_icon.run, daemon=True)
        self.tray_thread.start()

    def toggle_recording(self, icon=None, item=None):
        if not self.recording:
            self.start_recording_safe()
        else:
            self.stop_recording_safe()

    def start_recording_safe(self):
        """Inicia grabacion con proteccion contra doble-inicio."""
        if self.recording:
            logging.warning("Grabacion ya en curso")
            return

        # Esperar a que la grabacion anterior termine completamente
        if not self.recording_done_event.wait(timeout=3):
            logging.warning("Grabacion anterior aun finalizando, esperando...")
            self.recording_done_event.wait(timeout=10)

        # Limpiar archivos temporales residuales
        self._cleanup_temp_files()

        self.recording = True
        self.frames = []
        self._audio_finalized = False
        self.recording_done_event.clear()
        self.audio_thread = threading.Thread(target=self.record_audio, daemon=True)
        self.audio_thread.start()

        if self.tray_icon:
            self.tray_icon.icon = self.create_icon("green")

        self._overlay('show_recording')
        logging.info("Grabacion iniciada")

    def stop_recording_safe(self):
        """Detiene grabacion y procesa de forma segura."""
        if not self.recording:
            logging.warning("No hay ninguna grabacion en curso")
            return

        self.recording = False

        if self.tray_icon:
            self.tray_icon.icon = self.create_icon("yellow")

        self._overlay('show_processing')
        logging.info("Grabacion detenida, esperando finalizacion del hilo de audio...")

        # Esperar brevemente al hilo de audio; si no responde, guardamos
        # nosotros mismos los frames acumulados (no se pierde el audio)
        if self.audio_thread and self.audio_thread.is_alive():
            self.audio_thread.join(timeout=3)
            if self.audio_thread.is_alive():
                logging.error("El hilo de audio no respondio en 3s, guardando audio directamente")
                self._close_stream()
                self._finalize_audio()

        # Ahora si procesar la transcripcion
        future = self.executor.submit(self._process_and_reset)
        future.add_done_callback(self._handle_future_exception)

    def _process_and_reset(self):
        """Procesa transcripcion y resetea estado al terminar."""
        self.processing_since = time.time()
        try:
            self.process_transcription()
        finally:
            self.processing_since = None
            if self.tray_icon:
                self.tray_icon.icon = self.create_icon("red")
            self.recording_done_event.set()

    def show_status(self, icon=None, item=None):
        status = "Grabando" if self.recording else "Inactivo"
        cuda_status = "GPU" if self.device == "cuda" else "CPU"
        glosario_status = f"{len(GLOSSARY)} terminos"
        stats = f"OK: {self.total_transcriptions - self.failed_transcriptions} | Errores: {self.failed_transcriptions}"

        message = f"Estado: {status}\nProcesamiento: {cuda_status}\nGlosario: {glosario_status}\n{stats}"
        self.show_notification("Estado del Sistema", message)

    def show_config(self, icon=None, item=None):
        config_info = (
            f"Atajos: Ctrl+Alt+A (grabar), Ctrl+Alt+D (detener)\n"
            f"Modelo: Whisper Large V3 Turbo\n"
            f"Glosario: {len(GLOSSARY)} terminos\n"
            f"Dispositivo: {self.device.upper()}"
        )
        self.show_notification("Configuracion", config_info)

    def show_notification(self, title, message, timeout=3):
        """Notificacion de Windows en hilo aparte: plyer a veces se bloquea
        en Windows y no debe colgar al hilo que la dispara."""
        def _notify():
            try:
                notification.notify(
                    title=title,
                    message=message,
                    timeout=timeout,
                    app_name="Voice Transcriptor"
                )
            except Exception as e:
                logging.error(f"Error al mostrar notificacion: {e}")

        threading.Thread(target=_notify, daemon=True).start()

    def restart_application(self, icon=None, item=None):
        """Escape rapido: sale con codigo 1 y transcriptor_service.py lo relanza en ~5s."""
        logging.warning("Reinicio solicitado desde el menu de bandeja")
        os._exit(1)

    def quit_application(self, icon=None, item=None):
        self.is_running = False
        logging.info("Cerrando aplicacion desde bandeja del sistema...")
        if self.recording:
            self.recording = False
        self.shutdown()
        if self.tray_icon:
            self.tray_icon.stop()
        os._exit(0)

    def system_watchdog(self):
        """Monitoreo real del sistema con recovery."""
        health_check_interval = 300  # 5 minutos
        last_check = time.time()

        while self.is_running:
            try:
                sleep_started = time.time()
                time.sleep(30)
                current_time = time.time()

                # Deteccion de suspension: si el sleep(30) "duro" mucho mas,
                # el PC durmio y CUDA probablemente quedo en mal estado.
                # Recuperar proactivamente antes de la proxima grabacion.
                if current_time - sleep_started > 120 and self.device == "cuda":
                    logging.warning(
                        f"Suspension del sistema detectada "
                        f"({current_time - sleep_started:.0f}s dormido). Recuperando CUDA..."
                    )
                    self._recover_cuda()

                # Check si el ThreadPoolExecutor sigue vivo
                if hasattr(self, 'executor') and self.executor._shutdown:
                    logging.warning("ThreadPoolExecutor cerrado inesperadamente, reiniciando...")
                    self.executor = ThreadPoolExecutor(max_workers=2)

                # Reset de estado atascado: transcripcion que lleva >180s
                if self.processing_since and current_time - self.processing_since > 180:
                    logging.error("Transcripcion atascada >180s, reseteando estado")
                    self.processing_since = None
                    self.recording_done_event.set()
                    if self.tray_icon:
                        self.tray_icon.icon = self.create_icon("red")
                    self._overlay('show_error', 'Transcripcion atascada, reseteado')

                # Health check periodico (cada 5 min)
                if current_time - last_check >= health_check_interval:
                    last_check = current_time

                    # Verificar CUDA health
                    if self.device == "cuda":
                        try:
                            torch.cuda.synchronize()
                            _ = torch.zeros(1, device="cuda")
                        except Exception as e:
                            logging.error(f"CUDA health check fallo: {e}")
                            self._recover_cuda()

                    # Verificar que el stream de audio no este colgado
                    if self.recording and self.audio_thread and not self.audio_thread.is_alive():
                        logging.error("Hilo de audio murio durante grabacion, reseteando...")
                        self.recording = False
                        self.recording_done_event.set()
                        if self.tray_icon:
                            self.tray_icon.icon = self.create_icon("red")
                        self.show_notification("Error", "Grabacion interrumpida. Intenta de nuevo.")

                    logging.debug("Watchdog health check OK")

            except Exception as e:
                logging.error(f"Error en watchdog: {e}")

    def _recover_cuda(self):
        """Intenta recuperar CUDA reinicializando Whisper."""
        logging.warning("Intentando recuperar CUDA...")
        try:
            torch.cuda.empty_cache()
            torch.cuda.synchronize()
            self._init_whisper()
            logging.info("CUDA recuperado exitosamente")
            self.show_notification("Sistema", "GPU recuperada automaticamente")
        except Exception as e:
            logging.error(f"No se pudo recuperar CUDA, cambiando a CPU: {e}")
            self.device = "cpu"
            self._init_whisper()
            self.show_notification("Advertencia", "GPU no disponible, usando CPU")

    def start_system_watchdog(self):
        self.watchdog_thread = threading.Thread(target=self.system_watchdog, daemon=True)
        self.watchdog_thread.start()
        logging.info("Sistema watchdog iniciado")

    def record_audio(self):
        """Graba audio y guarda archivos WAV/MP3 antes de retornar."""
        self.frames = []

        try:
            self.stream = sd.InputStream(
                samplerate=self.sample_rate,
                channels=1,
                callback=self._audio_callback,
                blocksize=4096,
                latency='low'
            )
            self.stream.start()
            logging.info("Flujo de entrada de audio iniciado")

            while self.recording:
                if self.stream and not self.stream.active:
                    logging.error("Stream de audio se desconecto")
                    break
                sd.sleep(100)

        except Exception as e:
            logging.error(f"Error durante la grabacion: {e}")
        finally:
            # Cerrar stream
            self._close_stream()

            # Guardar archivos ANTES de retornar
            self._finalize_audio()

    def _audio_callback(self, indata, frames_count, time_info, status):
        if status:
            logging.warning(f"Estado de entrada de audio: {status}")
        with self.lock:
            self.frames.append(indata.copy())
        try:
            rms = float(np.sqrt(np.mean(np.square(indata))))
            self._overlay('push_level', rms)
        except Exception:
            pass

    def _close_stream(self):
        """Cierra el stream de audio de forma segura."""
        try:
            if self.stream:
                if self.stream.active:
                    self.stream.stop()
                self.stream.close()
                logging.info("Stream de audio cerrado")
        except Exception as e:
            logging.error(f"Error cerrando stream: {e}")
        finally:
            self.stream = None

    def _finalize_audio(self):
        """Guarda los frames acumulados una sola vez, sin importar que hilo llegue primero.

        Lo llaman tanto record_audio (camino normal) como stop_recording_safe
        (fallback si el hilo de audio quedo colgado). El lock garantiza que
        solo uno de los dos guarde.
        """
        with self.save_lock:
            if self._audio_finalized:
                return
            self._audio_finalized = True
            with self.lock:
                frames = list(self.frames)
            self._save_audio_files(self.sample_rate, frames)

    def _save_audio_files(self, fs, frames):
        """Guarda los frames como WAV y MP3."""
        if not frames:
            logging.warning("No hay datos de audio para guardar")
            return

        try:
            audio_data = np.concatenate(frames, axis=0)

            if len(audio_data) < fs * 0.5:
                logging.warning(f"Audio muy corto ({len(audio_data)/fs:.2f}s), omitiendo")
                return

            # Guardar WAV
            write(self.audio_filename_wav, fs, audio_data)

            # Convertir a MP3
            audio = AudioSegment.from_wav(self.audio_filename_wav)
            audio.export(self.audio_filename_mp3, format="mp3", bitrate="192k")

            logging.info(f"Audio guardado: {len(audio_data)/fs:.2f} segundos")

        except Exception as e:
            logging.error(f"Error guardando audio: {e}")

    def _cleanup_temp_files(self):
        """Limpia archivos temporales residuales."""
        for filename in [self.audio_filename_wav, self.audio_filename_mp3]:
            if os.path.exists(filename):
                try:
                    os.remove(filename)
                except Exception:
                    pass

    def _run_whisper_with_timeout(self, file_path, timeout=120):
        """Ejecuta Whisper con timeout duro. Si se cuelga, descarta el ejecutor
        (con su hilo atascado) y crea uno nuevo para la proxima transcripcion."""
        generate_kwargs = {}
        if getattr(self, "whisper_prompt_ids", None) is not None:
            generate_kwargs["prompt_ids"] = self.whisper_prompt_ids
        future = self.whisper_executor.submit(
            self.whisper_pipeline, file_path, generate_kwargs=generate_kwargs
        )
        try:
            return future.result(timeout=timeout)
        except FutureTimeoutError:
            logging.error(f"Whisper no respondio en {timeout}s, descartando ejecutor colgado")
            self.whisper_executor = ThreadPoolExecutor(max_workers=1)
            raise

    def transcribe_audio(self):
        file_path = self.audio_filename_mp3
        if not os.path.exists(file_path):
            logging.error(f"El archivo de audio {file_path} no existe.")
            return ""

        # Verificar que el archivo tiene contenido
        if os.path.getsize(file_path) < 1000:
            logging.error(f"Archivo de audio demasiado pequeno ({os.path.getsize(file_path)} bytes)")
            return ""

        try:
            logging.info(f"Transcribiendo audio con Whisper: {file_path}")
            result = self._run_whisper_with_timeout(file_path)
            transcription = result['text']
            self.consecutive_cuda_errors = 0
            logging.info(f"Transcripcion exitosa: {transcription}")
            return transcription

        except FutureTimeoutError:
            self._overlay('show_error', 'Whisper no respondio (120s)')
            self._recover_cuda()
            return ""

        except RuntimeError as e:
            error_str = str(e)
            if "CUDA" in error_str:
                self.consecutive_cuda_errors += 1
                logging.error(f"Error CUDA #{self.consecutive_cuda_errors}: {e}")

                if self.consecutive_cuda_errors >= 2:
                    logging.warning("Multiples errores CUDA, reinicializando Whisper...")
                    self._recover_cuda()

                    # Reintentar una vez en CPU/GPU recuperada
                    try:
                        result = self._run_whisper_with_timeout(file_path)
                        return result['text']
                    except Exception as retry_e:
                        logging.error(f"Reintento de transcripcion fallo: {retry_e}")
            else:
                logging.error(f"Error al transcribir audio: {e}")
            return ""

        except Exception as e:
            logging.error(f"Error al transcribir audio: {e}")
            return ""

        finally:
            # Limpiar archivos temporales
            for filename in [self.audio_filename_wav, self.audio_filename_mp3]:
                if os.path.exists(filename):
                    for attempt in range(3):
                        try:
                            os.remove(filename)
                            break
                        except PermissionError:
                            time.sleep(0.5)
                        except Exception as e:
                            logging.error(f"Error eliminando {filename}: {e}")
                            break

    def apply_glossary(self, text):
        """Correccion deterministica de nombres propios/jerga (reemplaza a Gemini)."""
        try:
            corrected, applied = normalize_text(text, GLOSSARY)
            if applied:
                logging.info(f"Glosario aplicado: {'; '.join(applied)}")
            return corrected
        except Exception as e:
            logging.error(f"Error aplicando glosario: {e}")
            return text

    def type_text(self, text):
        if text.strip():
            try:
                pyperclip.copy(text)
                time.sleep(0.1)
                pyautogui.hotkey('ctrl', 'v')
                logging.info("Texto pegado correctamente.")
            except Exception as e:
                logging.error(f"Error al escribir el texto: {e}")
        else:
            logging.warning("Texto de transcripcion vacio")

    def process_transcription(self):
        self.total_transcriptions += 1
        try:
            transcription = self.transcribe_audio()
            if transcription:
                logging.info("Transcripcion lista. Aplicando glosario...")
                corrected_text = self.apply_glossary(transcription)
                self.type_text(corrected_text)
                self._overlay('show_done')
                logging.info("Transcripcion completada, corregida y escrita.")
            else:
                self.failed_transcriptions += 1
                self._overlay('show_error', 'No se pudo transcribir el audio')
                logging.error("No se pudo transcribir el audio.")
        except Exception as e:
            self.failed_transcriptions += 1
            self._overlay('show_error', f'Error: {str(e)[:30]}')
            logging.error(f"Error en process_transcription: {e}")

    def on_start_recording(self):
        self.start_recording_safe()

    def on_stop_recording(self):
        self.stop_recording_safe()

    def _handle_future_exception(self, future):
        try:
            future.result()
        except Exception as e:
            logging.error(f"Excepcion en hilo: {e}")

    def shutdown(self):
        try:
            if self.recording:
                self.recording = False
                if self.audio_thread and self.audio_thread.is_alive():
                    self.audio_thread.join(timeout=5)

            self._close_stream()

            if hasattr(self, 'executor') and not self.executor._shutdown:
                self.executor.shutdown(wait=True)

            self._cleanup_temp_files()
            logging.info("Limpieza del sistema completada")

        except Exception as e:
            logging.error(f"Error durante shutdown: {e}")


def main():
    # Widget flotante (opcional: si falla, el transcriptor sigue funcionando igual)
    overlay = None
    try:
        from widget_overlay import OverlayWidget
        overlay = OverlayWidget()
    except Exception as e:
        logging.error(f"No se pudo crear el widget overlay: {e}")

    assistant = VoiceAssistant(overlay)

    # RegisterHotKey nativo (ver hotkeys_win.py): a diferencia de la libreria
    # `keyboard`, no usa hooks que Windows pueda remover en silencio.
    hotkeys = GlobalHotkeys()
    hotkeys.add(MOD_CONTROL | MOD_ALT, ord('A'), assistant.on_start_recording, 'Ctrl+Alt+A')
    hotkeys.add(MOD_CONTROL | MOD_ALT, ord('D'), assistant.on_stop_recording, 'Ctrl+Alt+D')
    hotkeys.start()

    print("Aplicacion en ejecucion.")
    logging.info("Aplicacion iniciada. Esperando comandos del usuario.")

    try:
        if overlay:
            # Tkinter necesita el hilo principal; reemplaza al viejo loop de sleep
            overlay.run()
        else:
            while assistant.is_running:
                time.sleep(1)
    except KeyboardInterrupt:
        pass
    print("Cerrando la aplicacion...")
    logging.info("Aplicacion terminada por el usuario.")
    assistant.shutdown()


if __name__ == "__main__":
    main()
