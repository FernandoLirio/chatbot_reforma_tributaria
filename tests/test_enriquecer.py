"""Testes do ingest/enriquecer.py. Rode com: pytest"""

from ingest.enriquecer import enriquecer


def test_acrescenta_nome_dos_tributos():
    chunk = {"id": "ec132_2023-a2-adct-129-p1",
             "texto": "Art. 129. Ficam extintos os impostos previstos nos arts. 155, II, e 156, III, da Constituição Federal."}
    texto = enriquecer(chunk)["texto"]
    assert "ICMS" in texto and "ISS" in texto


def test_nao_mexe_quando_nao_cita_a_constituicao():
    chunk = {"id": "lc214_2025-art-10-p1", "texto": "Art. 10. Aplica-se o disposto no art. 155, II, desta Lei."}
    assert enriquecer(chunk) == chunk


def test_nao_duplica_se_rodar_duas_vezes():
    chunk = {"id": "ec132_2023-art-22-p1", "texto": "Revogam-se o art. 195, I, b, da Constituição Federal."}
    uma_vez = enriquecer(chunk)
    assert enriquecer(uma_vez) == uma_vez
