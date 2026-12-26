"""A exclusividade vale no banco, mesmo com vários processos gravando juntos."""

from concurrent.futures import ProcessPoolExecutor

import pytest

from aurora import banco, config


@pytest.fixture(autouse=True)
def banco_limpo(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DIR_BANCOS", tmp_path)
    monkeypatch.setattr(config, "BANCO_CONDOMINIO", tmp_path / "condominio.db")
    banco.restaurar()
    return tmp_path / "condominio.db"


def _disputar(argumentos) -> bool:
    caminho, numero = argumentos
    config.BANCO_CONDOMINIO = caminho
    try:
        banco.criar_reserva("101", "quadra", "2030-08-01", f"execucao-{numero}")
        return True
    except banco.DataOcupada:
        return False


def test_uma_so_vence(banco_limpo):
    with ProcessPoolExecutor(8) as pool:
        assert sum(pool.map(_disputar, [(banco_limpo, n) for n in range(40)])) == 1


def test_repetir_a_mesma_execucao_nao_duplica():
    primeiro = banco.criar_reserva("101", "quadra", "2030-08-02", "mesma")
    assert banco.criar_reserva("101", "quadra", "2030-08-02", "mesma") == primeiro
    for _ in range(2):
        banco.autorizar_visitante("101", "Ana", "2030-08-02", "visita")
    assert len(banco.listar_visitantes("101")) == 1


def test_cancelar_libera_a_data_e_respeita_o_dono():
    assert not banco.cancelar_reserva("101", "salao-de-festas", "2030-03-16")
    assert banco.cancelar_reserva("302", "salao-de-festas", "2030-03-16")
    banco.criar_reserva("101", "salao-de-festas", "2030-03-16", "nova")
