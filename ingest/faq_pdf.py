"""
Extrai e divide um PDF de "Perguntas e Respostas" (uma pergunta = um chunk).

Uso (na pasta do projeto, com a .venv ativa):
    python -m ingest.faq_pdf data/raw/fazenda_perguntas_respostas.pdf data/processed/fazenda_pr_chunks.jsonl

Por que um arquivo separado do extract.py/chunk.py?
    Cada tipo de documento tem a sua "unidade de sentido". Na lei é o artigo;
    num documento de perguntas e respostas é a pergunta com a sua resposta.
    O formato de saída (JSONL com os mesmos campos) é o mesmo, então o
    embed.py salva tudo na mesma tabela sem precisar mudar.
"""

import json
import re
import sys
from dataclasses import asdict
from pathlib import Path

from pypdf import PdfReader

from ingest.chunk import MAX_CARACTERES, Chunk

# Dados da fonte
FONTE = "Perguntas e Respostas da Reforma Tributária (Ministério da Fazenda, ago/2023)"
LINK = ("https://www.gov.br/fazenda/pt-br/acesso-a-informacao/acoes-e-programas/"
        "reforma-tributaria/arquivos/perguntas-e-respostas-reforma-tributaria_.pdf")
# Atenção: o documento é de agosto de 2023, ANTES da EC 132 e da LC 214.
# Guardamos a data do documento (e não a do download) para o chatbot saber
# que ele pode estar desatualizado.
DATA_FONTE = "2023-08-14"
PREFIXO_ID = "fazenda_pr_2023"

# "5) Quais são as principais características da CBS e do IBS?"
RE_PERGUNTA = re.compile(r"^(\d{1,3})\)\s+(.*)")


def extrair_texto(caminho_pdf: Path) -> list[tuple[int, str]]:
    """Devolve (número da página, linha) para cada linha não vazia do PDF.

    O modo "layout" do pypdf respeita melhor os espaços entre as letras;
    no modo padrão, palavras como "atuais" saíam quebradas ("at uais").
    """
    linhas = []
    for n_pagina, pagina in enumerate(PdfReader(caminho_pdf).pages, start=1):
        for linha in pagina.extract_text(extraction_mode="layout").splitlines():
            linha = " ".join(linha.split())  # espaços repetidos viram um só
            if linha:
                linhas.append((n_pagina, linha))
    return linhas


def separar_perguntas(linhas: list[tuple[int, str]]) -> list[dict]:
    """Agrupa as linhas em perguntas: tudo entre "5)" e "6)" pertence à pergunta 5."""
    perguntas = []
    atual = None
    for n_pagina, linha in linhas:
        inicio = RE_PERGUNTA.match(linha)
        # só aceita o próximo número da sequência, para não confundir com
        # listas numeradas dentro das respostas ("1) primeiro item...")
        esperado = len(perguntas) + 1
        if inicio and int(inicio.group(1)) == esperado:
            atual = {"numero": esperado, "pagina": n_pagina, "pergunta": inicio.group(2), "linhas": []}
            perguntas.append(atual)
        elif atual is not None:
            # a pergunta pode continuar na linha de baixo até o "?"
            if not atual["pergunta"].rstrip().endswith("?") and not atual["linhas"]:
                atual["pergunta"] += " " + linha
            else:
                atual["linhas"].append(linha)
    return perguntas


def dividir_resposta(pergunta: str, linhas: list[str], maximo: int = MAX_CARACTERES) -> list[str]:
    """Junta as linhas da resposta; se ficar grande, divide repetindo a pergunta."""
    partes, atual = [], []
    for linha in linhas:
        if atual and len(pergunta) + sum(len(l) + 1 for l in atual) + len(linha) > maximo:
            partes.append(atual)
            atual = []
        atual.append(linha)
    if atual:
        partes.append(atual)
    return [f"Pergunta: {pergunta}\nResposta: " + " ".join(p) for p in partes]


def gerar_chunks(perguntas: list[dict]) -> list[Chunk]:
    chunks = []
    for p in perguntas:
        for n_parte, texto in enumerate(dividir_resposta(p["pergunta"], p["linhas"]), start=1):
            chunks.append(Chunk(
                id=f"{PREFIXO_ID}-perg-{p['numero']}-p{n_parte}",
                lei=FONTE,
                artigo=f"pergunta {p['numero']}",
                parte=n_parte,
                livro="", titulo="", capitulo="",
                secao=p["pergunta"],
                subsecao="",
                link=f"{LINK}#page={p['pagina']}",
                data_fonte=DATA_FONTE,
                citacao=f"Fazenda, Perguntas e Respostas (2023), pergunta {p['numero']}",
                texto=f"{FONTE}\n{texto}",
            ))
    return chunks


def main() -> None:
    if len(sys.argv) != 3:
        print("Uso: python -m ingest.faq_pdf <arquivo.pdf> <saida.jsonl>")
        sys.exit(1)
    entrada, saida = Path(sys.argv[1]), Path(sys.argv[2])

    perguntas = separar_perguntas(extrair_texto(entrada))
    chunks = gerar_chunks(perguntas)

    saida.parent.mkdir(parents=True, exist_ok=True)
    with saida.open("w", encoding="utf-8") as f:
        for chunk in chunks:
            f.write(json.dumps(asdict(chunk), ensure_ascii=False) + "\n")

    print(f"Perguntas encontradas: {len(perguntas)}")
    print(f"Chunks gerados: {len(chunks)}")
    print(f"Arquivo salvo em: {saida}")


if __name__ == "__main__":
    main()
