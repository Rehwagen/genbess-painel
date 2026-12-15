"""Palavras negativas por campanha (seção 6 do plano).

Regras de potência:
- venda: nenhuma potência de 20 a 10.000 kVA é bloqueada;
- locação: bloqueia abaixo de 40 kVA;
- nada acima de 1.000 kVA é bloqueado, nem na venda nem na locação.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import catalogo as c


@dataclass
class Veredito:
    bloquear: bool
    motivo: str = ""
    avaliar: bool = False  # sugestão para a pessoa decidir


def _contem(termo_norm: str, palavra: str) -> bool:
    return f" {palavra} " in f" {termo_norm} "


def verificar_termo(termo: str, campanha: str) -> Veredito:
    t = c.normalizar(termo)

    for p in c.NEGATIVAS_OBRIGATORIAS:
        if _contem(t, p):
            return Veredito(True, f"palavra obrigatória bloqueada: '{p}'")
    for p in c.NEGATIVAS_GERAIS:
        if _contem(t, p):
            return Veredito(True, f"palavra geral bloqueada: '{p}'")

    if campanha in c.CAMPANHAS_DE_VENDA:
        for p in c.NEGATIVAS_SO_VENDA:
            if _contem(t, p):
                return Veredito(True, f"'{p}' vai para a campanha de locação")

    kva = c.potencia_kva(termo)
    if campanha == "locacao":
        for p in c.NEGATIVAS_SO_LOCACAO:
            if _contem(t, p):
                return Veredito(True, f"'{p}' não é busca de locação")
        if kva is not None and kva < c.LOCACAO_KVA_MIN:
            return Veredito(True, f"locação só a partir de {c.LOCACAO_KVA_MIN} kVA ({kva:g} kVA)")

    for p in c.NEGATIVAS_AVALIAR:
        if _contem(t, p):
            return Veredito(False, f"contém '{p}': avaliar se vale bloquear", avaliar=True)

    return Veredito(False)


def lista_negativa_da_campanha(campanha: str) -> list[str]:
    """Lista completa de negativas que deve existir em cada campanha."""
    lista = list(c.NEGATIVAS_OBRIGATORIAS) + list(c.NEGATIVAS_GERAIS)
    if campanha in c.CAMPANHAS_DE_VENDA:
        lista += c.NEGATIVAS_SO_VENDA
    if campanha == "locacao":
        lista += c.NEGATIVAS_SO_LOCACAO
        lista += [f"{k} kva" for k in (2, 3, 5, 7, 10, 12, 15, 20, 25, 30)]
    return lista
