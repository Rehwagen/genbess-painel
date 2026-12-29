"""Mapa de demanda GenBess em MG a partir de dados públicos (IBGE, ANEEL, Comex Stat, PNCP).

Para cada serviço, a demanda de um município é a soma ponderada da parte dele em MG em fatores ligados ao serviço
(empregos por setor em 2024, potência fotovoltaica acumulada no cadastro ANEEL), ajustada em até 15% pela falta de luz
(DEC/FEC 2025). Só usa dados de 2024 em diante.
O total junta os serviços com o peso da verba do plano.
"""

import collections
import gzip
import json
import math
import re
import unicodedata
from pathlib import Path

import pandas as pd

from .base_estados import BASE


def norm(s):
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def _json(pasta, nome):
    with gzip.open(Path(pasta) / (nome + ".gz"), "rt", encoding="utf-8") as f:
        return json.load(f)


def pasta_uf(uf: str) -> Path:
    """Base fixa do estado: base/<UF>/ (montada por base_estados.py). MG também aceita a base antiga em base/."""
    p = BASE / uf
    return p if (p / "mun.json.gz").exists() or uf != "MG" else BASE


def _clip(v, a, b):
    return max(a, min(b, v))


def tendencia_dec(decm) -> dict:
    """Variação da falta de luz no estado: 2025 sobre 2024 (ano inteiro) e 2026 sobre 2025 (mesmos meses).

    A previsão de 2027 aplica ao ano de 2026 (completado com o peso que os meses que faltam tiveram em 2025)
    a variação média dos dois anos, limitada entre -25% e +25%.
    """
    meses = decm.dropna(subset=["2025", "2026"]).index.tolist() if "2026" in decm else []
    a24, a25 = (decm[ano].sum(min_count=12) for ano in ("2024", "2025"))
    y25 = decm.loc[meses, "2025"].sum() if meses else float("nan")
    y26 = decm.loc[meses, "2026"].sum() if meses else float("nan")
    return _tendencia(a24, a25, y25, y26, meses)


def _tendencia(a24, a25, y25, y26, meses) -> dict:
    v1 = a25 / a24 - 1 if a24 else float("nan")
    v2 = y26 / y25 - 1 if meses and y25 else float("nan")
    est26 = y26 * a25 / y25 if meses and y25 else float("nan")
    vs = [v for v in (v1, v2) if not math.isnan(v)]
    tend = _clip(sum(vs) / len(vs), -0.25, 0.25) if vs else 0.0
    r = lambda v, n=3: None if v is None or (isinstance(v, float) and math.isnan(v)) else round(float(v), n)
    return {"ano_2024": r(a24, 2), "ano_2025": r(a25, 2), "parcial_2025": r(y25, 2), "parcial_2026": r(y26, 2),
            "estimado_2026": r(est26, 2), "previsto_2027": r(est26 * (1 + tend), 2),
            "var_25_24": r(v1 * 100 if not math.isnan(v1) else None, 1), "var_26_25": r(v2 * 100 if not math.isnan(v2) else None, 1),
            "var_27_26": r(tend * 100, 1) if not math.isnan(est26) else None,
            "meses_2026": len(meses), "ate_mes_2026": max(meses) if meses else None,
            "sem_mes_2026": [m for m in range(1, max(meses) + 1) if m not in meses] if meses else []}


def dec_por_regiao(B, dec, base, decm) -> list[dict]:
    """Falta de luz (DEC, horas por consumidor) de cada região em 2024, 2025 e 2026 e a previsão de 2027.

    Usa os conjuntos elétricos que casam com um município pelo nome (o mesmo casamento do DEC por município).
    """
    arq = Path(B) / "dec_conj_mensal.csv.gz"
    if not arq.exists():
        return []
    cm = pd.read_csv(arq)
    ib = dec.drop_duplicates("IdeConjUndConsumidoras").set_index("IdeConjUndConsumidoras").ibge
    cm["ibge"] = cm.IdeConjUndConsumidoras.map(ib)
    cm = cm[cm.ibge.notna()]
    cm["regiao"] = cm.ibge.map(base.regiao)
    cm = cm[cm.regiao.notna()]
    meses = [m for m in decm.index if "2026" in decm and not math.isnan(decm.loc[m, "2026"])]
    cm["w"] = cm.DEC * cm.NumCon
    g = cm.groupby(["regiao", "AnoIndice", "NumPeriodoIndice"]).agg(w=("w", "sum"), c=("NumCon", "sum"))
    out = []
    for reg, d in g.groupby(level="regiao"):
        dec_reg = (d.w / d.c).droplevel("regiao").unstack("AnoIndice")
        cobertura = d.c.droplevel("regiao").unstack("AnoIndice")
        for ano in (2025, 2026):
            if ano in cobertura and ano - 1 in cobertura:
                dec_reg[ano] = dec_reg[ano].where(cobertura[ano] >= 0.8 * cobertura[ano - 1])
        dec_reg = dec_reg.reindex(index=range(1, 13), columns=[2024, 2025, 2026])
        dec_reg.loc[~dec_reg.index.isin(meses), 2026] = float("nan")
        t = tendencia_dec(dec_reg.rename(columns=str))
        out.append({"regiao": reg, **t})
    return sorted(out, key=lambda x: -(x["var_26_25"] or 0))


def calcular(pncp, comex=None, B=None, uf="MG"):
    """Devolve (resultado, tabela por município) de um estado. As partes (%) somam 100% dentro do estado."""
    B = Path(B) if B else pasta_uf(uf)
    mun = _json(B, "mun.json")
    base = pd.DataFrame([{
        "ibge": str(m["id"]), "nome": m["nome"],
        "intermediaria": m["regiao-imediata"]["regiao-intermediaria"]["nome"].replace("Juíz", "Juiz"),
        "imediata": m["regiao-imediata"]["nome"],
    } for m in mun]).set_index("ibge")

    # --- regiões do plano (por região intermediária do IBGE + ajustes por cidade)
    INTER = {
        "Belo Horizonte": "Grande BH", "Uberlândia": "Triângulo e Alto Paranaíba", "Uberaba": "Triângulo e Alto Paranaíba",
        "Patos de Minas": "Triângulo e Alto Paranaíba", "Varginha": "Sul de Minas", "Pouso Alegre": "Sul de Minas",
        "Ipatinga": "Vale do Aço e Quadrilátero", "Juiz de Fora": "Zona da Mata e Centro-Oeste",
        "Barbacena": "Zona da Mata e Centro-Oeste", "Divinópolis": "Zona da Mata e Centro-Oeste",
        "Montes Claros": "Norte e Noroeste", "Teófilo Otoni": "Leste e Nordeste (Vales)",
        "Governador Valadares": "Leste e Nordeste (Vales)",
    }
    QUADRILATERO = {"Itabira", "Itabirito", "Ouro Preto", "Congonhas", "Mariana", "Conselheiro Lafaiete", "Ouro Branco",
                    "João Monlevade", "Barão de Cocais", "Santa Bárbara", "Catas Altas", "Rio Piracicaba", "Nova Era",
                    "São Gonçalo do Rio Abaixo", "Brumadinho", "Belo Vale", "Jeceaba", "São Brás do Suaçuí"}
    NOROESTE = {"Paracatu", "Unaí", "João Pinheiro", "Vazante", "Buritis", "Arinos", "Bonfinópolis de Minas", "Lagoa Grande",
                "Guarda-Mor", "Brasilândia de Minas", "Dom Bosco", "Natalândia", "Uruana de Minas", "Formoso",
                "Cabeceira Grande", "Chapada Gaúcha", "Urucuia", "Riachinho", "Santa Fé de Minas", "Presidente Olegário"}
    if uf == "MG":
        base["regiao"] = base.intermediaria.map(INTER)
        base.loc[base.nome.isin(QUADRILATERO), "regiao"] = "Vale do Aço e Quadrilátero"
        base.loc[base.nome.isin(NOROESTE), "regiao"] = "Norte e Noroeste"
    else:  # fora de MG as regiões são as regiões intermediárias do IBGE
        base["regiao"] = base.intermediaria

    # --- PIB
    pib = _json(B, "pib.json")
    for v in pib:
        col = {"37": "pib", "517": "va_ind", "513": "va_agro", "6575": "va_serv"}[str(v["id"])]
        for s in v["resultados"][0]["series"]:
            for ano, val in s["serie"].items():
                try:
                    base.loc[s["localidade"]["id"], f"{col}_{ano}"] = float(val)
                except ValueError:
                    pass
    va = _json(B, "va.json")
    for v in va:
        col = {"517": "va_ind", "513": "va_agro", "6575": "va_serv", "525": "va_pub"}[str(v["id"])]
        for s in v["resultados"][0]["series"]:
            val = s["serie"].get("2021")
            try:
                base.loc[s["localidade"]["id"], f"{col}_2021"] = float(val)
            except (TypeError, ValueError):
                pass

    # --- CEMPRE (pessoal ocupado = 707)
    cem = _json(B, "cempre_mun.json")
    for ib, dd in cem.items():
        for k, val in dd.items():
            nome, var, ano = k.rsplit("_", 2)
            if var == "707":
                base.loc[ib, f"po_{nome}_{ano}"] = val
            elif var == "706" and nome == "total":
                base.loc[ib, f"ul_total_{ano}"] = val

    # --- GD solar
    gd = pd.read_csv(B / ("gd.csv.gz" if (B / "gd.csv.gz").exists() else "gd_mg.csv.gz"),
                     dtype={"CodMunicipioIbge": str}).set_index("CodMunicipioIbge")
    base = base.join(gd)
    arq_solar = B / "gd_solar.csv.gz"
    solar_ate = None
    base["gd_solar_kw"] = 0.0
    if arq_solar.is_file():
        solar = pd.read_csv(arq_solar, dtype={"ibge": str}).set_index("ibge")
        base["gd_solar_kw"] = solar.gd_solar_kw.reindex(base.index)
        solar_ate = solar.solar_ate.iloc[0] if not solar.empty else None

    # --- DEC/FEC (conjuntos -> municípios)
    arq_anual = B / "dec_conj_anual.csv.gz"
    dec = pd.read_csv(arq_anual if arq_anual.is_file() else B / "dec_conj.csv.gz")
    if "meses" in dec:
        dec = dec[dec.meses.eq(12)].copy()
    nomes = {" ".join(re.sub(r"[^a-z ]", " ", norm(n)).split()): ib for ib, n in base.nome.items()}
    ALIAS = {"bh": "Belo Horizonte", "ci contagem": "Contagem", "lafaiete": "Conselheiro Lafaiete", "neves": "Ribeirão das Neves",
             "monlevade": "João Monlevade", "valadares": "Governador Valadares", "gv": "Governador Valadares"}
    for a, n in ALIAS.items():
        if (base.nome == n).any():
            nomes.setdefault(a, base.index[base.nome == n][0])
    IGN = {"i", "ii", "iii", "iv", "v", "vi", "centro", "norte", "sul", "leste", "oeste", "urbano", "rural", "distrito", "industrial"}


    def casa(desc):
        t = [w for w in re.sub(r"[^a-z ]", " ", norm(desc)).split() if w not in IGN]
        for k in range(len(t), 0, -1):
            s = " ".join(t[:k])
            if s in nomes:
                return nomes[s]
        return None


    dec["ibge"] = dec.DscConjUndConsumidoras.map(casa)
    d25 = dec[(dec.AnoIndice == 2025) & dec.ibge.notna()]
    if not len(d25):
        d25 = pd.DataFrame({"ibge": [], "DEC": [], "FEC": [], "NumCon": []})
    agg = d25.groupby("ibge").apply(lambda g: pd.Series({
        "dec": (g.DEC * g.NumCon).sum() / g.NumCon.sum(), "fec": (g.FEC * g.NumCon).sum() / g.NumCon.sum(),
        "consumidores": g.NumCon.sum()}), include_groups=False)
    base = base.join(agg)
    # município sem conjunto próprio: usa a média da região imediata
    for col in ("dec", "fec"):
        media = base.groupby("imediata")[col].transform("mean")
        base[col + "_est"] = base[col].isna()
        base[col] = base[col].fillna(media).fillna(base[col].median())
        if base[col].isna().all() and len(dec):  # nenhum conjunto casou pelo nome (ex.: DF): média do estado
            todos = dec[dec.AnoIndice == 2025]
            base[col] = (todos[col.upper()] * todos.NumCon).sum() / todos.NumCon.sum()

    # --- PNCP (licitações)
    pn = pncp

    EXCLUI = re.compile(r"aeross?ol|ozonio|vapor|gerador de (preco|senha|ruido|imagem|sinal|ar|cloro|oxigenio|nitrogenio|vacuo)|fotovolt|solar|nobreak|portatil|gasolina|inverter|ar comprimido|combustive|anaerobiose|rocadeira|motosserra|serralheria|engenharia clinica|camaras? fria|transformador(es)? de potencial")
    TEM = re.compile(r"\bgeradore?s?\b|grupos? (motor )?geradore?s?|\bgmg\b|transferencia automatica|\bqta\b|\busca\b|subestac|eletrocentro")


    def categoria(obj):
        o = norm(obj)
        # “Pontos geradores” em editais de resíduos são locais de coleta.
        o = re.sub(r"\b(?:pontos?|unidades?|fontes?) gerador(?:es|as?)?\b", "", o)
        if not TEM.search(o):
            return None
        if re.search(r"gerador (?:para |de )?estimulacao medular|van der graaff|"
                     r"(?:aquisicao|fornecimento) de (?:oleo diesel|combustivel)"
                     r"|recuperacao d[ae]s? fachadas? .*subestacao", o):
            return None
        if EXCLUI.search(o) and not re.search(r"grupos? (motor )?gerador(?!es ?\? ?gmgs a ser)|kva", o) or re.search(r"combustive|anaerobiose", o):
            return None
        if re.search(r"(locacao|aluguel|locar)", o) and re.search(r"\bgeradore?s?\b|grupos? gerador", o):
            return "Locação"
        if re.search(r"(manutencao|revisao|reparo|conserto|assistencia)", o) and re.search(r"\bgeradore?s?\b|grupos? gerador", o):
            return "Manutenção e retrofit"
        if re.search(r"(?:aquisicao|fornecimento) de (?:\d+(?:\s*\([^)]*\))?\s+)?(?:um\s+)?grupo (?:motor )?gerador", o):
            return "Venda de geradores"
        if re.search(r"transferencia automatica|\bqta\b|\busca\b|regulador de tensao", o):
            return "QTA, painéis e peças"
        if re.search(r"subestac|eletrocentro", o):
            return "Eletrocentros e subestações"
        if re.search(r"\bgeradore?s?\b|grupos? (motor )?gerador|\bgmg\b", o):
            return "Venda de geradores"
        return None


    lic = []
    for x in pn["achados"]:
        c = categoria(x["objeto"])
        if c and x.get("ibge") and str(x["ibge"]) in base.index:
            lic.append({**x, "cat": c})
    lic = pd.DataFrame(lic)
    if len(lic):
        lic["ibge"] = lic.ibge.astype(str)
        base = base.join(lic.groupby("ibge").size().rename("lic_n"))
        base = base.join(lic.groupby("ibge").valor.sum().rename("lic_valor"))
        for c, g in lic.groupby("cat"):
            base = base.join(g.groupby("ibge").size().rename("lic_" + c))
    base = base.fillna({c: 0 for c in base.columns if c.startswith("lic_")})
    if "lic_n" not in base:
        base["lic_n"] = 0

    # --- índices
    num = lambda c: base[c].fillna(0).clip(lower=0)


    def pct(serie):
        """Posição de 0 a 1 entre os 853 municípios, em escala log (tamanho)."""
        return serie.fillna(0).clip(lower=0).map(math.log1p).rank(pct=True)


    P = {
        "porte": pct(num("po_total_2024")), "transf": pct(num("po_transformacao_2024")), "extr": pct(num("po_extrativa_2024")),
        "saude": pct(num("po_saude_2024")), "constr": pct(num("po_construcao_2024")), "varejo": pct(num("po_varejo_2024")),
        "armaz": pct(num("po_armazenagem_2024")), "dados": pct(num("po_info_dados_2024") + num("po_telecom_2024")),
        "aloj": pct(num("po_alojamento_2024")), "aluguel": pct(num("po_aluguel_maquinas_2024")),
        "agro": pct(num("po_agro_2024")), "gd": pct(num("gd_solar_kw")), "lic": pct(num("lic_n")),
    }
    falta_luz = (base.dec.rank(pct=True) * 0.6 + base.fec.rank(pct=True) * 0.4)
    fator_luz = 0.85 + 0.30 * falta_luz  # de 0,85 a 1,15

    PESOS = {
        "Venda de geradores": {"transf": .25, "saude": .15, "dados": .10, "armaz": .10, "varejo": .10, "extr": .10, "porte": .10, "agro": .10},
        "Manutenção e retrofit": {"extr": .30, "transf": .30, "saude": .15, "porte": .25},
        "QTA, painéis e peças": {"gd": .30, "saude": .20, "varejo": .15, "transf": .15, "porte": .20},
        "Eletrocentros": {"extr": .45, "transf": .25, "dados": .15, "porte": .15},
        "Locação": {"constr": .35, "aluguel": .20, "aloj": .15, "agro": .15, "porte": .15},
    }
    # tamanho absoluto importa: um índice relativo puro daria peso igual a cidades pequenas.
    # por isso o potencial final = índice (0-100) x peso econômico do município.
    for serv, pesos in PESOS.items():
        idx = sum(P[k] * w for k, w in pesos.items()) * fator_luz
        lic_col = {"Venda de geradores": "lic_Venda de geradores", "Manutenção e retrofit": "lic_Manutenção e retrofit",
                   "QTA, painéis e peças": "lic_QTA, painéis e peças", "Eletrocentros": "lic_Eletrocentros e subestações",
                   "Locação": "lic_Locação"}[serv]
        bonus = num(lic_col) if lic_col in base else pd.Series(0.0, index=base.index)
        base["idx_" + serv] = (idx * 100 + 3 * bonus.clip(upper=5)).round(1)

    # potencial absoluto: participação de MG em cada fator (soma 100% no estado), por serviço
    DRV = {"porte": num("po_total_2024"), "transf": num("po_transformacao_2024"), "extr": num("po_extrativa_2024"),
           "saude": num("po_saude_2024"), "constr": num("po_construcao_2024"), "varejo": num("po_varejo_2024"),
           "armaz": num("po_armazenagem_2024"), "dados": num("po_info_dados_2024") + num("po_telecom_2024"),
           "aloj": num("po_alojamento_2024"), "aluguel": num("po_aluguel_maquinas_2024"), "agro": num("po_agro_2024"),
           "gd": num("gd_solar_kw")}
    SH = {k: v / (v.sum() or 1) for k, v in DRV.items()}
    for serv, pesos in PESOS.items():
        pot = sum(SH[k] * w for k, w in pesos.items()) * fator_luz
        base["pot_" + serv] = pot / (pot.sum() or 1)
    VERBA = {"Venda de geradores": 10500, "Manutenção e retrofit": 7000, "QTA, painéis e peças": 3600, "Eletrocentros": 2400, "Locação": 2000}
    tot = sum(VERBA.values())
    base["potencial"] = sum(base["pot_" + s] * v / tot for s, v in VERBA.items())
    base["potencial_pct"] = base.potencial / base.potencial.sum() * 100

    # crescimento
    base["cresc_pib"] = (base.pib_2023 / base.pib_2019 - 1) * 100
    base["cresc_emprego"] = (base.po_total_2024 / base.po_total_2022 - 1) * 100
    base["cresc_industria"] = ((base.po_transformacao_2024 + base.po_extrativa_2024.fillna(0)) /
                               (base.po_transformacao_2022 + base.po_extrativa_2022.fillna(0)) - 1) * 100
    base["gd_12m_pct"] = base.gd_kw_12m / base.gd_kw.replace(0, float("nan")) * 100

    # --- meses
    decm = pd.read_csv(B / "dec_mensal.csv.gz", index_col=0)
    anos_dec = [a for a in ("2024", "2025", "2026") if a in decm]
    historico_dec = decm[["2024", "2025"]].mean(axis=1, skipna=False)
    perfil_dec = decm[anos_dec].mean(axis=1)
    tend_uf = tendencia_dec(decm)
    total_2027 = tend_uf["previsto_2027"]
    soma_perfil = perfil_dec.sum(min_count=12)
    comex = (comex or {"data": {"list": []}})["data"]["list"]
    cm = collections.defaultdict(float)
    anos_cm = collections.defaultdict(set)
    for x in comex:
        if x["year"] in ("2022", "2023", "2024", "2025"):
            cm[int(x["monthNumber"])] += float(x["metricFOB"])
            anos_cm[int(x["monthNumber"])].add(x["year"])
    cm_anual = collections.defaultdict(float)
    for x in comex:
        cm_anual[x["year"]] += float(x["metricFOB"])
    faixa = collections.defaultdict(float)
    for x in comex:
        if x["year"] in ("2024", "2025", "2026"):
            n = x["coNcm"]
            f = {"850211": "até 75 kVA", "850212": "75 a 375 kVA", "850213": "acima de 375 kVA"}.get(n[:6], "outros")
            faixa[f] += float(x["metricFOB"])
    lic_mes = lic.groupby("mes").size().to_dict() if len(lic) else {}
    tot_mes = collections.defaultdict(int)
    totais_uf = {k: v for k, v in pn.get("totais", {}).items() if (k.count("|") == 1) == (uf == "MG") and (uf == "MG" or k.startswith(uf + "|"))}
    for k, v in totais_uf.items():
        tot_mes[k.split("|")[-1]] += v or 0

    meses = []
    for m in range(1, 13):
        chave = [k for k in lic_mes if int(k[5:]) == m]
        por_ano = {f"dec_{a}": (None if pd.isna(decm.loc[m, a]) else round(float(decm.loc[m, a]), 3)) for a in anos_dec}
        media = historico_dec.loc[m]
        previsao = round(float(perfil_dec.loc[m] / soma_perfil * total_2027), 3) if total_2027 is not None and soma_perfil > 0 else None
        meses.append({"mes": m, "dec": None if pd.isna(media) else round(float(media), 2), **por_ano,
                      "dec_2027": previsao, "import_fob": round(cm[m] / 4),
                      "licitacoes": int(sum(lic_mes[k] for k in chave))})

    # --- saídas
    reg = base.groupby("regiao").agg(potencial_pct=("potencial_pct", "sum"), municipios=("nome", "size"),
                                     pib=("pib_2023", "sum"), dec=("dec", "median"), lic=("lic_n", "sum"),
                                     gd_kw=("gd_kw", "sum"))
    for s in PESOS:
        reg["pot_" + s] = base.groupby("regiao")["pot_" + s].sum() * 100
    reg["cresc_pib"] = (base.groupby("regiao").pib_2023.sum() / base.groupby("regiao").pib_2019.sum() - 1) * 100
    reg["cresc_emprego"] = (base.groupby("regiao").po_total_2024.sum() / base.groupby("regiao").po_total_2022.sum() - 1) * 100
    reg = reg.sort_values("potencial_pct", ascending=False)

    top = base.sort_values("potencial", ascending=False).head(40)
    cols = ["nome", "regiao", "potencial_pct", "pib_2023", "dec", "fec", "dec_est", "lic_n", "gd_kw", "cresc_pib", "cresc_emprego",
            "po_transformacao_2024", "po_extrativa_2024", "po_saude_2024", "po_construcao_2024"] + ["idx_" + s for s in PESOS]
    top_serv = {s: base.sort_values("pot_" + s, ascending=False).head(10)[["nome", "regiao", "idx_" + s, "pot_" + s]]
                .assign(part=lambda d: d["pot_" + s] * 100).round(2).to_dict("records") for s in PESOS}
    emergentes = base[(base.pib_2023 > 1.5e6)].sort_values("cresc_emprego", ascending=False).head(12)[
        ["nome", "regiao", "cresc_emprego", "cresc_pib", "cresc_industria", "potencial_pct"]]
    falta = base[(base.consumidores > 20000)].sort_values("dec", ascending=False).head(12)[["nome", "regiao", "dec", "fec", "potencial_pct"]]
    solar = base.sort_values("gd_kw", ascending=False).head(12)[["nome", "regiao", "gd_kw", "gd_kw_12m", "gd_emp_n"]]
    if len(lic):
        lic["eventos"] = lic.objeto.map(lambda o: bool(re.search(r"palco|sonoriza|tenda|evento|show|camarim|iluminac", norm(o))))
        lic = lic.drop_duplicates("objeto")
    if len(lic):
        for c in ("data", "id", "orgao", "visto_em"):
            if c not in lic:
                lic[c] = None
        lic["data"] = lic.data.fillna(lic.mes)
    lic_top = (lic[~lic.eventos].sort_values(["data", "mes"], ascending=False)[
        ["mes", "data", "municipio", "cat", "valor", "objeto", "id", "orgao", "visto_em"]].to_dict("records") if len(lic) else [])

    res = {
        "regioes": reg.reset_index().round(2).to_dict("records"),
        "top": top[cols].reset_index().round(2).to_dict("records"),
        "top_servico": top_serv,
        "emergentes": emergentes.reset_index().round(1).to_dict("records"),
        "falta_luz": falta.reset_index().round(2).to_dict("records"),
        "solar": solar.reset_index().round(0).to_dict("records"),
        "meses": meses,
        "dec_regioes": dec_por_regiao(B, dec, base, decm),
        "dec_tendencia": tend_uf,
        "solar_ate": solar_ate,
        "import_anual": {k: round(v) for k, v in sorted(cm_anual.items())},
        "import_faixa": {k: round(v) for k, v in faixa.items()},
        "licitacoes": {"total": int(len(lic)), "por_cat": lic.cat.value_counts().to_dict() if len(lic) else {}, "eventos": int(lic.eventos.sum()) if len(lic) else 0,
                       "valor": float(lic.valor.fillna(0).sum()) if len(lic) else 0, "maiores": lic_top,
                       "meses_cobertos": sorted({k.split("|")[-1] for k in totais_uf}),
                       "total_publicacoes": int(sum(tot_mes.values()))},
        "mapa": base[["potencial_pct", "regiao", "nome", "dec", "dec_est"]].reset_index().round(4).to_dict("records"),
        "dec_conj_casados": float(dec.ibge.notna().mean()) if len(dec) else 0.0,
        "uf": uf,
    }
    # conjunto elétrico da ANEEL -> município (para o aumento de demanda de energia por região)
    base.attrs["conj_ibge"] = {int(k): str(v) for k, v in dec.dropna(subset=["ibge"]).drop_duplicates("IdeConjUndConsumidoras")
                               .set_index("IdeConjUndConsumidoras").ibge.items()}
    return res, base
