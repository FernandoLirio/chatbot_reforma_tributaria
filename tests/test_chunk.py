"""Testes do ingest/chunk.py. Rode com: pytest"""

from ingest.chunk import dividir_artigo, gerar_chunks, link_do_artigo

LEI_DE_EXEMPLO = [
    "LIVRO I",
    "DOS TRIBUTOS",
    "CAPÍTULO I",
    "DISPOSIÇÕES GERAIS",
    "Art. 1º Ficam instituídos:",
    "I - o IBS;",
    "II - a CBS.",
    "CAPÍTULO II-A (Incluído pela Lei Complementar nº 227, de 2026)",
    "(Incluído pela Lei Complementar nº 227, de 2026)",
    "DO COMITÊ GESTOR",
    "Art. 7º-A. O Comitê Gestor terá sede em Brasília.",
    "Seção I",
    "Da Composição",
    "Art. 8. O Comitê é formado por representantes.",
]


def test_um_chunk_por_artigo():
    chunks = gerar_chunks(LEI_DE_EXEMPLO)
    assert [c.artigo for c in chunks] == ["1", "7-A", "8"]


def test_incisos_ficam_junto_do_artigo():
    primeiro = gerar_chunks(LEI_DE_EXEMPLO)[0]
    assert "I - o IBS;" in primeiro.texto
    assert "II - a CBS." in primeiro.texto


def test_metadados_de_estrutura():
    chunks = gerar_chunks(LEI_DE_EXEMPLO)
    assert chunks[0].capitulo == "CAPÍTULO I - DISPOSIÇÕES GERAIS"
    # a anotação "(Incluído...)" é pulada e o nome certo é usado
    assert chunks[1].capitulo == "CAPÍTULO II-A - DO COMITÊ GESTOR"
    assert chunks[1].secao == ""
    assert chunks[2].secao == "Seção I - Da Composição"


def test_novo_capitulo_zera_a_secao():
    linhas = LEI_DE_EXEMPLO + ["CAPÍTULO III", "DO FIM", "Art. 9. Fim."]
    ultimo = gerar_chunks(linhas)[-1]
    assert ultimo.capitulo == "CAPÍTULO III - DO FIM"
    assert ultimo.secao == ""


def test_artigo_longo_e_dividido_repetindo_o_caput():
    caput = "Art. 3º Consideram-se:"
    incisos = [f"{n} - " + "x" * 100 for n in range(1, 11)]
    partes = dividir_artigo([caput] + incisos, maximo=350)
    assert len(partes) > 1
    assert partes[0][0] == caput
    assert all(p[0].startswith("Art. 3º") for p in partes)
    # nenhum inciso se perde nem se repete
    assert sum(len(p) - 1 for p in partes) == len(incisos)


def test_link_aponta_para_o_artigo():
    assert link_do_artigo("7-A").endswith("#art7a")
