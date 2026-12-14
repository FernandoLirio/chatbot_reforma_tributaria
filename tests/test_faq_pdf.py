"""Testes do ingest/faq_pdf.py. Rode com: pytest"""

from ingest.faq_pdf import dividir_resposta, gerar_chunks, separar_perguntas

LINHAS = [
    (1, "Reforma Tributária – Perguntas e Respostas"),
    (1, "1) Quais os principais objetivos"),
    (1, "da reforma?"),
    (1, "Crescer a economia."),
    (2, "Lista dentro da resposta:"),
    (2, "1) item que não é pergunta"),
    (2, "2) Qual a alíquota?"),
    (2, "Ainda não definida."),
]


def test_separa_perguntas_em_sequencia():
    perguntas = separar_perguntas(LINHAS)
    assert [p["numero"] for p in perguntas] == [1, 2]
    # pergunta que quebrou em duas linhas é juntada
    assert perguntas[0]["pergunta"] == "Quais os principais objetivos da reforma?"
    # "1) item..." não é confundido com uma pergunta nova
    assert "1) item que não é pergunta" in perguntas[0]["linhas"]
    assert perguntas[1]["pagina"] == 2


def test_chunk_tem_citacao_e_link_da_pagina():
    chunk = gerar_chunks(separar_perguntas(LINHAS))[1]
    assert chunk.citacao.endswith("pergunta 2")
    assert chunk.link.endswith("#page=2")
    assert "Pergunta: Qual a alíquota?" in chunk.texto


def test_resposta_longa_repete_a_pergunta():
    partes = dividir_resposta("O que é?", ["x" * 100] * 10, maximo=350)
    assert len(partes) > 1
    assert all(p.startswith("Pergunta: O que é?") for p in partes)
