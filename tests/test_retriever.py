"""Testes das partes do rag/retriever.py que não precisam de banco nem de modelo."""

import sys
import types

# O retriever importa o modelo de embeddings; nos testes, trocamos por um "falso"
# para não precisar carregar 2 GB só para testar funções simples.
sys.modules.setdefault("sentence_transformers", types.SimpleNamespace(SentenceTransformer=None))

from rag.retriever import artigos_citados, diversificar, expandir_pergunta, juntar_com_rrf  # noqa: E402


def test_expande_siglas_e_barra():
    assert expandir_pergunta("O que é IBS/CBS?") == (
        "O que é IBS (Imposto sobre Bens e Serviços) e CBS (Contribuição Social sobre Bens e Serviços)?"
    )


def test_reconhece_artigo_citado():
    assert artigos_citados("o que diz o art. 5º e o artigo 218-a?") == ["5", "218-A"]


def test_rrf_premia_quem_aparece_nas_duas_listas():
    a = [{"id": "x"}, {"id": "y"}]
    b = [{"id": "z"}, {"id": "y"}]
    assert juntar_com_rrf(a, b)[0]["id"] == "y"


def test_limita_fontes_explicativas():
    trechos = [{"id": f"fazenda_pr_2023-perg-{n}"} for n in range(5)] + [{"id": "lc214_2025-art-1"}]
    escolhidos = diversificar(trechos, k=4, max_explicativos=2)
    assert [t["id"] for t in escolhidos] == [
        "fazenda_pr_2023-perg-0", "fazenda_pr_2023-perg-1", "lc214_2025-art-1",
    ]


def test_rrf_com_peso_menor_para_a_segunda_lista():
    a = [{"id": "x"}, {"id": "y"}]
    b = [{"id": "y"}, {"id": "x"}]
    assert juntar_com_rrf(a, b, pesos=[1.0, 0.3])[0]["id"] == "x"
