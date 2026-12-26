"""Caminhos e variáveis de ambiente."""

import os
from pathlib import Path

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent.parent
load_dotenv(RAIZ / ".env")

DADOS_INICIAIS = RAIZ / "dados"
DIR_BANCOS = Path(os.getenv("AURORA_DIR_BANCOS") or RAIZ / "var")
BANCO_CONDOMINIO = DIR_BANCOS / "condominio.db"
BANCO_SESSOES = DIR_BANCOS / "sessoes.db"

MODELO = os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite"
