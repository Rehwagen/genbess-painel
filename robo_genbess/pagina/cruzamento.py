"""Contas de prioridade da página ("Onde investir") a partir das tabelas públicas.

A nota de cada região junta os sinais disponíveis, todos em uma escala de 0 a 100 comparando as
regiões de MG, ES, MT e MS entre si. Quando um sinal ainda não tem dados (por exemplo, cliques do
Google Ads), ele sai da conta e os pesos dos demais são redistribuídos. Nada aqui altera anúncios.
"""

from __future__ import annotations

import math
from datetime import datetime

SERVICOS = ["Venda de geradores", "Manutenção e retrofit", "QTA, painéis e peças", "Eletrocentros", "Locação"]
PRODUTOS = [
    ("venda", "venda de geradores", "Venda de geradores"),
    ("retrofit", "retrofit", "Manutenção e retrofit"),
    ("manutencao", "manutenção", "Manutenção e retrofit"),
    ("locacao", "locação", "Locação"),
    ("qta", "QTA e USCA", "QTA, painéis e peças"),
    ("paineis", "painéis", "QTA, painéis e peças"),
    ("pecas", "peças", "QTA, painéis e peças"),
    ("eletrocentros", "eletrocentros e subestações", "Eletrocentros"),
]
NOME_CURTO = {
    "Venda de geradores": "venda de geradores",
    "Manutenção e retrofit": "retrofit",
    "QTA, painéis e peças": "QTA e USCA",
    "Eletrocentros": "eletrocentros e subestações",
    "Locação": "locação",
}
PESOS = {"mercado": 25, "compras": 15, "falta_luz": 15, "crescimento": 10, "energia": 10, "anuncios": 25}
MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]

SINAIS_TEXTO = {
    "energia": "demanda de energia subindo",
    "falta_luz": "muita falta de luz",
    "crescimento": "economia crescendo",
    "mercado": "mercado grande",
    "compras": "compras públicas aquecidas",
    "anuncios": "anúncios respondendo",
}
FRACOS_TEXTO = {
    "energia": "demanda de energia estável",
    "falta_luz": "pouca falta de luz",
    "crescimento": "economia parada",
    "mercado": "mercado pequeno",
    "compras": "poucas compras públicas",
    "anuncios": "anúncios sem resposta",
}


def _num(v, padrao=0.0) -> float:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return padrao
    return padrao if math.isnan(n) or math.isinf(n) else n


def percentil(valores: dict[str, float]) -> dict[str, float]:
    """Posição de cada valor entre 0 e 100 (empates recebem a média das posições)."""
    if not valores:
        return {}
    itens = sorted(valores.items(), key=lambda kv: kv[1])
    n = len(itens)
    out: dict[str, float] = {}
    i = 0
    while i < n:
        j = i
        while j + 1 < n and itens[j + 1][1] == itens[i][1]:
            j += 1
        pos = (i + 1 + j + 1) / 2  # posição 1..n
        nota = 100.0 * (pos - 1) / (n - 1) if n > 1 else 100.0
        for k in range(i, j + 1):
            out[itens[k][0]] = round(nota, 1)
        i = j + 1
    return out


def _por_chave(linhas: list[dict], chave: str = "chave") -> dict[str, dict]:
    return {r.get(chave): r for r in linhas if r.get(chave) is not None}


def _chave(uf: str, regiao: str) -> str:
    return f"{uf}|{regiao}"


def _meses_do_uf(uf: str, tabelas: dict) -> list[dict]:
    meses = sorted((m for m in tabelas.get("meses", []) if m.get("uf") == uf), key=lambda m: m.get("n", 0))
    if not meses:
        return []
    base_dec = sum(_num(m.get("dec_h")) for m in meses) / max(len(meses), 1)
    # editais do PNCP por mês (mês do ano, somando os anos)
    lic = [l for l in tabelas.get("licitacoes", []) if l.get("uf") == uf]
    por_mes = [0.0] * 12
    for l in lic:
        dt = str(l.get("mes") or l.get("data") or "")
        if len(dt) >= 7:
            try:
                por_mes[int(dt[5:7]) - 1] += 1
            except ValueError:
                pass
    # Com pouco histórico do PNCP, a distribuição mensal fica concentrada em um ou dois meses e distorceria
    # o calendário. Só usa os editais quando há uma amostra razoável; antes disso, o mês vale neutro (1,0).
    total_lic = sum(por_mes)
    media_lic = total_lic / 12 if total_lic >= 24 else 0.0
    linhas = []
    for m in meses:
        n = int(_num(m.get("n"), 1))
        dec_norm = _num(m.get("dec_h")) / base_dec if base_dec else 1.0
        lic_norm = ((por_mes[n - 1] + 3 * media_lic) / (4 * media_lic)) if media_lic else 1.0
        indice = 0.5 * dec_norm + 0.5 * lic_norm
        linhas.append({"n": n, "mes": MESES[n - 1], "indice": round(indice, 3),
                       "ajuste_verba": "aumentar" if indice >= 1.10 else "reduzir" if indice <= 0.90 else "manter"})
    return linhas


def _textos(sinais: dict[str, float | None]) -> tuple[str, str | None]:
    fortes = [(k, v) for k, v in sinais.items() if v is not None and v >= 60 and k in SINAIS_TEXTO]
    fortes.sort(key=lambda kv: -kv[1])
    fortes = fortes[:3]
    if fortes:
        partes = [SINAIS_TEXTO[k] for k, _ in fortes]
        porque = ", ".join(partes[:-1]) + (" e " if len(partes) > 1 else "") + partes[-1]
    else:
        porque = "nenhum sinal forte"
    fracos = [(k, v) for k, v in sinais.items() if v is not None and k in FRACOS_TEXTO and (
        (k == "mercado" and v < 27) or (k == "crescimento" and v < 30) or (k == "energia" and v < 30)
        or (k == "falta_luz" and v < 30) or (k == "compras" and v < 25) or (k == "anuncios" and v < 25))]
    fracos.sort(key=lambda kv: kv[1])
    fraco = None
    if fracos:
        partes = [FRACOS_TEXTO[k] for k, _ in fracos[:2]]
        fraco = ", ".join(partes[:-1]) + (" e " if len(partes) > 1 else "") + partes[-1]
    return porque, fraco


def construir(tabelas: dict, agora: datetime | None = None, clima: dict | None = None) -> dict:
    """Devolve as tabelas cruzamento_* prontas para a página (mesmas chaves do painel original)."""
    agora = agora or datetime.now()
    regioes = tabelas.get("regioes", [])
    cidades = tabelas.get("cidades", [])
    energia = _por_chave(tabelas.get("energia_regioes", []))
    decs = _por_chave([d for d in tabelas.get("dec_regioes", []) if not d.get("estado")])
    clima_reg = _por_chave(clima.get("clima_regioes", []) if clima else [])
    cliques = tabelas.get("cliques", [])
    chaves = [_chave(r["uf"], r["regiao"]) for r in regioes]

    # 1) calendário de verba por estado (metade falta de luz típica, metade editais do PNCP)
    meses_por_uf = {uf: _meses_do_uf(uf, tabelas) for uf in sorted({r["uf"] for r in regioes})}
    cruzamento_meses = []
    for uf, ms in meses_por_uf.items():
        ordem = sorted(ms, key=lambda m: -m["indice"])
        for pos, m in enumerate(ordem, 1):
            cruzamento_meses.append({"uf": uf, "mes": m["mes"], "n": m["n"], "chave": f"{uf}|{m['n']}",
                                     "indice": m["indice"], "ajuste_verba": m["ajuste_verba"], "posicao": pos})
    cruzamento_meses.sort(key=lambda r: (r["uf"], r["n"]))

    # 2) sinais de cada região
    # mercado = demanda (dentro do estado) x PIB do estado; a raiz quadrada suaviza a diferença entre estados.
    # Cada linha de "regioes" traz o PIB da região, então o PIB do estado é a soma das regiões dele.
    pib_uf: dict[str, float] = {}
    for r in regioes:
        pib_uf[r["uf"]] = pib_uf.get(r["uf"], 0.0) + _num(r.get("pib"))
    mercado_vals = {_chave(r["uf"], r["regiao"]): _num(r.get("demanda_pct")) * max(pib_uf.get(r["uf"], 1.0), 1.0)
                    for r in regioes}
    s_mercado: dict[str, float] = {}
    if mercado_vals:
        mxm = max(mercado_vals.values()) or 1.0
        s_mercado = {k: round(100.0 * math.sqrt(max(v, 0.0) / mxm), 1) for k, v in mercado_vals.items()}

    s_luz = None
    if regioes:
        rk_dec = percentil({_chave(r["uf"], r["regiao"]): _num(r.get("dec_mediana_h")) for r in regioes})
        var26 = {_chave(r["uf"], r["regiao"]): _num(decs.get(_chave(r["uf"], r["regiao"]), {}).get("var_26_25"))
                 for r in regioes}
        if any(k in decs for k in chaves):
            rk_var = percentil(var26)
            s_luz = {k: round(0.7 * rk_dec.get(k, 0.0) + 0.3 * rk_var.get(k, 0.0), 1) for k in chaves}
        else:
            s_luz = rk_dec

    s_cresc = percentil({_chave(r["uf"], r["regiao"]): _num(r.get("cresc_emprego")) for r in regioes}) if any(
        "cresc_emprego" in r for r in regioes) else None
    s_energia = percentil({k: _num(v.get("crescimento_pct")) for k, v in energia.items()}) if energia else None

    total_lic = sum(int(_num(r.get("licitacoes"))) for r in regioes)
    todas_ufs = {r["uf"] for r in regioes}
    ufs_com_lic = {r["uf"] for r in regioes if _num(r.get("licitacoes")) > 0}
    # Compara estados entre si; se o PNCP ainda só cobriu parte deles, o sinal fica de fora para não favorecer quem já foi lido.
    s_compras = (percentil({_chave(r["uf"], r["regiao"]): _num(r.get("licitacoes")) for r in regioes})
                 if total_lic and ufs_com_lic == todas_ufs else None)

    por_reg_cliques: dict[str, float] = {}
    for c in cliques:
        reg = c.get("regiao")
        uf = c.get("uf")
        if uf and reg:
            por_reg_cliques[_chave(uf, reg)] = por_reg_cliques.get(_chave(uf, reg), 0.0) + _num(c.get("cliques_total"))
    ufs_com_cliques = {str(c.get("uf")) for c in cliques if _num(c.get("cliques_total")) > 0}
    s_anuncios = (percentil({k: por_reg_cliques.get(k, 0.0) for k in chaves})
                  if sum(por_reg_cliques.values()) and ufs_com_cliques == todas_ufs else None)

    sinais_nomes = ["mercado", "compras", "falta_luz", "crescimento", "energia", "anuncios"]
    disponiveis = {"mercado": s_mercado, "compras": s_compras, "falta_luz": s_luz, "crescimento": s_cresc,
                   "energia": s_energia, "anuncios": s_anuncios}
    usados = [n for n in sinais_nomes if disponiveis[n] is not None]
    pesos_usados = {n: PESOS[n] for n in usados}
    soma_pesos = sum(pesos_usados.values()) or 1.0
    base = {k: {n: (disponiveis[n] or {}).get(k) for n in usados} for k in chaves}
    nota = {k: round(sum(PESOS[n] * v[n] for n in usados if v[n] is not None) / soma_pesos, 1) for k, v in base.items()}

    # 3) momento: média do índice do mês atual e do próximo, com pequeno reforço do clima
    def _momento(uf: str) -> float:
        ms = meses_por_uf.get(uf) or []
        idx = {m["n"]: m["indice"] for m in ms}
        if not idx:
            return 1.0
        mes = agora.month
        prox = mes % 12 + 1
        return (idx.get(mes, 1.0) + idx.get(prox, 1.0)) / 2

    nota_agora = {}
    for r in regioes:
        k = _chave(r["uf"], r["regiao"])
        mom = _momento(r["uf"])
        clim = clima_reg.get(k) or {}
        nv = clim.get("nivel")
        if nv == "Reforçar já":
            mom *= 1.04
        elif nv == "Atenção":
            mom *= 1.02
        nota_agora[k] = (round(nota.get(k, 0.0) * mom, 1), round(mom, 2))

    soma_quad = sum(v[0] ** 2 for v in nota_agora.values()) or 1.0
    regioes_por_chave = {_chave(r["uf"], r["regiao"]): r for r in regioes}
    cidades_por_uf: dict[str, list[dict]] = {}
    for c in sorted(cidades, key=lambda c: _num(c.get("demanda_pct")), reverse=True):
        cidades_por_uf.setdefault(c.get("uf", ""), []).append(c)

    linhas = []
    for r in regioes:
        k = _chave(r["uf"], r["regiao"])
        v = base[k]
        ng, mom = nota_agora[k]
        share = {s: _num(r.get(s)) for s in SERVICOS}
        foco = sorted(SERVICOS, key=lambda s: share.get(s, 0.0), reverse=True)
        produto_foco = NOME_CURTO[foco[0]] if foco else None
        produto_2 = NOME_CURTO[foco[1]] if len(foco) > 1 else None
        cl = cidades_por_uf.get(r["uf"], [])
        # o painel usa as cidades da região na ordem de demanda do estado
        partes = [c["cidade"] for c in cl if c.get("regiao") == r["regiao"]][:3]
        cidades_alvo = ", ".join(partes)
        porque, fraco = _textos({n: v[n] for n in usados})
        ms = meses_por_uf.get(r["uf"], [])
        melhores = ", ".join(m["mes"] for m in sorted(ms, key=lambda x: -x["indice"])[:3])
        clim = clima_reg.get(k) or {}
        linhas.append({
            "uf": r["uf"], "regiao": r["regiao"], "chave": k,
            "nota": nota.get(k, 0.0), "nota_agora": ng, "momento": mom,
            "clima_nivel": clim.get("nivel") if clim else None, "clima_quando": clim.get("quando") if clim else None,
            "s_mercado": v.get("mercado"), "s_compras": v.get("compras"), "s_falta_luz": v.get("falta_luz"),
            "s_crescimento": v.get("crescimento"), "s_energia": v.get("energia"), "s_anuncios": v.get("anuncios"),
            "produto_foco": produto_foco, "produto_2": produto_2, "melhores_meses": melhores,
            "cidades_alvo": cidades_alvo, "por_que": porque, "ponto_fraco": fraco,
            "demanda_pct": r.get("demanda_pct"), "caged_tendencia": None, "sinais": len(usados),
            "posicao": 0, "verba_pct": round(ng ** 2 / soma_quad * 100, 1),
            "acao": "Investir forte" if ng >= 64 else "Investir" if ng >= 50 else "Manter presença mínima",
        })
    linhas.sort(key=lambda x: -x["nota_agora"])
    for i, l in enumerate(linhas, 1):
        l["posicao"] = i
    # arredonda a verba para fechar 100,0%
    if linhas:
        dif = round(100.0 - sum(l["verba_pct"] for l in linhas), 1)
        if abs(dif) >= 0.1:
            linhas[0]["verba_pct"] = round(linhas[0]["verba_pct"] + dif, 1)

    acoes = []
    for l in linhas:
        texto = (f"{l['acao']} em {l['regiao']} ({l['uf']}): {str(l['verba_pct']).replace('.', ',')}% da verba, "
                 f"foco em {l['produto_foco']} e {l['produto_2']}, anúncios por cidade em {l['cidades_alvo']}. "
                 f"Por quê: {l['por_que']}.")
        if l["ponto_fraco"]:
            texto += f" Ponto fraco: {l['ponto_fraco']}."
        acoes.append({"posicao": l["posicao"], "uf": l["uf"], "regiao": l["regiao"], "chave": l["chave"],
                      "acao": l["acao"], "verba_pct": l["verba_pct"], "o_que_fazer": texto,
                      "palavras_chave": "", "melhores_meses": l["melhores_meses"]})

    # 4) nota prevista para 2027
    proj_cliques: dict[str, float] = {}
    for c in cliques:
        if c.get("uf") and c.get("regiao"):
            proj_cliques[_chave(c["uf"], c["regiao"])] = proj_cliques.get(_chave(c["uf"], c["regiao"]), 0.0) + _num(c.get("projecao_2027"))
    ufs_com_proj = {str(c.get("uf")) for c in cliques if _num(c.get("projecao_2027")) > 0}
    s_anuncios_27 = (percentil({k: proj_cliques.get(k, 0.0) for k in chaves})
                     if sum(proj_cliques.values()) and ufs_com_proj == todas_ufs else s_anuncios)
    rk_prev = percentil({_chave(r["uf"], r["regiao"]): _num(decs.get(_chave(r["uf"], r["regiao"]), {}).get("previsto_2027"))
                         for r in regioes}) if any(k in decs for k in chaves) else None
    rk_var27 = percentil({_chave(r["uf"], r["regiao"]): _num(decs.get(_chave(r["uf"], r["regiao"]), {}).get("var_27_26"))
                          for r in regioes}) if any(k in decs for k in chaves) else None
    s_luz_27 = None
    if rk_prev is not None:
        s_luz_27 = {k: round(0.7 * rk_prev.get(k, 0.0) + (0.3 * rk_var27.get(k, 0.0) if rk_var27 else 0.0), 1) for k in chaves}
    dispo_27 = {"mercado": s_mercado, "compras": s_compras, "falta_luz": s_luz_27 or s_luz, "crescimento": s_cresc,
                "energia": s_energia, "anuncios": s_anuncios_27}
    usados_27 = [n for n in sinais_nomes if dispo_27[n] is not None]
    soma_27 = sum(PESOS[n] for n in usados_27) or 1.0
    nota_27 = {k: round(sum(PESOS[n] * _num((dispo_27[n] or {}).get(k)) for n in usados_27) / soma_27, 1) for k in chaves}
    soma_q27 = sum(v ** 2 for v in nota_27.values()) or 1.0
    ordem_27 = sorted(chaves, key=lambda k: -nota_27[k])
    pos_27 = {k: i for i, k in enumerate(ordem_27, 1)}
    linhas_27 = []
    for l in linhas:
        k = l["chave"]
        dif = round(nota_27.get(k, 0.0) - l["nota"], 1)
        dec = decs.get(k, {})
        linhas_27.append({"uf": l["uf"], "regiao": l["regiao"], "chave": k, "nota_2027": nota_27.get(k, 0.0),
                          "nota_hoje": l["nota"], "variacao": dif,
                          "tendencia": "Sobe" if dif >= 3 else "Cai" if dif <= -3 else "Estável",
                          "falta_luz_2027_pct": dec.get("var_27_26"), "empregos_2027_pct": None, "confianca": None,
                          "meses_fortes_2027": l["melhores_meses"], "por_que": l["por_que"],
                          "posicao": pos_27.get(k, 0), "verba_2027_pct": round(nota_27.get(k, 0.0) ** 2 / soma_q27 * 100, 1)})
    linhas_27.sort(key=lambda x: x["posicao"])

    # 5) melhores regiões por produto
    produtos = []
    for pid, nome, servico in PRODUTOS:
        rank = sorted(linhas, key=lambda l: -(
            _num(regioes_por_chave[l["chave"]].get(servico)) * max(l["nota_agora"], 0.1) *
            max(pib_uf.get(l["uf"], 1.0), 1.0)))
        top3 = [f"{l['regiao']} ({l['uf']})" for l in rank[:3]]
        produtos.append({"id": pid, "produto": nome, "chave": pid,
                         "melhores_regioes": ", ".join(top3), "regiao_lider": top3[0] if top3 else "",
                         "meses_fortes": None, "tendencia_pct": None, "editais": None, "indice_mes_atual": None})

    return {"cruzamento_regioes": linhas, "cruzamento_acoes": acoes, "cruzamento_2027": linhas_27,
            "cruzamento_produtos": produtos, "cruzamento_meses": cruzamento_meses,
            "_sinais_usados": usados, "_momento": {r["uf"]: _momento(r["uf"]) for r in regioes}}


def metadados(usados: list[str], agora: datetime) -> dict[str, list[dict]]:
    """Textos de fonte/método das cinco tabelas cruzadas."""
    sinais = ", ".join(usados)
    quando = agora.strftime("%d/%m/%Y %H:%M") + " (Brasília)"
    base = [{"label": "Fontes", "value": "Todas as tabelas do robô: IBGE, PNCP, ANEEL, INMET, Google Ads, demanda de energia"},
            {"label": "Sinais usados nesta rodada", "value": sinais},
            {"label": "Atualizado em", "value": quando}]
    obs = {
        "cruzamento_regioes": "Nota de 0 a 100 que junta as fontes comparando as regiões de MG, ES, MT e MS entre si: mercado "
                              "(demanda × PIB do estado, 25%), compras públicas (15%), falta de luz e tendência (15%), crescimento "
                              "(IBGE, 10%), demanda de energia (10%) e resposta dos anúncios no Google Ads (25%). Sinal ainda sem "
                              "dados sai da conta e os outros pesos são redistribuídos. Nota agora = nota × momento (mês atual e "
                              "próximo, com reforço quando há alerta de clima). Verba = proporcional a nota agora², para concentrar.",
        "cruzamento_acoes": "O que fazer em cada região, na ordem da nota agora, com sugestão de foco de produto e cidades. "
                            "O robô não mexe nos anúncios: são sugestões.",
        "cruzamento_2027": "Nota prevista para o ano que vem com o que cada fonte projeta: falta de luz prevista pela ANEEL para "
                           "2027, cliques projetados do Google Ads e, sem projeção própria, mercado, compras públicas, crescimento "
                           "e energia de hoje. Mesmos pesos da nota atual. Sobe/Cai = 3 pontos ou mais de diferença.",
        "cruzamento_produtos": "Para cada produto, as regiões onde ele tem mais força: nota da região × parte do serviço na região × "
                               "tamanho do mercado.",
        "cruzamento_meses": "Índice do mês por estado (1,0 = mês médio): metade falta de luz típica do mês (ANEEL 2024 a 2026), "
                            "metade meses em que saem mais editais (PNCP). Aumentar = 10% ou mais acima da média; reduzir = 10% ou "
                            "mais abaixo.",
    }
    return {k: base + [{"label": "Observação", "value": v}] for k, v in obs.items()}
