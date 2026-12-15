"""Regras de proteção da versão pública: limites de uso e cache de respostas.

Ficam separadas da tela (streamlit_app.py) para dar para testar sem abrir o app.

Por que limitar? O Gemini grátis tem uma cota de perguntas por DIA para o
projeto inteiro. Sem limite, um único visitante curioso (ou um robô) poderia
gastar tudo e o chatbot ficaria fora do ar para todo mundo até o dia seguinte.
"""

import re
import unicodedata
from datetime import date

TAMANHO_MAXIMO_PERGUNTA = 500  # caracteres; perguntas enormes gastam mais cota


def normalizar_pergunta(pergunta: str) -> str:
    """Deixa perguntas "iguais" com a mesma cara, para o cache reconhecer.

    "O que é a CBS?" e "o que e a cbs" viram a mesma chave: sem acento,
    minúsculas, sem pontuação e com espaços simples.
    """
    sem_acento = unicodedata.normalize("NFKD", pergunta).encode("ascii", "ignore").decode()
    so_letras = re.sub(r"[^\w\s]", " ", sem_acento.lower())
    return " ".join(so_letras.split())


def erro_de_cota(erro: Exception) -> bool:
    """O Gemini avisa que a cota acabou com o código 429 / RESOURCE_EXHAUSTED."""
    texto = str(erro)
    return "429" in texto or "RESOURCE_EXHAUSTED" in texto


class ContadorDiario:
    """Conta quantas perguntas foram ao Gemini hoje, somando todos os visitantes.

    Funciona como a catraca de um ônibus: cada pergunta nova gira a catraca, e
    quando chega no limite ninguém mais entra até o dia virar. Perguntas que
    vêm do cache não giram a catraca, porque não gastam cota.

    Limitação: o contador fica na memória do app. Se o Streamlit reiniciar o
    app, ele volta a zero. Para um projeto de portfólio isso é aceitável,
    porque a própria cota do Gemini continua sendo a proteção final.
    """

    def __init__(self, limite: int):
        self.limite = limite
        self.dia = date.today()
        self.usadas = 0

    def _virar_o_dia(self) -> None:
        if date.today() != self.dia:
            self.dia = date.today()
            self.usadas = 0

    def pode_perguntar(self) -> bool:
        self._virar_o_dia()
        return self.usadas < self.limite

    def registrar(self) -> None:
        self._virar_o_dia()
        self.usadas += 1
