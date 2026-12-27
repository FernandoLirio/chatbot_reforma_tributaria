"""
Mostra uma tabela comparando os modelos avaliados, a partir de eval/historico.csv.

Uso:
    python -m eval.comparar

Para cada modelo, pega a avaliação completa MAIS RECENTE (as mais antigas
continuam guardadas no histórico). A tabela sai em Markdown, pronta para
colar no README.
"""

import csv
import re

from eval.avaliar import HISTORICO, JUIZ_PADRAO

METRICAS = ["recuperacao", "citacao", "correcao", "fidelidade", "fora_escopo", "tempo_medio"]
TITULOS = ["Recuperação", "Citação", "Correção", "Fidelidade", "Fora do escopo", "Tempo médio"]


def main() -> None:
    with HISTORICO.open(encoding="utf-8") as f:
        linhas = list(csv.DictReader(f))

    ultima_por_modelo = {}
    for linha in linhas:
        # só as avaliações completas que já anotam o modelo: "completo (gemini-x, busca vetorial)"
        achou = re.match(r"completo \(([^,]+), busca", linha["modo"])
        if achou:
            ultima_por_modelo[achou.group(1)] = linha  # a de baixo (mais nova) substitui a de cima

    if not ultima_por_modelo:
        print("Nenhuma avaliação com modelo anotado ainda. Rode: python -m eval.avaliar --modelo <nome>")
        return

    print(f"Juiz (o mesmo para todos): {JUIZ_PADRAO}\n")
    print("| Modelo | " + " | ".join(TITULOS) + " |")
    print("|---" * (len(TITULOS) + 1) + "|")
    for modelo, linha in ultima_por_modelo.items():
        print(f"| {modelo} | " + " | ".join(linha.get(m) or "-" for m in METRICAS) + " |")


if __name__ == "__main__":
    main()
