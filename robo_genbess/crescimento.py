"""Regra de crescimento e retração (seção 3 do plano).

Toda semana compara as últimas 4 semanas com as 4 anteriores, por região e por
setor/serviço, usando buscas, cliques e leads.

- Em alta: crescimento acima de 10% -> verba até +20%/semana e lance +20%.
- Estável: entre -10% e +10% -> mantém.
- Em queda: queda acima de 10% por 2 semanas seguidas -> verba até -20%/semana
  e lance -20%, mantendo um piso mínimo.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

LIMITE = 0.10
AJUSTE = 0.20


@dataclass
class Tendencia:
    grupo: str
    variacao: float | None  # ex.: 0.15 = +15%
    variacao_semana_anterior: float | None
    situacao: str  # em_alta, estavel, em_queda, sem_dados

    @property
    def ajuste_verba(self) -> float:
        return {"em_alta": AJUSTE, "em_queda": -AJUSTE}.get(self.situacao, 0.0)

    @property
    def ajuste_lance(self) -> float:
        return self.ajuste_verba


def _variacao(serie: list[dict], fim: int) -> float | None:
    """Compara as 4 semanas que terminam em `fim` (exclusivo) com as 4 anteriores."""
    if fim < 8:
        return None
    atual = serie[fim - 4 : fim]
    anterior = serie[fim - 8 : fim - 4]
    variacoes = []
    for m in ("buscas", "cliques", "leads"):
        a = sum(s.get(m, 0) or 0 for s in atual)
        b = sum(s.get(m, 0) or 0 for s in anterior)
        if b > 0:
            variacoes.append((a - b) / b)
    if not variacoes:
        return None
    return sum(variacoes) / len(variacoes)


def classificar(grupo: str, semanas: list[dict]) -> Tendencia:
    """`semanas`: lista ordenada (mais antiga -> mais recente) de dicts com buscas, cliques, leads."""
    v = _variacao(semanas, len(semanas))
    v_ant = _variacao(semanas, len(semanas) - 1)
    if v is None:
        return Tendencia(grupo, None, v_ant, "sem_dados")
    if v > LIMITE:
        situacao = "em_alta"
    elif v < -LIMITE and v_ant is not None and v_ant < -LIMITE:
        situacao = "em_queda"
    else:
        situacao = "estavel"
    return Tendencia(grupo, v, v_ant, situacao)


def tendencias_por(linhas: list, campo: str) -> dict[str, Tendencia]:
    """Agrupa as métricas semanais por `regiao` ou `servico` e classifica cada grupo."""
    por_grupo: dict[str, dict[str, dict]] = defaultdict(lambda: defaultdict(lambda: {"buscas": 0, "cliques": 0, "leads": 0}))
    for r in linhas:
        g = r[campo]
        s = por_grupo[g][r["semana"]]
        for m in ("buscas", "cliques", "leads"):
            s[m] += r[m] or 0
    resultado = {}
    for g, semanas in por_grupo.items():
        ordenadas = [semanas[k] for k in sorted(semanas)]
        resultado[g] = classificar(g, ordenadas)
    return resultado
