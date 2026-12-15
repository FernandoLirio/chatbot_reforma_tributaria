"""
O fluxo completo do RAG (a "chain", corrente em inglês):

    pergunta -> busca os trechos -> monta o prompt -> Gemini -> resposta + fontes

Uso (conversa no terminal):
    python -m rag.chain
Ou uma pergunta só:
    python -m rag.chain "Quais tributos o IBS substitui?"
"""

import os
import sys

from dotenv import load_dotenv
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_google_genai import ChatGoogleGenerativeAI

from rag.prompts import PROMPT_SISTEMA, PROMPT_USUARIO
from rag.retriever import buscar

load_dotenv()

# Quantos trechos da lei entregamos ao modelo em cada pergunta
TRECHOS_POR_PERGUNTA = 6

# O modelo fica no .env para dar para trocar sem mexer no código
MODELO_LLM = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")


def formatar_contexto(trechos: list[dict]) -> str:
    """Transforma os trechos num texto que o modelo consegue ler e citar."""
    blocos = []
    for n, t in enumerate(trechos, start=1):
        # tiramos a primeira linha (o "caminho" Livro > Título...), que é útil
        # para a busca mas só gastaria espaço aqui
        corpo = "\n".join(t["texto"].split("\n")[1:])
        blocos.append(f"[Trecho {n}] Citar como: ({t['citacao']}) | Data da fonte: {t['data_fonte']}\n{corpo}")
    return "\n\n".join(blocos)


def montar_chain():
    """Monta a corrente do LangChain: prompt | modelo | leitor de texto.

    O símbolo | funciona como um cano: a saída de um vira a entrada do próximo.
    """
    prompt = ChatPromptTemplate.from_messages([
        ("system", PROMPT_SISTEMA),
        ("human", PROMPT_USUARIO),
    ])
    llm = ChatGoogleGenerativeAI(
        model=MODELO_LLM,
        temperature=0.1,  # perto de 0 = respostas mais estáveis e menos "criativas"
    )
    return prompt | llm | StrOutputParser()


_chain = None


def responder(pergunta: str) -> dict:
    """Responde uma pergunta e devolve o texto e a lista de fontes usadas."""
    global _chain
    if _chain is None:
        _chain = montar_chain()

    trechos = buscar(pergunta, k=TRECHOS_POR_PERGUNTA)
    data_base = max(t["data_fonte"] for t in trechos) if trechos else "desconhecida"
    resposta = _chain.invoke({
        "pergunta": pergunta,
        "contexto": formatar_contexto(trechos),
        "data_base": data_base,
    })
    fontes = []
    for t in trechos:
        fonte = {"citacao": t["citacao"], "link": t["link"]}
        if fonte not in fontes:  # artigo dividido em partes aparece uma vez só
            fontes.append(fonte)
    return {"resposta": resposta, "fontes": fontes, "data_base": data_base, "trechos": trechos}


def imprimir(resultado: dict) -> None:
    print("\n" + resultado["resposta"])
    print(f"\nFontes consultadas (base de {resultado['data_base']}):")
    for f in resultado["fontes"]:
        print(f"  - {f['citacao']}: {f['link']}")
    print()


def main() -> None:
    if len(sys.argv) > 1:
        imprimir(responder(" ".join(sys.argv[1:])))
        return

    print("Chatbot da Reforma Tributária. Digite sua pergunta (ou 'sair').")
    while True:
        pergunta = input("\nVocê: ").strip()
        if pergunta.lower() in {"sair", "exit", "quit"}:
            break
        if pergunta:
            imprimir(responder(pergunta))


if __name__ == "__main__":
    main()
