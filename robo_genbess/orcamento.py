"""Verba de R$ 30.000/mês (seção 4 do plano) e tetos de segurança."""

from __future__ import annotations

import calendar
from datetime import date

from . import catalogo as cat
from .crescimento import Tendencia

PISO_REGIAO_PCT = 0.5  # uma região em queda nunca fica abaixo de 50% da verba inicial dela
AUMENTO_MAX_LANCE_DIA = 0.30
AJUSTE_SEMANAL = 0.20


def brl(valor: float) -> str:
    """Formata em reais: R$ 13.500"""
    return "R$ " + f"{valor:,.0f}".replace(",", ".")


def plano_mensal(mes: int) -> dict[str, float]:
    """Divisão por campanha no mês. Total sempre R$ 30.000; locação sempre R$ 2.000."""
    pct = cat.SAZONALIDADE[cat.estacao_do_mes(mes)]
    restante = cat.VERBA_MENSAL_TOTAL - cat.VERBA_LOCACAO_FIXA
    soma = sum(pct.values())
    plano = {k: round(restante * v / soma, 2) for k, v in pct.items()}
    # corrige centavos de arredondamento na maior campanha
    diferenca = round(restante - sum(plano.values()), 2)
    maior = max(plano, key=plano.get)
    plano[maior] = round(plano[maior] + diferenca, 2)
    plano["locacao"] = cat.VERBA_LOCACAO_FIXA
    return plano


def plano_regional_inicial() -> dict[str, float]:
    return {
        k: cat.VERBA_MENSAL_TOTAL * r["verba_pct"] / 100
        for k, r in cat.REGIOES.items()
        if r["verba_pct"] > 0
    }


def redistribuir_regioes(atual: dict[str, float], tendencias: dict[str, Tendencia]) -> dict[str, float]:
    """Aplica a regra de crescimento/retração mantendo o total em R$ 30.000.

    - Em queda: perde até 20% (nunca abaixo do piso de 50% da verba inicial).
    - Em alta: ganha até 20%, pago com a verba liberada pelas regiões em queda.
      Se não houver verba liberada suficiente, o aumento é dividido proporcionalmente.
    - Estável: mantém. Se sobrar verba liberada, ela vai para as regiões que não
      estão em queda, proporcionalmente ao tamanho de cada uma.
    """
    inicial = plano_regional_inicial()
    situacao = {r: (tendencias[r].situacao if r in tendencias else "sem_dados") for r in atual}
    novo = dict(atual)
    liberado = 0.0
    pedidos: dict[str, float] = {}
    for r, valor in atual.items():
        if situacao[r] == "em_queda":
            piso = inicial.get(r, valor) * PISO_REGIAO_PCT
            reduzido = max(valor * (1 - AJUSTE_SEMANAL), min(piso, valor))
            liberado += valor - reduzido
            novo[r] = reduzido
        elif situacao[r] == "em_alta":
            pedidos[r] = valor * AJUSTE_SEMANAL
    pedido_total = sum(pedidos.values())
    if pedido_total > 0:
        fator = min(1.0, liberado / pedido_total)
        for r, p in pedidos.items():
            novo[r] += p * fator
        liberado -= pedido_total * fator
    if liberado > 0.005:
        recebem = {r: novo[r] for r in novo if situacao[r] != "em_queda"}
        base = sum(recebem.values())
        for r, v in recebem.items():
            novo[r] += liberado * v / base if base else 0
    return {k: round(v, 2) for k, v in novo.items()}


def limitar_lance(lance_atual: float, lance_proposto: float) -> float:
    """Teto de segurança: o lance nunca sobe mais de 30% em um dia."""
    return min(lance_proposto, lance_atual * (1 + AUMENTO_MAX_LANCE_DIA))


def projecao_mes(gasto_ate_hoje: float, hoje: date) -> float:
    dias_mes = calendar.monthrange(hoje.year, hoje.month)[1]
    return gasto_ate_hoje / max(hoje.day, 1) * dias_mes


def alertas_de_verba(gasto_por_campanha: dict[str, float], hoje: date) -> list[str]:
    """Avisos quando o ritmo de gasto ameaça os tetos (total e locação)."""
    alertas = []
    total = sum(gasto_por_campanha.values())
    proj = projecao_mes(total, hoje)
    if proj > cat.VERBA_MENSAL_TOTAL:
        alertas.append(
            f"No ritmo atual o mês fecha em {brl(proj)}, acima do teto de {brl(cat.VERBA_MENSAL_TOTAL)}."
        )
    loc = gasto_por_campanha.get("locacao", 0.0)
    proj_loc = projecao_mes(loc, hoje)
    if proj_loc > cat.VERBA_LOCACAO_FIXA * 1.02:
        alertas.append(f"Locação projetada em {brl(proj_loc)}; o fixo é {brl(cat.VERBA_LOCACAO_FIXA)}.")
    return alertas
