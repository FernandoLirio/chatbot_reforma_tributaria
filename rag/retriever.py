"""
Busca híbrida: encontra os trechos da lei mais relevantes para uma pergunta.

Combina três buscas:
  1. Vetorial (por significado): acha "crédito de insumos" mesmo que a lei
     diga "apropriação de créditos sobre aquisições".
  2. Por palavra-chave (full-text search do PostgreSQL): boa para termos
     exatos, como "Simples Nacional" ou "nanoempreendedor".
  3. Por número de artigo: se a pergunta cita "art. 5º", esse artigo
     entra direto no topo.

As listas 1 e 2 são juntadas com a técnica RRF (Reciprocal Rank Fusion).

Teste rápido:
    python -m rag.retriever "o que diz o art. 5º?"
"""

import re
import sys
import threading

from ingest.embed import carregar_modelo, conectar

# Quantos candidatos cada busca traz antes de juntar
CANDIDATOS = 20
# Constante do RRF (60 é o valor usado no artigo original da técnica)
K_RRF = 60
# Quanto o voto da busca por palavras vale na busca híbrida, comparado ao da
# busca vetorial (1.0). Experimento de 2026-12-15 (eval/avaliar.py --so-busca,
# 28 perguntas), medindo se o trecho certo aparece entre os 6 primeiros:
#   só palavras ............ 21%
#   híbrida, peso 1.0 ...... 82%
#   híbrida, peso 0.5 ...... 86%
#   híbrida, peso 0.25 ..... 89%
#   só vetorial ............ 96%   <- melhor, virou o padrão (MODO_PADRAO)
# Quanto menos a busca por palavras "vota", melhor fica: neste projeto ela
# só atrapalha, porque o texto da lei usa palavras diferentes das perguntas.
PESO_PALAVRAS = 0.25
MODO_PADRAO = "vetorial"

_modelo = None  # o modelo é carregado uma vez só e reaproveitado


# Trava para duas linhas de execução não carregarem o modelo ao mesmo tempo
# (na API, o carregamento em segundo plano e uma pergunta que chega cedo).
_trava_modelo = threading.Lock()


def _obter_modelo():
    global _modelo
    with _trava_modelo:
        if _modelo is None:
            _modelo = carregar_modelo()
    return _modelo


COLUNAS = "id, lei, artigo, parte, capitulo, secao, link, data_fonte, citacao, texto"

BUSCA_VETORIAL = f"""
SELECT {COLUNAS} FROM chunks
ORDER BY embedding <=> %(vetor)s
LIMIT %(limite)s
"""

# plainto_tsquery junta as palavras com E (todas obrigatórias), o que é rígido
# demais para uma pergunta inteira. Trocamos o E (&) por OU (|) e deixamos o
# ts_rank_cd dar nota maior para quem tem mais palavras da pergunta.
BUSCA_PALAVRAS = f"""
WITH consulta AS (
    SELECT to_tsquery('simple',  -- 'simple': as palavras já vêm reduzidas ao radical
           replace(plainto_tsquery('portuguese', %(pergunta)s)::text, '&', '|')) AS q
)
SELECT {COLUNAS} FROM chunks, consulta
WHERE tsv @@ consulta.q
ORDER BY ts_rank_cd(tsv, consulta.q) DESC
LIMIT %(limite)s
"""

BUSCA_ARTIGO = f"SELECT {COLUNAS} FROM chunks WHERE artigo = %(artigo)s ORDER BY parte"

# "art. 5º", "artigo 218-A", "Art 12"
RE_ARTIGO_CITADO = re.compile(r"\bart(?:igo)?\.?\s*(\d+)\s*(?:º|°|o)?(?:\s*-\s*([A-Za-z]))?\b", re.IGNORECASE)


# Siglas que as pessoas usam na pergunta, mas que a lei costuma escrever por extenso.
# Expandir a sigla ajuda as duas buscas: o modelo de embeddings entende melhor
# "Imposto sobre Bens e Serviços" do que "IBS" sozinho.
GLOSSARIO = {
    "IBS": "Imposto sobre Bens e Serviços",
    "CBS": "Contribuição Social sobre Bens e Serviços",
    "IS": "Imposto Seletivo",
    "ICMS": "Imposto sobre Circulação de Mercadorias e Serviços",
    "ISS": "Imposto sobre Serviços",
    "IPI": "Imposto sobre Produtos Industrializados",
    "PIS": "Contribuição para o PIS/Pasep",
    "COFINS": "Contribuição para o Financiamento da Seguridade Social",
    "ZFM": "Zona Franca de Manaus",
    "MEI": "Microempreendedor Individual",
}


def expandir_pergunta(pergunta: str) -> str:
    """'O que é IBS/CBS?' -> 'O que é IBS (Imposto sobre Bens e Serviços) e CBS (...)?'

    Também troca a barra por " e ": o PostgreSQL leria "IBS/CBS" como uma
    palavra só (parecida com um caminho de arquivo) e não acharia nada.
    """
    texto = re.sub(r"\s*/\s*", " e ", pergunta)
    for sigla, extenso in GLOSSARIO.items():
        # "IS" só em maiúsculas, para não confundir com outras palavras
        flags = 0 if sigla == "IS" else re.IGNORECASE
        texto = re.sub(rf"\b{sigla}\b", f"{sigla} ({extenso})", texto, count=1, flags=flags)
    return texto


def _como_dicionarios(cursor) -> list[dict]:
    nomes = [coluna.name for coluna in cursor.description]
    return [dict(zip(nomes, linha)) for linha in cursor.fetchall()]


def artigos_citados(pergunta: str) -> list[str]:
    """'O que diz o art. 7-a?' -> ['7-A']"""
    return [n + (f"-{letra.upper()}" if letra else "") for n, letra in RE_ARTIGO_CITADO.findall(pergunta)]


def juntar_com_rrf(*listas: list[dict], pesos: list[float] | None = None) -> list[dict]:
    """Reciprocal Rank Fusion: cada lista "vota" nos seus resultados.

    Quem está em 1º lugar numa lista ganha 1/(60+1) pontos, em 2º ganha
    1/(60+2), e assim por diante. Somamos os pontos de todas as listas.
    Um trecho que aparece bem colocado nas duas buscas sobe para o topo.
    Os `pesos` dizem quanto vale o voto de cada lista (padrão: todas iguais).
    """
    pesos = pesos or [1.0] * len(listas)
    pontos, por_id = {}, {}
    for lista, peso in zip(listas, pesos):
        for posicao, item in enumerate(lista, start=1):
            pontos[item["id"]] = pontos.get(item["id"], 0) + peso / (K_RRF + posicao)
            por_id[item["id"]] = item
    ordem = sorted(pontos, key=pontos.get, reverse=True)
    return [por_id[i] for i in ordem]


# Fontes explicativas (não são lei). Elas são escritas em linguagem parecida
# com a das perguntas, então tendem a "ganhar" da lei na busca. Limitamos
# quantas entram, para a lei sempre ter espaço na resposta.
PREFIXOS_EXPLICATIVOS = ("fazenda_",)
MAX_EXPLICATIVOS = 2


def eh_explicativo(trecho: dict) -> bool:
    return trecho["id"].startswith(PREFIXOS_EXPLICATIVOS)


def diversificar(trechos: list[dict], k: int, max_explicativos: int = MAX_EXPLICATIVOS) -> list[dict]:
    """Pega os k melhores, mas com no máximo `max_explicativos` que não sejam lei."""
    escolhidos, explicativos = [], 0
    for t in trechos:
        if eh_explicativo(t):
            if explicativos >= max_explicativos:
                continue
            explicativos += 1
        escolhidos.append(t)
        if len(escolhidos) == k:
            break
    return escolhidos


def buscar(pergunta: str, k: int = 6, modo: str = MODO_PADRAO) -> list[dict]:
    """Devolve os k trechos mais relevantes para a pergunta.

    modo: "hibrida" (significado + palavras), "vetorial" (só significado) ou
    "palavras" (só palavras). O padrão é "vetorial", o que mediu melhor; os
    outros modos ficam para novos experimentos. Em qualquer modo, artigos
    citados pelo número na pergunta ("art. 346") entram na frente.
    """
    expandida = expandir_pergunta(pergunta)
    vetor = _obter_modelo().encode(expandida, normalize_embeddings=True)
    with conectar() as conexao:
        por_significado = _como_dicionarios(
            conexao.execute(BUSCA_VETORIAL, {"vetor": vetor, "limite": CANDIDATOS}))
        por_palavras = []
        if modo != "vetorial":  # não gasta tempo com uma busca que não será usada
            por_palavras = _como_dicionarios(
                conexao.execute(BUSCA_PALAVRAS, {"pergunta": expandida, "limite": CANDIDATOS}))
        citados = []
        for artigo in artigos_citados(pergunta):
            citados += _como_dicionarios(conexao.execute(BUSCA_ARTIGO, {"artigo": artigo}))

    if modo == "hibrida":
        resultado = juntar_com_rrf(por_significado, por_palavras, pesos=[1.0, PESO_PALAVRAS])
    else:
        resultado = juntar_com_rrf(por_significado if modo == "vetorial" else por_palavras)
    # artigos citados pelo número vão na frente, sem repetir
    ids_citados = {c["id"] for c in citados}
    return diversificar(citados + [r for r in resultado if r["id"] not in ids_citados], k)


if __name__ == "__main__":
    pergunta = " ".join(sys.argv[1:]) or "O que diz o art. 5º?"
    print(f"Pergunta expandida: {expandir_pergunta(pergunta)}\n")
    for trecho in buscar(pergunta):
        primeira_linha = trecho["texto"].split("\n")[1][:120]
        print(f"{trecho['citacao']} (parte {trecho['parte']}): {primeira_linha}...")
