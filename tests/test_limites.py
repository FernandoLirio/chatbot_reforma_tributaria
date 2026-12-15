from datetime import date, timedelta

from app.limites import ContadorDiario, erro_de_cota, normalizar_pergunta


def test_normalizar_ignora_acento_maiuscula_e_pontuacao():
    assert normalizar_pergunta("O que é a CBS?") == normalizar_pergunta("  o que e a cbs ")


def test_contador_bloqueia_no_limite():
    contador = ContadorDiario(limite=2)
    contador.registrar()
    assert contador.pode_perguntar()
    contador.registrar()
    assert not contador.pode_perguntar()


def test_contador_zera_quando_o_dia_vira():
    contador = ContadorDiario(limite=1)
    contador.registrar()
    contador.dia = date.today() - timedelta(days=1)  # finge que a contagem é de ontem
    assert contador.pode_perguntar()


def test_reconhece_erro_de_cota():
    assert erro_de_cota(Exception("429 RESOURCE_EXHAUSTED: quota"))
    assert not erro_de_cota(Exception("connection refused"))
