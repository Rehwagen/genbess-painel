"""Clima em tempo real: alertas do INMET (hoje e próximos dias) e previsão de 5 dias, por região.

Tempestade, vendaval, granizo e chuva forte derrubam a rede elétrica, e cada queda de energia gera procura por
gerador (locação emergencial, manutenção, QTA). O robô cruza os alertas com a parte da demanda de cada região e
com a falta de luz típica do mês (ANEEL) e sugere onde reforçar os anúncios. Não mexe no Google Ads: só sugere.

Fontes (públicas, sem chave):
  https://apiprevmet3.inmet.gov.br/avisos/ativos        alertas ativos ("hoje") e já emitidos para os próximos dias ("futuro")
  https://apiprevmet3.inmet.gov.br/previsao/<IBGE>      previsão de 5 dias de um município (manhã, tarde e noite)
"""

from __future__ import annotations

import json
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

INMET = "https://apiprevmet3.inmet.gov.br"
# O servidor do INMET recusa pedidos sem identificação do programa.
CABECALHO = {"User-Agent": "robo-genbess/1.0 (analise de clima)", "Accept": "application/json"}
UF_COD = {"MG": "31", "ES": "32", "MT": "51", "MS": "50", "SP": "35", "RJ": "33", "GO": "52", "DF": "53", "BA": "29"}
BRT = timezone(timedelta(hours=-3))

# quanto cada tipo de alerta derruba a rede elétrica (0 a 1)
PESO_EVENTO = {
    "tempestade": 1.0, "vendaval": 1.0, "granizo": 1.0, "ciclone": 1.0, "tornado": 1.0,
    "chuvas intensas": 0.9, "chuva intensa": 0.9, "acumulado de chuva": 0.7, "ventos costeiros": 0.6,
    "onda de calor": 0.5, "tempestade tropical": 1.0, "geada": 0.2, "declinio de temperatura": 0.1,
    "baixa umidade": 0.1, "onda de frio": 0.2,
}
PESO_SEVERIDADE = {"perigo potencial": 1, "perigo": 2, "grande perigo": 3}
COR_NIVEL = {"perigo potencial": "amarelo", "perigo": "laranja", "grande perigo": "vermelho"}

PALAVRAS_TEMPORAL = ["locação de gerador emergencial", "gerador para queda de energia", "aluguel de gerador 24 horas",
                     "manutenção de gerador urgente", "conserto de QTA", "assistência técnica gerador diesel"]
PALAVRAS_CALOR = ["manutenção preventiva de gerador", "locação de gerador", "gerador para pico de consumo",
                  "revisão de grupo gerador"]


def _sem_acento(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c)).lower().strip()


def _get(url: str, tentativas: int = 3, espera: float = 5):
    req = urllib.request.Request(url, headers=CABECALHO)
    for i in range(tentativas):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read())
        except Exception:
            if i == tentativas - 1:
                raise
            time.sleep(espera * (i + 1))


def buscar_avisos() -> dict:
    return _get(f"{INMET}/avisos/ativos")


def buscar_previsao(ibge: str) -> dict:
    return _get(f"{INMET}/previsao/{ibge}").get(str(ibge), {})


def peso_evento(descricao: str) -> float:
    d = _sem_acento(descricao)
    if d in PESO_EVENTO:
        return PESO_EVENTO[d]
    return next((v for k, v in PESO_EVENTO.items() if k in d), 0.3)


def _lista(v) -> list[str]:
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    s = str(v or "").strip()
    if s.startswith("["):
        try:
            import ast
            return [str(x).strip() for x in ast.literal_eval(s)]
        except Exception:
            pass
    return [s] if s else []


def alertas_do_estado(avisos: dict, uf: str, base, hoje: date) -> list[dict]:
    """Alertas que pegam municípios do estado, com as regiões atingidas e a parte da demanda que elas somam.

    base: tabela por município (índice = código IBGE) com as colunas nome, regiao e potencial_pct.
    """
    cod = UF_COD[uf]
    vistos, out = set(), []
    for quando in ("hoje", "futuro"):
        for a in avisos.get(quando) or []:
            chave = (a.get("id_aviso"), a.get("id_sequencia"))
            if chave in vistos:
                continue
            geos = [g.strip() for g in str(a.get("geocodes") or "").split(",") if g.strip().startswith(cod)]
            geos = [g for g in geos if g in base.index]
            if not geos:
                continue
            vistos.add(chave)
            sub = base.loc[geos]
            ini, fim = str(a.get("inicio") or ""), str(a.get("fim") or "")
            d_ini = ini[:10]
            sev = _sem_acento(a.get("severidade"))
            regs = sub.groupby("regiao").potencial_pct.sum().sort_values(ascending=False)
            tot_reg = base.groupby("regiao").potencial_pct.sum()
            out.append({
                "uf": uf, "id": f"{uf}|{a.get('id_aviso')}|{a.get('id_sequencia')}",
                "tipo": a.get("descricao"), "severidade": a.get("severidade"), "nivel": COR_NIVEL.get(sev, ""),
                "cor": a.get("aviso_cor"), "inicio": ini, "fim": fim,
                "agora": d_ini <= hoje.isoformat() <= fim[:10],
                "municipios": len(geos), "demanda_atingida_pct": round(float(sub.potencial_pct.sum()), 1),
                "regioes": ", ".join(regs.index),
                "_regioes": {r: float(v / tot_reg[r]) for r, v in regs.items() if tot_reg[r]},
                "cidades": ", ".join(sub.sort_values("potencial_pct", ascending=False).nome.head(6)),
                "riscos": " ".join(_lista(a.get("riscos")))[:300],
                "peso": peso_evento(a.get("descricao")) * PESO_SEVERIDADE.get(sev, 1),
                "link": "https://alertas2.inmet.gov.br/" + str(a.get("id_aviso")) if a.get("id_aviso") else "https://alertas2.inmet.gov.br/",
            })
    out.sort(key=lambda x: (not x["agora"], -x["peso"], x["inicio"]))
    return out


def _dia(d: str) -> str:
    """'13/12/2026' -> '2026-12-13'."""
    try:
        return datetime.strptime(d, "%d/%m/%Y").date().isoformat()
    except ValueError:
        return d


def resumir_previsao(prev: dict) -> list[dict]:
    """Um registro por dia: o pior período (manhã, tarde, noite) e se há trovoada, chuva forte ou rajadas."""
    dias = []
    for d, v in prev.items():
        periodos = [p for k, p in v.items() if isinstance(p, dict)] if all(isinstance(p, dict) for p in v.values()) else [v]
        if not periodos:
            continue
        txt = " ".join(_sem_acento(p.get("resumo", "")) for p in periodos)
        vento = " ".join(_sem_acento(p.get("int_vento", "")) for p in periodos)
        trovoada = "trovoad" in txt or "tempestade" in txt
        chuva_forte = "chuva forte" in txt or "chuvas fortes" in txt or "chuva intensa" in txt or "temporal" in txt
        rajadas = "rajada" in vento or "fortes" in vento
        chuva = "chuva" in txt or "pancada" in txt
        # período mais severo para o resumo
        pior = max(periodos, key=lambda p: ("trovoad" in _sem_acento(p.get("resumo", ""))) * 2 + ("chuva" in _sem_acento(p.get("resumo", ""))))
        tmax = max((p.get("temp_max") for p in periodos if isinstance(p.get("temp_max"), (int, float))), default=None)
        tmin = min((p.get("temp_min") for p in periodos if isinstance(p.get("temp_min"), (int, float))), default=None)
        risco = 1.0 * trovoada + 0.6 * chuva_forte + 0.4 * rajadas + 0.3 * (tmax is not None and tmax >= 35)
        dias.append({"dia": _dia(d), "resumo": pior.get("resumo", ""), "temp_max": tmax, "temp_min": tmin,
                     "vento": pior.get("int_vento", ""), "trovoada": trovoada, "chuva_forte": chuva_forte,
                     "rajadas": rajadas, "chuva": chuva, "risco": round(risco, 2)})
    return sorted(dias, key=lambda x: x["dia"])[:5]


def nivel(indice: float) -> str:
    return "Reforçar já" if indice >= 3.0 else "Atenção" if indice >= 1.2 else "Normal"


def sugestao(nv: str, tipos: set[str], quando: str, cidade: str, regiao: str) -> tuple[str, str]:
    """Texto curto do que fazer nos anúncios e as palavras-chave sugeridas."""
    calor = any("calor" in _sem_acento(t) for t in tipos)
    temporal = any(peso_evento(t) >= 0.7 for t in tipos)
    palavras = PALAVRAS_TEMPORAL if temporal or not calor else PALAVRAS_CALOR
    pal = ", ".join(f"{p} {cidade}" for p in palavras[:3]) + ", " + ", ".join(palavras[3:])
    if nv == "Reforçar já":
        txt = (f"Subir lances e verba de locação emergencial e manutenção em {regiao} {quando}; "
               "deixar anúncios de chamada (telefone e WhatsApp) ativos 24h, inclusive à noite e no fim de semana.")
    elif nv == "Atenção":
        txt = (f"Preparar {regiao}: anúncios de locação e manutenção prontos para subir {quando}; "
               "conferir orçamento diário e extensões de chamada.")
    else:
        txt = f"Manter o plano em {regiao}. Sem alerta forte do INMET nos próximos dias."
    if calor and not temporal and nv != "Normal":
        txt += " Onda de calor: destacar manutenção preventiva e locação para picos de consumo (ar-condicionado)."
    return txt, pal


def analisar(avisos: dict, previsoes: dict[str, list[dict]], uf: str, base, dec_mensal, agora: datetime | None = None) -> dict:
    """Junta alertas, previsão e falta de luz típica do mês e devolve as tabelas de um estado.

    previsoes: {regiao: [dias de resumir_previsao]} da cidade de referência (a de maior demanda) de cada região.
    dec_mensal: tabela DEC por mês (linhas 1-12, colunas anos), para o fator do mês.
    """
    agora = agora or datetime.now(BRT)
    hoje = agora.date()
    alertas = alertas_do_estado(avisos, uf, base, hoje)
    anos = [c for c in ("2024", "2025", "2026") if c in dec_mensal]
    dm = dec_mensal[anos].mean(axis=1)
    fator_mes = float(dm.loc[hoje.month] / dm.mean()) if len(dm) else 1.0

    reg = base.groupby("regiao").agg(demanda_pct=("potencial_pct", "sum")).sort_values("demanda_pct", ascending=False)
    ref = base.sort_values("potencial_pct", ascending=False).groupby("regiao").head(1).set_index("regiao")
    linhas = []
    for r, x in reg.iterrows():
        # cada um dos próximos 5 dias vale o maior entre o pior alerta do dia e o risco da previsão;
        # alertas sobrepostos no mesmo dia não somam, e dias mais distantes pesam menos
        tipos, datas = set(), []
        dias_prev = previsoes.get(r, [])
        risco_prev = {d["dia"]: d["risco"] for d in dias_prev}
        pont = 0.0
        for k in range(5):
            dia = (hoje + timedelta(days=k)).isoformat()
            pior = 0.0
            for a in alertas:
                cob = a["_regioes"].get(r, 0)
                if cob <= 0 or not (a["inicio"][:10] <= dia <= a["fim"][:10]) or peso_evento(a["tipo"]) < 0.5:
                    continue
                pior = max(pior, a["peso"] * min(1.0, cob * 1.5))
                tipos.add(a["tipo"])
                datas.append(max(a["inicio"][:10], hoje.isoformat()))
            pont += max(pior, risco_prev.get(dia, 0) * 0.5) * (1.0, 0.9, 0.8, 0.7, 0.6)[k]
        indice = round(pont * fator_mes, 2)
        nv = nivel(indice)
        if datas:
            d0, d1 = min(datas), max(datas)
            fmt = lambda s: f"{s[8:10]}/{s[5:7]}"
            quando = "hoje" if d0 <= hoje.isoformat() and d1 <= hoje.isoformat() else (
                f"de {fmt(max(d0, hoje.isoformat()))} a {fmt(d1)}" if d1 > d0 else f"em {fmt(d0)}")
        else:
            trov = [d["dia"] for d in dias_prev if d["trovoada"] or d["chuva_forte"]]
            ds = [t[8:10] + "/" + t[5:7] for t in trov[:3]]
            quando = (f"no dia {ds[0]}" if len(ds) == 1 else f"nos dias {', '.join(ds)}") if ds else "nos próximos dias"
            tipos |= {"Tempestade"} if trov else set()
        cidade = ref.loc[r, "nome"] if r in ref.index else r
        txt, pal = sugestao(nv, tipos, quando, cidade, r)
        linhas.append({
            "uf": uf, "regiao": r, "chave": f"{uf}|{r}", "cidade_ref": cidade, "demanda_pct": round(float(x.demanda_pct), 1),
            "indice": indice, "nivel": nv, "ordem": {"Reforçar já": 0, "Atenção": 1, "Normal": 2}[nv],
            "alertas": sum(1 for a in alertas if a["_regioes"].get(r, 0) > 0),
            "alertas_agora": sum(1 for a in alertas if a["_regioes"].get(r, 0) > 0 and a["agora"]),
            "tipos": ", ".join(sorted(tipos)), "quando": quando,
            "dias_trovoada": sum(1 for d in dias_prev if d["trovoada"]),
            "proximos_dias": " · ".join(f"{d['dia'][8:10]}/{d['dia'][5:7]}: {d['resumo']}" for d in dias_prev[:3]),
            "fator_mes": round(fator_mes, 2), "sugestao": txt, "palavras": pal,
            # onde o dinheiro rende mais: risco de queda de energia × tamanho da demanda da região
            "prioridade": round(indice * float(x.demanda_pct) / 10, 2),
        })
    linhas.sort(key=lambda l: (l["ordem"], -l["prioridade"]))
    prev_rows = [{"uf": uf, "regiao": r, "cidade": ref.loc[r, "nome"] if r in ref.index else r,
                  "chave": f"{uf}|{r}|{d['dia']}", **d} for r, ds in previsoes.items() for d in ds]
    al_rows = [{k: v for k, v in a.items() if not k.startswith("_") and k != "peso"} for a in alertas]
    return {"clima_regioes": linhas, "clima_alertas": al_rows, "clima_previsao": prev_rows}


def cidades_referencia(base) -> dict[str, str]:
    """A cidade de maior demanda de cada região: {regiao: código IBGE}."""
    top = base.sort_values("potencial_pct", ascending=False).reset_index()
    col = top.columns[0]
    return {r: str(g.iloc[0][col]) for r, g in top.groupby("regiao")}


def guardar_historico(hc: dict, juntas: dict, agora: datetime) -> None:
    """Acumula o que o robô viu: o pior índice de cada região por dia e cada alerta uma vez só.

    Com o tempo isso mostra quais regiões mais recebem alertas em cada mês e permite cruzar com cliques e pedidos.
    """
    dia = agora.date().isoformat()
    reg = hc.setdefault("regioes", {})
    for l in juntas["clima_regioes"]:
        k = f"{dia}|{l['chave']}"
        antigo = reg.get(k)
        if not antigo or l["indice"] > antigo["indice"]:
            reg[k] = {"indice": l["indice"], "nivel": l["nivel"], "tipos": l["tipos"], "alertas": l["alertas_agora"]}
    al = hc.setdefault("alertas", {})
    for a in juntas["clima_alertas"]:
        al.setdefault(a["id"], {k: a[k] for k in ("uf", "tipo", "severidade", "inicio", "fim", "regioes", "demanda_atingida_pct")})
    hc["rodadas"] = hc.get("rodadas", 0) + 1
    hc["atualizado_em"] = agora.isoformat(timespec="minutes")


def tabela_historico(hc: dict) -> list[dict]:
    """Por estado, região e mês: dias com alerta, dias em 'Reforçar já' e índice médio."""
    acc: dict[tuple, dict] = {}
    for k, v in (hc.get("regioes") or {}).items():
        dia, uf, reg = k.split("|", 2)
        c = acc.setdefault((uf, reg, dia[:7]), {"dias": 0, "dias_alerta": 0, "dias_reforcar": 0, "soma": 0.0})
        c["dias"] += 1
        c["dias_alerta"] += v.get("alertas", 0) > 0
        c["dias_reforcar"] += v.get("nivel") == "Reforçar já"
        c["soma"] += v.get("indice", 0)
    return [{"uf": uf, "regiao": reg, "mes": mes, "chave": f"{uf}|{reg}|{mes}", "dias_observados": c["dias"],
             "dias_com_alerta": c["dias_alerta"], "dias_reforcar": c["dias_reforcar"], "indice_medio": round(c["soma"] / c["dias"], 2)}
            for (uf, reg, mes), c in sorted(acc.items())]


def rodar(ufs, hist, pasta, historico_clima=None) -> dict:
    """Busca alertas e previsões, calcula e grava clima_regioes, clima_alertas, clima_previsao e clima_historico.

    historico_clima: arquivo JSON onde o robô acumula o que viu a cada rodada (criado se não existir).
    """
    import pandas as pd

    from .demanda import calcular, pasta_uf

    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    avisos = buscar_avisos()
    agora = datetime.now(BRT)
    juntas: dict[str, list] = {"clima_regioes": [], "clima_alertas": [], "clima_previsao": []}
    falhas = []
    for uf in ufs:
        _, base = calcular(hist, uf=uf)
        prev = {}
        for r, ib in cidades_referencia(base).items():
            try:
                prev[r] = resumir_previsao(buscar_previsao(ib))
            except Exception as e:  # uma cidade sem previsão não para a rodada
                falhas.append(f"{uf} {r}: {e}")
            time.sleep(0.3)
        dm = pd.read_csv(pasta_uf(uf) / "dec_mensal.csv.gz", index_col=0)
        for k, v in analisar(avisos, prev, uf, base, dm, agora).items():
            juntas[k] += v
    hc = {}
    if historico_clima is not None:
        hp = Path(historico_clima)
        hc = json.loads(hp.read_text()) if hp.exists() else {}
        guardar_historico(hc, juntas, agora)
        hp.parent.mkdir(parents=True, exist_ok=True)
        hp.write_text(json.dumps(hc, ensure_ascii=False))
    juntas["clima_historico"] = tabela_historico(hc)
    obs = {
        "clima_regioes": "Índice = soma dos próximos 5 dias; cada dia vale o pior alerta do INMET que pega a região (peso do tipo × "
                         "severidade × parte da demanda atingida) ou o risco da previsão da maior cidade (trovoada, chuva forte, "
                         "rajadas), o que for maior; dias mais distantes pesam menos. Tudo multiplicado pela falta de luz típica do "
                         "mês (ANEEL 2024 a 2026). Reforçar já ≥ 3; Atenção ≥ 1,2. Prioridade = índice × parte da demanda. "
                         "São sugestões: o robô não mexe nos anúncios.",
        "clima_alertas": "Alertas ativos e já emitidos para os próximos dias pelo INMET que pegam municípios de cada estado.",
        "clima_previsao": "Previsão de 5 dias do INMET para a maior cidade de cada região.",
        "clima_historico": "O que o robô acumulou desde que passou a olhar o clima: por região e mês, quantos dias teve alerta, "
                           "quantos ficou em Reforçar já e o índice médio. Serve para cruzar depois com cliques e pedidos.",
    }
    tam = {}
    for nome, rows in juntas.items():
        meta = [{"label": "Fonte", "value": "INMET (alertas e previsão do tempo), ANEEL (falta de luz típica do mês)"},
                {"label": "Atualizado em", "value": agora.strftime("%d/%m/%Y %H:%M") + " (Brasília)"},
                {"label": "Observação", "value": obs[nome]}]
        (pasta / f"{nome}.json").write_text(json.dumps({"rows": rows, "meta": meta}, ensure_ascii=False, allow_nan=False))
        tam[nome] = len(rows)
    return {"tabelas": tam, "falhas_previsao": falhas[:10], "rodadas_no_historico": hc.get("rodadas", 0)}
