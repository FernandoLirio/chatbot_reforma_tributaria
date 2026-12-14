"""Testes do ingest/chunk_emenda.py. Rode com: pytest"""

from ingest.chunk_emenda import gerar_chunks, separar

EMENDA_DE_EXEMPLO = [
    "EMENDA CONSTITUCIONAL Nº 132",
    "Art. 1º A Constituição Federal passa a vigorar com as seguintes alterações:",
    '"Art. 43..........................................',
    "§ 4º Critérios de sustentabilidade ambiental.\" (NR)",
    "Art. 156-A. Lei complementar instituirá imposto sobre bens e serviços.",
    "§ 1º O imposto será informado pelo princípio da neutralidade.",
    "Art. 2º O Ato das Disposições Constitucionais Transitórias passa a vigorar com as seguintes alterações:",
    '"Art. 125. Em 2026, o imposto será cobrado à alíquota de 0,1%."',
    "Art. 3º A Constituição Federal passa a vigorar com as seguintes alterações: Vigência",
    '"Art. 156-A...........................',
    "IX - não integrará sua própria base de cálculo.\" (NR)",
    "Art. 4º Fica criada a Cesta Básica Nacional de Alimentos.",
    "Brasília, em 20 de dezembro de 2023",
    "Deputado FULANO Presidente",
]


def test_separa_artigos_da_emenda_e_da_constituicao():
    blocos = separar(EMENDA_DE_EXEMPLO)
    assert [(b["origem"], b["artigo"]) for b in blocos] == [
        ("CF/1988", "43"), ("CF/1988", "156-A"), ("ADCT", "125"),
        ("CF/1988", "156-A"), ("EC 132/2023", "4"),
    ]


def test_limpa_pontilhado_aspas_e_nr():
    blocos = separar(EMENDA_DE_EXEMPLO)
    assert blocos[0]["linhas"] == ["Art. 43", "§ 4º Critérios de sustentabilidade ambiental."]


def test_para_nas_assinaturas():
    ultimo = separar(EMENDA_DE_EXEMPLO)[-1]
    assert not any("Deputado" in linha for linha in ultimo["linhas"])


def test_citacao_e_vigencia():
    chunks = gerar_chunks(separar(EMENDA_DE_EXEMPLO))
    assert chunks[1].citacao == "CF/1988, art. 156-A, na redação da EC 132/2023"
    assert chunks[2].citacao.startswith("ADCT, art. 125")
    assert chunks[3].citacao.endswith("vigência a partir de 2027")
    assert chunks[4].citacao == "EC 132/2023, art. 4, vigência a partir de 2033"
    assert len({c.id for c in chunks}) == len(chunks)  # ids sem repetição
