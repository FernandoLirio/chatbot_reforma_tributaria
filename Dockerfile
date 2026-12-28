# Receita do container do chatbot, usada pelo Google Cloud Run.
#
# Um container é como uma "marmita" pronta: leva o Python, as bibliotecas,
# o nosso código e até o modelo bge-m3. Onde for aberta, funciona igual.

FROM python:3.12-slim

# Pasta onde o modelo de embeddings fica guardado dentro do container.
# O ingest/embed.py vê que o modelo já está aqui e trabalha "offline".
ENV HF_HOME=/modelo \
    PYTHONUNBUFFERED=1 \
    EMBED_PRECISAO=fp16

WORKDIR /app

# 1º as bibliotecas (mudam pouco): o Docker reaproveita esta etapa enquanto o
# requirements.txt não mudar, e as próximas construções ficam bem mais rápidas.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 2º o modelo, baixado e convertido para fp16 UMA vez na construção (veja
# deploy/converter_fp16.py). Guardamos só a versão fp16 (1,1 GB) e apagamos a
# original (2,3 GB): o app carrega direto a versão menor, sem estourar a memória.
COPY deploy/converter_fp16.py deploy/
RUN python deploy/converter_fp16.py /modelo/bge-m3-fp16 && rm -rf /modelo/hub /modelo/xet
ENV EMBED_MODELO=/modelo/bge-m3-fp16 \
    HF_HUB_OFFLINE=1

# 3º o nosso código (muda sempre, por isso vem por último)
COPY . .

# O Cloud Run avisa em qual porta o app deve atender pela variável PORT (8080).
# A MESMA imagem serve dois serviços: com SERVICO=api, liga a API (FastAPI);
# sem nada, liga o chat (Streamlit). Como uma cozinha com dois balcões.
CMD if [ "$SERVICO" = "api" ]; then \
        exec uvicorn api.main:app --host 0.0.0.0 --port ${PORT:-8080}; \
    else \
        exec streamlit run app/streamlit_app.py \
            --server.port=${PORT:-8080} \
            --server.address=0.0.0.0 \
            --server.headless=true \
            --browser.gatherUsageStats=false; \
    fi
