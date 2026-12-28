"""
Gera os embeddings (vetores) de cada chunk e salva tudo no PostgreSQL/pgvector.

Uso (na pasta do projeto, com a .venv ativa e o Docker rodando):
    python -m ingest.embed data/processed/lc214_2025_chunks.jsonl

Pode rodar de novo quantas vezes quiser: chunks que já existem no banco
são atualizados (não ficam duplicados).
"""

import json
import os
import sys
import time
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from pgvector.psycopg import register_vector

# Se o modelo já foi baixado, avisamos às bibliotecas da Hugging Face para
# trabalharem "offline". Sem isso, toda vez que o modelo é carregado elas
# consultam o site para ver se há versão nova, e o site responde com o erro
# 429 (excesso de pedidos) quando isso acontece muitas vezes.
# Precisa vir ANTES de importar o sentence_transformers, que lê essa variável.
_PASTA_DO_MODELO = (
    Path(os.getenv("HF_HOME", Path.home() / ".cache" / "huggingface")) / "hub" / "models--BAAI--bge-m3"
)
if _PASTA_DO_MODELO.exists():
    os.environ.setdefault("HF_HUB_OFFLINE", "1")

from sentence_transformers import SentenceTransformer  # noqa: E402 (import depois do ajuste acima)

from ingest.enriquecer import enriquecer  # noqa: E402

# Modelo de embeddings: gratuito, roda no seu computador e entende português.
# Cada texto vira uma lista de 1024 números.
# Nome no Hugging Face ou uma pasta local. No Cloud Run, EMBED_MODELO aponta para
# a cópia já convertida para fp16 dentro da imagem (deploy/converter_fp16.py).
MODELO = os.getenv("EMBED_MODELO", "BAAI/bge-m3")
DIMENSOES = 1024

# Quantos chunks o modelo processa de uma vez. Se faltar memória, diminua.
LOTE = 16

CRIAR_TABELA = f"""
CREATE TABLE IF NOT EXISTS chunks (
    id          TEXT PRIMARY KEY,
    lei         TEXT NOT NULL,
    artigo      TEXT NOT NULL,
    parte       INTEGER NOT NULL,
    livro       TEXT,
    titulo      TEXT,
    capitulo    TEXT,
    secao       TEXT,
    subsecao    TEXT,
    link        TEXT,
    data_fonte  TEXT,
    citacao     TEXT,
    texto       TEXT NOT NULL,
    embedding   VECTOR({DIMENSOES}) NOT NULL,
    -- versão do texto preparada para busca por palavra-chave (usaremos na semana 2)
    tsv         TSVECTOR GENERATED ALWAYS AS (to_tsvector('portuguese', texto)) STORED
);

-- a coluna "citacao" entrou depois (semana 2); este comando a cria em bancos
-- antigos e preenche as linhas que já existiam
ALTER TABLE chunks ADD COLUMN IF NOT EXISTS citacao TEXT;
UPDATE chunks SET citacao = lei || ', art. ' || artigo WHERE citacao IS NULL;

-- índice que acelera a busca por vetores parecidos
CREATE INDEX IF NOT EXISTS chunks_embedding_idx ON chunks USING hnsw (embedding vector_cosine_ops);
-- índice que acelera a busca por palavras
CREATE INDEX IF NOT EXISTS chunks_tsv_idx ON chunks USING gin (tsv);
"""

INSERIR = """
INSERT INTO chunks (id, lei, artigo, parte, livro, titulo, capitulo, secao, subsecao,
                    link, data_fonte, citacao, texto, embedding)
VALUES (%(id)s, %(lei)s, %(artigo)s, %(parte)s, %(livro)s, %(titulo)s, %(capitulo)s,
        %(secao)s, %(subsecao)s, %(link)s, %(data_fonte)s, %(citacao)s, %(texto)s, %(embedding)s)
ON CONFLICT (id) DO UPDATE SET
    texto = EXCLUDED.texto, embedding = EXCLUDED.embedding,
    livro = EXCLUDED.livro, titulo = EXCLUDED.titulo, capitulo = EXCLUDED.capitulo,
    secao = EXCLUDED.secao, subsecao = EXCLUDED.subsecao,
    link = EXCLUDED.link, data_fonte = EXCLUDED.data_fonte, citacao = EXCLUDED.citacao
"""


def carregar_modelo() -> SentenceTransformer:
    """Carrega o bge-m3. Na primeira vez ele é baixado (cerca de 2 GB) e fica guardado."""
    import torch

    dispositivo = "cuda" if torch.cuda.is_available() else "cpu"
    # EMBED_PRECISAO=fp16 guarda cada número do modelo em 2 bytes em vez de 4.
    # Usamos na versão publicada (Cloud Run): medido
    # em 2026-12-15 com deploy/medir_memoria.py, ficou em ~1,8 GB e com
    # vetores 0,9998 parecidos com os do fp32, então os vetores já salvos
    # no banco (fp32) continuam valendo. No PC, o padrão segue fp32.
    precisao = os.getenv("EMBED_PRECISAO", "fp32")
    tipo = torch.float16 if precisao == "fp16" else torch.float32
    print(f"Carregando o modelo {MODELO} ({precisao}) na "
          f"{'placa de vídeo (GPU)' if dispositivo == 'cuda' else 'CPU'}...")
    modelo = SentenceTransformer(MODELO, device=dispositivo, model_kwargs={"torch_dtype": tipo})
    # Nossos chunks têm no máximo ~1.000 tokens; limitar economiza memória.
    modelo.max_seq_length = 1024
    return modelo


def conectar() -> psycopg.Connection:
    """Conecta ao banco usando o DATABASE_URL do arquivo .env."""
    load_dotenv()
    endereco = os.environ.get("DATABASE_URL", "").strip()
    if not endereco:
        # Sem esta checagem, o psycopg tenta um banco "local" e o erro fica
        # confuso ("No such file or directory"). Melhor dizer o que falta.
        raise RuntimeError(
            "DATABASE_URL está vazio. No PC, confira o .env; no GitHub Actions, o segredo "
            "DATABASE_URL_LEITURA; no Cloud Run, as variáveis do serviço."
        )
    conexao = psycopg.connect(endereco)
    conexao.execute("CREATE EXTENSION IF NOT EXISTS vector")
    register_vector(conexao)  # ensina o psycopg a enviar e receber vetores
    return conexao


def ler_chunks(caminho: Path) -> list[dict]:
    with caminho.open(encoding="utf-8") as f:
        chunks = [json.loads(linha) for linha in f if linha.strip()]
    for c in chunks:  # arquivos gerados antes de existir o campo "citacao"
        c.setdefault("citacao", f"{c['lei']}, art. {c['artigo']}")
    return chunks


def main() -> None:
    if len(sys.argv) != 2:
        print("Uso: python -m ingest.embed <chunks.jsonl>")
        sys.exit(1)

    chunks = [enriquecer(c) for c in ler_chunks(Path(sys.argv[1]))]
    enriquecidos = sum(1 for c in chunks if "[Referências:" in c["texto"])
    print(f"Chunks lidos: {len(chunks)} ({enriquecidos} com referências de tributos acrescentadas)")

    modelo = carregar_modelo()

    inicio = time.time()
    vetores = modelo.encode(
        [c["texto"] for c in chunks],
        batch_size=LOTE,
        normalize_embeddings=True,  # deixa todos os vetores do mesmo "tamanho", para comparar só a direção
        show_progress_bar=True,
    )
    print(f"Embeddings gerados em {time.time() - inicio:.0f} segundos")

    with conectar() as conexao:
        conexao.execute(CRIAR_TABELA)
        with conexao.cursor() as cursor:
            cursor.executemany(INSERIR, [{**c, "embedding": v} for c, v in zip(chunks, vetores)])
        total = conexao.execute("SELECT count(*) FROM chunks").fetchone()[0]
    print(f"Pronto! A tabela 'chunks' tem {total} linhas.")


if __name__ == "__main__":
    main()
