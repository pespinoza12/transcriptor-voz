"""
Hotkeys globales para Windows via RegisterHotKey (API nativa de win32).

Por que esto y no la libreria `keyboard`: `keyboard` instala un hook de
teclado de bajo nivel (WH_KEYBOARD_LL) que Windows puede REMOVER EN
SILENCIO si el hook tarda en responder (LowLevelHooksTimeout) o tras
ciclos de suspension/bloqueo de sesion. El proceso no se entera y los
atajos mueren sin ningun error en el log. RegisterHotKey en cambio es
la API disenada para hotkeys globales: el registro vive en el sistema
operativo, sobrevive suspensiones, y si otra aplicacion ya tomo el
atajo la registracion FALLA CON ERROR (visible en el log).

Uso:
    hk = GlobalHotkeys()
    hk.add(MOD_CONTROL | MOD_ALT, ord('A'), mi_funcion, 'Ctrl+Alt+A')
    hk.start()   # no bloquea; corre su propio hilo con message loop

Los callbacks se despachan en hilos worker para que el message pump
nunca se bloquee, sin importar cuanto tarde el callback.
"""
import ctypes
import logging
import threading
from ctypes import wintypes

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000   # no repetir mientras se mantiene presionado

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012


class GlobalHotkeys:
    def __init__(self):
        self._defs = []        # (id, modificadores, vk, etiqueta)
        self._callbacks = {}   # id -> callable
        self._thread = None
        self._thread_id = None
        self._next_id = 1

    def add(self, modifiers, vk, callback, label=""):
        """Registra un atajo. vk = codigo de tecla virtual (ord('A') para la A)."""
        hk_id = self._next_id
        self._next_id += 1
        self._defs.append((hk_id, modifiers, vk, label))
        self._callbacks[hk_id] = callback

    def start(self):
        """Lanza el hilo con el message loop. RegisterHotKey exige que el
        registro y el GetMessage ocurran en el MISMO hilo."""
        self._thread = threading.Thread(
            target=self._message_loop, daemon=True, name="global-hotkeys"
        )
        self._thread.start()

    def stop(self):
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)

    def _message_loop(self):
        self._thread_id = kernel32.GetCurrentThreadId()

        for hk_id, mods, vk, label in self._defs:
            if user32.RegisterHotKey(None, hk_id, mods | MOD_NOREPEAT, vk):
                logging.info(f"Hotkey global registrada: {label}")
            else:
                logging.error(
                    f"NO se pudo registrar la hotkey {label} "
                    f"(otra aplicacion ya la tiene tomada?)"
                )

        try:
            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    callback = self._callbacks.get(msg.wParam)
                    if callback:
                        # Hilo aparte: el message pump jamas debe bloquearse
                        threading.Thread(
                            target=self._safe_call, args=(callback,), daemon=True
                        ).start()
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            for hk_id, _, _, _ in self._defs:
                user32.UnregisterHotKey(None, hk_id)

    @staticmethod
    def _safe_call(callback):
        try:
            callback()
        except Exception as e:
            logging.error(f"Error en callback de hotkey: {e}")
