# 📚 Chatbot da Reforma Tributária (RAG)

Chatbot que responde perguntas sobre a Reforma Tributária do consumo no Brasil (IBS, CBS e Imposto Seletivo) **com base no texto da lei**, citando o artigo de cada afirmação e com link para a fonte oficial.

**👉 Teste online:** https://chatbot-reforma-pbf4lswkrq-uk.a.run.app/

> ⚠️ **Projeto educacional e de portfólio.** As respostas são geradas por IA e podem conter erros. Não substitui a orientação de um contador ou advogado. Confira sempre o artigo citado.

---

## Como funciona

O chatbot usa **RAG** (*Retrieval-Augmented Generation*, ou geração aumentada por busca). Em vez de confiar no que o modelo de IA "lembra", ele primeiro **busca os artigos da lei** mais relevantes e só depois pede ao modelo que responda **usando apenas esses trechos**.

```
Pergunta ─► embedding (bge-m3) ─► busca no PostgreSQL/pgvector ─► 6 trechos mais parecidos
                                                                        │
            Resposta com citações ◄── Gemini (só pode usar os trechos) ◄┘
```

1. **Ingestão:** os textos oficiais são baixados, limpos (trechos revogados e riscados são removidos) e cortados **por artigo**. Cada trecho guarda livro, título, capítulo e seção, a citação pronta ("LC 214/2025, art. 346") e o link direto para o artigo no Planalto.
2. **Embeddings:** cada trecho vira um vetor de 1.024 números com o modelo **bge-m3** (multilíngue, roda localmente, sem custo).
3. **Busca:** a pergunta também vira vetor, e o PostgreSQL com **pgvector** (índice HNSW) devolve os trechos de significado mais próximo. Se a pergunta citar um artigo ("o que diz o art. 5º?"), ele entra direto.
4. **Resposta:** o **Gemini** recebe a pergunta e os trechos, com regras rígidas: responder só com base neles, citar a fonte de cada afirmação e dizer "Não encontrei essa informação" quando não houver base.

## Fontes

| Fonte | Versão |
|---|---|
| [LC 214/2025](https://www.planalto.gov.br/ccivil_03/leis/lcp/lcp214compilado.htm) (texto compilado) | baixado em 11/12/2026, com as alterações da LC 227/2026 |
| [EC 132/2023](https://www.planalto.gov.br/ccivil_03/constituicao/emendas/emc/emc132.htm) | texto original, incluindo os artigos da Constituição e do ADCT alterados |
| [Perguntas e Respostas do Ministério da Fazenda](https://www.gov.br/fazenda/pt-br/acesso-a-informacao/acoes-e-programas/reforma-tributaria/arquivos/perguntas-e-respostas-reforma-tributaria_.pdf) | ago/2023 (anterior à lei final; usado só para explicar conceitos, e a lei tem prioridade) |

Ao todo são **773 trechos**.

## Avaliação

Criei um conjunto de **31 perguntas de teste** (definições, cronograma da transição, casos práticos e 3 perguntas fora do tema), cada uma com a fonte esperada. O script `eval/avaliar.py` mede:

| Métrica | O que mede | Resultado |
|---|---|---|
| Recuperação | a busca trouxe o artigo certo? | **96%** |
| Citação | a resposta citou o artigo certo? | **96%** |
| Correção | a resposta está certa? (avaliada por um LLM "juiz") | **96%** |
| Fidelidade | tudo o que a resposta afirma está nos trechos? | **100%** |
| Fora do escopo | recusou perguntas fora do tema (IR, IPVA, futebol)? | **100%** |

A avaliação roda sozinha no **GitHub Actions** a cada push: se a recuperação cair abaixo de 90%, o teste fica vermelho e eu fico sabendo antes de publicar.

### Comparação entre modelos

Mesmas 31 perguntas, mesma busca e **o mesmo juiz** (Flash-Lite) para os dois, para a diferença vir do modelo que responde, e não de quem corrige:

| Modelo que responde | Recuperação | Citação | Correção | Fidelidade | Fora do escopo | Tempo médio por resposta |
|---|---|---|---|---|---|---|
| **Gemini 3.5 Flash-Lite** (usado no app) | 96% | 96% | 96% | 100% | 100% | **2,8 s** |
| Gemini 3.5 Flash | 96% | 96% | 100% | 100% | 100% | 30,9 s |

O Flash acertou uma pergunta a mais (a do início da cobrança da CBS, porque também explica o que muda em 2027), mas foi **11 vezes mais lento**. Num chatbot, esperar meio minuto por resposta afasta quem está testando, e o Flash ainda tem bem menos uso gratuito por dia. Por isso o app continua com o Flash-Lite. Para repetir: `python -m eval.avaliar --modelo <nome>` e depois `python -m eval.comparar`.

### Um achado: a busca híbrida foi pior

Muitos tutoriais recomendam combinar busca por significado com busca por palavras-chave (busca híbrida). Medi as duas formas aqui, só a etapa de busca, nas 28 perguntas dentro do tema:

| Tipo de busca | Recuperação |
|---|---|
| Só palavras-chave | 21% |
| Híbrida (pesos iguais) | 82% |
| Híbrida (peso 0,25 para palavras) | 89% |
| **Só por significado (vetorial)** | **96%** |

O texto jurídico quase nunca usa as mesmas palavras de quem pergunta. A lei diz "fica instituída a contribuição", e a pessoa pergunta "o que é a CBS?". Por isso a busca por palavras atrapalhava mais do que ajudava, e o padrão do projeto passou a ser a busca vetorial. **Medir antes de decidir** foi a principal lição do projeto.

### Limitações conhecidas

- Pergunta "Quando a CBS começa a ser cobrada de verdade?": com o Flash-Lite, o chatbot responde 2026 (alíquota de teste de 0,9%), sem mencionar que esse valor é compensável (art. 348). Na prática, a cobrança efetiva começa em 2027. O Flash fala de 2027, mas também não cita o art. 348.
- Pergunta sobre o Simples Nacional: a busca não encontra o art. 41 da LC 214, e a resposta se apoia no material da Fazenda de 2023.
- A base é uma "foto" da legislação na data indicada. Mudanças posteriores exigem reprocessar os textos.

## Tecnologias

- **Python**, **LangChain** (`langchain-core`, `langchain-google-genai`)
- **PostgreSQL + pgvector**: Docker no desenvolvimento, [Neon](https://neon.com) (plano gratuito) na versão publicada, com usuário só leitura
- **bge-m3** via `sentence-transformers` (em meia precisão, fp16, na nuvem, para caber em ~1,8 GB de memória)
- **Gemini 3.5 Flash-Lite** (plano gratuito)
- **Streamlit** (interface), **FastAPI** (API) e **Google Cloud Run** (hospedagem, container Docker que acorda sozinho a cada visita)
- **pytest** (testes) e avaliação própria com LLM-como-juiz

Custo total do projeto: **R$ 0**.

### Proteções da versão pública

- Limite de perguntas por visitante e por dia, para proteger a cota gratuita do Gemini
- Cache de respostas: perguntas repetidas não gastam cota
- Banco acessado por um usuário que **só pode ler** (apagar ou alterar é recusado)
- Nenhuma chave ou senha no repositório (`.env` e `.streamlit/secrets.toml` ficam no `.gitignore`)

## Estrutura

```
ingest/   extração, divisão por artigo, enriquecimento e embeddings
rag/      busca (retriever.py), prompts e a chain com o Gemini
app/      interface em Streamlit e regras de limite
api/      API em FastAPI, para outros sistemas usarem o chatbot
eval/     perguntas de teste, script de avaliação e histórico das medições
deploy/   medição de memória para a hospedagem
tests/    testes automatizados (pytest)
```

## Como rodar no seu computador

Pré-requisitos: Python 3.12+, Docker e uma chave gratuita do Gemini ([Google AI Studio](https://aistudio.google.com/apikey)).

```bash
git clone https://github.com/FernandoLirio/chatbot_reforma_tributaria.git
cd chatbot_reforma_tributaria
python -m venv .venv
# Windows: .venv\Scripts\activate    |    Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env        # preencha GOOGLE_API_KEY e uma senha para o banco
docker compose up -d        # sobe o PostgreSQL com pgvector
```

Baixe os textos das [fontes](#fontes) para `data/raw/` e gere a base:

```bash
python -m ingest.extract data/raw/lc214_2025_compilado.html data/processed/lc214_2025.txt
python -m ingest.chunk data/processed/lc214_2025.txt data/processed/lc214_2025_chunks.jsonl
python -m ingest.embed data/processed/lc214_2025_chunks.jsonl
# (o mesmo para a EC 132 com ingest.chunk_emenda e para o PDF da Fazenda com ingest.faq_pdf)
```

E então:

```bash
python -m rag.chain "Qual a alíquota da CBS em 2026?"   # no terminal
streamlit run app/streamlit_app.py                       # interface no navegador
uvicorn api.main:app --reload                             # API em http://127.0.0.1:8000/docs
pytest                                                    # testes
python -m eval.avaliar --so-busca                         # avaliação da busca (sem gastar cota)
```

## API

O mesmo chatbot, sem a tela, para outros sistemas usarem. Cada chamada precisa de uma chave de acesso no cabeçalho `X-API-Key`. A documentação interativa fica em `/docs`.

```bash
curl -X POST https://SEU-ENDERECO/perguntar \
  -H "X-API-Key: sua-chave" -H "Content-Type: application/json" \
  -d '{"pergunta": "O que é o split payment?"}'
```

Resposta:

```json
{
  "resposta": "O split payment é ... (LC 214/2025, art. 31)",
  "fontes": [{"citacao": "LC 214/2025, art. 31", "link": "https://www.planalto.gov.br/..."}],
  "data_base": "2025-01-16",
  "do_cache": false
}
```

Para receber só os artigos, sem resposta escrita e **sem gastar cota do Gemini**, use `/buscar` (`quantidade` é opcional, de 1 a 10):

```bash
curl -X POST https://SEU-ENDERECO/buscar \
  -H "X-API-Key: sua-chave" -H "Content-Type: application/json" \
  -d '{"pergunta": "crédito nas compras", "quantidade": 3}'
```

A chave fica sempre no servidor de quem chama, nunca no JavaScript da página: no navegador, qualquer visitante consegue vê-la.

| Código | Quando |
|---|---|
| 200 | deu certo |
| 401 | chave ausente ou inválida |
| 422 | pergunta vazia ou com mais de 500 caracteres |
| 429 | a chave (ou a API) atingiu o limite de perguntas do dia |
| 503 | a cota gratuita do Gemini acabou por hoje |
| 500 | erro interno (fica registrado nos logs) |

## Próximos passos

- Simulador de preço usando a [calculadora oficial da Receita Federal](https://github.com/ReceitaFederal/calculadora-rtc-regime-regular): quanto de IBS/CBS incide sobre um produto e quanto repassar ao consumidor
- Incluir mais normas e regulamentações conforme forem publicadas

---

Feito por [Fernando Lirio](https://github.com/FernandoLirio) como projeto de aprendizado em IA aplicada.
