"""Testes da API sem gastar cota: trocamos o RAG de verdade por um de mentira."""

import pytest
from fastapi.testclient import TestClient

import api.main as api

CHAVE = "chave-de-teste"


class ChainDeMentira:
    def __init__(self):
        self.chamadas = 0
        self.erro = None

    def responder(self, pergunta):
        self.chamadas += 1
        if self.erro:
            raise self.erro
        return {"resposta": f"Resposta para: {pergunta}", "trechos": [],
                "fontes": [{"citacao": "LC 214/2025, art. 1", "link": "https://exemplo"}],
                "data_base": "2025-01-16"}


@pytest.fixture
def cliente(monkeypatch):
    import rag

    falsa = ChainDeMentira()
    monkeypatch.setattr(rag, "chain", falsa, raising=False)  # "from rag import chain" pega a falsa
    monkeypatch.setattr(api, "precarregar", lambda: None)   # não carrega o bge-m3
    monkeypatch.setenv("API_CHAVES", CHAVE)
    monkeypatch.setattr(api, "estado", api.Estado())
    with TestClient(api.app) as c:
        c.falsa = falsa
        yield c


def test_saude_nao_pede_chave(cliente):
    assert cliente.get("/saude").json() == {"status": "ok"}


def test_sem_chave_recusa(cliente):
    assert cliente.post("/perguntar", json={"pergunta": "O que é a CBS?"}).status_code == 401
    assert cliente.post("/perguntar", json={"pergunta": "O que é a CBS?"},
                        headers={"X-API-Key": "errada"}).status_code == 401


def test_responde_e_usa_cache(cliente):
    cab = {"X-API-Key": CHAVE}
    r1 = cliente.post("/perguntar", json={"pergunta": "O que é a CBS?"}, headers=cab)
    assert r1.status_code == 200
    assert r1.json()["fontes"][0]["citacao"] == "LC 214/2025, art. 1"
    assert r1.json()["do_cache"] is False
    r2 = cliente.post("/perguntar", json={"pergunta": "o que e a cbs"}, headers=cab)
    assert r2.json()["do_cache"] is True
    assert cliente.falsa.chamadas == 1  # a segunda não foi ao Gemini


def test_pergunta_vazia_da_422(cliente):
    assert cliente.post("/perguntar", json={"pergunta": ""}, headers={"X-API-Key": CHAVE}).status_code == 422


def test_cota_do_gemini_vira_503(cliente):
    cliente.falsa.erro = Exception("429 RESOURCE_EXHAUSTED")
    r = cliente.post("/perguntar", json={"pergunta": "O que é o IBS?"}, headers={"X-API-Key": CHAVE})
    assert r.status_code == 503


def test_limite_por_chave(cliente, monkeypatch):
    monkeypatch.setattr(api, "LIMITE_POR_CHAVE", 1)
    api.estado.por_chave.clear()
    cab = {"X-API-Key": CHAVE}
    assert cliente.post("/perguntar", json={"pergunta": "Pergunta um"}, headers=cab).status_code == 200
    assert cliente.post("/perguntar", json={"pergunta": "Pergunta dois"}, headers=cab).status_code == 429


class RetrieverDeMentira:
    def __init__(self):
        self.pedidos = []
        self.erro = None

    def buscar(self, pergunta, k):
        self.pedidos.append((pergunta, k))
        if self.erro:
            raise self.erro
        return [{"id": "lc214_art47", "citacao": "LC 214/2025, art. 47", "link": "https://exemplo",
                 "data_fonte": "2026-12-11", "texto": "Livro I > Título I\nArt. 47. Texto.\n§ 1º Mais."},
                {"id": "fazenda_1", "citacao": "Fazenda, pergunta 1", "link": None,
                 "data_fonte": None, "texto": "Caminho\nExplicação."}]

    def eh_explicativo(self, trecho):
        return trecho["id"].startswith("fazenda_")


@pytest.fixture
def busca(cliente, monkeypatch):
    import rag

    falso = RetrieverDeMentira()
    monkeypatch.setattr(rag, "retriever", falso, raising=False)
    return falso


def buscar(cliente, chave=CHAVE, **dados):
    return cliente.post("/buscar", json=dados, headers={"X-API-Key": chave})


def test_buscar_devolve_trechos_sem_ir_ao_gemini(cliente, busca):
    r = buscar(cliente, pergunta=" crédito nas compras ", quantidade=2)
    assert r.status_code == 200
    lei, fazenda = r.json()["trechos"]
    assert lei == {"citacao": "LC 214/2025, art. 47", "link": "https://exemplo", "data_fonte": "2026-12-11",
                   "eh_lei": True, "texto": "Art. 47. Texto.\n§ 1º Mais."}
    assert fazenda["eh_lei"] is False
    assert busca.pedidos == [("crédito nas compras", 2)]
    assert cliente.falsa.chamadas == 0


def test_buscar_exige_chave_e_quantidade_valida(cliente, busca):
    assert buscar(cliente, chave="errada", pergunta="split payment").status_code == 401
    assert buscar(cliente, pergunta="split payment", quantidade=11).status_code == 422
    assert busca.pedidos == []


def test_buscar_tem_limite_proprio(cliente, busca, monkeypatch):
    monkeypatch.setattr(api, "LIMITE_BUSCAS_POR_CHAVE", 1)
    assert buscar(cliente, pergunta="split payment").status_code == 200
    assert buscar(cliente, pergunta="split payment").status_code == 429
    r = cliente.post("/perguntar", json={"pergunta": "O que é a CBS?"}, headers={"X-API-Key": CHAVE})
    assert r.status_code == 200  # buscar não consome o limite das perguntas


def test_erro_na_busca_nao_vaza_detalhes(cliente, busca):
    busca.erro = Exception("postgresql://usuario:senha@banco")
    r = buscar(cliente, pergunta="split payment")
    assert r.status_code == 500
    assert "senha" not in r.text
