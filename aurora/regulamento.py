"""Divide o regulamento em capítulos, para ler um por vez."""

import re

from aurora import config

_texto = (config.DADOS_INICIAIS / "regulamento.md").read_text(encoding="utf-8")
_capitulos = re.split(r"^(?=## Capítulo )", _texto, flags=re.MULTILINE)[1:]


def indice() -> str:
    """Só os títulos, numerados."""
    titulos = (c.splitlines()[0].split(": ", 1)[1] for c in _capitulos)
    return "\n".join(f"{numero}. {titulo}" for numero, titulo in enumerate(titulos, start=1))


def capitulo(numero: int) -> str | None:
    if 1 <= numero <= len(_capitulos):
        return _capitulos[numero - 1].strip()
    return None
