"""
API do Chatbot da Reforma Tributária, para outros sistemas usarem o RAG.

É o mesmo "cérebro" do app (busca + Gemini), mas sem tela: outro programa
manda a pergunta em JSON e recebe a resposta em JSON. Pense no app como o
balcão de atendimento e na API como a janela do drive-thru: a cozinha é a mesma.

Rodar no PC (com a .venv ativa e o Docker ligado):
    uvicorn api.main:app --reload
Depois abra http://127.0.0.1:8000/docs, onde dá para testar no navegador.

Rotas:
    GET  /saude       "estou de pé?" (sem chave; usada pelo Cloud Run)
    POST /perguntar   {"pergunta": "..."}  ->  resposta, fontes e data da base
    POST /buscar      {"pergunta": "..."}  ->  só os trechos da lei, sem o Gemini

Toda chamada a /perguntar e /buscar precisa do cabeçalho X-API-Key com uma das chaves
da variável de ambiente API_CHAVES (separadas por vírgula). Sem a variável,
a API recusa tudo: é melhor ficar fechada do que aberta sem querer.
"""

import logging
import os
import secrets
import threading
import time
from collections import OrderedDict
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from app.limites import TAMANHO_MAXIMO_PERGUNTA, ContadorDiario, erro_de_cota, normalizar_pergunta

load_dotenv()

# Os logs vão para a saída padrão; no Cloud Run, aparecem na aba "Logs" do serviço.
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger("api")

LIMITE_DIARIO = int(os.getenv("LIMITE_DIARIO_API", "200"))      # todas as chaves somadas
LIMITE_POR_CHAVE = int(os.getenv("LIMITE_POR_CHAVE", "100"))    # cada chave, por dia
# /buscar não gasta cota do Gemini, só processador e banco: o limite é mais folgado
LIMITE_BUSCAS_POR_CHAVE = int(os.getenv("LIMITE_BUSCAS_POR_CHAVE", "1000"))
TAMANHO_CACHE = 500


def chaves_validas() -> list[str]:
    return [c.strip() for c in os.getenv("API_CHAVES", "").split(",") if c.strip()]


# ---------------------------------------------------------------- modelos ----
# Os "formulários" de entrada e saída. O FastAPI confere o formato sozinho e
# devolve erro 422 se vier algo errado (ex.: pergunta vazia ou gigante).

class Pergunta(BaseModel):
    pergunta: str = Field(min_length=3, max_length=TAMANHO_MAXIMO_PERGUNTA,
                          examples=["O que é o split payment?"])


class Fonte(BaseModel):
    citacao: str
    link: str


class Resposta(BaseModel):
    resposta: str
    fontes: list[Fonte]
    data_base: str = Field(description="data da versão mais recente dos textos usados")
    do_cache: bool = Field(description="true = resposta repetida, não gastou cota do Gemini")


class Busca(Pergunta):
    quantidade: int = Field(default=5, ge=1, le=10, description="quantos trechos devolver")


class Trecho(BaseModel):
    citacao: str
    link: str | None
    data_fonte: str | None
    eh_lei: bool = Field(description="false = material explicativo da Fazenda, anterior à lei final")
    texto: str


class Trechos(BaseModel):
    trechos: list[Trecho]


# ---------------------------------------------------------------- estado ----

class Estado:
    """O que a API guarda na memória enquanto está ligada."""

    def __init__(self):
        self.trava = threading.Lock()  # duas perguntas ao mesmo tempo não bagunçam as contas
        self.cache: OrderedDict[str, dict] = OrderedDict()
        self.total = ContadorDiario(LIMITE_DIARIO)
        self.por_chave: dict[str, ContadorDiario] = {}
        self.buscas: dict[str, ContadorDiario] = {}

    def contador_da_chave(self, chave: str) -> ContadorDiario:
        if chave not in self.por_chave:
            self.por_chave[chave] = ContadorDiario(LIMITE_POR_CHAVE)
        return self.por_chave[chave]

    def contador_de_buscas(self, chave: str) -> ContadorDiario:
        if chave not in self.buscas:
            self.buscas[chave] = ContadorDiario(LIMITE_BUSCAS_POR_CHAVE)
        return self.buscas[chave]


estado = Estado()


def precarregar() -> None:
    """Carrega o bge-m3 ao ligar, para a 1ª pergunta não esperar ~1 minuto."""
    from rag import retriever

    retriever._obter_modelo()


@asynccontextmanager
async def ciclo_de_vida(_app: FastAPI):
    if not chaves_validas():
        log.warning("API_CHAVES está vazia: todas as chamadas a /perguntar e /buscar serão recusadas.")
    # Em segundo plano: o Cloud Run só considera o serviço "de pé" quando a
    # porta abre, e o uvicorn só abre a porta depois desta função. Se
    # esperássemos o bge-m3 carregar aqui, o Cloud Run desistia antes.
    threading.Thread(target=precarregar, daemon=True).start()
    yield


app = FastAPI(
    title="Chatbot da Reforma Tributária: API",
    description="Responde dúvidas sobre IBS, CBS e Imposto Seletivo citando o artigo da lei. "
                "Projeto educacional: não substitui um contador ou advogado.",
    version="2.0",
    lifespan=ciclo_de_vida,
)


def conferir_chave(x_api_key: str = Header(default="", description="sua chave de acesso")) -> str:
    """Confere a chave do cabeçalho X-API-Key (como o porteiro conferindo o crachá)."""
    for valida in chaves_validas():
        # compare_digest leva o mesmo tempo acerte ou erre, para não dar pistas da chave
        if secrets.compare_digest(x_api_key.encode(), valida.encode()):
            return valida
    raise HTTPException(status_code=401, detail="Chave de API ausente ou inválida (cabeçalho X-API-Key).")


# ----------------------------------------------------------------- rotas ----

@app.get("/saude")
def saude() -> dict:
    return {"status": "ok"}


@app.post("/perguntar", response_model=Resposta)
def perguntar(dados: Pergunta, chave: str = Depends(conferir_chave)) -> dict:
    # "def" (e não "async def"): o FastAPI roda cada pergunta numa linha de
    # execução separada, então uma pergunta lenta não trava as outras.
    pergunta = dados.pergunta.strip()
    normalizada = normalizar_pergunta(pergunta)
    apelido = chave[:4] + "…"  # nos logs, nunca a chave inteira

    with estado.trava:
        guardada = estado.cache.get(normalizada)
        if guardada:
            estado.cache.move_to_end(normalizada)
    if guardada:
        log.info("pergunta (cache) chave=%s: %r", apelido, pergunta)
        return {**guardada, "do_cache": True}

    with estado.trava:
        if not estado.contador_da_chave(chave).pode_perguntar():
            raise HTTPException(status_code=429, detail=f"Esta chave atingiu o limite de {LIMITE_POR_CHAVE} perguntas hoje.")
        if not estado.total.pode_perguntar():
            raise HTTPException(status_code=429, detail="A API atingiu o limite diário de perguntas. Tente amanhã.")

    from rag import chain

    inicio = time.perf_counter()
    try:
        resultado = chain.responder(pergunta)
    except Exception as erro:  # noqa: BLE001 — quem chama não deve receber um erro técnico
        if erro_de_cota(erro):
            log.warning("cota do Gemini esgotada (chave=%s)", apelido)
            raise HTTPException(status_code=503, detail="A cota gratuita do Gemini acabou por hoje. Tente amanhã.") from erro
        log.exception("Erro ao responder (chave=%s): %r", apelido, pergunta)
        raise HTTPException(status_code=500, detail="Erro interno ao gerar a resposta.") from erro

    saida = {k: resultado[k] for k in ("resposta", "fontes", "data_base")}
    with estado.trava:
        estado.total.registrar()
        estado.contador_da_chave(chave).registrar()
        estado.cache[normalizada] = saida
        if len(estado.cache) > TAMANHO_CACHE:
            estado.cache.popitem(last=False)  # joga fora a mais antiga
    log.info("pergunta chave=%s em %.1fs: %r", apelido, time.perf_counter() - inicio, pergunta)
    return {**saida, "do_cache": False}


@app.post("/buscar", response_model=Trechos)
def buscar(dados: Busca, chave: str = Depends(conferir_chave)) -> dict:
    """Só a busca, sem resposta escrita: não gasta cota do Gemini."""
    apelido = chave[:4] + "…"
    with estado.trava:
        contador = estado.contador_de_buscas(chave)
        if not contador.pode_perguntar():
            raise HTTPException(status_code=429, detail=f"Esta chave atingiu o limite de {LIMITE_BUSCAS_POR_CHAVE} buscas hoje.")
        contador.registrar()

    from rag import retriever

    inicio = time.perf_counter()
    try:
        achados = retriever.buscar(dados.pergunta.strip(), k=dados.quantidade)
    except Exception as erro:  # noqa: BLE001 — quem chama não deve receber um erro técnico
        log.exception("Erro ao buscar (chave=%s): %r", apelido, dados.pergunta)
        raise HTTPException(status_code=500, detail="Erro interno ao buscar os artigos.") from erro

    log.info("busca chave=%s em %.1fs: %r", apelido, time.perf_counter() - inicio, dados.pergunta)
    return {"trechos": [{
        "citacao": t["citacao"], "link": t["link"], "data_fonte": t["data_fonte"],
        "eh_lei": not retriever.eh_explicativo(t),
        # a 1ª linha é o "caminho" (Livro > Título...), útil só para a busca
        "texto": "\n".join(t["texto"].split("\n")[1:]),
    } for t in achados]}
