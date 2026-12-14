"""
Entrega da semana 1: mostra os 5 trechos da lei mais parecidos com uma pergunta.

Uso:
    python -m ingest.testar_busca "Quais tributos o IBS substitui?"
"""

import sys

from ingest.embed import carregar_modelo, conectar

BUSCA = """
SELECT lei, artigo, parte,
       1 - (embedding <=> %(vetor)s) AS similaridade,
       left(split_part(texto, E'\\n', 2), 150) AS inicio
FROM chunks
ORDER BY embedding <=> %(vetor)s   -- <=> é a "distância de cosseno": quanto menor, mais parecido
LIMIT 5
"""


def main() -> None:
    pergunta = " ".join(sys.argv[1:]) or "O que é o Imposto Seletivo?"
    modelo = carregar_modelo()
    vetor = modelo.encode(pergunta, normalize_embeddings=True)

    with conectar() as conexao:
        resultados = conexao.execute(BUSCA, {"vetor": vetor}).fetchall()

    print(f"\nPergunta: {pergunta}\n")
    for lei, artigo, parte, similaridade, inicio in resultados:
        print(f"[{similaridade:.2f}] {lei}, art. {artigo} (parte {parte})")
        print(f"       {inicio}...\n")


if __name__ == "__main__":
    main()
