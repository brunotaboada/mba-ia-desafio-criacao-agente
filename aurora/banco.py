"""Dados do condomínio em SQLite. As regras de gravação valem aqui, no banco."""

import json
import secrets
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager

from aurora import config

ESQUEMA = """
CREATE TABLE IF NOT EXISTS reservas (
    codigo      TEXT PRIMARY KEY,
    apartamento TEXT NOT NULL,
    area        TEXT NOT NULL,
    data        TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'ativa' CHECK (status IN ('ativa', 'cancelada')),
    execucao    TEXT UNIQUE
);
-- Garantia 5: o banco recusa a segunda reserva ativa no instante da gravação.
CREATE UNIQUE INDEX IF NOT EXISTS uma_reserva_ativa_por_area_e_data
    ON reservas (area, data) WHERE status = 'ativa';

CREATE TABLE IF NOT EXISTS visitantes (
    id          INTEGER PRIMARY KEY,
    apartamento TEXT NOT NULL,
    nome        TEXT NOT NULL,
    data        TEXT NOT NULL,
    execucao    TEXT UNIQUE
);
"""


class DataOcupada(Exception):
    """Já existe reserva ativa para a área na data."""


def _ler_inicial(nome: str) -> list[dict]:
    return json.loads((config.DADOS_INICIAIS / nome).read_text(encoding="utf-8"))


APARTAMENTOS = {a["numero"] for a in _ler_inicial("apartamentos.json")}
AREAS = {a["id"]: a for a in _ler_inicial("areas.json")}


@contextmanager
def _transacao() -> Iterator[sqlite3.Connection]:
    conexao = sqlite3.connect(config.BANCO_CONDOMINIO, timeout=15, isolation_level=None)
    conexao.row_factory = sqlite3.Row
    try:
        conexao.execute("BEGIN IMMEDIATE")
        yield conexao
        conexao.execute("COMMIT")
    except BaseException:
        if conexao.in_transaction:
            conexao.execute("ROLLBACK")
        raise
    finally:
        conexao.close()


def _consultar(sql: str, *parametros: str) -> list[dict]:
    conexao = sqlite3.connect(config.BANCO_CONDOMINIO, timeout=15)
    conexao.row_factory = sqlite3.Row
    try:
        return [dict(linha) for linha in conexao.execute(sql, parametros)]
    finally:
        conexao.close()


def _carregar_iniciais(conexao: sqlite3.Connection) -> None:
    conexao.executemany(
        "INSERT INTO reservas (codigo, apartamento, area, data)"
        " VALUES (:codigo, :apartamento, :area, :data)",
        _ler_inicial("reservas.json"),
    )
    conexao.executemany(
        "INSERT INTO visitantes (apartamento, nome, data) VALUES (:apartamento, :nome, :data)",
        _ler_inicial("visitantes.json"),
    )


def preparar() -> None:
    """Cria o banco com os dados iniciais na primeira subida; depois não mexe em nada."""
    if config.BANCO_CONDOMINIO.exists():
        return
    restaurar()


def restaurar() -> None:
    """Volta reservas e visitantes ao estado dos arquivos de dados/."""
    config.DIR_BANCOS.mkdir(parents=True, exist_ok=True)
    conexao = sqlite3.connect(config.BANCO_CONDOMINIO, timeout=15)
    conexao.executescript(ESQUEMA)
    conexao.close()
    with _transacao() as conexao:
        conexao.execute("DELETE FROM reservas")
        conexao.execute("DELETE FROM visitantes")
        _carregar_iniciais(conexao)


def listar_reservas(apartamento: str) -> list[dict]:
    return _consultar(
        "SELECT codigo, area, data FROM reservas"
        " WHERE apartamento = ? AND status = 'ativa' ORDER BY data, area",
        apartamento,
    )


def listar_visitantes(apartamento: str) -> list[dict]:
    return _consultar(
        "SELECT nome, data FROM visitantes WHERE apartamento = ? ORDER BY data, id", apartamento
    )


def data_ocupada(area: str, data: str) -> bool:
    """Só diz se está ocupada. De quem é a reserva não sai daqui."""
    return bool(
        _consultar(
            "SELECT 1 FROM reservas WHERE area = ? AND data = ? AND status = 'ativa'", area, data
        )
    )


def _codigo_novo(conexao: sqlite3.Connection) -> str:
    # Reservas canceladas continuam na tabela, então o código delas também conta.
    while True:
        codigo = f"RSV-{secrets.token_hex(4).upper()}"
        if not conexao.execute("SELECT 1 FROM reservas WHERE codigo = ?", (codigo,)).fetchone():
            return codigo


def criar_reserva(apartamento: str, area: str, data: str, execucao: str) -> str:
    """Grava a reserva e devolve o código. `execucao` torna a repetição inofensiva."""
    with _transacao() as conexao:
        ja_feita = conexao.execute(
            "SELECT codigo FROM reservas WHERE execucao = ?", (execucao,)
        ).fetchone()
        if ja_feita:
            return ja_feita["codigo"]
        codigo = _codigo_novo(conexao)
        try:
            conexao.execute(
                "INSERT INTO reservas (codigo, apartamento, area, data, execucao)"
                " VALUES (?, ?, ?, ?, ?)",
                (codigo, apartamento, area, data, execucao),
            )
        except sqlite3.IntegrityError as erro:
            raise DataOcupada from erro
        return codigo


def cancelar_reserva(apartamento: str, area: str, data: str) -> bool:
    """Cancela só se a reserva for do apartamento informado."""
    with _transacao() as conexao:
        cursor = conexao.execute(
            "UPDATE reservas SET status = 'cancelada'"
            " WHERE apartamento = ? AND area = ? AND data = ? AND status = 'ativa'",
            (apartamento, area, data),
        )
        return cursor.rowcount == 1


def autorizar_visitante(apartamento: str, nome: str, data: str, execucao: str) -> None:
    with _transacao() as conexao:
        conexao.execute(
            "INSERT INTO visitantes (apartamento, nome, data, execucao) VALUES (?, ?, ?, ?)"
            " ON CONFLICT (execucao) DO NOTHING",
            (apartamento, nome, data, execucao),
        )
