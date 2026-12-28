"""
Divide um comunicado oficial publicado no gov.br (HTML) em pedaços (chunks).

Uso (na pasta do projeto, com a .venv ativa):
    python -m ingest.comunicado data/raw/comunicado_adiamento.html data/processed/comunicado_adiamento_chunks.jsonl

Feito para o comunicado conjunto da Receita Federal e do Comitê Gestor do IBS
de 23/12/2026, que anuncia o adiamento da reforma para 1º/03/2027. Ele tem
duas partes, e cada uma vira chunks de um jeito:
    - os informes numerados (1., 2., 3.1. ...): um chunk por informe;
    - as "PERGUNTAS E RESPOSTAS": um chunk por pergunta, com a resposta.

Por que guardar um comunicado, se ele não é lei? Porque ele traz uma mudança
de data que a lei ainda não reflete: o adiamento veio de um acordo judicial
homologado no STF, não de uma alteração no texto da LC 214. Sem ele, o
chatbot responderia com as datas antigas da lei.
"""

import json
import re
import sys
from dataclasses import asdict
from pathlib import Path

from bs4 import BeautifulSoup

from ingest.chunk import MAX_CARACTERES, Chunk

FONTE = "Comunicado RFB/CGIBS de 23/12/2026"
LINK = ("https://cgibs.gov.br/comite-gestor-do-ibs-e-receita-federal-emitem-comunicado-"
        "conjunto-sobre-adiamento-da-reforma-tributaria")
DATA_FONTE = "2026-12-23"
PREFIXO_ID = "comunicado_rfb_cgibs_2026-12-23"

# Frase que abre o comunicado: usamos para achar o texto no meio do menu do site.
INICIO = "Em cumprimento ao Acordo"

RE_INFORME = re.compile(r"^(\d+(?:\.\d+)?)\.\s")      # "1. ", "3.1. "
RE_SECAO = re.compile(r"^(?:[A-Z]\.\s)?[A-ZÀ-Ú/ ]{4,}$")  # "A. DOCUMENTOS FISCAIS", "CASHBACK"


def extrair_linhas(caminho: Path) -> list[str]:
    """Tira o texto do comunicado, já juntando as linhas que o site quebrou no meio.

    O site coloca palavras em itálico ou links em "caixinhas" separadas, e aí
    uma frase vira várias linhas ("como fica o" / "cashback" / "?"). Juntamos
    toda linha que não começa um item novo à linha anterior.
    """
    soup = BeautifulSoup(caminho.read_text(encoding="utf-8", errors="replace"), "html.parser")
    for lixo in soup(["script", "style", "nav", "header", "footer"]):
        lixo.decompose()
    inicio = soup.find(string=lambda t: t and INICIO in t)
    if inicio is None:
        raise SystemExit(f"Não achei o início do comunicado ('{INICIO}') no arquivo.")
    bloco = inicio.find_parent()
    while bloco.find_parent() and len(bloco.get_text()) < 5000:  # sobe até o bloco do texto todo
        bloco = bloco.find_parent()

    linhas: list[str] = []
    for bruta in bloco.get_text("\n").splitlines():
        linha = " ".join(bruta.split())
        if not linha:
            continue
        comeca_item = (linha.startswith(("Pergunta:", "Resposta:", INICIO))
                       or RE_INFORME.match(linha) or RE_SECAO.match(linha))
        if linhas and not comeca_item:
            junta = "" if linha[0] in ".,;:?)" or linhas[-1].endswith("(") else " "
            linhas[-1] += junta + linha
        else:
            linhas.append(linha)
    return linhas


def montar_chunk(numero: int, artigo: str, caminho: str, texto: str, citacao: str) -> Chunk:
    texto = texto[:MAX_CARACTERES]  # as respostas são curtas; é só uma garantia
    return Chunk(
        id=f"{PREFIXO_ID}-{artigo}", lei=FONTE, artigo=artigo, parte=1,
        livro="", titulo=caminho, capitulo="", secao="", subsecao="",
        link=LINK, data_fonte=DATA_FONTE, citacao=citacao,
        # 1ª linha = "caminho" (ajuda a busca; a chain tira antes de mandar ao Gemini)
        texto=f"{FONTE} > {caminho}\n{texto}",
    )


def gerar_chunks(linhas: list[str]) -> list[Chunk]:
    chunks: list[Chunk] = []
    introducao = next(l for l in linhas if l.startswith(INICIO))
    secao, pergunta, n_pergunta = "Informes", None, 0

    for linha in linhas:
        if linha == "PERGUNTAS E RESPOSTAS":
            secao = "Perguntas e Respostas"
        elif RE_SECAO.match(linha):
            secao = f"Perguntas e Respostas > {linha}"
        elif (m := RE_INFORME.match(linha)) and secao == "Informes":
            numero = m.group(1)
            # cada informe leva a frase de abertura, que explica de onde vem a mudança (o acordo no STF)
            chunks.append(montar_chunk(len(chunks), f"item-{numero}", "Informes",
                                       f"{introducao}\n{linha}", f"{FONTE}, item {numero}"))
        elif linha.startswith("Pergunta:"):
            n_pergunta += 1
            pergunta = [linha]
        elif pergunta is not None:
            pergunta.append(linha)  # a resposta e os parágrafos que continuam a resposta
            proxima = linhas[linhas.index(linha) + 1] if linha != linhas[-1] else ""
            if not proxima or proxima.startswith("Pergunta:") or RE_SECAO.match(proxima) \
                    or proxima == "PERGUNTAS E RESPOSTAS":
                chunks.append(montar_chunk(len(chunks), f"pergunta-{n_pergunta}", secao,
                                           "\n".join(pergunta), f"{FONTE}, pergunta {n_pergunta}"))
                pergunta = None
    return chunks


def main() -> None:
    if len(sys.argv) != 3:
        print("Uso: python -m ingest.comunicado <comunicado.html> <saida.jsonl>")
        sys.exit(1)
    entrada, saida = Path(sys.argv[1]), Path(sys.argv[2])
    chunks = gerar_chunks(extrair_linhas(entrada))
    saida.parent.mkdir(parents=True, exist_ok=True)
    with saida.open("w", encoding="utf-8") as f:
        for chunk in chunks:
            f.write(json.dumps(asdict(chunk), ensure_ascii=False) + "\n")
    informes = sum(c.artigo.startswith("item") for c in chunks)
    print(f"Informes: {informes} | Perguntas e respostas: {len(chunks) - informes}")
    print(f"Arquivo salvo em: {saida}")


if __name__ == "__main__":
    main()
