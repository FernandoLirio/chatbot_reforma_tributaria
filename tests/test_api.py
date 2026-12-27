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
