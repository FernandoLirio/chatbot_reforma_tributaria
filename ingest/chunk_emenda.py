"""
Divide a Emenda Constitucional 132/2023 em chunks.

Uso (na pasta do projeto, com a .venv ativa):
    python -m ingest.chunk_emenda data/processed/ec132_2023.txt data/processed/ec132_2023_chunks.jsonl

Por que a emenda precisa de um tratamento diferente da LC 214?
    Uma emenda é uma "lei que altera outra lei". Os arts. 1º a 5º da EC 132
    dizem só "a Constituição passa a vigorar com as seguintes alterações:" e,
    dentro deles, vêm dezenas de artigos da Constituição entre aspas
    ("Art. 156-A. Lei complementar instituirá imposto..."). Se usássemos o
    chunk.py, o art. 1º da emenda viraria um bloco gigante, e a resposta
    citaria "EC 132, art. 1º" para tudo. Aqui, cada artigo da Constituição
    alterado vira o seu próprio chunk, citado como "CF/1988, art. 156-A".
"""

import json
import re
import sys
from dataclasses import asdict
from pathlib import Path

from ingest.chunk import RE_ARTIGO, Chunk, dividir_artigo

EMENDA = "EC 132/2023"
LINK = "https://www.planalto.gov.br/ccivil_03/constituicao/emendas/emc/emc132.htm"
DATA_FONTE = "2026-12-14"
PREFIXO_ID = "ec132_2023"

# Do art. 23 da emenda: alguns artigos só passam a valer depois.
VIGENCIA = {3: "a partir de 2027", 11: "a partir de 2027", 4: "a partir de 2033", 5: "a partir de 2033"}

# Artigo citado entre aspas: "Art. 156-A. Lei complementar..." (às vezes sem as aspas)
RE_ARTIGO_ALTERADO = re.compile(r'^["“]?Art\. (\d+)(?:º|°)?(-[A-Z]+)?\b')


def limpar(linha: str) -> str:
    """Tira as linhas pontilhadas, as aspas e o "(NR)" = nova redação."""
    linha = re.sub(r"\.{5,}", " ", linha)
    linha = linha.replace("(NR)", "").replace('"', "").replace("“", "").replace("”", "")
    linha = re.sub(r"\s+Vigência$", "", linha)  # link solto do Planalto
    return " ".join(linha.split())


def eh_so_numeracao(linha: str) -> bool:
    """'I -', '§ 1º', 'a)' sozinhos: sobras das linhas pontilhadas, sem conteúdo."""
    return bool(re.fullmatch(r"(§ ?\d+º?\.?|[IVXLC]+ ?-|[a-z]\)|Art\. \d+(-[A-Z])?)", linha))


def separar(linhas: list[str]) -> list[dict]:
    """Agrupa as linhas em blocos: artigos próprios da emenda ou artigos alterados da CF/ADCT."""
    blocos = []
    art_emenda = 0        # número do artigo da emenda em que estamos
    destino = None        # "CF/1988" ou "ADCT" quando o artigo da emenda altera outro texto
    atual = None
    for linha in linhas:
        if linha.startswith("Brasília,"):
            break  # daqui para baixo são só as assinaturas

        proprio = RE_ARTIGO.match(linha)
        # Os artigos da própria emenda vêm em sequência (1º, 2º, 3º...). Um "Art. 156-A"
        # sem aspas no meio do art. 1º NÃO é o próximo da sequência, então é da CF.
        if proprio and not proprio.group(2) and int(proprio.group(1)) == art_emenda + 1:
            art_emenda += 1
            if "seguintes alterações" in linha:
                destino = "ADCT" if "Transitórias" in linha else "CF/1988"
                atual = None  # o conteúdo virá nos artigos alterados abaixo
            else:
                destino = None
                atual = {"origem": EMENDA, "artigo": str(art_emenda), "art_emenda": art_emenda, "linhas": []}
                blocos.append(atual)
            if atual is not None:
                atual["linhas"].append(limpar(linha))
            continue

        alterado = RE_ARTIGO_ALTERADO.match(linha)
        if destino and alterado:
            numero = alterado.group(1) + (alterado.group(2) or "")
            atual = {"origem": destino, "artigo": numero, "art_emenda": art_emenda, "linhas": []}
            blocos.append(atual)

        if atual is not None:
            texto = limpar(linha)
            if texto and not (eh_so_numeracao(texto) and atual["linhas"]):
                atual["linhas"].append(texto)
    return blocos


def gerar_chunks(blocos: list[dict]) -> list[Chunk]:
    chunks = []
    for b in blocos:
        vigencia = VIGENCIA.get(b["art_emenda"])
        if b["origem"] == EMENDA:
            lei = EMENDA
            citacao = f"{EMENDA}, art. {b['artigo']}"
            secao = "Disposições da própria emenda"
            id_base = f"{PREFIXO_ID}-art-{b['artigo']}"
            link = f"{LINK}#art{b['artigo']}"
        else:
            lei = f"{b['origem']} (alterada pela {EMENDA})"
            citacao = f"{b['origem']}, art. {b['artigo']}, na redação da {EMENDA}"
            secao = f"Texto incluído/alterado pelo art. {b['art_emenda']} da {EMENDA}"
            id_base = f"{PREFIXO_ID}-a{b['art_emenda']}-{b['origem'].split('/')[0].lower()}-{b['artigo']}"
            link = f"{LINK}#art{b['art_emenda']}"
        if vigencia:
            secao += f" (vigência: {vigencia})"
            citacao += f", vigência {vigencia}"

        cabecalho = f"{EMENDA} > {secao}"
        for n_parte, parte in enumerate(dividir_artigo(b["linhas"]), start=1):
            chunks.append(Chunk(
                id=f"{id_base}-p{n_parte}",
                lei=lei,
                artigo=b["artigo"],
                parte=n_parte,
                livro="", titulo="", capitulo="",
                secao=secao,
                subsecao="",
                link=link,
                data_fonte=DATA_FONTE,
                citacao=citacao,
                texto=cabecalho + "\n" + "\n".join(parte),
            ))
    return chunks


def main() -> None:
    if len(sys.argv) != 3:
        print("Uso: python -m ingest.chunk_emenda <texto.txt> <saida.jsonl>")
        sys.exit(1)
    entrada, saida = Path(sys.argv[1]), Path(sys.argv[2])
    blocos = separar(entrada.read_text(encoding="utf-8").splitlines())
    chunks = gerar_chunks(blocos)

    saida.parent.mkdir(parents=True, exist_ok=True)
    with saida.open("w", encoding="utf-8") as f:
        for c in chunks:
            f.write(json.dumps(asdict(c), ensure_ascii=False) + "\n")

    proprios = sum(1 for b in blocos if b["origem"] == EMENDA)
    print(f"Artigos da própria emenda: {proprios}")
    print(f"Artigos da Constituição/ADCT alterados: {len(blocos) - proprios}")
    print(f"Chunks gerados: {len(chunks)}")
    print(f"Arquivo salvo em: {saida}")


if __name__ == "__main__":
    main()
