"""Confirmações pendentes, lidas dos eventos gravados na sessão."""

from dataclasses import dataclass

from google.adk.events import Event
from google.adk.flows.llm_flows.functions import REQUEST_CONFIRMATION_FUNCTION_CALL_NAME
from google.genai import types


@dataclass(frozen=True)
class Pendencia:
    id: str
    agente: str
    acao: str
    detalhes: dict
    id_da_chamada: str


def pendentes(eventos: list[Event]) -> dict[str, Pendencia]:
    """Pedidos de confirmação que ainda não receberam resposta, por id."""
    pedidos: dict[str, Pendencia] = {}
    for evento in eventos:
        for chamada in evento.get_function_calls():
            if chamada.name == REQUEST_CONFIRMATION_FUNCTION_CALL_NAME:
                original = chamada.args["originalFunctionCall"]
                pedidos[chamada.id] = Pendencia(
                    id=chamada.id,
                    agente=evento.author,
                    acao=original["name"],
                    detalhes=chamada.args["toolConfirmation"]["payload"],
                    id_da_chamada=original["id"],
                )
        for resposta in evento.get_function_responses():
            pedidos.pop(resposta.id, None)
    return pedidos


def montar_resposta(id_: str, confirmado: bool) -> types.Content:
    return types.Content(
        role="user",
        parts=[
            types.Part(
                function_response=types.FunctionResponse(
                    id=id_,
                    name=REQUEST_CONFIRMATION_FUNCTION_CALL_NAME,
                    response={"confirmed": confirmado},
                )
            )
        ],
    )


def tool_respondeu(eventos: list[Event], id_da_chamada: str) -> bool:
    return any(r.id == id_da_chamada for e in eventos for r in e.get_function_responses())
