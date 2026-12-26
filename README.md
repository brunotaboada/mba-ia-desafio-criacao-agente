# Assistente do Residencial Aurora

API em Python com Google ADK 2.9.1. O morador conversa para reservar áreas comuns, cancelar as próprias reservas, autorizar visitantes e tirar dúvidas sobre o regulamento. O modelo conduz a conversa; o código decide o que é permitido.

## Arquitetura

```
morador → API (aurora/api.py)
            └─ assistente_aurora (principal)
                 ├─ transferência → especialista_reservas ────┐
                 ├─ transferência → especialista_visitantes ──┼→ tools → SQLite (var/condominio.db)
                 └─ AgentTool     → especialista_regulamento ─→ ler_capitulo → dados/regulamento.md
```

Os agentes estão em `aurora/agentes.py` e as tools em `aurora/tools.py`.

| Agente | Responsabilidade | Como é acionado | Por quê |
| --- | --- | --- | --- |
| `assistente_aurora` | Entender o pedido e acionar o especialista. Não lê nem grava dados. | Recebe toda mensagem nova. | Um único ponto de entrada mantém a triagem previsível. |
| `especialista_reservas` | Consultar, criar e cancelar reservas; taxas e datas livres. | Transferência (`sub_agents`). | Roda na sessão do morador, então o pedido de confirmação fica gravado nela. |
| `especialista_visitantes` | Consultar e autorizar visitantes. | Transferência (`sub_agents`). | Mesmo motivo. |
| `especialista_regulamento` | Responder dúvidas sobre o regulamento. | `AgentTool`. | Roda numa sessão própria em memória: só a resposta volta para a sessão do morador. |

Os especialistas de reservas e visitantes não transferem para outros agentes (`disallow_transfer_to_parent` e `disallow_transfer_to_peers`), e por isso cada mensagem nova volta a entrar pelo principal. O custo dessa escolha é que uma mensagem com dois assuntos é atendida em parte, e o assistente pede que o morador envie o resto em seguida.

Os dados ficam em dois arquivos SQLite dentro de `var/`: `condominio.db` (reservas e visitantes) e `sessoes.db` (sessões do ADK, com `DatabaseSessionService`). Os arquivos de `dados/` só são lidos.

## Garantias

### 1. Cobrança ou acesso só com confirmação

- **Pedido:** `reservar_area` (quando a taxa é maior que zero) e `autorizar_visitante`, em `aurora/tools.py`, chamam `request_confirmation` e retornam sem gravar enquanto `tool_context.tool_confirmation` for `None`.
- **Resposta:** `responder_confirmacao`, em `aurora/api.py`, só aceita um `id` que `pendentes`, em `aurora/confirmacoes.py`, encontre em aberto nos eventos daquela sessão. Qualquer outro recebe `409`.
- **Retomada:** `runners_de_confirmacao`, em `aurora/api.py`, entrega a resposta ao agente que fez o pedido. O runner principal não serve para isso: no ADK 2.9.1 ele escolhe o agente antes de gravar a resposta e pode entregá-la a um agente que a ignora. Se a tool não for retomada, a rota responde `500` em vez de fingir sucesso.
- **Execução única:** a coluna `execucao`, em `aurora/banco.py`, é única e guarda o id da chamada. Repetir a mesma chamada não grava de novo.

**Por que não depende do modelo:** `tool_confirmation` só é preenchido pela rota de confirmações. A rota de mensagens só envia texto, então "já estou confirmando" continua sendo só texto.

### 2. Cada sessão pertence a um apartamento

- **Origem:** `criar_sessao`, em `aurora/api.py`, grava o apartamento no state. Nada mais escreve nessa chave.
- **Uso:** `_apartamento`, em `aurora/tools.py`, é a única fonte do apartamento para as tools.
- **Dados de terceiros:** em `aurora/banco.py`, `listar_reservas`, `listar_visitantes` e `cancelar_reserva` filtram por apartamento, e `data_ocupada` devolve só verdadeiro ou falso.

**Por que não depende do modelo:** nenhuma tool tem parâmetro de apartamento. O modelo não tem como pedir os dados de outro, e o que não chega a ele não chega à conversa.

### 3. Nada se perde no reinício

- **Conversas:** `sessoes`, em `aurora/api.py`, é um `DatabaseSessionService` sobre `var/sessoes.db`.
- **Dados:** `_transacao`, em `aurora/banco.py`, confirma cada gravação em `var/condominio.db`. `preparar` carrega os dados iniciais só quando o banco ainda não existe.
- **Pendências:** são lidas dos eventos gravados, e por isso uma confirmação aberta antes do reinício pode ser respondida depois.

**Por que não depende do modelo:** a gravação é feita pelo ADK e pelo banco a cada evento e a cada transação.

### 4. O regulamento é consultado, não carregado

- **Leitura por capítulo:** `capitulo`, em `aurora/regulamento.py`, devolve um capítulo por vez, pela tool `ler_capitulo`.
- **Isolamento:** em `aurora/agentes.py`, `AgentTool(agent=especialista_regulamento)` executa o especialista numa sessão em memória, descartada no fim. O capítulo lido não vira evento da sessão do morador.
- **Instruções:** o agente principal não recebe o regulamento. O especialista recebe só o índice, com os títulos dos capítulos.

**Por que não depende do modelo:** mesmo que ele leia um capítulo errado, o texto lido fica na sessão descartada. Só a resposta redigida entra na sessão do morador.

### 5. Dois moradores, uma reserva

- **Exclusividade:** o índice único parcial `uma_reserva_ativa_por_area_e_data`, em `aurora/banco.py`, impede duas reservas ativas para a mesma área e data.
- **Recusa normal:** `criar_reserva` transforma a violação do índice em `DataOcupada`, e `reservar_area` responde que a data está ocupada, com `200`.

**Por que não depende do modelo:** quem recusa a segunda reserva é o SQLite, no instante do `INSERT`. A consulta feita antes serve só para não pedir confirmação à toa.

## Como rodar

**Pré-requisitos:** [uv](https://docs.astral.sh/uv/) e uma chave do [Google AI Studio](https://aistudio.google.com/apikey). Não há serviço externo para subir.

```bash
cp .env.example .env   # preencha GOOGLE_API_KEY
uv sync
```

| Variável | Obrigatória | Uso |
| --- | --- | --- |
| `GOOGLE_API_KEY` | sim | Chave do Google AI Studio. |
| `GEMINI_MODEL` | não | Modelo de todos os agentes. Vazia, usa `gemini-3.5-flash-lite`. |

**Restaurar os dados iniciais** (com a API parada; também apaga as sessões):

```bash
uv run python -m aurora.restaurar
```

**Subir a API** em `http://localhost:8000`:

```bash
uv run uvicorn aurora.api:app --port 8000
```

Use um processo só, como no comando acima: a fila de mensagens de cada sessão fica na memória da API.

**Testes** (sem chave; usam um modelo roteirizado, que verifica o código e não a interpretação do Gemini):

```bash
uv run pytest
```
