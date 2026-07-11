"""
Widget flotante de estado para el transcriptor de voz.

Muestra una ventanita sin bordes abajo al centro de la pantalla:
  - Grabando: punto verde + barras que se mueven con el nivel del microfono.
  - Transcribiendo: punto ambar + barras animadas + texto.
  - Listo: check verde breve y desaparece.
  - Error: mensaje rojo 4 segundos y desaparece.

La ventana NUNCA roba el foco (WS_EX_NOACTIVATE) y es click-through
(WS_EX_TRANSPARENT), para que el Ctrl+V del transcriptor caiga siempre
en la aplicacion donde estaba el cursor.

Uso: OverlayWidget.run() debe llamarse desde el HILO PRINCIPAL (Tkinter
lo exige) y bloquea en el mainloop. Todos los demas metodos son
thread-safe: encolan comandos que el hilo de Tk consume cada ~33 ms.

Demo standalone: python widget_overlay.py
"""
import ctypes
import math
import queue
import threading
import time
import tkinter as tk

# Estilos extendidos de ventana (win32)
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TRANSPARENT = 0x00000020
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
SW_SHOWNOACTIVATE = 4

# Geometria y colores
WIDTH, HEIGHT = 340, 64
NUM_BARS = 24
TRANSPARENT_COLOR = '#0a0b0a'   # color reservado que se vuelve transparente
CARD_BG = '#1c1c26'
CARD_OUTLINE = '#3a3a4a'
COLOR_RECORDING = '#34d399'
COLOR_PROCESSING = '#fbbf24'
COLOR_DONE = '#34d399'
COLOR_ERROR = '#f87171'
COLOR_TEXT = '#e5e7eb'


class OverlayWidget:
    def __init__(self):
        self._cmd_queue = queue.Queue()
        self._level_queue = queue.Queue(maxsize=64)
        self._levels = [0.0] * NUM_BARS
        self._state = 'hidden'
        self._hide_at = None       # time.monotonic() al que ocultarse solo
        self._error_msg = ''
        self._anim_phase = 0.0
        self.root = None

    # ------------------------------------------------------------------
    # API publica (thread-safe: cualquier hilo puede llamarla)
    # ------------------------------------------------------------------
    def show_recording(self):
        self._cmd_queue.put(('recording', None))

    def show_processing(self):
        self._cmd_queue.put(('processing', None))

    def show_done(self):
        self._cmd_queue.put(('done', None))

    def show_error(self, msg):
        self._cmd_queue.put(('error', str(msg)))

    def stop(self):
        self._cmd_queue.put(('quit', None))

    def push_level(self, rms):
        """Recibe el nivel RMS de un bloque de audio (float). Nunca bloquea."""
        try:
            self._level_queue.put_nowait(float(rms))
        except queue.Full:
            pass

    # ------------------------------------------------------------------
    # Hilo principal (Tkinter)
    # ------------------------------------------------------------------
    def run(self):
        """Crea la ventana y entra al mainloop. Bloquea. Llamar desde el hilo principal."""
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.attributes('-topmost', True)
        self.root.attributes('-alpha', 0.92)
        try:
            self.root.attributes('-transparentcolor', TRANSPARENT_COLOR)
        except tk.TclError:
            pass  # si no soporta transparencia, queda rectangular; no es fatal

        self.canvas = tk.Canvas(
            self.root, width=WIDTH, height=HEIGHT,
            bg=TRANSPARENT_COLOR, highlightthickness=0, bd=0
        )
        self.canvas.pack()

        self._place_window()
        self.root.update_idletasks()
        self._apply_win32_styles()
        self.root.withdraw()

        self.root.after(33, self._tick)
        self.root.mainloop()

    def _place_window(self):
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = (sw - WIDTH) // 2
        y = sh - HEIGHT - 90  # sobre la barra de tareas
        self.root.geometry(f'{WIDTH}x{HEIGHT}+{x}+{y}')

    def _apply_win32_styles(self):
        """No robar foco, click-through, sin icono en barra de tareas."""
        try:
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
            if not hwnd:
                hwnd = self.root.winfo_id()
            style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            style |= WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT | WS_EX_LAYERED
            ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
            self._hwnd = hwnd
        except Exception:
            self._hwnd = None

    def _show_window(self):
        self._place_window()
        self.root.deiconify()
        self._apply_win32_styles()  # reaplica por si Windows los reseteo
        if self._hwnd:
            ctypes.windll.user32.ShowWindow(self._hwnd, SW_SHOWNOACTIVATE)
        self.root.lift()
        self.root.attributes('-topmost', True)

    def _hide_window(self):
        self._state = 'hidden'
        self._hide_at = None
        self.root.withdraw()

    # ------------------------------------------------------------------
    # Loop de render
    # ------------------------------------------------------------------
    def _tick(self):
        try:
            self._drain_commands()
            self._drain_levels()

            if self._hide_at is not None and time.monotonic() >= self._hide_at:
                self._hide_window()

            if self._state != 'hidden':
                self._render()
        except Exception:
            pass  # el widget jamas debe tumbar al transcriptor
        self.root.after(33, self._tick)

    def _drain_commands(self):
        while True:
            try:
                cmd, arg = self._cmd_queue.get_nowait()
            except queue.Empty:
                return
            if cmd == 'quit':
                self.root.destroy()
                return
            if cmd == 'recording':
                self._levels = [0.0] * NUM_BARS
                self._state = 'recording'
                self._hide_at = None
                self._show_window()
            elif cmd == 'processing':
                self._state = 'processing'
                self._hide_at = None
                self._show_window()
            elif cmd == 'done':
                self._state = 'done'
                self._hide_at = time.monotonic() + 0.7
                self._show_window()
            elif cmd == 'error':
                self._state = 'error'
                self._error_msg = (arg or 'Error')[:38]
                self._hide_at = time.monotonic() + 4.0
                self._show_window()

    def _drain_levels(self):
        while True:
            try:
                rms = self._level_queue.get_nowait()
            except queue.Empty:
                return
            # RMS de voz ronda 0.01-0.2; escalar a 0..1
            self._levels.append(min(1.0, rms * 14.0))
            self._levels = self._levels[-NUM_BARS:]

    def _render(self):
        c = self.canvas
        c.delete('all')
        self._rounded_rect(c, 2, 2, WIDTH - 2, HEIGHT - 2, 16,
                           fill=CARD_BG, outline=CARD_OUTLINE)

        if self._state == 'recording':
            self._draw_dot(COLOR_RECORDING, pulse=True)
            self._draw_bars(48, WIDTH - 24, COLOR_RECORDING, live=True)
        elif self._state == 'processing':
            self._draw_dot(COLOR_PROCESSING, pulse=True)
            c.create_text(52, HEIGHT // 2, anchor='w', fill=COLOR_TEXT,
                          font=('Segoe UI', 11), text='Transcribiendo…')
            self._draw_bars(185, WIDTH - 24, COLOR_PROCESSING, live=False)
        elif self._state == 'done':
            c.create_text(WIDTH // 2, HEIGHT // 2, fill=COLOR_DONE,
                          font=('Segoe UI Semibold', 13), text='✓ Listo')
        elif self._state == 'error':
            c.create_text(WIDTH // 2, HEIGHT // 2, fill=COLOR_ERROR,
                          font=('Segoe UI', 11), text=f'✕ {self._error_msg}')

        self._anim_phase += 0.28

    def _draw_dot(self, color, pulse=False):
        r = 6 + (1.5 * math.sin(self._anim_phase * 0.7) if pulse else 0)
        cx, cy = 28, HEIGHT // 2
        self.canvas.create_oval(cx - r, cy - r, cx + r, cy + r,
                                fill=color, outline='')

    def _draw_bars(self, x_start, x_end, color, live):
        n = NUM_BARS if live else 10
        span = x_end - x_start
        step = span / n
        bar_w = max(3, step * 0.55)
        cy = HEIGHT // 2
        max_h = (HEIGHT - 24) / 2
        for i in range(n):
            if live:
                level = self._levels[-n:][i] if i < len(self._levels) else 0.0
            else:
                level = 0.35 + 0.3 * math.sin(self._anim_phase + i * 0.6)
            h = max(2, level * max_h)
            x = x_start + i * step
            self.canvas.create_rectangle(x, cy - h, x + bar_w, cy + h,
                                         fill=color, outline='')

    @staticmethod
    def _rounded_rect(c, x1, y1, x2, y2, r, **kw):
        pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
               x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
               x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        return c.create_polygon(pts, smooth=True, **kw)


if __name__ == '__main__':
    # Demo: grabando 3s con niveles sinteticos -> transcribiendo -> listo -> error
    import random

    w = OverlayWidget()

    def demo():
        w.show_recording()
        t0 = time.time()
        while time.time() - t0 < 3:
            w.push_level(random.uniform(0.005, 0.18))
            time.sleep(0.03)
        w.show_processing()
        time.sleep(2.5)
        w.show_done()
        time.sleep(1.5)
        w.show_error('Error de prueba')
        time.sleep(5)
        w.stop()

    threading.Thread(target=demo, daemon=True).start()
    w.run()
    print('Demo OK')
