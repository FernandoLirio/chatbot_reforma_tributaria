"""Converte o bge-m3 para meia precisão (fp16) e salva numa pasta.

Usado no Dockerfile, na construção da imagem:
    python deploy/converter_fp16.py /modelo/bge-m3-fp16

Por que isso existe? O bge-m3 é publicado em fp32 (2,3 GB). Para usar em fp16,
o computador lia o arquivo inteiro em fp32 e SÓ DEPOIS convertia: por alguns
segundos, as duas versões ficavam juntas na memória (~3,4 GB) e, somadas ao
resto do app, passavam do limite de 4 GB do Cloud Run. O serviço caía e
reiniciava sem parar, e a página ficava eternamente em "Carregando o modelo".

É como reduzir um livro de letra grande para letra pequena: em vez de cada
visitante fazer isso na hora (e precisar das duas versões na mesa ao mesmo
tempo), fazemos uma vez só, na construção, e guardamos só a versão pequena.
Ao ligar, o app lê direto o arquivo de 1,1 GB: usa menos memória e carrega
mais rápido. Os números são os mesmos que o app já usava (fp16).
"""

import sys
from pathlib import Path

import torch
from sentence_transformers import SentenceTransformer

destino = Path(sys.argv[1])
modelo = SentenceTransformer("BAAI/bge-m3", device="cpu", model_kwargs={"torch_dtype": torch.float16})
modelo.save(str(destino))  # grava no formato safetensors, que é lido direto do disco

tamanho = sum(f.stat().st_size for f in destino.rglob("*") if f.is_file()) / 1024**3
print(f"Modelo em fp16 salvo em {destino} ({tamanho:.2f} GB)")
