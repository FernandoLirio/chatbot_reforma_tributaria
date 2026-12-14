"""
Enriquecimento dos chunks: acrescenta o "nome popular" dos tributos que a lei
cita só pelo número do artigo da Constituição.

Exemplo: o ADCT, art. 129 diz "Ficam extintos, a partir de 2033, os impostos
previstos nos arts. 155, II, e 156, III". Quem lê não sabe que isso é o ICMS
e o ISS, nem o Gemini (que só pode usar o que está nos trechos), nem a busca
(quem pergunta escreve "ICMS", não "155, II"). Acrescentamos ao texto:

    [Referências: art. 155, II da CF = ICMS; art. 156, III da CF = ISS]
"""

import re

# Artigo da Constituição -> tributo
REFERENCIAS = [
    (r"\b153, IV\b", "art. 153, IV da CF = IPI (Imposto sobre Produtos Industrializados)"),
    (r"\b153, VIII\b", "art. 153, VIII da CF = Imposto Seletivo"),
    (r"\b155, II\b", "art. 155, II da CF = ICMS (imposto estadual sobre mercadorias e serviços)"),
    (r"\b156, III\b", "art. 156, III da CF = ISS (imposto municipal sobre serviços)"),
    (r"\b156-A\b", "art. 156-A da CF = IBS (Imposto sobre Bens e Serviços)"),
    (r"\b195, V\b", "art. 195, V da CF = CBS (Contribuição Social sobre Bens e Serviços)"),
    (r"\b195, I, [\"“]?b\b", "art. 195, I, b da CF = Cofins (contribuição sobre receita ou faturamento)"),
    (r"\bart(?:s)?\.[^.]{0,40}\b239\b", "art. 239 da CF = PIS/Pasep"),
]


def enriquecer(chunk: dict) -> dict:
    """Devolve o chunk com a linha de referências no fim do texto (se houver alguma)."""
    # Só faz sentido onde a Constituição é citada; na LC 214, "art. 155, II"
    # pode ser um artigo da própria lei complementar.
    if "Constituição" not in chunk["texto"] and not chunk["id"].startswith("ec132"):
        return chunk
    achados = [nome for padrao, nome in REFERENCIAS if re.search(padrao, chunk["texto"])]
    if not achados or "[Referências:" in chunk["texto"]:
        return chunk
    return {**chunk, "texto": chunk["texto"] + "\n[Referências: " + "; ".join(achados) + "]"}
