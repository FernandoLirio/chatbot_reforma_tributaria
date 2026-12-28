"""Copia os trechos do banco local (Docker) para o Neon, sem recalcular os embeddings.

Uso (na pasta do projeto, com a .venv ativa e o Docker ligado):
    python -m deploy.copiar_para_neon

Por que existe? Gerar os embeddings leva ~12 minutos na CPU. Eles já estão
prontos no banco local, então basta copiar as linhas (texto + vetor) para o
Neon, o que leva segundos. É como fotocopiar um caderno já escrito em vez de
escrever tudo de novo à mão.

O endereço do Neon é pedido com o getpass, que NÃO mostra o que você cola
(diferente do Read-Host do PowerShell). Use o usuário DONO do banco: o
app_leitura só pode ler, e o Neon recusaria a gravação.
"""

import getpass

import psycopg
from pgvector.psycopg import register_vector

from ingest.embed import CRIAR_TABELA, INSERIR, conectar

COLUNAS = ("id, lei, artigo, parte, livro, titulo, capitulo, secao, subsecao, "
           "link, data_fonte, citacao, texto, embedding")


def main() -> None:
    destino = getpass.getpass("Endereço do Neon (usuário dono; nada aparece enquanto cola): ").strip()
    destino = destino.replace("-pooler", "")  # o endereço "pooler" atrapalha a criação da tabela
    if not destino.startswith("postgres"):
        raise SystemExit("Isso não parece um endereço do PostgreSQL. Nada foi copiado.")
    if "app_leitura" in destino:
        raise SystemExit("Esse é o usuário só-leitura (app_leitura). Use o usuário dono do banco.")

    with conectar() as local:  # o banco do Docker, pelo DATABASE_URL do .env
        linhas = local.execute(f"SELECT {COLUNAS} FROM chunks").fetchall()
    nomes = [c.strip() for c in COLUNAS.split(",")]
    registros = [dict(zip(nomes, linha)) for linha in linhas]
    print(f"Trechos no banco local: {len(registros)}")

    with psycopg.connect(destino) as neon:
        register_vector(neon)
        antes = neon.execute("SELECT count(*) FROM chunks").fetchone()[0]
        neon.execute(CRIAR_TABELA)  # não muda nada se a tabela já existe
        with neon.cursor() as cursor:
            cursor.executemany(INSERIR, registros)  # insere os novos e atualiza os que já existiam
        depois = neon.execute("SELECT count(*) FROM chunks").fetchone()[0]
    print(f"Neon: {antes} trechos antes, {depois} agora.")


if __name__ == "__main__":
    main()
