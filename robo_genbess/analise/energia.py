"""Aumento da demanda de energia elétrica em cada região: onde a carga cresce, onde a rede está no limite.

Mais consumidores ligados e mais consumo por consumidor querem dizer empresas novas, obras, ampliações e carga nova,
que precisam de gerador, QTA, painel e eletrocentro. Rede carregada perto do limite quer dizer mais queda de energia
e distribuidora sem folga para aumentar a carga: mais procura por gerador de backup. O robô junta quatro fontes
públicas e sugere onde reforçar os anúncios. Não mexe no Google Ads: só sugere.

Fontes (públicas, sem chave):
  ANEEL, indicadores de continuidade (já na base de cada estado): consumidores de cada conjunto elétrico, mês a mês
  ANEEL, INDGER dados técnicos de alimentadores: carregamento máximo de cada alimentador (rede), mês a mês
  ANEEL, SAMP: energia faturada por distribuidora e classe (industrial, comercial, rural...), mês a mês
  ONS, carga de energia diária do subsistema Sudeste/Centro-Oeste (MG, ES, MT e MS), atualizada todo dia

    python -m robo_genbess.analise energia --historico H --saida PASTA

Os arquivos da ANEEL só são baixados quando há publicação nova (o carimbo fica em base/energia.json);
a carga do ONS é lida a cada rodada (cerca de 150 KB).
"""

from __future__ import annotations

import io
import json
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from .base_estados import BASE

BRT = timezone(timedelta(hours=-3))
CABECALHO = {"User-Agent": "robo-genbess/1.0 (analise de energia)"}
CKAN = "https://dadosabertos.aneel.gov.br/api/3/action/package_show?id="
PACOTE_ALIM = "indger-indicadores-gerenciais-da-distribuicao"
RECURSO_ALIM = "indger-dados-tecnicos-alimentadores.parquet"
PACOTE_SAMP = "samp"
ONS = "https://ons-aws-prod-opendata.s3.amazonaws.com/dataset/carga_energia_di/CARGA_ENERGIA_{ano}.csv"
CARIMBO = BASE / "energia.json"
UFS = ("MG", "ES", "MT", "MS")

CLASSES = {"Industrial": "industrial", "Comercial": "comercial", "Rural": "rural", "Residencial": "residencial",
           "Poder público": "publico", "Serviço público": "publico", "Serviço Público": "publico",
           "Iluminação pública": "publico"}
NOME_CLASSE = {"industrial": "Indústria", "comercial": "Comércio e serviços", "rural": "Rural (agro)",
               "residencial": "Residências", "publico": "Poder e serviço público", "outros": "Outros"}

PALAVRAS_ALTA = ["grupo gerador para indústria", "gerador diesel para ampliação de carga", "QTA quadro de transferência automática",
                 "eletrocentro", "venda de gerador de energia", "painel de transferência"]
PALAVRAS_REDE = ["gerador de backup para empresa", "gerador para queda de energia", "QTA para gerador",
                 "locação de gerador", "manutenção de gerador"]
PALAVRAS_BASE = ["manutenção de gerador", "retrofit de gerador", "revisão de grupo gerador", "locação de gerador"]


# ----------------------------------------------------------------------------------------------- downloads

def _abrir(url: str, timeout: int = 120, tentativas: int = 3) -> bytes:
    req = urllib.request.Request(url, headers=CABECALHO)
    for i in range(tentativas):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception:
            if i == tentativas - 1:
                raise
            time.sleep(5 * (i + 1))
    return b""


def _baixar(url: str, destino: Path, tentativas: int = 4) -> Path:
    destino.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers=CABECALHO)
    for i in range(tentativas):  # o portal da ANEEL às vezes responde 502 e volta em seguida
        try:
            with urllib.request.urlopen(req, timeout=600) as r, open(destino, "wb") as f:
                while bloco := r.read(1 << 20):
                    f.write(bloco)
            return destino
        except Exception:
            if i == tentativas - 1:
                raise
            time.sleep(10 * (i + 1))
    return destino


def recursos_aneel(pacote: str) -> dict[str, tuple[str, str]]:
    """{nome do arquivo: (data da última publicação, url)} de um pacote do portal de dados abertos da ANEEL."""
    pkg = json.loads(_abrir(CKAN + pacote, 60))["result"]
    out = {}
    for res in pkg["resources"]:
        nome = res.get("name") or str(res.get("url", "")).rsplit("/", 1)[-1]
        out[nome] = (res.get("last_modified") or res.get("metadata_modified") or "", res["url"])
    return out


def _carimbo() -> dict:
    return json.loads(CARIMBO.read_text()) if CARIMBO.exists() else {}


# ----------------------------------------------------------------------------------------------- bases (ANEEL)

def conjuntos_por_uf(ufs=UFS) -> dict[int, str]:
    """Conjunto elétrico (id da ANEEL) -> estado, pela base de falta de luz de cada estado."""
    out = {}
    for uf in ufs:
        arq = BASE / uf / "dec_conj.csv.gz"
        if arq.exists():
            for c in pd.read_csv(arq, usecols=["IdeConjUndConsumidoras"]).IdeConjUndConsumidoras.unique():
                out[int(c)] = uf
    return out


def _cnpj(v) -> str:
    s = str(v).split(".")[0].strip()
    return s.lstrip("0")


def resumir_alimentadores(a: pd.DataFrame, conj_uf: dict[int, str]) -> tuple[dict[str, pd.DataFrame], dict[str, str]]:
    """Por estado: por conjunto e mês, quantos alimentadores, a soma do carregamento máximo (%) e quantos passam de 80%.

    Devolve também {cnpj da distribuidora: estado}, pelo estado onde ela tem mais conjuntos (para ler o SAMP).
    """
    a = a.copy()
    a["conj"] = pd.to_numeric(a.CodConjuntoUC, errors="coerce")
    a = a[a.conj.isin(list(conj_uf))]
    a["conj"] = a.conj.astype(int)
    a["uf"] = a.conj.map(conj_uf)
    # o arquivo repete linhas (reenvios): fica o envio mais novo de cada alimentador e mês
    a = a.sort_values("DthCarga").drop_duplicates(["NumCNPJ", "CodAlimentador", "DatReferenciaInformada"], keep="last")
    a["pct"] = pd.to_numeric(a.PctCarregamentoMaxAlimentador.astype(str).str.replace(",", "."), errors="coerce")
    a["cnpj"] = a.NumCNPJ.map(_cnpj)
    cnpj_uf = a.groupby("cnpj").uf.agg(lambda s: s.value_counts().index[0]).to_dict()
    a = a[(a.pct > 0) & (a.pct < 300)]
    a["mes"] = a.DatReferenciaInformada.astype(str).str[:7]
    a["acima80"] = a.pct > 80
    g = a.groupby(["uf", "conj", "mes"]).agg(alimentadores=("pct", "size"), soma_pct=("pct", "sum"),
                                             acima_80=("acima80", "sum")).reset_index()
    g["soma_pct"] = g.soma_pct.round(1)
    return {uf: d.drop(columns="uf") for uf, d in g.groupby("uf")}, cnpj_uf


def resumir_samp(s: pd.DataFrame, cnpj_uf: dict[str, str]) -> dict[str, pd.DataFrame]:
    """Por estado, mês e classe: energia consumida (MWh), cativo e livre, sem os refaturamentos.

    Mercado regular: energia TUSD (toda a energia que passa pela rede, cativo e livre). Consumidores com geração própria
    (sistema de compensação, GD): a energia consumida por eles, e não a faturada, que já desconta a energia solar
    compensada; assim o crescimento da energia solar não aparece como queda de demanda.
    """
    tipo = s.NomTipoMercado.astype(str)
    gd = tipo.str.contains("Compensação")
    s = s[~tipo.str.contains("Refaturamento") & ((~gd & (s.DscDetalheMercado == "Energia TUSD (kWh)"))
                                                 | (gd & (s.DscDetalheMercado == "Energia Consumida (kWh)")))].copy()
    s["cnpj"] = s.NumCNPJAgenteDistribuidora.map(_cnpj)
    s["uf"] = s.cnpj.map(cnpj_uf)
    s = s[s.uf.notna()]
    s["classe"] = s.DscClasseConsumoMercado.map(CLASSES).fillna("outros")
    s["mes"] = s.DatCompetencia.astype(str).str[:7]
    s["mwh"] = pd.to_numeric(s.VlrMercado, errors="coerce") / 1000
    g = s.groupby(["uf", "mes", "cnpj", "classe"]).mwh.sum().round(1).reset_index()
    return {uf: d.drop(columns="uf") for uf, d in g.groupby("uf")}


def atualizar_bases(ufs=UFS, pasta: Path = Path("/home/user/aneel_energia"), forcar: bool = False) -> dict:
    """Baixa da ANEEL o que tiver publicação nova e regrava base/<UF>/energia_alim.csv.gz e energia_samp.csv.gz."""
    car = _carimbo()
    out = {}
    conj_uf = conjuntos_por_uf(ufs)
    rec_alim = recursos_aneel(PACOTE_ALIM)
    pub_alim, url_alim = rec_alim[RECURSO_ALIM]
    cnpj_uf = car.get("cnpj_uf") or {}
    if forcar or pub_alim > car.get("alim", "") or not cnpj_uf:
        a = pd.read_parquet(_baixar(url_alim, pasta / "alim.parquet"),
                            columns=["NumCNPJ", "CodConjuntoUC", "CodAlimentador", "DatReferenciaInformada",
                                     "PctCarregamentoMaxAlimentador", "DthCarga"])
        por_uf, cnpj_uf = resumir_alimentadores(a, conj_uf)
        for uf, d in por_uf.items():
            d.to_csv(BASE / uf / "energia_alim.csv.gz", index=False, compression="gzip")
        car.update(alim=pub_alim, cnpj_uf=cnpj_uf)
        out["alimentadores"] = {"atualizado": True, "publicado_em": pub_alim}
    else:
        out["alimentadores"] = {"atualizado": False, "publicado_em": pub_alim}

    rec_samp = recursos_aneel(PACOTE_SAMP)
    hoje = date.today()
    anos = [hoje.year - 2, hoje.year - 1, hoje.year]
    nomes = {ano: f"samp-{ano}.parquet" for ano in anos if f"samp-{ano}.parquet" in rec_samp}
    pub_samp = max(rec_samp[n][0] for n in nomes.values())
    if forcar or pub_samp > car.get("samp", ""):
        partes = []
        for ano, nome in nomes.items():
            arq = _baixar(rec_samp[nome][1], pasta / nome)
            partes.append(pd.read_parquet(arq, columns=["NumCNPJAgenteDistribuidora", "NomTipoMercado", "DscClasseConsumoMercado",
                                                         "DscDetalheMercado", "DatCompetencia", "VlrMercado"]))
        for uf, d in resumir_samp(pd.concat(partes), cnpj_uf).items():
            d.to_csv(BASE / uf / "energia_samp.csv.gz", index=False, compression="gzip")
        car["samp"] = pub_samp
        out["consumo"] = {"atualizado": True, "publicado_em": pub_samp}
    else:
        out["consumo"] = {"atualizado": False, "publicado_em": pub_samp}
    CARIMBO.write_text(json.dumps(car, ensure_ascii=False, indent=1))
    return out


# ----------------------------------------------------------------------------------------------- ONS

def carga_ons(hoje: date | None = None) -> pd.Series:
    """Carga diária (MWmed) do subsistema Sudeste/Centro-Oeste, dos últimos dois anos e do atual."""
    hoje = hoje or date.today()
    partes = []
    for ano in (hoje.year - 2, hoje.year - 1, hoje.year):
        try:
            partes.append(pd.read_csv(io.BytesIO(_abrir(ONS.format(ano=ano), 60)), sep=";"))
        except Exception:
            if ano == hoje.year:
                raise
    d = pd.concat(partes)
    d = d[d.id_subsistema == "SE"]
    return pd.Series(pd.to_numeric(d.val_cargaenergiamwmed, errors="coerce").values,
                     index=pd.to_datetime(d.din_instante)).sort_index().dropna()


def resumo_ons(serie: pd.Series) -> dict:
    """Carga dos últimos 7 dias, 30 dias e 12 meses contra o mesmo período do ano anterior (364 dias antes: mesmos dias da semana)."""
    if not len(serie):
        return {}
    fim = serie.index.max()

    def var(dias):
        atual = serie[(serie.index > fim - pd.Timedelta(days=dias)) & (serie.index <= fim)]
        ant = serie[(serie.index > fim - pd.Timedelta(days=dias + 364)) & (serie.index <= fim - pd.Timedelta(days=364))]
        if len(atual) < dias * 0.8 or len(ant) < dias * 0.8:
            return None, None
        return round(float(atual.mean()), 0), round((atual.mean() / ant.mean() - 1) * 100, 1)

    m7, v7 = var(7)
    m30, v30 = var(30)
    m365, v365 = var(364)
    return {"ons_ate": fim.date().isoformat(), "ons_carga_7d_mwmed": m7, "ons_var_7d_pct": v7,
            "ons_carga_30d_mwmed": m30, "ons_var_30d_pct": v30, "ons_var_12m_pct": v365}


# ----------------------------------------------------------------------------------------------- cálculo

def _mes_ant(mes: str, n: int) -> str:
    a, m = int(mes[:4]), int(mes[5:7])
    t = a * 12 + (m - 1) - n
    return f"{t // 12:04d}-{t % 12 + 1:02d}"


def ultimo_mes_completo(d: pd.DataFrame, col_mes: str, col_id: str, cobertura: float = 0.9) -> str | None:
    """O mês mais recente em que informaram pelo menos 90% dos itens do mês com mais itens."""
    n = d.groupby(col_mes)[col_id].nunique()
    if not len(n):
        return None
    ok = n[n >= cobertura * n.max()]
    return ok.index.max() if len(ok) else None


def consumidores(cm: pd.DataFrame, conj_ibge: dict[int, str]) -> tuple[pd.DataFrame, str | None]:
    """Consumidores de cada conjunto no último mês completo, 12 e 24 meses antes, com o município (se casou pelo nome)."""
    cm = cm.copy()
    cm["mes"] = cm.AnoIndice.astype(int).astype(str) + "-" + cm.NumPeriodoIndice.astype(int).map("{:02d}".format)
    L = ultimo_mes_completo(cm, "mes", "IdeConjUndConsumidoras")
    if not L:
        return pd.DataFrame(), None
    p = cm.pivot_table(index="IdeConjUndConsumidoras", columns="mes", values="NumCon", aggfunc="last")
    out = pd.DataFrame({"agora": p.get(L), "ha_12m": p.get(_mes_ant(L, 12)), "ha_24m": p.get(_mes_ant(L, 24))})
    out.index = out.index.astype(int)
    out["ibge"] = out.index.map(conj_ibge)
    return out, L


def alimentadores(al: pd.DataFrame, conj_ibge: dict[int, str]) -> tuple[pd.DataFrame, str | None]:
    """Carregamento da rede de cada conjunto no último mês completo e 12 meses antes."""
    if not len(al):
        return pd.DataFrame(), None
    M = ultimo_mes_completo(al, "mes", "conj", 0.85)
    if not M:
        return pd.DataFrame(), None
    agora = al[al.mes == M].set_index("conj")
    antes = al[al.mes == _mes_ant(M, 12)].set_index("conj")
    out = pd.DataFrame({"alim": agora.alimentadores, "soma": agora.soma_pct, "acima": agora.acima_80,
                        "alim_12m": antes.alimentadores, "soma_12m": antes.soma_pct, "acima_12m": antes.acima_80})
    out["ibge"] = out.index.map(conj_ibge)
    return out, M


def consumo_estado(samp: pd.DataFrame) -> tuple[dict, list[dict]]:
    """Energia consumida no estado nos últimos 12 meses contra os 12 anteriores, no total e por classe, e a série mensal."""
    if not len(samp):
        return {}, []
    # último mês em que as distribuidoras que somam 97% da energia já informaram
    peso = samp.groupby("cnpj").mwh.sum().sort_values(ascending=False)
    principais = peso[peso.cumsum() <= peso.sum() * 0.97].index.union(peso.index[:1])
    por_mes = samp[samp.cnpj.isin(principais)].groupby("mes").cnpj.nunique()
    L = por_mes[por_mes == len(principais)].index.max()
    tab = samp[samp.mes <= L].pivot_table(index="mes", columns="classe", values="mwh", aggfunc="sum").fillna(0)
    tab["total"] = tab.sum(axis=1)
    ult = [_mes_ant(L, k) for k in range(12)]
    ant = [_mes_ant(L, k) for k in range(12, 24)]
    res = {"consumo_ate": L}
    if all(m in tab.index for m in ult + ant):
        for c in ["total"] + [c for c in NOME_CLASSE if c in tab.columns]:
            a, b = tab.loc[ult, c].sum(), tab.loc[ant, c].sum()
            res[f"cresc_{c}_pct"] = round((a / b - 1) * 100, 1) if b else None
            res[f"{c}_12m_gwh"] = round(a / 1000, 0)
    serie = []
    for mes, r in tab.iterrows():
        if mes < "2024-01":
            continue
        a1 = _mes_ant(mes, 12)
        serie.append({"mes": mes, "consumo_gwh": round(r.total / 1000, 1),
                      **{f"{c}_gwh": round(r.get(c, 0) / 1000, 1) for c in ("industrial", "comercial", "rural", "residencial")},
                      "var_anual_pct": round((r.total / tab.loc[a1, "total"] - 1) * 100, 1) if a1 in tab.index and tab.loc[a1, "total"] else None})
    return res, serie


def _pct(a, b):
    return round((a / b - 1) * 100, 2) if b and a == a and b == b else None


def nivel(cresc: float | None) -> str:
    if cresc is None:
        return "Sem dados"
    return "Forte alta" if cresc >= 4 else "Alta" if cresc >= 2 else "Estável" if cresc >= 0 else "Queda"


def sugestao(nv: str, rede: str, cresc, acima, regiao: str, cidades: list[str]) -> tuple[str, str]:
    """Texto curto do que fazer nos anúncios e as palavras-chave sugeridas."""
    cid = cidades[0] if cidades else regiao
    lista = ", ".join(cidades[:3]) if cidades else regiao
    partes, palavras = [], []
    if nv in ("Forte alta", "Alta"):
        partes.append(f"Consumo de energia crescendo cerca de {cresc:.1f}% ao ano em {regiao}: empresas novas, obras e ampliações "
                      f"ligando carga. Reforçar venda de geradores, QTA, painéis e eletrocentros em {lista}.")
        palavras += PALAVRAS_ALTA
    elif nv == "Estável":
        partes.append(f"Demanda de energia estável em {regiao}: manter o plano, com foco em manutenção e retrofit da base instalada.")
        palavras += PALAVRAS_BASE
    elif nv == "Queda":
        partes.append(f"Consumo de energia caindo em {regiao}: segurar a verba de venda e priorizar manutenção, retrofit e locação.")
        palavras += PALAVRAS_BASE
    else:
        partes.append(f"Ainda sem dados de consumo para {regiao}.")
    if rede != "Normal" and acima is not None:
        inicio = "Rede no limite" if rede == "No limite" else "Rede ficando carregada"
        partes.append(f"{inicio}: {acima:.0f}% dos alimentadores passam de 80% da capacidade. Mais quedas e menos folga para "
                      "aumentar carga com a distribuidora: destacar gerador de backup, QTA e eletrocentro.")
        palavras = PALAVRAS_REDE[:2] + [p for p in palavras if p not in PALAVRAS_REDE[:2]]
    vistos, pal = set(), []
    for p in palavras:
        if p not in vistos:
            vistos.add(p)
            pal.append(p)
    pal = [f"{p} {cid}" for p in pal[:3]] + pal[3:6]
    return " ".join(partes), ", ".join(pal)


# conjuntos elétricos com nome de bairro ou de usina: o município onde ficam (só os que temos certeza)
BAIRROS = {
    "ES": {"ibes": "Vila Velha", "itapoa": "Vila Velha", "carapina": "Serra", "manguinhos": "Serra", "civit": "Serra",
           "goiabeiras": "Vitória", "bento ferreira": "Vitória", "alto lage": "Cariacica", "ceasa": "Cariacica",
           "barra do sahy": "Aracruz", "canivete": "Linhares", "cachoeiro": "Cachoeiro de Itapemirim",
           "sao silvano": "Colatina", "angelo frechiani": "Colatina", "venda nova": "Venda Nova do Imigrante",
           "sao roque": "São Roque do Canaã", "sao gabriel": "São Gabriel da Palha"},
    "MT": {"coxipo": "Cuiabá", "cpa": "Cuiabá", "beira rio": "Cuiabá", "cidade alta": "Cuiabá", "cristo rei": "Várzea Grande",
           "trevo do lagarto": "Várzea Grande", "qurencia do norte": "Querência", "quatro marcos": "São José dos Quatro Marcos",
           "chapada": "Chapada dos Guimarães", "campo novo parecis": "Campo Novo do Parecis",
           "ut sao jose rio claro": "São José do Rio Claro", "sao jose rio claro": "São José do Rio Claro",
           "guaranta": "Guarantã do Norte", "nova canaa": "Nova Canaã do Norte"},
    "MS": {"rio verde": "Rio Verde de Mato Grosso"},
}


def _sem_acento(t: str) -> str:
    import re
    import unicodedata
    t = unicodedata.normalize("NFKD", str(t or ""))
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    t = re.sub(r"_?\d+[,.]?\d*\s*kv", " ", t)
    return " ".join(re.sub(r"[^a-z ]", " ", t).split())


def ligar_conjuntos(uf: str, base: pd.DataFrame, conjuntos: pd.DataFrame) -> dict[int, str]:
    """Conjunto -> município: o casamento da demanda (pelo nome) mais o nome completo ("Mimoso do Sul", que a demanda
    corta no "sul"), o começo do nome do município e os bairros conhecidos."""
    m = dict(base.attrs.get("conj_ibge", {}))
    nomes = {_sem_acento(n): ib for ib, n in base.nome.items()}
    bairros = {k: nomes.get(_sem_acento(v)) for k, v in BAIRROS.get(uf, {}).items()}
    for cid, desc in conjuntos.drop_duplicates("IdeConjUndConsumidoras")[["IdeConjUndConsumidoras", "DscConjUndConsumidoras"]].values:
        cid = int(cid)
        if cid in m:
            continue
        t = _sem_acento(desc)
        ib = nomes.get(t) or bairros.get(t)
        if not ib and len(t) >= 6:
            achados = [i for n, i in nomes.items() if n.startswith(t + " ")]
            ib = achados[0] if len(achados) == 1 else None
        if ib:
            m[cid] = ib
    return m


def analisar(uf: str, base: pd.DataFrame, cm: pd.DataFrame, al: pd.DataFrame, samp: pd.DataFrame, ons: dict) -> dict:
    """Tabelas de um estado: regiões, cidades, resumo do estado e série mensal de consumo.

    base: tabela por município (índice = código IBGE) com nome, regiao e potencial_pct; base.attrs["conj_ibge"] liga
    cada conjunto elétrico a um município.
    """
    conj_ibge = ligar_conjuntos(uf, base, cm) if "DscConjUndConsumidoras" in cm else base.attrs.get("conj_ibge", {})
    cons, L = consumidores(cm, conj_ibge)
    rede, M = alimentadores(al, conj_ibge)
    est, serie = consumo_estado(samp)

    # estado: consumidores (todos os conjuntos, casados ou não) e consumo por consumidor
    tot = cons.dropna(subset=["agora", "ha_12m"]) if len(cons) else cons
    cresc_cons_uf = _pct(tot.agora.sum(), tot.ha_12m.sum()) if len(tot) else None
    cresc_uf = est.get("cresc_total_pct")
    # consumo por consumidor no estado (o SAMP não abre por região): somado ao crescimento de consumidores de cada região
    ajuste = (cresc_uf - cresc_cons_uf) if cresc_uf is not None and cresc_cons_uf is not None else 0.0

    c = cons[cons.ibge.notna()].copy() if len(cons) else pd.DataFrame(columns=["agora", "ha_12m", "ha_24m", "ibge"])
    c["regiao"] = c.ibge.map(base.regiao)
    r = rede[rede.ibge.notna()].copy() if len(rede) else pd.DataFrame(columns=["alim", "soma", "acima", "alim_12m", "soma_12m", "acima_12m", "ibge"])
    r["regiao"] = r.ibge.map(base.regiao)

    # cidades
    cid = c.dropna(subset=["agora"]).groupby("ibge").agg(agora=("agora", "sum"), ha_12m=("ha_12m", "sum"), n12=("ha_12m", "count"))
    cid = cid[cid.n12 > 0]
    cid["novos"] = cid.agora - cid.ha_12m
    cid["cresc"] = (cid.agora / cid.ha_12m - 1) * 100
    rc = r.groupby("ibge").agg(alim=("alim", "sum"), soma=("soma", "sum"), acima=("acima", "sum"))
    cid = cid.join(rc)
    cid = cid.join(base[["nome", "regiao", "potencial_pct"]])
    cid = cid[cid.nome.notna()]

    linhas = []
    reg = base.groupby("regiao").potencial_pct.sum().sort_values(ascending=False)
    for nome_reg, dem in reg.items():
        x = c[(c.regiao == nome_reg)]
        x12 = x.dropna(subset=["agora", "ha_12m"])
        x24 = x.dropna(subset=["ha_12m", "ha_24m"])
        cr_cons = _pct(x12.agora.sum(), x12.ha_12m.sum()) if len(x12) else None
        cr_cons_ant = _pct(x24.ha_12m.sum(), x24.ha_24m.sum()) if len(x24) else None
        y = r[r.regiao == nome_reg]
        n_al = float(y.alim.sum()) if len(y) else 0
        carga = round(float(y.soma.sum() / n_al), 1) if n_al else None
        acima = round(float(y.acima.sum() / n_al * 100), 1) if n_al else None
        y12 = y.dropna(subset=["alim_12m"])
        n12 = float(y12.alim_12m.sum()) if len(y12) else 0
        carga_12 = float(y12.soma_12m.sum() / n12) if n12 else None
        var_carga = round(carga - carga_12, 1) if carga is not None and carga_12 is not None else None
        cresc = round(cr_cons + ajuste, 1) if cr_cons is not None else None
        nv = nivel(cresc)
        rede_nv = "No limite" if (acima or 0) >= 15 else "Atenção" if (acima or 0) >= 5 or (var_carga or 0) >= 5 else "Normal"
        top = cid[cid.regiao == nome_reg].sort_values("novos", ascending=False)
        cidades = list(top.nome.head(3))
        txt, pal = sugestao(nv, rede_nv, cresc, acima, nome_reg, cidades)
        pont = max(cresc or 0, 0) + (acima or 0) / 10 + max(var_carga or 0, 0) / 5
        linhas.append({
            "uf": uf, "regiao": nome_reg, "chave": f"{uf}|{nome_reg}", "demanda_pct": round(float(dem), 1),
            "consumidores": int(x.agora.sum()) if len(x) else None,
            "novos_consumidores_12m": int(x12.agora.sum() - x12.ha_12m.sum()) if len(x12) else None,
            "cresc_consumidores_pct": cr_cons, "cresc_consumidores_ano_anterior_pct": cr_cons_ant,
            "ritmo": (None if cr_cons is None or cr_cons_ant is None else
                      "acelerando" if cr_cons > cr_cons_ant + 0.2 else "desacelerando" if cr_cons < cr_cons_ant - 0.2 else "estável"),
            "cresc_energia_pct": cresc, "crescimento_pct": cresc, "nivel": nv,
            "ordem": {"Forte alta": 0, "Alta": 1, "Estável": 2, "Queda": 3, "Sem dados": 4}[nv],
            "alimentadores": int(n_al) if n_al else None, "carregamento_medio_pct": carga,
            "alimentadores_acima_80_pct": acima, "var_carregamento_pp": var_carga, "rede": rede_nv,
            "cidades_destaque": ", ".join(cidades), "sugestao": txt, "palavras": pal,
            # onde o dinheiro rende mais: crescimento da carga e rede no limite × tamanho da demanda da região
            "prioridade": round(pont * float(dem) / 10, 2),
            "conjuntos": int(len(x)),
        })
    linhas.sort(key=lambda l: -l["prioridade"])
    for i, l in enumerate(linhas):
        l["posicao"] = i + 1

    top = cid[cid.agora >= 3000].sort_values("novos", ascending=False).head(30)
    cidades = [{"uf": uf, "ibge": ib, "chave": f"{uf}|{ib}", "posicao": i + 1, "cidade": t.nome, "regiao": t.regiao,
                "consumidores": int(t.agora), "novos_consumidores_12m": int(t.novos), "cresc_consumidores_pct": round(float(t.cresc), 2),
                "cresc_energia_pct": round(float(t.cresc + ajuste), 1),
                "carregamento_medio_pct": round(float(t.soma / t.alim), 1) if t.alim == t.alim and t.alim else None,
                "alimentadores_acima_80_pct": round(float(t.acima / t.alim * 100), 1) if t.alim == t.alim and t.alim else None,
                "demanda_pct": round(float(t.potencial_pct), 2)}
               for i, (ib, t) in enumerate(top.iterrows())]

    tot_rede = rede if len(rede) else None
    estado = {
        "uf": uf, "consumidores": int(tot.agora.sum()) if len(tot) else None,
        "novos_consumidores_12m": int(tot.agora.sum() - tot.ha_12m.sum()) if len(tot) else None,
        "cresc_consumidores_pct": cresc_cons_uf, "consumidores_ate": L,
        **est, **ons,
        "carregamento_medio_pct": round(float(tot_rede.soma.sum() / tot_rede.alim.sum()), 1) if tot_rede is not None and tot_rede.alim.sum() else None,
        "alimentadores_acima_80_pct": round(float(tot_rede.acima.sum() / tot_rede.alim.sum() * 100), 1) if tot_rede is not None and tot_rede.alim.sum() else None,
        "rede_ate": M,
        "regioes_em_alta": sum(1 for l in linhas if l["nivel"] in ("Forte alta", "Alta")),
        "regioes_forte_alta": sum(1 for l in linhas if l["nivel"] == "Forte alta"),
        "regioes_rede_limite": sum(1 for l in linhas if l["rede"] == "No limite"),
        "regioes": len(linhas),
        "conjuntos_casados_pct": round(float(cons.ibge.notna().mean() * 100), 0) if len(cons) else None,
    }
    mensal = [{"uf": uf, "chave": f"{uf}|{s['mes']}", **s} for s in serie]
    return {"energia_regioes": linhas, "energia_cidades": cidades, "energia_estado": [estado], "energia_mensal": mensal}


def _ler(uf: str, nome: str, **kw) -> pd.DataFrame:
    arq = BASE / uf / nome
    return pd.read_csv(arq, **kw) if arq.exists() else pd.DataFrame()


def rodar(ufs, hist, pasta, atualizar: bool = True, consultar_ons: bool = True) -> dict:
    """Atualiza as bases da ANEEL se houver publicação nova, lê a carga do ONS e grava as tabelas de energia."""
    from .demanda import calcular, pasta_uf

    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    avisos = []
    aneel = {}
    if atualizar:
        try:
            aneel = atualizar_bases(ufs)
        except Exception as e:  # ANEEL fora do ar: segue com a base do repositório
            avisos.append(f"ANEEL: {e}")
    ons = {}
    if consultar_ons:
        try:
            ons = resumo_ons(carga_ons())
        except Exception as e:
            avisos.append(f"ONS: {e}")
    agora = datetime.now(BRT)
    juntas: dict[str, list] = {"energia_regioes": [], "energia_cidades": [], "energia_estado": [], "energia_mensal": []}
    for uf in ufs:
        _, base = calcular(hist, uf=uf)
        cm = pd.read_csv(pasta_uf(uf) / "dec_conj_mensal.csv.gz")
        al = _ler(uf, "energia_alim.csv.gz", dtype={"mes": str})
        sp = _ler(uf, "energia_samp.csv.gz", dtype={"mes": str, "cnpj": str})
        for k, v in analisar(uf, base, cm, al, sp, ons).items():
            juntas[k] += v
    est = {e["uf"]: e for e in juntas["energia_estado"]}
    datas = "; ".join(f"{u}: consumidores até {e.get('consumidores_ate')}, consumo até {e.get('consumo_ate')}, rede até {e.get('rede_ate')}"
                      for u, e in est.items())
    obs = {
        "energia_regioes": "Aumento estimado do consumo de energia (%/ano) = crescimento dos consumidores ligados na região em 12 meses "
                           "(ANEEL, conjuntos elétricos ligados a um município pelo nome) + variação do consumo por consumidor no estado "
                           "(ANEEL SAMP, energia consumida nos últimos 12 meses contra os 12 anteriores, com os consumidores que têm energia solar). Forte alta ≥ 4%; Alta ≥ 2%; "
                           "Estável ≥ 0. Rede no limite: 15% ou mais dos alimentadores acima de 80% da capacidade (ANEEL INDGER). "
                           "Prioridade = (crescimento + rede carregada) × parte da demanda. São sugestões: o robô não mexe nos anúncios.",
        "energia_cidades": "As 30 cidades (com 3 mil consumidores ou mais) que mais ganharam consumidores de energia em 12 meses.",
        "energia_estado": "Resumo do estado: consumidores, energia consumida por classe (ANEEL SAMP) e carga diária do ONS no "
                          "subsistema Sudeste/Centro-Oeste, que atende MG, ES, MT e MS.",
        "energia_mensal": "Energia consumida no estado (mercado regular e consumidores com geração própria), mês a mês, por classe (ANEEL SAMP), com a variação contra o mesmo mês do ano anterior.",
    }
    tam = {}
    for nome, rows in juntas.items():
        fonte = "ANEEL (consumidores por conjunto, alimentadores INDGER, mercado SAMP)"
        if ons:
            fonte += " e ONS (carga diária)"
        meta = [{"label": "Fonte", "value": fonte},
                {"label": "Atualizado em", "value": agora.strftime("%d/%m/%Y %H:%M") + " (Brasília)"},
                {"label": "Dados até", "value": datas + (f"; ONS até {ons.get('ons_ate')}" if ons else "")},
                {"label": "Observação", "value": obs[nome]}]
        (pasta / f"{nome}.json").write_text(json.dumps({"rows": rows, "meta": meta}, ensure_ascii=False, allow_nan=False))
        tam[nome] = len(rows)
    return {"tabelas": tam, "aneel": aneel, "ons_ate": ons.get("ons_ate"), "avisos": avisos,
            # "Forte alta" (≥ 4% ao ano) e "em alta" (Forte alta + Alta, ≥ 2%), com os nomes, como no painel
            "forte_alta": {u: [l["regiao"] for l in juntas["energia_regioes"] if l["uf"] == u and l["nivel"] == "Forte alta"] for u in est},
            "em_alta": {u: [l["regiao"] for l in juntas["energia_regioes"] if l["uf"] == u and l["nivel"] in ("Forte alta", "Alta")] for u in est},
            "rede_no_limite": {u: [l["regiao"] for l in juntas["energia_regioes"] if l["uf"] == u and l["rede"] == "No limite"] for u in est}}


def main(argv=None) -> None:
    import argparse

    ap = argparse.ArgumentParser(prog="python -m robo_genbess.analise.energia")
    ap.add_argument("passo", choices=["atualizar"])
    ap.add_argument("--ufs", default=",".join(UFS))
    ap.add_argument("--forcar", action="store_true", help="baixa da ANEEL mesmo sem publicação nova")
    a = ap.parse_args(argv)
    ufs = tuple(u.strip().upper() for u in a.ufs.split(",") if u.strip())
    print(json.dumps(atualizar_bases(ufs, forcar=a.forcar), ensure_ascii=False))


if __name__ == "__main__":
    main()
