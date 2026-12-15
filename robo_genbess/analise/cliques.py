"""Lê o relatório de locais exportado do Google Ads (cliques por cidade) e projeta 2027.

Aceita o CSV baixado em "Onde os anúncios foram mostrados → Local do usuário", em português ou inglês,
separado por vírgula, ponto e vírgula ou tabulação, em UTF-8 ou UTF-16 (o Google usa os dois).
Não precisa de token: é um arquivo que a pessoa baixa da própria conta.
"""

from __future__ import annotations

import csv
import io
import re
import unicodedata
from collections import defaultdict
from pathlib import Path


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", "".join(c for c in s if not unicodedata.combining(c)).lower()).split())


def _numero(v: str) -> float:
    v = (v or "").strip().replace("R$", "").replace("%", "").replace(" ", "").strip()
    if not v or v in ("--", "-"):
        return 0.0
    if "," in v and "." in v:
        v = v.replace(".", "").replace(",", ".") if v.rfind(",") > v.rfind(".") else v.replace(",", "")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", v):
        v = v.replace(".", "")
    elif "," in v:
        v = v.replace(",", ".") if len(v.split(",")[-1]) != 3 else v.replace(",", "")
    try:
        return float(v)
    except ValueError:
        return 0.0


def _texto(caminho: Path) -> str:
    b = Path(caminho).read_bytes()
    if b[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return b.decode("utf-16")
    try:
        return b.decode("utf-8-sig")
    except UnicodeDecodeError:
        return b.decode("latin-1")


COLUNAS = {
    "cidade": ("cidade", "city", "local", "location", "municipio"),
    "cliques": ("cliques", "clicks"),
    "impressoes": ("impressoes", "impr", "impressions"),
    "custo": ("custo", "cost"),
    "periodo": ("mes", "month", "ano", "year", "dia", "day", "semana", "week", "trimestre", "quarter"),
}


def ler_relatorio(caminho: Path) -> list[dict]:
    """Linhas {cidade, ano, cliques, impressoes, custo}. ano é None quando o relatório não separa por período."""
    texto = _texto(caminho)
    linhas = [l for l in texto.splitlines() if l.strip()]
    sep = max((";", ",", "\t"), key=lambda s: sum(l.count(s) for l in linhas[:10]))
    tabela = list(csv.reader(io.StringIO("\n".join(linhas)), delimiter=sep))
    # o Google põe 1 ou 2 linhas de título antes do cabeçalho
    for i, cab in enumerate(tabela[:10]):
        n = [_norm(c) for c in cab]
        achar = lambda chaves: next((j for j, c in enumerate(n) if any(c == k or c.startswith(k + " ") for k in chaves)), None)
        idx = {k: achar(v) for k, v in COLUNAS.items()}
        if idx["cidade"] is not None and idx["cliques"] is not None:
            break
    else:
        raise ValueError("Não encontrei as colunas de cidade e de cliques no arquivo.")
    saida = []
    for row in tabela[i + 1:]:
        if len(row) <= max(v for v in idx.values() if v is not None):
            continue
        cidade = row[idx["cidade"]].strip()
        if not cidade or _norm(cidade).startswith(("total", "outros", "other")):
            continue
        ano = None
        if idx["periodo"] is not None:
            m = re.search(r"(20\d\d)", row[idx["periodo"]])
            ano = int(m[1]) if m else None
        saida.append({"cidade": cidade, "ano": ano, "cliques": _numero(row[idx["cliques"]]),
                      "impressoes": _numero(row[idx["impressoes"]]) if idx["impressoes"] is not None else 0.0,
                      "custo": _numero(row[idx["custo"]]) if idx["custo"] is not None else 0.0})
    return saida


def casar_municipios(linhas: list[dict], municipios: dict[str, str], uf: str = "MG") -> tuple[dict, list[str]]:
    """municipios: {ibge: nome}, de um estado. O Google escreve 'Belo Horizonte, Minas Gerais, Brasil' ou 'Belo Horizonte'."""
    from .base_estados import NOMES
    nome_uf = _norm(NOMES[uf])
    deste = {nome_uf, uf.lower(), "state of " + nome_uf}
    por_nome = {_norm(n): ib for ib, n in municipios.items()}
    agrupado: dict[str, dict] = defaultdict(lambda: defaultdict(float))
    sem_par = set()
    for l in linhas:
        partes = [p.strip() for p in l["cidade"].split(",")]
        if len(partes) > 1 and not any(_norm(p) in deste for p in partes[1:]):
            continue  # cidade de outro estado
        ib = por_nome.get(_norm(partes[0]))
        if not ib:
            sem_par.add(l["cidade"])
            continue
        chave = str(l["ano"]) if l["ano"] else "periodo"
        agrupado[ib][chave] += l["cliques"]
        agrupado[ib]["impressoes"] += l["impressoes"]
        agrupado[ib]["custo"] += l["custo"]
    return agrupado, sorted(sem_par)


def projetar_2027(por_ano: dict[str, float], fracao_2026: float = 1.0) -> float | None:
    """Projeção simples: aplica ao ano mais recente a variação média dos anos anteriores, limitada entre -50% e +100%.

    fracao_2026 corrige 2026 quando o ano ainda não fechou (ex.: 0,95 em meados de dezembro).
    """
    anos = {int(a): v for a, v in por_ano.items() if a.isdigit()}
    if 2026 in anos and fracao_2026 > 0:
        anos[2026] = anos[2026] / fracao_2026
    seq = [anos[a] for a in sorted(anos) if a >= 2024]
    if not seq:
        return None
    if len(seq) == 1:
        return seq[-1]
    variacoes = [(b / a - 1) for a, b in zip(seq, seq[1:]) if a > 0]
    g = sum(variacoes) / len(variacoes) if variacoes else 0.0
    return seq[-1] * (1 + max(-0.5, min(1.0, g)))


def tabela_cliques(caminho: Path, base, hoje=None, uf: str = "MG") -> tuple[list[dict], list[str]]:
    """Junta o relatório do Google Ads com a tabela de municípios (saída de demanda.calcular)."""
    from datetime import date
    hoje = hoje or date.today()
    fracao = (hoje.timetuple().tm_yday / 365) if hoje.year == 2026 else 1.0
    agrupado, sem_par = casar_municipios(ler_relatorio(caminho), base.nome.to_dict(), uf)
    linhas = []
    for ib, v in agrupado.items():
        anos = {k: v[k] for k in ("2024", "2025", "2026") if k in v}
        total = sum(anos.values()) + v.get("periodo", 0)
        linhas.append({"ibge": ib, "cidade": base.at[ib, "nome"], "regiao": base.at[ib, "regiao"],
                       "cliques_total": round(total), **{f"cliques_{k}": round(x) for k, x in anos.items()},
                       "impressoes": round(v["impressoes"]), "custo": round(v["custo"], 2),
                       "projecao_2027": (round(p) if (p := projetar_2027(anos, fracao)) is not None else None),
                       "demanda_estimada_pct": round(float(base.at[ib, "potencial_pct"]), 3)})
    linhas.sort(key=lambda r: -r["cliques_total"])
    for i, r in enumerate(linhas):
        r["posicao"] = i + 1
    return linhas, sem_par
