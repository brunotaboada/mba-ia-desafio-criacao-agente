"""Sobe a API com um modelo roteirizado no lugar do Gemini.

Serve para testar o que é do código: confirmação, isolamento, persistência e disputa.
Não diz nada sobre como o Gemini interpreta as mensagens.
"""

import re

from google.adk.models import BaseLlm, LlmResponse
from google.genai import types

from aurora import agentes
from aurora.api import app  # noqa: F401  (uvicorn tests.modelo_falso:app)


def _chamar(tool: str, /, **argumentos) -> types.Part:
    return types.Part(function_call=types.FunctionCall(name=tool, args=argumentos))


def _ultima_fala(contents: list[types.Content]) -> str:
    for conteudo in reversed(contents):
        for parte in conteudo.parts or []:
            if conteudo.role == "user" and parte.text and "For context:" not in parte.text:
                if not parte.text.startswith("["):
                    return parte.text
    return ""


class ModeloFalso(BaseLlm):
    papel: str

    async def generate_content_async(self, llm_request, stream=False):
        ultima = llm_request.contents[-1].parts[-1]
        if ultima.function_response and ultima.function_response.name != "transfer_to_agent":
            parte = types.Part(text=str(ultima.function_response.response))
        else:
            parte = self._decidir(_ultima_fala(llm_request.contents))
        yield LlmResponse(content=types.Content(role="model", parts=[parte]))

    def _decidir(self, fala: str) -> types.Part:
        baixa = fala.lower()
        data = (re.findall(r"\d{4}-\d{2}-\d{2}", fala) or [""])[0]
        if self.papel == "principal":
            if "piscina" in baixa:
                return _chamar("especialista_regulamento", request=fala)
            if "entrada" in baixa or "visitantes o" in baixa:
                return _chamar("transfer_to_agent", agent_name="especialista_visitantes")
            return _chamar("transfer_to_agent", agent_name="especialista_reservas")
        if self.papel == "regulamento":
            return _chamar("ler_capitulo", numero=4)
        if self.papel == "visitantes":
            nome = re.search(r"entrada d[ao] (.+?) no dia", fala)
            if nome:
                return _chamar("autorizar_visitante", nome=nome[1], data=data)
            return _chamar("listar_meus_visitantes")
        area = "quadra" if "quadra" in baixa else "salao-de-festas"
        if baixa.startswith("cancele"):
            return _chamar("cancelar_minha_reserva", area=area, data=data)
        if baixa.startswith("reserve"):
            return _chamar("reservar_area", area=area, data=data)
        return _chamar("listar_minhas_reservas")


for agente, papel in (
    (agentes.agente_principal, "principal"),
    (agentes.especialista_reservas, "reservas"),
    (agentes.especialista_visitantes, "visitantes"),
    (agentes.especialista_regulamento, "regulamento"),
):
    agente.model = ModeloFalso(model="falso", papel=papel)
