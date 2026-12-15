"""Gatilho do anúncio regional, adaptativo de 3 a 5 cliques (seção 3 do plano).

- Conta cliques VÁLIDOS e DISTINTOS (IPs diferentes) do mesmo termo, na mesma
  região, dentro da última hora.
- Começa em 3. Se disparar mais de um anúncio novo por dia no mesmo serviço e
  região, sobe para 4 e depois 5. Uma semana sem disparar: desce 1. Nunca
  abaixo de 3 nem acima de 5.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta

from . import catalogo as cat
from .armazenamento import Banco
from .modelos import Clique
from .negativas import verificar_termo

LIMIAR_MIN, LIMIAR_MAX = 3, 5


@dataclass
class Disparo:
    termo: str
    regiao: str
    cidade: str
    servico: str
    campanha: str
    cliques_validos: int
    limiar: int


def chave(regiao: str, servico: str) -> str:
    return f"{regiao}|{servico}"


class GatilhoAdaptativo:
    def __init__(self, banco: Banco):
        self.banco = banco

    def limiar(self, regiao: str, servico: str) -> int:
        r = self.banco.estado_gatilho(chave(regiao, servico))
        return int(r["limiar"]) if r else LIMIAR_MIN

    def verificar(self, cliques_validos: list[Clique], agora: datetime) -> list[Disparo]:
        """Recebe cliques já aprovados pela antifraude e devolve os disparos desta hora."""
        janela = agora - timedelta(hours=1)
        grupos: dict[tuple[str, str], list[Clique]] = defaultdict(list)
        for c in cliques_validos:
            if janela <= c.momento <= agora:
                grupos[(cat.normalizar(c.termo), c.regiao)].append(c)

        disparos: list[Disparo] = []
        for (termo, regiao), cliques in grupos.items():
            classe = cat.classificar_servico(termo)
            if not classe:
                continue
            servico, campanha = classe
            if verificar_termo(termo, campanha).bloquear:
                continue  # termo que vira palavra negativa nunca gera anúncio
            distintos = len({c.ip_hash for c in cliques})
            lim = self.limiar(regiao, servico)
            # não dispara de novo o mesmo termo na mesma região em 24h
            if distintos >= lim and not self.banco.ja_disparou(termo, regiao, agora - timedelta(hours=24)):
                cidade = max({c.cidade for c in cliques}, key=lambda x: sum(1 for c in cliques if c.cidade == x))
                disparos.append(Disparo(termo, regiao, cidade, servico, campanha, distintos, lim))
        return disparos

    def registrar_disparo(self, d: Disparo, agora: datetime) -> None:
        """Depois de um disparo, sobe o limiar se a região/serviço está disparando demais."""
        k = chave(d.regiao, d.servico)
        lim = self.limiar(d.regiao, d.servico)
        hoje = self.banco.disparos_desde(agora - timedelta(hours=24), d.regiao, d.servico)
        r = self.banco.estado_gatilho(k)
        ultima_mudanca = r["ultima_mudanca"] if r else None
        if len(hoje) > 1 and lim < LIMIAR_MAX:
            lim += 1
            ultima_mudanca = agora.isoformat()
        self.banco.salvar_estado_gatilho(k, lim, agora.isoformat(), ultima_mudanca)

    def relaxar(self, agora: datetime) -> list[str]:
        """Uma semana sem disparar: desce o limiar em 1 (mínimo 3)."""
        mudancas = []
        for r in self.banco.todos_estados_gatilho():
            lim = int(r["limiar"])
            if lim <= LIMIAR_MIN:
                continue
            referencia = max(
                datetime.fromisoformat(x) for x in (r["ultimo_disparo"], r["ultima_mudanca"]) if x
            )
            if agora - referencia >= timedelta(days=7):
                self.banco.salvar_estado_gatilho(r["chave"], lim - 1, r["ultimo_disparo"], agora.isoformat())
                mudancas.append(f"{r['chave']}: {lim} → {lim - 1}")
        return mudancas


def hora_de_pico(cliques: list[Clique], regiao: str) -> int | None:
    """Hora do dia com mais cliques válidos na região (para programar o anúncio)."""
    cont: dict[int, int] = defaultdict(int)
    for c in cliques:
        if c.regiao == regiao:
            cont[c.momento.hour] += 1
    if not cont:
        return None
    return max(cont, key=lambda h: (cont[h], -h))
