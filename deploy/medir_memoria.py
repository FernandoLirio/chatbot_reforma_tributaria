"""Mede quanta memória o bge-m3 ocupa, para saber se cabe no Streamlit Cloud.

O Streamlit Community Cloud dá no máximo ~2,7 GB de memória por app. Este
script carrega o modelo do jeito que ele rodaria lá (na CPU), faz algumas
buscas e mostra o pico de memória.

Rode duas vezes, cada uma num processo novo (para uma medição não "sujar" a outra):
    python -m deploy.medir_memoria --precisao fp32
    python -m deploy.medir_memoria --precisao fp16

fp32 = cada número do modelo ocupa 4 bytes (o jeito normal).
fp16 = 2 bytes, ou seja, metade da memória. A pergunta é se a busca continua
igual. Por isso a segunda execução compara os vetores com os da primeira.
"""
import argparse
import os
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")  # usa o modelo já baixado no PC

import numpy as np
import psutil
import torch
from sentence_transformers import SentenceTransformer

MODELO = "BAAI/bge-m3"
PASTA = Path(__file__).parent / "medicoes"
PERGUNTAS = [
    "O que é a CBS?",
    "Qual a alíquota da CBS em 2026?",
    "Como funciona o cashback para famílias de baixa renda?",
    "Quais tributos serão extintos com a reforma?",
    "Empresas do Simples Nacional pagam IBS?",
]


def memoria_gb() -> float:
    return psutil.Process().memory_info().rss / 1024**3


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--precisao", choices=["fp32", "fp16"], required=True)
    args = parser.parse_args()

    tipo = torch.float16 if args.precisao == "fp16" else torch.float32
    print(f"Memória antes de carregar: {memoria_gb():.2f} GB")
    modelo = SentenceTransformer(MODELO, device="cpu", model_kwargs={"torch_dtype": tipo})
    modelo.max_seq_length = 1024
    print(f"Memória com o modelo carregado ({args.precisao}): {memoria_gb():.2f} GB")

    vetores = modelo.encode(PERGUNTAS, normalize_embeddings=True)
    vetores = np.asarray(vetores, dtype=np.float32)
    print(f"Memória depois de 5 buscas: {memoria_gb():.2f} GB  (limite do Streamlit: ~2,7 GB)")

    PASTA.mkdir(exist_ok=True)
    np.save(PASTA / f"vetores_{args.precisao}.npy", vetores)

    outro = PASTA / ("vetores_fp32.npy" if args.precisao == "fp16" else "vetores_fp16.npy")
    if outro.exists():
        referencia = np.load(outro)
        # Os vetores são normalizados, então o produto escalar é a similaridade
        # do cosseno: 1.0 = idênticos. Acima de 0.999 a busca fica praticamente igual.
        semelhanca = (vetores * referencia).sum(axis=1)
        print("\nSemelhança entre fp32 e fp16 (1.0 = idênticos):")
        for pergunta, s in zip(PERGUNTAS, semelhanca):
            print(f"  {s:.5f}  {pergunta}")


if __name__ == "__main__":
    main()
