"""Restaura os dados iniciais e apaga as sessões. Rode com a API parada."""

from aurora import banco, config


def main() -> None:
    banco.restaurar()
    # Uma sessão antiga poderia guardar confirmações pendentes de um estado que não existe mais.
    for sufixo in ("", "-wal", "-shm", "-journal"):
        config.BANCO_SESSOES.with_name(config.BANCO_SESSOES.name + sufixo).unlink(missing_ok=True)
    print("Reservas e visitantes restaurados; sessões apagadas.")


if __name__ == "__main__":
    main()
