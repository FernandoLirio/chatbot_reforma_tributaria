"""
Divide o texto limpo de uma lei em pedaços (chunks), um por artigo.

Uso (na pasta do projeto, com a .venv ativa):
    python -m ingest.chunk data/processed/lc214_2025.txt data/processed/lc214_2025_chunks.jsonl

Por que dividir por artigo e não por tamanho fixo?
    Se cortássemos a cada 1.000 caracteres, um corte poderia cair no meio
    de um artigo, separando a regra da sua exceção. O artigo é a "unidade
    de sentido" da lei, e é também o que queremos citar na resposta
    ("LC 214/2025, art. 5º"). Artigos muito longos são divididos em partes,
    sempre entre parágrafos e repetindo o caput no começo de cada parte.

Saída: um arquivo JSONL (uma linha = um chunk em formato JSON) com o
texto e os metadados de cada pedaço.
"""

import argparse
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

# Dados da fonte (depois vamos ler isso do data/fontes.csv para várias leis)
LEI = "LC 214/2025"
LINK = "https://www.planalto.gov.br/ccivil_03/leis/lcp/lcp214compilado.htm"
DATA_FONTE = "2026-12-28"

# Tamanho máximo de um chunk, em caracteres. Acima disso o artigo é dividido.
MAX_CARACTERES = 3000

# Níveis da estrutura da lei, do maior para o menor.
NIVEIS = ["LIVRO", "TÍTULO", "CAPÍTULO", "Seção", "Subseção"]

# "CAPÍTULO II-A", "Seção IV", "TÍTULO ÚNICO" (com ou sem anotação no fim)
RE_CABECALHO = re.compile(r"^(LIVRO|TÍTULO|CAPÍTULO|Seção|Subseção) ([IVXLC]+(?:-[A-Z])?|ÚNIC[OA])\b")

# "Art. 5º", "Art. 10.", "Art. 7º-A.", "Art. 218-A."  ->  número "5", "10", "7-A", "218-A"
RE_ARTIGO = re.compile(r"^Art\. (\d+)(?:º|°)?(-[A-Z]+)?\.?\s")

# Linhas como "(Incluído pela Lei Complementar nº 227, de 2026)"
RE_ANOTACAO = re.compile(r"^\(.*\)$")


@dataclass
class Chunk:
    id: str           # identificador único, ex.: "lc214_2025-art-5-p1"
    lei: str          # "LC 214/2025"
    artigo: str       # "5", "218-A"
    parte: int        # 1, 2, 3... (quando o artigo é dividido)
    livro: str
    titulo: str
    capitulo: str
    secao: str
    subsecao: str
    link: str         # link direto para o artigo no Planalto
    data_fonte: str
    citacao: str      # como citar na resposta, ex.: "LC 214/2025, art. 5"
    texto: str        # o que vai virar embedding


def remover_anotacao(texto: str) -> str:
    """'CAPÍTULO II-A (Incluído pela LC 227)' -> 'CAPÍTULO II-A'"""
    return re.sub(r"\s*\(.*\)\s*$", "", texto).strip()


def ler_estrutura(linhas: list[str]) -> list[dict]:
    """Percorre o texto e agrupa as linhas de cada artigo, anotando onde ele está na lei.

    Funciona como um "GPS": guarda em `posicao` em que Livro, Título,
    Capítulo, Seção e Subseção estamos. Toda vez que aparece um cabeçalho,
    o GPS é atualizado; toda vez que começa um artigo, ele recebe uma cópia
    da posição atual.
    """
    posicao = {nivel: "" for nivel in NIVEIS}
    artigos = []
    atual = None
    i = 0
    while i < len(linhas):
        linha = linhas[i]

        cabecalho = RE_CABECALHO.match(linha)
        if cabecalho:
            nivel = cabecalho.group(1)
            # o nome vem na linha seguinte (pulando anotações entre parênteses)
            j = i + 1
            while j < len(linhas) and RE_ANOTACAO.match(linhas[j]):
                j += 1
            nome = linhas[j] if j < len(linhas) else ""
            posicao[nivel] = f"{remover_anotacao(linha)} - {nome}"
            # entrar num nível novo "zera" os níveis abaixo dele
            for abaixo in NIVEIS[NIVEIS.index(nivel) + 1:]:
                posicao[abaixo] = ""
            atual = None  # cabeçalho encerra o artigo anterior
            i = j + 1
            continue

        artigo = RE_ARTIGO.match(linha)
        if artigo:
            numero = artigo.group(1) + (artigo.group(2) or "")
            atual = {"numero": numero, "posicao": dict(posicao), "linhas": [linha]}
            artigos.append(atual)
        elif atual is not None:
            atual["linhas"].append(linha)  # parágrafo, inciso ou alínea do artigo atual
        # linhas antes do primeiro artigo (preâmbulo) são ignoradas
        i += 1
    return artigos


def dividir_artigo(linhas: list[str], maximo: int = MAX_CARACTERES) -> list[list[str]]:
    """Divide um artigo longo em partes, sem cortar no meio de uma linha.

    A primeira linha (o caput, ex.: "Art. 3º Para fins desta Lei, consideram-se:")
    é repetida no começo de cada parte, para a parte não ficar "órfã".
    """
    if sum(len(l) for l in linhas) <= maximo:
        return [linhas]

    caput, resto = linhas[0], linhas[1:]
    partes = []
    parte = [caput]
    tamanho = len(caput)
    for linha in resto:
        if tamanho + len(linha) > maximo and len(parte) > 1:
            partes.append(parte)
            parte = [caput + " (continuação)"]
            tamanho = len(parte[0])
        parte.append(linha)
        tamanho += len(linha)
    partes.append(parte)
    return partes


def link_do_artigo(numero: str) -> str:
    """O Planalto tem âncoras como #art5 e #art7a para pular direto ao artigo."""
    return f"{LINK}#art{numero.replace('-', '').lower()}"


def gerar_chunks(linhas: list[str]) -> list[Chunk]:
    chunks = []
    prefixo_id = LEI.lower().replace(" ", "").replace("/", "_")  # "lc214_2025"
    for artigo in ler_estrutura(linhas):
        pos = artigo["posicao"]
        # Cabeçalho de contexto colocado no topo do texto: ajuda a busca a
        # saber que o artigo fala, por exemplo, do "Imposto Seletivo".
        contexto = " > ".join([LEI] + [pos[n] for n in NIVEIS if pos[n]])
        for n_parte, parte in enumerate(dividir_artigo(artigo["linhas"]), start=1):
            chunks.append(Chunk(
                id=f"{prefixo_id}-art-{artigo['numero']}-p{n_parte}",
                lei=LEI,
                artigo=artigo["numero"],
                parte=n_parte,
                livro=pos["LIVRO"],
                titulo=pos["TÍTULO"],
                capitulo=pos["CAPÍTULO"],
                secao=pos["Seção"],
                subsecao=pos["Subseção"],
                link=link_do_artigo(artigo["numero"]),
                data_fonte=DATA_FONTE,
                citacao=f"{LEI}, art. {artigo['numero']}",
                texto=contexto + "\n" + "\n".join(parte),
            ))
    return chunks


def main() -> None:
    # Os padrões são os da LC 214; para outra lei do Planalto, basta informar
    # nome, link e data. Ex.: --lei "LC 227/2026" --link https://... --data 2026-12-28
    global LEI, LINK, DATA_FONTE
    parser = argparse.ArgumentParser(description="Divide o texto de uma lei em chunks (um por artigo).")
    parser.add_argument("entrada", type=Path, help="texto gerado pelo extract.py")
    parser.add_argument("saida", type=Path, help="arquivo .jsonl de saída")
    parser.add_argument("--lei", default=LEI, help='como citar, ex.: "LC 227/2026"')
    parser.add_argument("--link", default=LINK, help="endereço da lei no Planalto")
    parser.add_argument("--data", default=DATA_FONTE, help="data em que o texto foi baixado (AAAA-MM-DD)")
    args = parser.parse_args()
    LEI, LINK, DATA_FONTE = args.lei, args.link, args.data

    entrada, saida = args.entrada, args.saida
    linhas = entrada.read_text(encoding="utf-8").splitlines()
    chunks = gerar_chunks(linhas)

    saida.parent.mkdir(parents=True, exist_ok=True)
    with saida.open("w", encoding="utf-8") as f:
        for chunk in chunks:
            f.write(json.dumps(asdict(chunk), ensure_ascii=False) + "\n")

    artigos = len({c.artigo for c in chunks})
    divididos = len({c.artigo for c in chunks if c.parte > 1})
    tamanhos = [len(c.texto) for c in chunks]
    print(f"Artigos: {artigos}")
    print(f"Chunks gerados: {len(chunks)} ({divididos} artigos longos foram divididos)")
    print(f"Tamanho dos chunks: médio {sum(tamanhos) // len(tamanhos)}, maior {max(tamanhos)} caracteres")
    print(f"Arquivo salvo em: {saida}")


if __name__ == "__main__":
    main()
