"""
Glosario de correccion para el transcriptor de voz — PLANTILLA DE EJEMPLO.

Copia este archivo como `glosario.py` y personalizalo con TUS terminos
(el instalador lo hace automaticamente si no existe). `glosario.py` esta
en .gitignore para que tus nombres propios y clientes queden solo en tu PC.

Resuelve el problema de los nombres propios y jerga que Whisper no puede
adivinar desde el sonido (ej. "guasap" -> "WhatsApp"). Dos usos:

  1. build_whisper_prompt(): arma el initial_prompt que se le pasa a Whisper
     para SESGAR el reconocimiento hacia estas grafias.
  2. normalize_text(): correccion deterministica POST-transcripcion. Reemplaza
     variantes mal escritas por el termino canonico (word-boundary, sin importar
     mayusculas).

COMO AGREGAR TERMINOS:
  Agrega una entrada a GLOSSARY:  "Termino Canonico": ["variante1", "variante2"]
  - El lado izquierdo es como QUIERES que quede escrito.
  - La lista de la derecha son las formas en que Whisper suele equivocarse.
  - REGLA DE SEGURIDAD: NO pongas variantes que sean palabras comunes del
    espanol/portugues (ej. "en el", "bi", "bo"). Se reemplazan con \\b (limite
    de palabra) sin contexto, asi que corromperian dictado normal.
"""

from __future__ import annotations

import re

# Termino canonico -> lista de variantes que produce el ASR.
GLOSSARY: dict[str, list[str]] = {
    # --- Productos / stack tecnico (ejemplos genericos) ---
    "WhatsApp": ["wasap", "wassap", "guasap", "whatsap", "wasup", "wats app"],
    "PostgreSQL": ["postgre", "postgres ql", "postgresql", "post gres"],
    "Whisper": ["wisper", "guisper"],
    "GitHub": ["git hub", "guithub", "gijab"],
    "Python": ["paiton", "pyton"],

    # --- Agrega aqui tus clientes, proyectos y nombres propios ---
    # "Mi Empresa SA": ["mi empresa", "miempresa"],
    # "Juan Perez": ["juan peres"],
}


# Reemplazos CON CONTEXTO para casos ambiguos que un \b simple arruinaria.
# Cada item: (patron_regex, reemplazo, etiqueta_para_log).
# Se aplican DESPUES del glosario normal. Usa estos cuando una variante choca
# con una palabra real (los lookbehind protegen las excepciones).
GUARDED_REPLACEMENTS: list[tuple[str, str, str]] = [
    # Ejemplo: "cloud" suele ser "Claude" al dictar sobre IA, PERO no en
    # "Google Cloud" / "AWS Cloud".
    # (r"(?<!google )(?<!aws )\bcloud\b", "Claude", "cloud -> Claude (salvo Google/AWS Cloud)"),
]


def normalize_text(raw: str, glossary: dict[str, list[str]] = GLOSSARY) -> tuple[str, list[str]]:
    """Reemplaza variantes conocidas por su forma canonica.

    Usa regex con limite de palabra (\\b), sin importar mayus/minus.

    Returns:
        (texto_normalizado, lista_de_correcciones_aplicadas)
    """
    out = raw
    applied: list[str] = []

    # Ordenar variantes por longitud DESC para que las frases largas
    # se reemplacen antes que sus subcadenas.
    flat: list[tuple[str, str]] = [
        (canonical, variant)
        for canonical, variants in glossary.items()
        for variant in variants
    ]
    flat.sort(key=lambda x: len(x[1]), reverse=True)

    for canonical, variant in flat:
        pattern = rf"\b{re.escape(variant)}\b"
        out, n = re.subn(pattern, canonical, out, flags=re.IGNORECASE)
        if n > 0:
            applied.append(f"{variant} -> {canonical} (x{n})")

    # Reemplazos con contexto (lookbehind/lookahead) que el glosario simple no cubre.
    for pattern, repl, label in GUARDED_REPLACEMENTS:
        out, n = re.subn(pattern, repl, out, flags=re.IGNORECASE)
        if n > 0:
            applied.append(f"{label} (x{n})")

    return out, applied


def build_whisper_prompt(glossary: dict[str, list[str]] = GLOSSARY) -> str:
    """Arma el initial_prompt para sesgar a Whisper hacia estos terminos.

    Solo usa los terminos canonicos (no las variantes). Whisper tiene un
    limite de ~224 tokens para el prompt; la lista actual queda holgada.
    """
    terms = ", ".join(glossary.keys())
    return f"Glosario: {terms}."
