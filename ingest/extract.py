"""
Extrai o texto limpo de uma lei salva do site do Planalto (HTML).

Uso (na pasta do projeto, com a .venv ativa):
    python -m ingest.extract data/raw/lc214_2025_compilado.html data/processed/lc214_2025.txt

Saída: um arquivo .txt com um dispositivo por linha
(título, capítulo, artigo, parágrafo, inciso, alínea...).
A divisão por artigo é feita depois, no chunk.py.
"""

import re
import sys
from pathlib import Path

from bs4 import BeautifulSoup

# O Planalto usa a codificação antiga do Windows (cp1252), não UTF-8.
# Se lermos como UTF-8, "Ã§" e "Ã£" aparecem no lugar de "ç" e "ã".
CODIFICACAO = "cp1252"

# Onde termina o texto da lei. Depois disso vêm os anexos (tabelas)
# e o texto da promulgação das partes vetadas, que repete artigos.
MARCA_FIM = "Este texto não substitui o publicado"


def remover_texto_revogado(soup: BeautifulSoup) -> int:
    """Apaga o texto antigo (riscado) que o Planalto mantém na versão compilada.

    Quando um artigo muda, o Planalto deixa a redação antiga riscada
    e coloca a nova logo abaixo. Para o chatbot só interessa a versão
    em vigor, então removemos tudo o que está riscado.
    """
    riscados = soup.find_all(["strike", "s", "del"])
    riscados += soup.find_all(style=re.compile(r"line-through", re.IGNORECASE))
    for elemento in riscados:
        elemento.decompose()  # remove o elemento e tudo dentro dele
    return len(riscados)


def limpar_linha(texto: str) -> str:
    """Normaliza espaços e pequenos defeitos de digitação do HTML."""
    texto = " ".join(texto.split())             # quebras de linha e espaços repetidos viram um espaço
    texto = re.sub(r"^Art\s*\.\s*", "Art. ", texto)  # "Art . 2º" -> "Art. 2º"
    texto = re.sub(r"\s+([,;:.])", r"\1", texto)     # "2017 ;" -> "2017;"
    texto = texto.replace("Produção de efeitos", "").strip()  # link solto do Planalto
    return texto


def decodificar(conteudo: bytes) -> str:
    """O Planalto antigo usa cp1252; o portal novo da Presidência usa UTF-8.

    Tentamos UTF-8 primeiro porque ele é "exigente": um arquivo cp1252 com
    acentos quase nunca passa como UTF-8 válido, então não há confusão.
    """
    try:
        return conteudo.decode("utf-8")
    except UnicodeDecodeError:
        return conteudo.decode(CODIFICACAO, errors="replace")


def extrair_linhas(caminho_html: Path) -> list[str]:
    html = decodificar(caminho_html.read_bytes())
    soup = BeautifulSoup(html, "html.parser")

    removidos = remover_texto_revogado(soup)
    print(f"Trechos revogados (riscados) removidos: {removidos}")

    linhas = []
    for p in soup.find_all("p"):
        if p.find("p"):  # parágrafo que contém outros parágrafos: pegamos só os de dentro
            continue
        texto = limpar_linha(p.get_text(" "))
        if not texto:
            continue
        if texto.startswith(MARCA_FIM):
            break
        if texto.startswith("(Revogad"):
            # sobra de um artigo inteiro revogado: o número dele estava riscado
            # e já foi removido, então essa linha solta não diz nada útil
            continue
        linhas.append(texto)
    return linhas


def main() -> None:
    if len(sys.argv) != 3:
        print("Uso: python -m ingest.extract <arquivo.html> <saida.txt>")
        sys.exit(1)

    entrada = Path(sys.argv[1])
    saida = Path(sys.argv[2])

    linhas = extrair_linhas(entrada)

    saida.parent.mkdir(parents=True, exist_ok=True)
    saida.write_text("\n".join(linhas), encoding="utf-8")

    artigos = sum(1 for linha in linhas if re.match(r"^Art\. \d", linha))
    print(f"Linhas extraídas: {len(linhas)}")
    print(f"Artigos encontrados: {artigos}")
    print(f"Arquivo salvo em: {saida}")


if __name__ == "__main__":
    main()
