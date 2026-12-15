"""Dados de DEMONSTRAÇÃO, para ver o painel funcionando antes dos dados reais.

Tudo que vem daqui fica marcado como demo no banco e o painel mostra um aviso.
Os números são inventados e não dizem nada sobre o mercado real.
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta

from .. import catalogo as cat
from ..armazenamento import Banco
from ..modelos import Clique

TERMOS = [
    ("gerador de energia bh", "Belo Horizonte"),
    ("manutencao de gerador contagem", "Contagem"),
    ("qta gerador", "Betim"),
    ("eletrocentro para mineracao", "Itabira"),
    ("aluguel de gerador 100 kva", "Uberlândia"),
    ("grupo gerador diesel 500 kva", "Uberlândia"),
    ("retrofit de gerador", "Ipatinga"),
    ("painel de transferencia automatica", "Pouso Alegre"),
    ("gerador para hospital", "Juiz de Fora"),
    ("pecas para gerador diesel", "Montes Claros"),
]

# tendência inventada por região, para mostrar o mapa com cores diferentes
TENDENCIA_DEMO = {
    "grande_bh": 1.04, "triangulo": 1.06, "sul_de_minas": 1.0,
    "vale_aco_quadrilatero": 0.95, "zona_mata_centro_oeste": 1.01, "norte_noroeste": 0.97,
}


def _ip_demo(n: int) -> str:
    return f"demo{n:06d}"


def gerar(banco: Banco, agora: datetime, semente: int = 7) -> dict:
    rnd = random.Random(semente)
    n_cliques = 0

    # 8 semanas de métricas por região e serviço
    segunda = (agora - timedelta(days=agora.weekday())).date()
    servicos = ["venda", "manutencao", "qta", "eletrocentro", "locacao", "retrofit", "painel", "pecas"]
    for i in range(9, 0, -1):
        semana = (segunda - timedelta(weeks=i)).isoformat()
        for regiao, fator in TENDENCIA_DEMO.items():
            peso = max(cat.REGIOES[regiao]["verba_pct"], 3) / 10
            for s in servicos:
                base = 120 * peso * (fator ** (9 - i))
                buscas = base * rnd.uniform(0.9, 1.1)
                cliques = buscas * 0.08 * rnd.uniform(0.85, 1.15)
                leads = cliques * 0.12 * rnd.uniform(0.7, 1.3)
                banco.gravar_metrica_semanal(semana, regiao, s, demo=True, buscas=round(buscas),
                                             cliques=round(cliques, 1), leads=round(leads, 1),
                                             custo=round(cliques * rnd.uniform(4, 9), 2))

    # gasto do mês até hoje (um pouco abaixo do ritmo planejado)
    from ..orcamento import plano_mensal
    mes = agora.strftime("%Y-%m")
    for camp, verba in plano_mensal(agora.month).items():
        banco.gravar_gasto(mes, camp, round(verba * agora.day / 31 * rnd.uniform(0.85, 1.0), 2), demo=True)

    # cliques da última semana (histórico) e da última hora
    ip = 1
    for _ in range(400):
        termo, cidade = rnd.choice(TERMOS)
        momento = agora - timedelta(minutes=rnd.randint(70, 7 * 24 * 60))
        banco.inserir_clique(_clique(momento, termo, cidade, _ip_demo(ip), rnd), demo=True)
        ip += 1
        n_cliques += 1

    # um termo que deve disparar o gatilho: 4 cliques válidos de pessoas diferentes
    for k in range(4):
        banco.inserir_clique(
            _clique(agora - timedelta(minutes=10 + 9 * k), "gerador de energia bh", "Belo Horizonte", _ip_demo(ip), rnd),
            demo=True,
        )
        ip += 1
        n_cliques += 1

    # fraude: o mesmo IP clicando 4 vezes (não pode disparar o gatilho)
    for k in range(4):
        c = _clique(agora - timedelta(minutes=5 + 3 * k), "aluguel de gerador 100 kva", "Uberlândia", "demo_fraude_ip", rnd)
        c.duracao_s, c.rolou_pagina = 1.0, False
        banco.inserir_clique(c, demo=True)
        n_cliques += 1

    # robô: navegador automatizado
    c = _clique(agora - timedelta(minutes=20), "qta gerador", "Betim", _ip_demo(ip), rnd)
    c.automatizado = True
    banco.inserir_clique(c, demo=True)
    n_cliques += 1

    # buscas que devem virar palavra negativa
    for termo, cidade in [("gerador portatil a gasolina", "Contagem"), ("curso manutencao de gerador", "Betim")]:
        banco.inserir_clique(_clique(agora - timedelta(minutes=30), termo, cidade, _ip_demo(ip), rnd), demo=True)
        ip += 1
        n_cliques += 1

    return {"cliques": n_cliques}


def _clique(momento: datetime, termo: str, cidade: str, ip_hash: str, rnd: random.Random) -> Clique:
    classe = cat.classificar_servico(termo)
    return Clique(
        momento=momento, termo=termo, cidade=cidade, regiao=cat.regiao_da_cidade(cidade), ip_hash=ip_hash,
        campanha=cat.CAMPANHAS[classe[1]][0] if classe else "",
        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0",
        duracao_s=rnd.uniform(15, 240), rolou_pagina=True,
    )
