# 🎙 Transcriptor de Voz

Dictado por voz para Windows con **Whisper corriendo 100% local** (gratis, sin límites, sin mandar tu voz a la nube). Presionas un atajo, hablas, presionas otro, y el texto aparece escrito donde tenías el cursor — en cualquier aplicación: WhatsApp Web, Word, el navegador, tu editor de código.

> Creado por [Pedro Espinoza](https://github.com/pespinoza12) — un no-programador construyendo herramientas con IA. Lo uso todos los días para dictar mensajes, emails y hasta instrucciones para agentes de IA.

## ✨ Qué hace

- **Ctrl+Alt+A** → empieza a grabar. Aparece un widget flotante con barras que se mueven con tu voz.
- **Ctrl+Alt+D** → deja de grabar. El widget muestra "Transcribiendo…" y en segundos el texto se pega solo donde estaba tu cursor. El widget hace ✓ y desaparece.
- **Whisper Large V3 Turbo local**: usa tu GPU NVIDIA si tienes (transcribe ~70 s de audio en ~4 s), o la CPU si no.
- **Glosario personal**: corrige automáticamente nombres propios y jerga que Whisper no puede adivinar ("guasap" → "WhatsApp", los nombres de tus clientes, tus proyectos). Además sesga el modelo hacia tus términos *antes* de transcribir.
- **Widget que no molesta**: nunca roba el foco ni recibe clicks — tu cursor sigue donde estaba. Si algo falla, el widget se pone rojo y te dice qué pasó.
- **A prueba de cuelgues**: se recupera solo cuando la GPU queda en mal estado tras suspender el laptop, corta transcripciones colgadas a los 120 s, y un servicio watchdog lo reinicia si llega a morir.

## 📦 Requisitos

| Qué | Detalle |
|---|---|
| Windows | 10 u 11 |
| Python | 3.10 o superior ([descargar](https://www.python.org/downloads/), marcar *Add to PATH*) |
| ffmpeg | `winget install ffmpeg` |
| GPU NVIDIA | Opcional pero muy recomendada (sin GPU funciona, más lento) |
| Disco | ~1.6 GB para el modelo Whisper (se descarga solo la primera vez) |

## 🚀 Instalación

```bat
git clone https://github.com/pespinoza12/transcriptor-voz.git
cd transcriptor-voz
install.bat
```

El instalador crea un entorno virtual, instala todo (detecta si tienes GPU), crea tu `glosario.py` personal y te ofrece dejarlo iniciando junto con Windows.

## 🕹 Uso

1. Deja el cursor donde quieres que aparezca el texto (un chat, un documento…).
2. **Ctrl+Alt+A** — habla con naturalidad (el widget te muestra que está escuchando).
3. **Ctrl+Alt+D** — espera 2-5 segundos y el texto se pega solo.

En la bandeja del sistema hay un ícono (🔴 inactivo / 🟢 grabando / 🟡 transcribiendo) con menú: estado, reiniciar y salir.

## 📖 Personalizar el glosario

Edita `glosario.py` (es tuyo, no se sube a git). Cada entrada es *cómo quieres que quede escrito* → *las formas en que Whisper suele equivocarse*:

```python
GLOSSARY = {
    "WhatsApp": ["wasap", "guasap", "whatsap"],
    "Mi Empresa SA": ["mi empresa", "miempresa"],
    "Juan Pérez": ["juan peres"],
}
```

Regla de oro: no uses como variante palabras comunes del idioma ("en el", "bi"), porque se reemplazan en cualquier parte del dictado.

## 🧩 Cómo funciona

```
Ctrl+Alt+A ──► sounddevice graba el micrófono ──► widget muestra las barras
Ctrl+Alt+D ──► WAV → MP3 (ffmpeg) ──► Whisper Large V3 Turbo (GPU/CPU)
           ──► glosario corrige nombres propios ──► Ctrl+V en tu app
```

| Archivo | Rol |
|---|---|
| `transcriptor5.py` | El programa: hotkeys, grabación, Whisper, pegado, bandeja |
| `widget_overlay.py` | Widget flotante (Tkinter, no roba foco, click-through) |
| `hotkeys_win.py` | Atajos globales nativos (`RegisterHotKey`: sobreviven suspensión, no usan hooks frágiles) |
| `glosario_ejemplo.py` | Plantilla del glosario (cópiala como `glosario.py`) |
| `transcriptor_service.py` | Watchdog: relanza el programa si muere |
| `iniciar_transcriptor.bat` | Lanzador (lo usa el autoinicio de Windows) |
| `kill_and_restart.py` | Utilidad para matar y reiniciar todo a mano |

## 🔧 Problemas frecuentes

- **No pega el texto** → algunas apps con permisos elevados bloquean el Ctrl+V simulado; ejecuta el transcriptor como administrador.
- **"CUDA no disponible"** → instala torch con CUDA: `pip install torch --index-url https://download.pytorch.org/whl/cu124` (el instalador lo hace solo si detecta `nvidia-smi`).
- **Va lento** → sin GPU usa CPU; la primera transcripción siempre tarda más (carga del modelo).
- **Algo quedó raro** → click derecho en el ícono de la bandeja → *Reiniciar programa*.
- Los logs viven en `app.log` (programa) y `service.log` (watchdog).

## 📄 Licencia

[MIT](LICENSE) — úsalo, modifícalo y compártelo libremente.
