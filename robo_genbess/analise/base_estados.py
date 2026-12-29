"""Monta a base fixa de dados públicos de um estado em robo_genbess/analise/base/<UF>/.

    python -m robo_genbess.analise.base_estados SP RJ ES --aneel PASTA

Baixa do IBGE (municípios, PIB, valor adicionado, empregos por setor no CEMPRE 2022 e 2024 e contornos) e
lê da ANEEL a energia solar instalada (geração distribuída) e a falta de luz (DEC/FEC por conjunto elétrico).
Os dois arquivos da ANEEL são grandes (cerca de 160 MB) e vêm do portal de dados abertos:
  empreendimento-geracao-distribuida.parquet e indicadores-continuidade-coletivos-2020-2029.parquet
Baixe-os uma vez para PASTA (nomes gd.parquet e cont.parquet). Só roda quando entra um estado novo
ou uma vez por ano, para atualizar os números; não faz parte da rodada a cada 6 horas.
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import time
import unicodedata
import urllib.request
from datetime import date, timedelta
from pathlib import Path

BASE = Path(os.environ.get("GENBESS_BASE_ANALISE", Path(__file__).parent / "base"))
IBGE = "https://servicodados.ibge.gov.br/api"

UFS = {"RO": 11, "AC": 12, "AM": 13, "RR": 14, "PA": 15, "AP": 16, "TO": 17, "MA": 21, "PI": 22, "CE": 23, "RN": 24,
       "PB": 25, "PE": 26, "AL": 27, "SE": 28, "BA": 29, "MG": 31, "ES": 32, "RJ": 33, "SP": 35, "PR": 41, "SC": 42,
       "RS": 43, "MS": 50, "MT": 51, "GO": 52, "DF": 53}
NOMES = {"RO": "Rondônia", "AC": "Acre", "AM": "Amazonas", "RR": "Roraima", "PA": "Pará", "AP": "Amapá", "TO": "Tocantins",
         "MA": "Maranhão", "PI": "Piauí", "CE": "Ceará", "RN": "Rio Grande do Norte", "PB": "Paraíba", "PE": "Pernambuco",
         "AL": "Alagoas", "SE": "Sergipe", "BA": "Bahia", "MG": "Minas Gerais", "ES": "Espírito Santo", "RJ": "Rio de Janeiro",
         "SP": "São Paulo", "PR": "Paraná", "SC": "Santa Catarina", "RS": "Rio Grande do Sul", "MS": "Mato Grosso do Sul",
         "MT": "Mato Grosso", "GO": "Goiás", "DF": "Distrito Federal"}

# CEMPRE (tabela 9528 do SIDRA): setor -> categoria da CNAE 2.0
CNAE = {"total": 117897, "agro": 116830, "extrativa": 116880, "transformacao": 116910, "construcao": 117329,
        "varejo": 117438, "armazenagem": 117521, "alojamento": 117544, "telecom": 117581, "info_dados": 117601,
        "aluguel_maquinas": 117724, "saude": 117811}


def _get(url: str, tentativas: int = 6):
    for i in range(tentativas):
        try:
            with urllib.request.urlopen(url, timeout=180) as r:
                return json.loads(r.read())
        except Exception:
            if i == tentativas - 1:
                raise
            time.sleep(5 * (i + 1))


def _grava(pasta: Path, nome: str, dados) -> None:
    with gzip.open(pasta / (nome + ".gz"), "wt", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, separators=(",", ":"))


def _norm(s):
    s = unicodedata.normalize("NFKD", s or "")
    return " ".join(re.sub(r"[^a-z ]", " ", "".join(c for c in s if not unicodedata.combining(c)).lower()).split())


def ibge(uf: str, pasta: Path) -> list[dict]:
    cod = UFS[uf]
    mun = _get(f"{IBGE}/v1/localidades/estados/{cod}/municipios")
    _grava(pasta, "mun.json", mun)
    loc = f"N6[N3[{cod}]]"
    _grava(pasta, "pib.json", _get(f"{IBGE}/v3/agregados/5938/periodos/2019|2023/variaveis/37|517|513|6575?localidades={loc}"))
    _grava(pasta, "va.json", _get(f"{IBGE}/v3/agregados/5938/periodos/2021/variaveis/517|513|6575|525?localidades={loc}"))

    nome_cat = {v: k for k, v in CNAE.items()}
    cem: dict[str, dict] = {}
    cats = ",".join(str(c) for c in CNAE.values())
    for ano in (2022, 2024):
        d = _get(f"{IBGE}/v3/agregados/9528/periodos/{ano}/variaveis/706|707?localidades={loc}&classificacao=12762[{cats}]")
        for var in d:
            for r in var["resultados"]:
                cat = nome_cat[int(next(iter(r["classificacoes"][0]["categoria"])))]
                for s in r["series"]:
                    v = s["serie"].get(str(ano))
                    try:
                        v = float(v)
                    except (TypeError, ValueError):
                        v = None
                    cem.setdefault(s["localidade"]["id"], {})[f"{cat}_{var['id']}_{ano}"] = v
    _grava(pasta, "cempre_mun.json", cem)

    malha = _get(f"{IBGE}/v3/malhas/estados/{cod}?formato=application/vnd.geo+json&intrarregiao=municipio&qualidade=minima")
    for f in malha["features"]:  # 4 casas decimais bastam para o mapa
        f["geometry"]["coordinates"] = _arredonda(f["geometry"]["coordinates"])
    _grava(pasta, "malha.json", malha)
    return mun


def _arredonda(c):
    return [round(x, 4) for x in c] if c and isinstance(c[0], (int, float)) else [_arredonda(x) for x in c]


def aneel(uf: str, pasta: Path, mun: list[dict], dir_aneel: Path, hoje: date | None = None) -> dict:
    import pandas as pd

    hoje = hoje or date.today()
    gd = pd.read_parquet(dir_aneel / "gd.parquet", columns=["SigUF", "CodMunicipioIbge", "MdaPotenciaInstaladaKW",
                                                               "DthAtualizaCadastralEmpreend", "SigTipoConsumidor",
                                                               "NumCNPJDistribuidora"])
    cnpj_uf = gd.groupby("NumCNPJDistribuidora").SigUF.agg(lambda s: s.value_counts().index[0])
    g = gd[gd.SigUF == uf].copy()
    g["kw"] = pd.to_numeric(g.MdaPotenciaInstaladaKW.astype(str).str.replace(",", "."), errors="coerce").fillna(0)
    g["dt"] = pd.to_datetime(g.DthAtualizaCadastralEmpreend, errors="coerce")
    ini = pd.Timestamp(hoje - timedelta(days=365))
    out = g.groupby("CodMunicipioIbge").agg(gd_n=("kw", "size"), gd_kw=("kw", "sum"))
    out["gd_emp_n"] = g[g.SigTipoConsumidor == "PJ"].groupby("CodMunicipioIbge").size()
    out["gd_kw_12m"] = g[g.dt >= ini].groupby("CodMunicipioIbge").kw.sum()
    out = out.fillna(0)
    out.index = out.index.astype(str).str.replace(r"\.0$", "", regex=True)
    out.index.name = "CodMunicipioIbge"
    out.round(2).to_csv(pasta / "gd.csv.gz", compression="gzip")

    c = pd.read_parquet(dir_aneel / "cont.parquet")
    c = c[c.SigIndicador.isin(["DEC", "FEC", "NumCon"]) & c.AnoIndice.isin(ANOS_DEC)]
    c = c.assign(SigAgente=c.SigAgente.str.strip(), uf=c.NumCNPJ.astype(str).str.lstrip("0").map(
        {str(k).lstrip("0"): v for k, v in cnpj_uf.items()}))
    c = c[c.uf == uf]
    # o arquivo repete linhas (reenvios): fica um valor por conjunto, ano, mês e indicador
    p = c.pivot_table(index=["SigAgente", "IdeConjUndConsumidoras", "DscConjUndConsumidoras", "AnoIndice", "NumPeriodoIndice"],
                      columns="SigIndicador", values="VlrIndiceEnviado", aggfunc="last").reset_index()
    for col in ("DEC", "FEC", "NumCon"):
        p[col] = pd.to_numeric(p[col], errors="coerce")

    _dec_mensal(p).to_csv(pasta / "dec_mensal.csv.gz", compression="gzip")
    _dec_conj_mensal(p).to_csv(pasta / "dec_conj_mensal.csv.gz", compression="gzip", index=False)

    anual = p[p.AnoIndice.isin([2024, 2025])].groupby(["SigAgente", "IdeConjUndConsumidoras", "DscConjUndConsumidoras", "AnoIndice"]).agg(
        DEC=("DEC", "sum"), FEC=("FEC", "sum"), NumCon=("NumCon", "mean"), meses=("DEC", "count")).reset_index()
    anual = anual[anual.meses >= 10]
    anual.to_csv(pasta / "dec_conj.csv.gz", compression="gzip", index=False)
    return {"gd_municipios": len(out), "conjuntos": int(anual.IdeConjUndConsumidoras.nunique())}


ANOS_DEC = [2022, 2023, 2024, 2025, 2026]


def _dec_mensal(p):
    """Falta de luz mês a mês no estado (DEC médio ponderado pelos consumidores).

    Um mês só entra quando os conjuntos que já informaram somam pelo menos 80% dos consumidores do mesmo mês
    no ano anterior: as distribuidoras enviam com atraso e um mês com poucos conjuntos distorce a média.
    """
    import pandas as pd

    p = p[p.DEC.notna() & p.NumCon.notna()].copy()
    p["w"] = p.DEC * p.NumCon
    g = p.groupby(["NumPeriodoIndice", "AnoIndice"]).agg(w=("w", "sum"), con=("NumCon", "sum"))
    mens = (g.w / g.con).unstack()
    con = g.con.unstack()
    for ano in mens.columns:
        if ano - 1 in con.columns:
            mens.loc[con[ano] < 0.8 * con[ano - 1], ano] = float("nan")
    mens = mens.reindex(range(1, 13))
    mens.columns = [str(x) for x in mens.columns]
    mens.index.name = "NumPeriodoIndice"
    return mens


def _dec_conj_mensal(p):
    """Falta de luz de cada conjunto elétrico, mês a mês, de 2024 em diante (para comparar as regiões ano a ano)."""
    q = p[(p.AnoIndice >= 2024) & p.DEC.notna() & p.NumCon.notna()]
    q = q[["SigAgente", "IdeConjUndConsumidoras", "DscConjUndConsumidoras", "AnoIndice", "NumPeriodoIndice", "DEC", "NumCon"]]
    return q.assign(DEC=q.DEC.round(3), NumCon=q.NumCon.round(0).astype(int)).sort_values(
        ["SigAgente", "IdeConjUndConsumidoras", "AnoIndice", "NumPeriodoIndice"])


def atualizar_dec(uf: str, cont: Path) -> dict:
    """Atualiza a falta de luz mensal e anual de um estado com o arquivo de continuidade da ANEEL.

    As distribuidoras do estado são as que já estão na base (dec_conj). Roda quando a ANEEL publica meses novos.
    """
    import pandas as pd

    pasta = BASE / uf
    agentes = set(pd.read_csv(pasta / "dec_conj.csv.gz").SigAgente.str.strip())
    c = pd.read_parquet(cont, columns=["SigAgente", "IdeConjUndConsumidoras", "DscConjUndConsumidoras", "SigIndicador",
                                       "AnoIndice", "NumPeriodoIndice", "VlrIndiceEnviado"])
    c = c[c.SigIndicador.isin(["DEC", "FEC", "NumCon"]) & c.AnoIndice.isin(ANOS_DEC)]
    c = c.assign(SigAgente=c.SigAgente.str.strip())
    c = c[c.SigAgente.isin(agentes)]
    p = c.pivot_table(index=["SigAgente", "IdeConjUndConsumidoras", "DscConjUndConsumidoras", "AnoIndice", "NumPeriodoIndice"],
                      columns="SigIndicador", values="VlrIndiceEnviado", aggfunc="last").reset_index()
    for col in ("DEC", "FEC", "NumCon"):
        p[col] = pd.to_numeric(p[col].astype(str).str.replace(",", "."), errors="coerce")
    mens = _dec_mensal(p)
    mens.to_csv(pasta / "dec_mensal.csv.gz", compression="gzip")
    _dec_conj_mensal(p).to_csv(pasta / "dec_conj_mensal.csv.gz", compression="gzip", index=False)
    chaves = ["SigAgente", "IdeConjUndConsumidoras", "DscConjUndConsumidoras", "AnoIndice"]
    completos = p[p.AnoIndice.isin([2024, 2025])].dropna(subset=["DEC", "FEC", "NumCon"])
    anual = completos.groupby(chaves, as_index=False).agg(
        DEC=("DEC", "sum"), FEC=("FEC", "sum"), NumCon=("NumCon", "mean"), meses=("NumPeriodoIndice", "nunique"),
    )
    anual[anual.meses.eq(12)].to_csv(pasta / "dec_conj_anual.csv.gz", compression="gzip", index=False)
    return {"uf": uf, "meses_2026": int(mens["2026"].notna().sum()) if "2026" in mens else 0}


def atualizar_solar(ufs, arquivo: Path) -> dict:
    """Soma a potência fotovoltaica do cadastro, por município e data da base."""
    import pandas as pd

    colunas = ["DatGeracaoConjuntoDados", "SigUF", "CodMunicipioIbge",
               "SigTipoGeracao", "MdaPotenciaInstaladaKW"]
    gd = pd.read_parquet(arquivo, columns=colunas, filters=[("SigTipoGeracao", "=", "UFV")])
    gd = gd[gd.SigUF.isin(ufs)].copy()
    data = pd.to_datetime(gd.DatGeracaoConjuntoDados, errors="coerce").max()
    if pd.isna(data) or set(gd.SigUF) != set(ufs):
        raise ValueError("Cadastro UFV sem data de referência ou sem todos os estados solicitados.")
    gd["kw"] = pd.to_numeric(gd.MdaPotenciaInstaladaKW.astype(str).str.replace(",", "."), errors="coerce")
    gd["ibge"] = pd.to_numeric(gd.CodMunicipioIbge, errors="coerce").astype("Int64")
    carimbo = data.date().isoformat()
    contagem = {}
    for uf, dados in gd.dropna(subset=["ibge", "kw"]).groupby("SigUF"):
        quadro = dados.groupby("ibge").kw.sum().round(2).rename("gd_solar_kw").to_frame()
        quadro["solar_ate"] = carimbo
        destino = BASE / uf / "gd_solar.csv.gz"
        temporario = destino.with_suffix(".tmp")
        quadro.to_csv(temporario, compression="gzip")
        temporario.replace(destino)
        contagem[uf] = len(quadro)
    return {"data_base": carimbo, "municipios": contagem}


def montar(uf: str, dir_aneel: Path) -> dict:
    pasta = BASE / uf
    pasta.mkdir(parents=True, exist_ok=True)
    mun = ibge(uf, pasta)
    r = aneel(uf, pasta, mun, dir_aneel)
    return {"uf": uf, "municipios": len(mun), **r}


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m robo_genbess.analise.base_estados")
    ap.add_argument("ufs", nargs="+")
    ap.add_argument("--aneel", type=Path, required=True, help="pasta com gd.parquet e cont.parquet da ANEEL")
    ap.add_argument("--so-dec", action="store_true", help="atualiza a falta de luz mensal e anual (cont.parquet)")
    ap.add_argument("--so-solar", action="store_true", help="atualiza só a potência fotovoltaica acumulada (gd.parquet)")
    a = ap.parse_args(argv)
    if a.so_solar:
        if a.so_dec:
            ap.error("Use apenas um dos modos de atualização.")
        print(json.dumps(atualizar_solar(tuple(uf.upper() for uf in a.ufs), a.aneel / "gd.parquet")))
        return
    if a.so_dec:
        for uf in a.ufs:
            print(json.dumps(atualizar_dec(uf.upper(), a.aneel / "cont.parquet"), ensure_ascii=False), flush=True)
        return
    for uf in a.ufs:
        print(json.dumps(montar(uf.upper(), a.aneel), ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
