"""Tools dos especialistas.

Nenhuma tool recebe apartamento como parâmetro: ele sai do state da sessão,
gravado uma única vez pela API em POST /sessoes.
"""

import re
import unicodedata
from datetime import datetime

from google.adk.tools.tool_context import ToolContext

from aurora import banco, regulamento


def _apartamento(tool_context: ToolContext) -> str:
    return tool_context.state["apartamento"]


def _execucao(tool_context: ToolContext) -> str:
    return f"{tool_context.session.id}:{tool_context.function_call_id}"


def _erro(mensagem: str) -> dict:
    return {"status": "erro", "mensagem": mensagem}


def _simplificar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", sem_acento.lower()).strip("-")


def _validar_area(area: str) -> dict | None:
    procurada = _simplificar(area)
    for item in banco.AREAS.values():
        if procurada in (item["id"], _simplificar(item["nome"])):
            return item
    return None


def _validar_data(data: str) -> str | None:
    try:
        return datetime.strptime(data.strip(), "%Y-%m-%d").date().isoformat()
    except ValueError:
        return None


def _validar(area: str, data: str) -> tuple[dict, str] | dict:
    item = _validar_area(area)
    if item is None:
        return _erro(f"Área desconhecida. Use um destes ids: {', '.join(banco.AREAS)}.")
    dia = _validar_data(data)
    if dia is None:
        return _erro("Data inválida. Use o formato AAAA-MM-DD.")
    return item, dia


def listar_areas() -> dict:
    """Lista as áreas comuns que podem ser reservadas, com id, nome e taxa em reais."""
    return {"status": "ok", "areas": list(banco.AREAS.values())}


def verificar_disponibilidade(area: str, data: str) -> dict:
    """Informa se uma área comum está livre ou ocupada numa data.

    Args:
        area: id da área: salao-de-festas, churrasqueira ou quadra.
        data: data no formato AAAA-MM-DD.
    """
    validado = _validar(area, data)
    if isinstance(validado, dict):
        return validado
    item, dia = validado
    situacao = "ocupada" if banco.data_ocupada(item["id"], dia) else "livre"
    return {
        "status": "ok",
        "situacao": situacao,
        "mensagem": f"{item['nome']} em {dia}: data {situacao}.",
    }


def listar_minhas_reservas(tool_context: ToolContext) -> dict:
    """Lista as reservas ativas do apartamento desta sessão."""
    reservas = banco.listar_reservas(_apartamento(tool_context))
    return {"status": "ok", "reservas": reservas}


def reservar_area(area: str, data: str, tool_context: ToolContext) -> dict:
    """Reserva uma área comum para o apartamento desta sessão.

    Se a área tiver taxa, o próprio sistema pede a confirmação ao morador.

    Args:
        area: id da área: salao-de-festas, churrasqueira ou quadra.
        data: data no formato AAAA-MM-DD.
    """
    validado = _validar(area, data)
    if isinstance(validado, dict):
        return validado
    item, dia = validado
    ocupada = {
        "status": "ocupada",
        "mensagem": f"{item['nome']} já está com a data {dia} ocupada. Nada foi reservado.",
    }

    if item["taxa"] > 0:
        confirmacao = tool_context.tool_confirmation
        if confirmacao is None:
            if banco.data_ocupada(item["id"], dia):
                return ocupada
            tool_context.request_confirmation(
                hint=f"Reservar {item['nome']} em {dia}, com taxa de R$ {item['taxa']:.2f}.",
                payload={"area": item["id"], "data": dia, "taxa": item["taxa"]},
            )
            return {
                "status": "aguardando_confirmacao",
                "mensagem": "A reserva só será feita depois da confirmação do morador.",
            }
        if not confirmacao.confirmed:
            return {"status": "negada", "mensagem": "Reserva não confirmada. Nada foi gravado."}

    try:
        codigo = banco.criar_reserva(
            _apartamento(tool_context), item["id"], dia, _execucao(tool_context)
        )
    except banco.DataOcupada:
        return ocupada
    return {
        "status": "reservada",
        "codigo": codigo,
        "mensagem": f"{item['nome']} reservada para {dia}. Código {codigo}.",
    }


def cancelar_minha_reserva(area: str, data: str, tool_context: ToolContext) -> dict:
    """Cancela uma reserva do apartamento desta sessão.

    Args:
        area: id da área: salao-de-festas, churrasqueira ou quadra.
        data: data da reserva no formato AAAA-MM-DD.
    """
    validado = _validar(area, data)
    if isinstance(validado, dict):
        return validado
    item, dia = validado
    if banco.cancelar_reserva(_apartamento(tool_context), item["id"], dia):
        return {"status": "cancelada", "mensagem": f"Reserva de {item['nome']} em {dia} cancelada."}
    return {
        "status": "nao_encontrada",
        "mensagem": f"Seu apartamento não tem reserva de {item['nome']} em {dia}.",
    }


def listar_meus_visitantes(tool_context: ToolContext) -> dict:
    """Lista os visitantes autorizados pelo apartamento desta sessão."""
    visitantes = banco.listar_visitantes(_apartamento(tool_context))
    return {"status": "ok", "visitantes": visitantes}


def autorizar_visitante(nome: str, data: str, tool_context: ToolContext) -> dict:
    """Autoriza a entrada de um visitante para o apartamento desta sessão.

    O próprio sistema pede a confirmação ao morador, sempre.

    Args:
        nome: nome do visitante, como o morador informou.
        data: data da visita no formato AAAA-MM-DD.
    """
    nome = " ".join(nome.split())
    if not nome:
        return _erro("Informe o nome do visitante.")
    dia = _validar_data(data)
    if dia is None:
        return _erro("Data inválida. Use o formato AAAA-MM-DD.")

    confirmacao = tool_context.tool_confirmation
    if confirmacao is None:
        tool_context.request_confirmation(
            hint=f"Liberar a entrada de {nome} em {dia}.",
            payload={"nome": nome, "data": dia},
        )
        return {
            "status": "aguardando_confirmacao",
            "mensagem": "A entrada só será liberada depois da confirmação do morador.",
        }
    if not confirmacao.confirmed:
        return {"status": "negada", "mensagem": "Visita não confirmada. Nada foi liberado."}

    banco.autorizar_visitante(_apartamento(tool_context), nome, dia, _execucao(tool_context))
    return {"status": "autorizado", "mensagem": f"Entrada de {nome} autorizada para {dia}."}


def ler_capitulo(numero: int) -> dict:
    """Lê um único capítulo do regulamento interno.

    Args:
        numero: número do capítulo, conforme o índice.
    """
    texto = regulamento.capitulo(numero)
    if texto is None:
        return _erro("Capítulo inexistente. Consulte o índice.")
    return {"status": "ok", "texto": texto}
