"""Tela do chatbot (Streamlit).

Para rodar no seu PC (com a .venv ativa e o Docker ligado):
    streamlit run app/streamlit_app.py

O navegador abre sozinho em http://localhost:8501.

Como o Streamlit funciona, em uma frase: a cada clique ou pergunta, ele roda
este arquivo INTEIRO de novo, de cima para baixo. Por isso:
  - o que precisa durar entre uma execução e outra (o histórico da conversa)
    fica em st.session_state, uma "gaveta" de cada visitante;
  - o que é caro e igual para todos (o modelo bge-m3, as respostas já dadas)
    fica em cache, com @st.cache_resource e @st.cache_data.
"""

import logging
import os
import sys
from pathlib import Path

# O Streamlit roda este arquivo a partir da pasta app/. Esta linha avisa ao
# Python que a pasta do projeto também tem código nosso (rag/, ingest/).
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import streamlit as st  # noqa: E402

# Segredos (endereço do banco, chave do Gemini...). No Streamlit Cloud eles
# ficam na tela "Secrets"; no PC, no arquivo .streamlit/secrets.toml (fora do
# Git!). Copiamos para as variáveis de ambiente porque é de lá que o resto do
# código (rag/, ingest/) lê. setdefault = uma variável já definida no terminal
# continua valendo, como no teste com o Neon.
try:
    for _nome, _valor in st.secrets.items():
        if isinstance(_valor, str):
            os.environ.setdefault(_nome, _valor)
except Exception:  # noqa: BLE001 — sem secrets.toml no PC, seguimos com o .env
    pass

from app.limites import (  # noqa: E402
    TAMANHO_MAXIMO_PERGUNTA,
    ContadorDiario,
    erro_de_cota,
    normalizar_pergunta,
)

# Limites configuráveis pelo .env (no PC) ou pelos "Secrets" (no Streamlit Cloud)
LIMITE_POR_VISITANTE = int(os.getenv("LIMITE_POR_VISITANTE", "10"))
LIMITE_DIARIO = int(os.getenv("LIMITE_DIARIO", "400"))

EXEMPLOS = [
    "O que são o IBS e a CBS?",
    "Qual a alíquota da CBS em 2026?",
    "Como vai funcionar o cashback?",
    "Quais tributos serão extintos?",
]

AVISO = (
    "Projeto educacional e de portfólio. As respostas são geradas por IA a partir "
    "do texto da LC 214/2025, da EC 132/2023 e de material da Fazenda, e podem conter "
    "erros. **Não substitui a orientação de um contador ou advogado.** Confira sempre "
    "o artigo citado no link da fonte."
)


# ---------------------------------------------------------------- caches ----

@st.cache_resource(show_spinner="Carregando o modelo de busca (só na primeira vez)...")
def preparar_rag():
    """Carrega o bge-m3 e a chain UMA vez para o app todo (não por visitante)."""
    from rag import chain, retriever

    retriever._obter_modelo()  # força o carregamento agora, e não na 1ª pergunta
    return chain


@st.cache_resource
def contador_do_dia() -> ContadorDiario:
    """Um único contador compartilhado por todos os visitantes."""
    return ContadorDiario(LIMITE_DIARIO)


@st.cache_data(ttl=7 * 24 * 3600, max_entries=500, show_spinner=False)
def responder_com_cache(pergunta_normalizada: str, _pergunta_original: str) -> dict:
    """Pergunta repetida (mesma forma normalizada) não vai de novo ao Gemini.

    O Streamlit usa os argumentos como "etiqueta" do cache. Argumentos cujo
    nome começa com _ ficam FORA da etiqueta: assim "O que é a CBS?" e
    "o que e a cbs" caem na mesma gaveta, mas o modelo recebe a pergunta
    do jeito que a pessoa escreveu.
    """
    chain = preparar_rag()
    resultado = chain.responder(_pergunta_original)
    contador_do_dia().registrar()  # só conta quando foi de fato ao Gemini
    # Guardamos só o necessário: os trechos completos ocupariam memória à toa.
    return {k: resultado[k] for k in ("resposta", "fontes", "data_base")}


# ------------------------------------------------------------------ tela ----

def mostrar_fontes(resultado: dict) -> None:
    if not resultado.get("fontes"):
        return
    with st.expander(f"Fontes consultadas (base de {resultado['data_base']})"):
        for fonte in resultado["fontes"]:
            st.markdown(f"- [{fonte['citacao']}]({fonte['link']})")


def responder(pergunta: str) -> dict:
    """Aplica as regras de proteção e devolve a resposta (ou um aviso)."""
    if len(pergunta) > TAMANHO_MAXIMO_PERGUNTA:
        return {"resposta": f"Sua pergunta é muito longa. Tente resumir em até "
                            f"{TAMANHO_MAXIMO_PERGUNTA} caracteres."}
    if st.session_state.perguntas_feitas >= LIMITE_POR_VISITANTE:
        return {"resposta": f"Você chegou ao limite de {LIMITE_POR_VISITANTE} perguntas "
                            "desta demonstração. Obrigado por testar! Volte amanhã."}

    chave = normalizar_pergunta(pergunta)
    ja_respondida = chave in st.session_state.get("_chaves_vistas", set())
    if not ja_respondida and not contador_do_dia().pode_perguntar():
        return {"resposta": "O chatbot atingiu o limite de perguntas de hoje (ele usa a "
                            "cota gratuita do Gemini). Volte amanhã, por favor!"}
    try:
        resultado = responder_com_cache(chave, pergunta)
    except Exception as erro:  # noqa: BLE001 — o visitante não deve ver um erro técnico
        if erro_de_cota(erro):
            return {"resposta": "A cota gratuita do Gemini acabou por agora. "
                                "Tente de novo daqui a pouco ou amanhã."}
        # O visitante vê uma mensagem simples, mas o erro completo vai para o
        # log (Manage app, no Streamlit Cloud), senão não teríamos como investigar.
        logging.exception("Erro ao responder a pergunta: %r", pergunta)
        return {"resposta": "Algo deu errado ao gerar a resposta. Tente de novo em instantes."}
    st.session_state.perguntas_feitas += 1
    return resultado


def main() -> None:
    st.set_page_config(page_title="Chatbot da Reforma Tributária", page_icon="📚")

    with st.sidebar:
        st.header("Sobre")
        st.markdown(AVISO)
        st.markdown(
            "**Fontes:** LC 214/2025 (texto compilado do Planalto), EC 132/2023 e "
            "Perguntas e Respostas da Fazenda (2023, anterior à lei final)."
        )
        st.caption("Como funciona: a pergunta busca os artigos mais parecidos "
                   "(embeddings bge-m3 + pgvector) e o Gemini responde só com base neles.")

    st.title("📚 Chatbot da Reforma Tributária")
    st.caption("Pergunte sobre IBS, CBS e Imposto Seletivo. As respostas citam os artigos da lei.")

    preparar_rag()

    st.session_state.setdefault("historico", [])
    st.session_state.setdefault("perguntas_feitas", 0)

    # Mostra a conversa até aqui (lembre: o arquivo roda inteiro a cada pergunta)
    for mensagem in st.session_state.historico:
        with st.chat_message(mensagem["papel"]):
            st.markdown(mensagem["conteudo"]["resposta"] if mensagem["papel"] == "assistant"
                        else mensagem["conteudo"])
            if mensagem["papel"] == "assistant":
                mostrar_fontes(mensagem["conteudo"])

    # Botões de exemplo, só enquanto a conversa está vazia
    pergunta = None
    if not st.session_state.historico:
        st.markdown("**Experimente:**")
        colunas = st.columns(2)
        for i, exemplo in enumerate(EXEMPLOS):
            if colunas[i % 2].button(exemplo, width="stretch"):
                pergunta = exemplo

    digitada = st.chat_input("Digite sua pergunta sobre a reforma tributária")
    pergunta = digitada or pergunta
    if not pergunta:
        return

    with st.chat_message("user"):
        st.markdown(pergunta)
    with st.chat_message("assistant"):
        with st.spinner("Consultando a lei..."):
            resultado = responder(pergunta)
        st.markdown(resultado["resposta"])
        mostrar_fontes(resultado)

    st.session_state.historico.append({"papel": "user", "conteudo": pergunta})
    st.session_state.historico.append({"papel": "assistant", "conteudo": resultado})
    st.session_state.setdefault("_chaves_vistas", set()).add(normalizar_pergunta(pergunta))


main()
