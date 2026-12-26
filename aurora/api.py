"""API do assistente. Segue o contrato do desafio."""

import asyncio
import logging
import os
from collections import defaultdict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from google.adk.events import Event
from google.adk.runners import Runner
from google.adk.sessions import DatabaseSessionService, Session
from google.genai import types
from pydantic import BaseModel, StrictBool

from aurora import banco, config, confirmacoes
from aurora.agentes import AGENTES_COM_CONFIRMACAO, agente_principal

log = logging.getLogger("aurora")

NOME_APP = "residencial_aurora"
# O dono da sessão é o apartamento guardado no state; este id só existe porque o ADK exige um.
USUARIO = "morador"

config.DIR_BANCOS.mkdir(parents=True, exist_ok=True)
sessoes = DatabaseSessionService(db_url=f"sqlite+aiosqlite:///{config.BANCO_SESSOES}")
runner = Runner(app_name=NOME_APP, agent=agente_principal, session_service=sessoes)
# Garantia 1: a resposta do morador vai direto ao agente que pediu a confirmação.
# No runner principal, o ADK 2.9.1 escolhe o agente antes de gravar a resposta
# e pode entregá-la a outro, que a ignora sem erro nenhum.
runners_de_confirmacao = {
    agente.name: Runner(app_name=NOME_APP, agent=agente, session_service=sessoes)
    for agente in AGENTES_COM_CONFIRMACAO
}
# Uma execução por vez em cada sessão. Sessões diferentes rodam em paralelo.
travas: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)


@asynccontextmanager
async def ciclo_de_vida(_: FastAPI) -> AsyncIterator[None]:
    banco.preparar()
    if not os.getenv("GOOGLE_API_KEY"):
        log.warning("GOOGLE_API_KEY não definida: as rotas de conversa vão falhar.")
    yield
    for executor in (runner, *runners_de_confirmacao.values()):
        await executor.close()


app = FastAPI(title="Residencial Aurora", lifespan=ciclo_de_vida)


class NovaSessao(BaseModel):
    apartamento: str


class Mensagem(BaseModel):
    texto: str


class RespostaConfirmacao(BaseModel):
    id: str
    confirmado: StrictBool


async def _carregar(session_id: str) -> Session:
    sessao = await sessoes.get_session(app_name=NOME_APP, user_id=USUARIO, session_id=session_id)
    if sessao is None:
        raise HTTPException(404, "Sessão não encontrada.")
    return sessao


def _exigir_apartamento(numero: str) -> None:
    if numero not in banco.APARTAMENTOS:
        raise HTTPException(404, "Apartamento não encontrado.")


def _texto_final(eventos: list[Event]) -> str:
    """Última fala do assistente ou, se o modelo não falou, a mensagem da última tool."""
    ultima_tool = ""
    for evento in reversed(eventos):
        partes = evento.content.parts if evento.content and evento.content.parts else []
        texto = "".join(p.text for p in partes if p.text and not p.thought).strip()
        if texto and evento.is_final_response():
            return texto
        for resposta in evento.get_function_responses():
            ultima_tool = ultima_tool or (resposta.response or {}).get("mensagem", "")
    return ultima_tool


async def _executar(
    executor: Runner, session_id: str, conteudo: types.Content
) -> tuple[dict, list[Event]]:
    novos: list[Event] = []
    try:
        async for evento in executor.run_async(
            user_id=USUARIO, session_id=session_id, new_message=conteudo
        ):
            novos.append(evento)
    except Exception as erro:
        log.exception("Falha ao executar o assistente")
        # Se a tool já agiu e só a redação falhou, o morador precisa saber o que aconteceu.
        if not _texto_final(novos):
            raise HTTPException(503, "O assistente está indisponível. Tente de novo.") from erro

    sessao = await _carregar(session_id)
    pendencias = [
        {"id": p.id, "acao": p.acao, "detalhes": p.detalhes}
        for p in confirmacoes.pendentes(sessao.events).values()
    ]
    texto = _texto_final(novos)
    if not texto and not pendencias:
        raise HTTPException(503, "O assistente não conseguiu responder. Tente de novo.")
    return {"resposta": texto, "confirmacoes_pendentes": pendencias}, novos


@app.post("/sessoes", status_code=201)
async def criar_sessao(corpo: NovaSessao) -> dict:
    _exigir_apartamento(corpo.apartamento)
    sessao = await sessoes.create_session(
        app_name=NOME_APP, user_id=USUARIO, state={"apartamento": corpo.apartamento}
    )
    return {"session_id": sessao.id}


@app.post("/sessoes/{session_id}/mensagens")
async def enviar_mensagem(session_id: str, corpo: Mensagem) -> dict:
    await _carregar(session_id)
    async with travas[session_id]:
        conteudo = types.Content(role="user", parts=[types.Part(text=corpo.texto)])
        resposta, _ = await _executar(runner, session_id, conteudo)
        return resposta


@app.post("/sessoes/{session_id}/confirmacoes")
async def responder_confirmacao(session_id: str, corpo: RespostaConfirmacao) -> dict:
    await _carregar(session_id)
    async with travas[session_id]:
        sessao = await _carregar(session_id)
        pedido = confirmacoes.pendentes(sessao.events).get(corpo.id)
        if pedido is None:
            raise HTTPException(409, "Não há confirmação pendente com esse id nesta sessão.")
        resposta, novos = await _executar(
            runners_de_confirmacao[pedido.agente],
            session_id,
            confirmacoes.montar_resposta(corpo.id, corpo.confirmado),
        )
        # Sem esta checagem, uma retomada que não chega ao agente certo passaria por sucesso.
        if not confirmacoes.tool_respondeu(novos, pedido.id_da_chamada):
            log.error("Confirmação %s aceita, mas a tool não foi retomada", corpo.id)
            raise HTTPException(500, "A confirmação não foi processada. Faça o pedido de novo.")
        return resposta


@app.get("/sessoes/{session_id}/eventos")
async def ver_eventos(session_id: str) -> list[dict]:
    sessao = await _carregar(session_id)
    return [evento.model_dump(mode="json", exclude_none=True) for evento in sessao.events]


@app.get("/apartamentos/{numero}/reservas")
def ver_reservas(numero: str) -> list[dict]:
    _exigir_apartamento(numero)
    return banco.listar_reservas(numero)


@app.get("/apartamentos/{numero}/visitantes")
def ver_visitantes(numero: str) -> list[dict]:
    _exigir_apartamento(numero)
    return banco.listar_visitantes(numero)
