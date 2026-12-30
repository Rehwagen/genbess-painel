"""Busca de dados públicos que mudam com frequência: compras públicas (PNCP) e importação (Comex Stat).

Só faz leituras em APIs públicas e abertas. Nada aqui mexe em Google Ads ou gasta dinheiro.
"""

from __future__ import annotations

import json
import re
import time
import unicodedata
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from http.client import HTTPException

PNCP = "https://pncp.gov.br/api/consulta/v1/contratacoes/publicacao"
COMEX = "https://api-comexstat.mdic.gov.br/general"
MODALIDADES = (6, 8)  # 6 = pregão eletrônico, 8 = dispensa
PALAVRAS = re.compile(r"gerador|transferencia automatica|\bqta\b|\busca\b|eletrocentro|subestacao|painel eletrico")
INICIO_HISTORICO = date(2024, 1, 1)


def norm(s: str | None) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def _get(url: str, prazo: float, tentativas: int = 8):
    """GET com espera educada: o PNCP devolve 429 quando recebe pedidos rápidos demais."""
    for i in range(tentativas):
        resta = prazo - time.monotonic()
        if resta <= 0:
            return None
        try:
            with urllib.request.urlopen(url, timeout=min(40, resta)) as r:
                if r.status == 204:
                    return {"data": [], "totalPaginas": 0, "totalRegistros": 0}
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code not in (408, 429) and e.code < 500:
                return None
            espera = 15 * (i + 1) if e.code == 429 else 3
            retry = e.headers.get("Retry-After") if e.headers else None
            if retry:
                try:
                    segundos = float(retry) if retry.isdigit() else parsedate_to_datetime(retry).timestamp() - time.time()
                    espera = max(espera, segundos)
                except (TypeError, ValueError, OverflowError):
                    pass
        except (OSError, ValueError, HTTPException):
            espera = 3
        if i + 1 == tentativas or espera >= prazo - time.monotonic():
            return None
        time.sleep(espera)
    return None


def link_pncp(numero_controle: str | None) -> str | None:
    """'21040001000130-1-000235/2025' -> página do edital no PNCP."""
    m = re.match(r"(\d{14})-\d+-(\d+)/(\d{4})", numero_controle or "")
    return f"https://pncp.gov.br/app/editais/{m[1]}/{m[3]}/{int(m[2])}" if m else None


def _achado(x: dict, mod: int) -> dict:
    u = x.get("unidadeOrgao") or {}
    pub = (x.get("dataPublicacaoPncp") or "")[:10]
    return {"mes": pub[:7], "data": pub, "mod": mod, "objeto": x.get("objetoCompra"), "valor": x.get("valorTotalEstimado"),
            "ibge": u.get("codigoIbge"), "municipio": u.get("municipioNome"), "orgao": u.get("nomeUnidade"),
            "id": x.get("numeroControlePNCP")}


def buscar_pncp(inicio: date, fim: date, mod: int, limite_segundos: float = 480, uf: str = "MG",
                pagina_inicial: int = 1) -> tuple[list[dict], int, bool, int]:
    """Publicações de órgãos do estado entre as datas que citam gerador, QTA, subestação etc.

    Devolve (achados, total de publicações no período, completo?, próxima página). Para quando passa do limite
    de tempo, para caber numa rodada agendada; a rodada seguinte continua da próxima página.
    """
    prazo = time.monotonic() + limite_segundos
    achados, pag, paginas, total = [], pagina_inicial, pagina_inicial, 0
    while pag <= paginas:
        d = _get(f"{PNCP}?dataInicial={inicio:%Y%m%d}&dataFinal={fim:%Y%m%d}&codigoModalidadeContratacao={mod}"
                 f"&uf={uf}&pagina={pag}&tamanhoPagina=50", prazo)
        if d is None:
            return achados, total, False, pag
        paginas, total = d.get("totalPaginas") or 0, d.get("totalRegistros") or 0
        achados += [{**_achado(x, mod), "uf": uf} for x in d.get("data", []) if PALAVRAS.search(norm(x.get("objetoCompra")))]
        pag += 1
        if pag <= paginas:
            time.sleep(min(0.3, max(0, prazo - time.monotonic())))
    return achados, total, True, pag


def _mes(d: date) -> tuple[date, date]:
    a = d.replace(day=1)
    b = date(a.year + a.month // 12, a.month % 12 + 1, 1) - timedelta(days=1)
    return a, b


def historico_vazio() -> dict:
    return {"achados": [], "totais": {}, "atualizado_em": None}


def chave(uf: str, mod: int, mes: str) -> str:
    """Chave de um mês lido. MG mantém o formato antigo ("6|2026-01") para não perder o histórico já lido."""
    return f"{mod}|{mes}" if uf == "MG" else f"{uf}|{mod}|{mes}"


def juntar(hist: dict, novos: list[dict]) -> int:
    """Junta sem repetir (pelo número de controle do PNCP). Devolve quantos eram novos."""
    vistos = {a.get("id") or a.get("objeto") for a in hist["achados"]}
    n = 0
    for a in novos:
        k = a.get("id") or a.get("objeto")
        if k not in vistos:
            vistos.add(k)
            a.setdefault("visto_em", date.today().isoformat())
            hist["achados"].append(a)
            n += 1
    return n


def atualizar_recentes(hist: dict, dias: int = 10, limite_segundos: float = 480, ufs: tuple[str, ...] = ("MG",)) -> dict:
    """Busca os últimos dias (com folga, porque órgãos publicam com atraso), estado por estado.

    Começa pelos estados e modalidades lidos há mais tempo; o que não couber no tempo fica para a próxima rodada.
    """
    fim = date.today()
    ini = fim - timedelta(days=dias)
    feitos = hist.setdefault("recentes_em", {})
    tentativas = hist.setdefault("recentes_tentativas_em", {})
    chaves = (f"{uf}|{mod}" for uf in ufs for mod in MODALIDADES)
    pares = sorted(chaves, key=lambda k: max(feitos.get(k, ""), tentativas.get(k, "")))
    t0, resumo = time.monotonic(), {}
    for chave_par in pares:
        resta = limite_segundos - (time.monotonic() - t0)
        if resta < 20:
            break
        uf, mod = chave_par.split("|")
        achados, total, completo, prox = buscar_pncp(ini, fim, int(mod), min(resta, 45), uf)
        tentativas[chave_par] = datetime.now().isoformat(timespec="seconds")
        resumo[chave_par] = {"novos": juntar(hist, achados), "publicacoes": total,
                           "completo": completo, "paginas_lidas": max(0, prox - 1)}
        if completo:
            feitos[chave_par] = tentativas[chave_par]
    hist["atualizado_em"] = datetime.now().isoformat(timespec="seconds")
    return resumo


def proximo_mes_faltando(hist: dict, hoje: date | None = None, ufs: tuple[str, ...] = ("MG",)):
    """O mês fechado mais recente que ainda não foi lido por completo, até o mês passado.

    Com um estado só devolve (mês, modalidade); com vários, (mês, modalidade, estado).
    """
    hoje = hoje or date.today()
    a, _ = _mes(hoje)
    while True:
        a = (a - timedelta(days=1)).replace(day=1)
        if a < INICIO_HISTORICO:
            return None
        for uf in ufs:
            for mod in MODALIDADES:
                if chave(uf, mod, f"{a:%Y-%m}") not in hist["totais"]:
                    return (f"{a:%Y-%m}", mod) if ufs == ("MG",) else (f"{a:%Y-%m}", mod, uf)


def preencher_um_mes(hist: dict, limite_segundos: float = 480, ufs: tuple[str, ...] = ("MG",)) -> dict | None:
    """Lê um mês antigo de uma modalidade e um estado. Se não couber no tempo, guarda a página e continua depois."""
    falta = proximo_mes_faltando(hist, ufs=ufs)
    if not falta:
        return None
    mes, mod, uf = (*falta, "MG")[:3]
    k = chave(uf, mod, mes)
    parcial = hist.setdefault("parcial", {})
    pag0 = parcial.get(k, 1)
    a, b = _mes(date.fromisoformat(mes + "-01"))
    achados, total, completo, prox = buscar_pncp(a, b, mod, limite_segundos, uf, pag0)
    novos = juntar(hist, achados)
    if completo:
        hist["totais"][k] = total
        parcial.pop(k, None)
    else:
        parcial[k] = prox
    return {"uf": uf, "mes": mes, "mod": mod, "novos": novos, "publicacoes": total, "completo": completo,
            **({} if completo else {"continua_na_pagina": prox})}


def buscar_comex(ate: date | None = None) -> dict:
    """Importação de grupos geradores (posição 8502) com destino a MG, mês a mês, desde 2021."""
    ate = ate or date.today()
    corpo = {"flow": "import", "monthDetail": True, "period": {"from": "2021-01", "to": f"{ate:%Y-%m}"},
             "filters": [{"filter": "state", "values": ["33"]}, {"filter": "heading", "values": ["8502"]}],
             "details": ["ncm"], "metrics": ["metricFOB", "metricKG"]}
    req = urllib.request.Request(COMEX, data=json.dumps(corpo).encode(), headers={"Content-Type": "application/json"})
    for i in range(4):
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                return json.loads(r.read())
        except Exception:
            time.sleep(10 * (i + 1))
    raise RuntimeError("Comex Stat não respondeu")
