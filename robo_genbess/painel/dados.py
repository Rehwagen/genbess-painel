"""Monta os números do painel (seção 8 do plano) a partir do banco."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from .. import catalogo as cat
from ..armazenamento import Banco
from ..crescimento import tendencias_por
from ..gatilho import LIMIAR_MIN
from ..orcamento import plano_mensal, plano_regional_inicial, projecao_mes, redistribuir_regioes


def montar(banco: Banco, agora: datetime | None = None) -> dict:
    agora = agora or datetime.now()
    semana = banco.cliques_desde(agora - timedelta(days=7))
    situacoes = {
        r["id"]: r["situacao"]
        for r in banco.con.execute("SELECT id, situacao FROM cliques WHERE momento >= ?",
                                   ((agora - timedelta(days=7)).isoformat(),))
    }

    # cliques válidos x inválidos por região
    por_regiao: dict[str, Counter] = defaultdict(Counter)
    por_hora: Counter = Counter()
    for c in semana:
        s = situacoes.get(c.id, "pendente")
        por_regiao[c.regiao][s] += 1
        if s == "valido":
            por_hora[c.momento.hour] += 1
    ult24 = Counter(situacoes.get(c.id, "pendente") for c in semana if c.momento >= agora - timedelta(hours=24))

    # regiões: situação + verba
    metricas = banco.metricas_semanais()
    t_reg = tendencias_por(metricas, "regiao")
    verba_inicial = plano_regional_inicial()
    verba_proposta = redistribuir_regioes(verba_inicial, t_reg)
    leads_semana: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for r in metricas:
        leads_semana[r["regiao"]][r["semana"]] += r["leads"] or 0
    regioes = []
    for chave, info in cat.REGIOES.items():
        t = t_reg.get(chave)
        regioes.append({
            "chave": chave,
            "nome": info["nome"],
            "situacao": t.situacao if t else "sem_dados",
            "variacao": t.variacao if t else None,
            "verba_inicial": verba_inicial.get(chave),
            "verba_proposta": verba_proposta.get(chave),
            "leads_semana": [round(v, 1) for _, v in sorted(leads_semana.get(chave, {}).items())][-8:],
            "cliques": dict(por_regiao.get(chave, {})),
        })

    t_serv = tendencias_por(metricas, "servico")
    servicos = [
        {"servico": s, "nome": cat.NOMES_SERVICO.get(s, s), "situacao": t.situacao, "variacao": t.variacao}
        for s, t in sorted(t_serv.items())
    ]

    # verba gasta x planejada
    mes = agora.strftime("%Y-%m")
    plano = plano_mensal(agora.month)
    gasto = banco.gasto_do_mes(mes)
    campanhas = [
        {"chave": k, "nome": cat.NOMES_CAMPANHA[k], "planejado": v, "gasto": round(gasto.get(k, 0.0), 2)}
        for k, v in sorted(plano.items(), key=lambda kv: -kv[1])
    ]
    total_gasto = sum(gasto.values())

    anuncios = []
    for a in banco.anuncios(limite=30):
        anuncios.append({
            "id": a["id"], "criado_em": a["criado_em"], "termo": a["termo"], "cidade": a["cidade"],
            "regiao": cat.REGIOES.get(a["regiao"], {}).get("nome", a["regiao"]),
            "servico": cat.NOMES_SERVICO.get(a["servico"], a["servico"]),
            "status": a["status"], "comentario": a["comentario"], "hora_pico": a["hora_pico"],
            "titulos": json.loads(a["titulos"]) if a["titulos"] else [],
            "descricoes": json.loads(a["descricoes"]) if a["descricoes"] else [],
        })

    limiares = [
        {"regiao": cat.REGIOES.get(r["chave"].split("|")[0], {}).get("nome", r["chave"]),
         "servico": cat.NOMES_SERVICO.get(r["chave"].split("|")[1], r["chave"]), "limiar": r["limiar"]}
        for r in banco.todos_estados_gatilho()
    ]

    ciclo = banco.ultimo_ciclo()
    return {
        "gerado_em": agora.isoformat(timespec="minutes"),
        "modo": "observar",
        "demo": banco.tem_dados_demo(),
        "ultimo_ciclo": {
            "inicio": ciclo["inicio"] if ciclo else None,
            "resumo": json.loads(ciclo["resumo"]) if ciclo and ciclo["resumo"] else None,
        },
        "kpis": {
            "validos_24h": ult24.get("valido", 0),
            "suspeitos_24h": ult24.get("suspeito", 0),
            "invalidos_24h": ult24.get("invalido", 0),
            "disparos_7d": len(banco.disparos_desde(agora - timedelta(days=7))),
            "anuncios_aguardando": sum(1 for a in anuncios if a["status"] == "aguardando_aprovacao"),
            "gasto_mes": round(total_gasto, 2),
            "projecao_mes": round(projecao_mes(total_gasto, agora.date()), 2),
            "teto_mes": cat.VERBA_MENSAL_TOTAL,
        },
        "regioes": regioes,
        "servicos": servicos,
        "campanhas": campanhas,
        "picos": [por_hora.get(h, 0) for h in range(24)],
        "anuncios": anuncios,
        "limiar_padrao": LIMIAR_MIN,
        "limiares": limiares,
        "recomendacoes": [dict(r) for r in banco.recomendacoes(limite=60)],
    }
