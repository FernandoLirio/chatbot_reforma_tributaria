"""
Avaliação do chatbot: roda as perguntas de eval/perguntas.csv e dá uma nota.

Uso (na pasta do projeto, com a .venv ativa e o Docker rodando):
    python -m eval.avaliar --so-busca                         # rápido, não gasta cota do Gemini
    python -m eval.avaliar --descricao "antes do ajuste X"    # completo
    python -m eval.avaliar --modelo gemini-3.5-flash          # completo, com outro modelo respondendo
    python -m eval.comparar                                   # tabela comparando os modelos

Mede quatro coisas (as do PDF do projeto):
    Recuperação  O trecho certo apareceu entre os trechos buscados?        (só código)
    Citação      A resposta cita a fonte certa?                             (só código)
    Correção     A resposta bate com a resposta esperada?                   (Gemini como "juiz")
    Fidelidade   A resposta só afirma o que está nos trechos, sem inventar? (Gemini como "juiz")
Nas perguntas "fora_escopo", o certo é o chatbot dizer que não encontrou.

Cada execução gera um relatório em eval/resultados/ e uma linha em
eval/historico.csv, para comparar o antes e o depois de cada ajuste.
"""

import argparse
import csv
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

PASTA = Path(__file__).parent
PERGUNTAS = PASTA / "perguntas.csv"
RESULTADOS = PASTA / "resultados"
HISTORICO = PASTA / "historico.csv"
# Guarda cada pergunta já avaliada; se a execução parar no meio (ex.: limite
# do Gemini), a próxima continua de onde parou em vez de começar do zero.
# Um arquivo por modelo, para o progresso de um não se misturar com o de outro.
def arquivo_em_andamento(modelo: str) -> Path:
    return RESULTADOS / f"em_andamento_{re.sub(r'[^a-z0-9.]+', '-', modelo.lower())}.jsonl"


# O juiz é SEMPRE o mesmo modelo, qualquer que seja o modelo que responde.
# É como um concurso: se cada candidato tivesse um corretor diferente, a
# diferença nas notas poderia ser do corretor, e não do candidato.
JUIZ_PADRAO = "gemini-3.5-flash-lite"

# O plano gratuito do Gemini limita quantos pedidos por minuto aceitamos fazer.
# Esperamos um pouco entre as chamadas para não estourar o limite.
PAUSA_SEGUNDOS = float(os.getenv("EVAL_PAUSA", "6"))

PROMPT_JUIZ = """Você é um avaliador rigoroso de um chatbot sobre a Reforma Tributária.

Pergunta: {pergunta}

Resposta esperada (gabarito): {esperada}

Trechos que o chatbot recebeu como fonte:
{trechos}

Resposta do chatbot: {resposta}

Avalie e responda SOMENTE com um JSON neste formato:
{{"correta": true ou false, "fiel": true ou false, "comentario": "uma frase"}}

- "correta": a resposta do chatbot contém as informações principais do gabarito, sem contradizê-lo?
  Informações a mais não tornam a resposta errada.
- "fiel": TUDO o que a resposta afirma está apoiado nos trechos? Se afirmar algo que não está nos trechos, é false."""


def cita(texto: str, fonte: str) -> bool:
    """'LC 214/2025, art. 1' aparece no texto, sem confundir com 'art. 10' ou 'art. 1-A'?"""
    return re.search(re.escape(fonte) + r"(?![\d-])", texto, re.IGNORECASE) is not None


def recuperou(trechos: list[dict], fontes: list[str]) -> bool:
    return any(cita(t["citacao"], f) for t in trechos for f in fontes)


def julgar(juiz, linha: dict, resposta: str, trechos: list[dict]) -> dict:
    prompt = PROMPT_JUIZ.format(
        pergunta=linha["pergunta"],
        esperada=linha["resposta_esperada"],
        # O juiz precisa ver os trechos INTEIROS: na 1ª avaliação completa eles
        # eram cortados em 1.500 caracteres e o juiz marcava como "inventado"
        # o que estava no fim do trecho (ex.: art. 127 e art. 26, parte 4).
        trechos="\n\n".join(f"({t['citacao']}) {t['texto']}" for t in trechos),
        resposta=resposta,
    )
    texto = chamar_com_paciencia(lambda: juiz.invoke(prompt).content)
    if isinstance(texto, list):  # alguns modelos devolvem a resposta em partes
        texto = "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in texto)
    achado = re.search(r"\{.*\}", texto, re.DOTALL)
    try:
        return json.loads(achado.group(0)) if achado else {}
    except json.JSONDecodeError:
        return {}


class CotaDiariaEsgotada(Exception):
    """O Gemini gratuito tem um limite de pedidos POR DIA; esperar alguns segundos não resolve."""


def chamar_com_paciencia(funcao, tentativas: int = 4):
    """Chama o Gemini; se ele responder "429 / limite atingido", espera e tenta de novo."""
    for n in range(tentativas):
        try:
            resultado = funcao()
            time.sleep(PAUSA_SEGUNDOS)
            return resultado
        except Exception as erro:  # noqa: BLE001
            mensagem = str(erro)
            if "429" in mensagem and re.search(r"per ?day|PerDay", mensagem, re.IGNORECASE):
                raise CotaDiariaEsgotada(mensagem) from erro
            if "429" in mensagem and n < tentativas - 1:
                espera = 30 * (n + 1)
                print(f"    limite do Gemini atingido, esperando {espera}s...")
                time.sleep(espera)
            elif "429" in mensagem:
                raise CotaDiariaEsgotada(mensagem) from erro
            else:
                raise


def avisar_cota(feitas: int, total: int, erro: Exception, quem: str) -> None:
    print(f"\nA cota do Gemini acabou para {quem} ({feitas} de {total} perguntas avaliadas).")
    # o começo da mensagem do Google diz qual limite estourou (por minuto, por dia...)
    print(f"Mensagem do Google: {str(erro)[:400]}")
    print("O progresso foi salvo. Rode o mesmo comando mais tarde (ou amanhã) que ele continua de onde parou.")
    print("Dica: no .env, defina EVAL_MODELO_JUIZ com outro modelo para dividir a cota.")


def porcentagem(valores: list[bool]) -> str:
    return f"{100 * sum(valores) / len(valores):.0f}%" if valores else "-"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--so-busca", action="store_true", help="mede só a recuperação (não usa o Gemini)")
    parser.add_argument("--descricao", default="", help="o que mudou desde a última avaliação")
    parser.add_argument("--busca", default="vetorial", choices=["hibrida", "vetorial", "palavras"],
                        help="tipo de busca (só com --so-busca), para comparar")
    parser.add_argument("--peso-palavras", type=float, default=None,
                        help="peso da busca por palavras na busca híbrida (ex.: 0.5)")
    parser.add_argument("--modelo", default=None,
                        help="modelo que RESPONDE as perguntas (padrão: GEMINI_MODEL do .env); o juiz não muda")
    parser.add_argument("--minimo-recuperacao", type=float, default=None,
                        help="falha (código de saída 1) se a recuperação ficar abaixo deste %% (ex.: 90). "
                             "Usado no GitHub Actions para barrar mudanças que pioram a busca.")
    args = parser.parse_args()
    if args.modelo:
        # precisa vir antes de importar rag.chain, que lê GEMINI_MODEL ao ser importado
        os.environ["GEMINI_MODEL"] = args.modelo

    import rag.retriever
    from rag.retriever import buscar  # importado aqui: carrega o modelo de embeddings

    if args.peso_palavras is not None:
        rag.retriever.PESO_PALAVRAS = args.peso_palavras
    busca = args.busca if args.so_busca else rag.retriever.MODO_PADRAO
    modo = f"so-busca {busca}" if args.so_busca else f"completo (busca {busca})"
    if busca == "hibrida":
        modo += f" (peso palavras {rag.retriever.PESO_PALAVRAS})"

    with PERGUNTAS.open(encoding="utf-8") as f:
        linhas = list(csv.DictReader(f))

    if not args.so_busca:
        from langchain_google_genai import ChatGoogleGenerativeAI

        from rag.chain import MODELO_LLM, TRECHOS_POR_PERGUNTA, responder
        # O juiz pode usar outro modelo (ex.: um "flash-lite"): cada modelo tem
        # a sua própria cota gratuita, então dividimos o gasto entre dois.
        juiz = ChatGoogleGenerativeAI(model=os.getenv("EVAL_MODELO_JUIZ", JUIZ_PADRAO), temperature=0)
        modo = modo.replace("completo (", f"completo ({MODELO_LLM}, ")
        em_andamento = arquivo_em_andamento(MODELO_LLM)

        def responder_medindo(pergunta: str) -> dict:
            """Responde e anota quantos segundos o modelo levou (sem contar as pausas)."""
            inicio = time.perf_counter()
            saida = responder(pergunta)
            saida["tempo_s"] = round(time.perf_counter() - inicio, 1)
            return saida
    else:
        from rag.chain import TRECHOS_POR_PERGUNTA
        em_andamento = None

    detalhes = []
    feitos = set()
    if em_andamento and em_andamento.exists():
        detalhes = [json.loads(l) for l in em_andamento.read_text(encoding="utf-8").splitlines() if l]
        feitos = {d["id"] for d in detalhes}
        print(f"Continuando de onde parou: {len(feitos)} perguntas já avaliadas.")
    RESULTADOS.mkdir(exist_ok=True)

    for linha in linhas:
        if linha["id"] in feitos:
            continue
        fontes = [f for f in linha["fonte_esperada"].split("|") if f]
        fora = linha["tipo"] == "fora_escopo"
        print(f"[{linha['id']}/{len(linhas)}] {linha['pergunta']}")
        r = {"id": linha["id"], "tipo": linha["tipo"], "pergunta": linha["pergunta"]}

        if args.so_busca:
            trechos = buscar(linha["pergunta"], k=TRECHOS_POR_PERGUNTA, modo=args.busca)
        else:
            try:
                saida = chamar_com_paciencia(lambda: responder_medindo(linha["pergunta"]))
            except CotaDiariaEsgotada as erro:
                avisar_cota(len(detalhes), len(linhas), erro, f"o modelo que responde ({MODELO_LLM})")
                return
            trechos, resposta = saida["trechos"], saida["resposta"]
            r["resposta"] = resposta
            r["tempo_s"] = saida["tempo_s"]

        r["fontes_buscadas"] = " | ".join(t["citacao"] for t in trechos)
        if not fora:
            r["recuperacao"] = recuperou(trechos, fontes)
        if not args.so_busca:
            if fora:
                r["correta"] = "não encontrei" in resposta.lower()
            else:
                r["citacao"] = any(cita(resposta, f) for f in fontes)
                try:
                    nota = julgar(juiz, linha, resposta, trechos)
                except CotaDiariaEsgotada as erro:
                    avisar_cota(len(detalhes), len(linhas), erro, f"o juiz ({os.getenv('EVAL_MODELO_JUIZ', JUIZ_PADRAO)})")
                    return
                r["correta"] = bool(nota.get("correta"))
                r["fiel"] = bool(nota.get("fiel"))
                r["comentario_juiz"] = nota.get("comentario", "")
        detalhes.append(r)
        if not args.so_busca:
            with em_andamento.open("a", encoding="utf-8") as f:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    # ---------- resumo ----------
    def coluna(nome, tipo=None):
        return [d[nome] for d in detalhes if nome in d and (tipo is None or d["tipo"] == tipo)]

    resumo = {"recuperacao": porcentagem(coluna("recuperacao"))}
    if not args.so_busca:
        resumo["citacao"] = porcentagem(coluna("citacao"))
        resumo["correcao"] = porcentagem([d["correta"] for d in detalhes if d["tipo"] != "fora_escopo"])
        resumo["fidelidade"] = porcentagem(coluna("fiel"))
        resumo["fora_escopo"] = porcentagem(coluna("correta", "fora_escopo"))
        tempos = coluna("tempo_s")
        resumo["tempo_medio"] = f"{sum(tempos) / len(tempos):.1f}s" if tempos else "-"

    print("\n===== RESULTADO =====")
    for nome, valor in resumo.items():
        print(f"{nome:>12}: {valor}")
    print("\nPor tipo de pergunta (recuperação):")
    for tipo in sorted({d["tipo"] for d in detalhes} - {"fora_escopo"}):
        print(f"{tipo:>12}: {porcentagem(coluna('recuperacao', tipo))}")
    falhas = [d for d in detalhes if d.get("recuperacao") is False]
    if falhas:
        print("\nPerguntas em que a busca NÃO trouxe a fonte esperada:")
        for d in falhas:
            print(f"  [{d['id']}] {d['pergunta']}")

    # ---------- arquivos ----------
    agora = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    nome_modo = re.sub(r"[^a-z0-9.]+", "-", modo.lower()).strip("-")
    arquivo = RESULTADOS / f"{agora}_{nome_modo}.csv"
    campos = list(dict.fromkeys(c for d in detalhes for c in d))  # todas as colunas, sem repetir
    with arquivo.open("w", newline="", encoding="utf-8") as f:
        escritor = csv.DictWriter(f, fieldnames=campos)
        escritor.writeheader()
        escritor.writerows(detalhes)

    preparar_historico()
    with HISTORICO.open("a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow([agora, modo, args.descricao] + [resumo.get(c, "") for c in COLUNAS_HISTORICO[3:]])
    if em_andamento and em_andamento.exists():
        em_andamento.unlink()  # avaliação completa: o arquivo de progresso não é mais necessário
    print(f"\nDetalhes salvos em {arquivo}")
    print(f"Histórico atualizado em {HISTORICO}")

    escrever_resumo_github(modo, resumo, falhas)
    if args.minimo_recuperacao is not None:
        valores = coluna("recuperacao")
        nota = 100 * sum(valores) / len(valores) if valores else 0
        if nota < args.minimo_recuperacao:
            print(f"\n❌ Recuperação de {nota:.0f}% ficou abaixo do mínimo de {args.minimo_recuperacao:.0f}%.")
            sys.exit(1)  # código diferente de 0 = "falhou" para o GitHub Actions
        print(f"\n✅ Recuperação de {nota:.0f}% (mínimo exigido: {args.minimo_recuperacao:.0f}%).")


COLUNAS_HISTORICO = ["data", "modo", "descricao", "recuperacao", "citacao",
                      "correcao", "fidelidade", "fora_escopo", "tempo_medio"]


def preparar_historico() -> None:
    """Cria o historico.csv, ou acrescenta colunas novas (ex.: tempo_medio) às linhas antigas."""
    if not HISTORICO.exists():
        with HISTORICO.open("w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(COLUNAS_HISTORICO)
        return
    with HISTORICO.open(encoding="utf-8") as f:
        antigas = list(csv.DictReader(f))
        f.seek(0)
        cabecalho = next(csv.reader(f))
    if cabecalho == COLUNAS_HISTORICO:
        return
    with HISTORICO.open("w", newline="", encoding="utf-8") as f:
        escritor = csv.DictWriter(f, fieldnames=COLUNAS_HISTORICO, restval="")
        escritor.writeheader()
        escritor.writerows(antigas)


def escrever_resumo_github(modo: str, resumo: dict, falhas: list[dict]) -> None:
    """No GitHub Actions, mostra o resultado como uma tabela na página da execução.

    O GitHub cria um arquivo e avisa o caminho na variável GITHUB_STEP_SUMMARY;
    o que escrevermos nele (em Markdown) aparece no resumo da execução.
    Fora do GitHub a variável não existe, e a função não faz nada.
    """
    caminho = os.getenv("GITHUB_STEP_SUMMARY")
    if not caminho:
        return
    linhas = [f"### Avaliação: {modo}", "", "| Métrica | Resultado |", "|---|---|"]
    linhas += [f"| {nome} | {valor} |" for nome, valor in resumo.items()]
    if falhas:
        linhas += ["", "**Perguntas em que a busca não trouxe a fonte esperada:**"]
        linhas += [f"- [{d['id']}] {d['pergunta']}" for d in falhas]
    with open(caminho, "a", encoding="utf-8") as f:
        f.write("\n".join(linhas) + "\n")


if __name__ == "__main__":
    main()
