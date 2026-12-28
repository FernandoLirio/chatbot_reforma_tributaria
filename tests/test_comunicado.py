"""Testes da leitura do comunicado (ingest/comunicado.py) com um HTML pequeno de exemplo."""

from ingest.comunicado import gerar_chunks, extrair_linhas

HTML = """<html><body><nav>Menu Início Notícias</nav><div><div>
<p>Em cumprimento ao Acordo de Composição Judicial homologado no STF, informamos:</p>
<p>1. O início da cobrança da CBS e do IBS será em 1º de março de 2027.</p>
<p>2. Até 28/02/2027 continua a cobrança de PIS/Cofins.</p>
<p>3.1. O cronograma está mantido.</p>
<p>PERGUNTAS E RESPOSTAS</p>
<p>CASHBACK</p>
<p>Pergunta: como fica o <em>cashback</em>?</p>
<p>Resposta: vale para compras a partir de março de 2027.</p>
<p>Continua a resposta em outro parágrafo.</p>
<p>A. DOCUMENTOS FISCAIS</p>
<p>Pergunta: preciso emitir nota?</p>
<p>Resposta: sim.</p>
</div></div><footer>Rodapé</footer></body></html>""" + " " * 5000


def test_informes_e_perguntas(tmp_path):
    arquivo = tmp_path / "comunicado.html"
    arquivo.write_text(HTML, encoding="utf-8")
    chunks = gerar_chunks(extrair_linhas(arquivo))

    citacoes = [c.citacao for c in chunks]
    assert citacoes == [
        "Comunicado RFB/CGIBS de 23/12/2026, item 1",
        "Comunicado RFB/CGIBS de 23/12/2026, item 2",
        "Comunicado RFB/CGIBS de 23/12/2026, item 3.1",
        "Comunicado RFB/CGIBS de 23/12/2026, pergunta 1",
        "Comunicado RFB/CGIBS de 23/12/2026, pergunta 2",
    ]
    # cada informe leva a frase de abertura, que explica a origem (o acordo no STF)
    assert "Acordo de Composição Judicial" in chunks[0].texto
    # palavra em itálico no meio da frase é juntada de volta, e a resposta em 2 parágrafos fica junta
    cashback = chunks[3].texto
    assert "como fica o cashback?" in cashback
    assert "Continua a resposta" in cashback
    assert chunks[3].titulo == "Perguntas e Respostas > CASHBACK"
    assert "Menu" not in " ".join(c.texto for c in chunks)
