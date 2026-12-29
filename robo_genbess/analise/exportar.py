"""Grava as tabelas do painel de demanda (um JSON {rows, meta} por tabela)."""

from __future__ import annotations

import json
import math
from datetime import date, datetime, timedelta
from pathlib import Path

from .fontes import INICIO_HISTORICO, MODALIDADES, chave, link_pncp

SERV = ["Venda de geradores", "Manutenção e retrofit", "QTA, painéis e peças", "Eletrocentros", "Locação"]
MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
FONTES = ("IBGE (empregos por setor, CEMPRE 2024), ANEEL (DEC/FEC 2024 a 2026, mês a mês; potência fotovoltaica acumulada no cadastro), "
          "PNCP (pregões e dispensas de órgãos de cada estado, 2024 a 2026), Google Ads (cliques por cidade, quando o relatório é enviado)")


def _limpa(v):
    return None if isinstance(v, float) and math.isnan(v) else v


def _txt(v) -> str:
    return v if isinstance(v, str) else ""


def _mes_extenso(m: str) -> str:
    a, n = m.split("-")
    return f"{MESES[int(n) - 1]}/{a}"


def _cobertura_pncp(pncp, uf, hoje):
    inicio = INICIO_HISTORICO.year * 12 + INICIO_HISTORICO.month - 1
    fim = hoje.year * 12 + hoje.month - 1
    meses = [f"{n // 12:04d}-{n % 12 + 1:02d}" for n in range(inicio, fim)]
    totais = pncp.get("totais", {})
    completos = [m for m in meses if all(chave(uf, mod, m) in totais for mod in MODALIDADES)]
    return len(completos), len(meses)


NOMES_UF = {"MG": "Minas Gerais", "ES": "Espírito Santo", "MT": "Mato Grosso", "MS": "Mato Grosso do Sul",
            "SP": "São Paulo", "RJ": "Rio de Janeiro", "GO": "Goiás", "DF": "Distrito Federal", "BA": "Bahia"}


def _tabelas(res: dict, pncp: dict, cliques: list[dict] | None, hoje: date) -> dict[str, list[dict]]:
    """Linhas de cada tabela para um estado. Toda linha leva a sigla do estado em "uf"."""
    uf = res.get("uf", "MG")
    t: dict[str, list[dict]] = {}
    t["regioes"] = [{"uf": uf, "regiao": x["regiao"], "chave": f"{uf}|{x['regiao']}", "demanda_pct": round(x["potencial_pct"], 1),
                     "municipios": x["municipios"], "dec_mediana_h": round(x["dec"], 1), "licitacoes": int(x["lic"]),
                     **{s: round(x["pot_" + s], 1) for s in SERV}} for x in res["regioes"]]
    t["cidades"] = [{"uf": uf, "posicao": i + 1, "cidade": x["nome"], "chave": f"{uf}|{x['nome']}", "regiao": x["regiao"],
                     "demanda_pct": round(x["potencial_pct"], 2), "dec_h": round(x["dec"], 1), "dec_estimado": bool(x["dec_est"]),
                     "licitacoes": int(x["lic_n"])} for i, x in enumerate(res["top"][:30])]
    t["municipios"] = [{"uf": uf, "ibge": str(x["ibge"]), "cidade": x["nome"], "regiao": x["regiao"],
                        "demanda_pct": round(x["potencial_pct"], 3), "dec_h": round(x["dec"], 1),
                        "dec_estimado": bool(x.get("dec_est"))} for x in res["mapa"]]
    t["servicos"] = [{"uf": uf, "servico": s, "posicao": i + 1, "cidade": x["nome"], "regiao": x["regiao"],
                      "parte_pct": round(x["part"], 1), "chave": f"{uf}|{s}|{i + 1}"}
                     for s, lst in res["top_servico"].items() for i, x in enumerate(lst[:6])]
    t["meses"] = [{"uf": uf, "mes": MESES[m["mes"] - 1], "n": m["mes"], "chave": f"{uf}|{m['mes']}", "dec_h": m["dec"],
                   **{k: m.get(k) for k in ("dec_2024", "dec_2025", "dec_2026", "dec_2027")}}
                  for m in res["meses"]]
    td = res.get("dec_tendencia") or {}
    dec_regioes = [{"regiao": "Estado inteiro", "estado": True, **td}] if td else []
    dec_regioes += [{"estado": False, **x} for x in res.get("dec_regioes", [])]
    t["dec_regioes"] = []
    for x in dec_regioes:
        ate = x["ate_mes_2026"]
        ausentes = set(x["sem_mes_2026"])
        janela = ", ".join(MESES[m - 1] for m in range(1, (ate or 0) + 1) if m not in ausentes)
        t["dec_regioes"].append({"uf": uf, "chave": f"{uf}|{'*' if x['estado'] else x['regiao']}",
                                 "janela_2026": janela or None, **x})

    sete = (hoje - timedelta(days=7)).isoformat()
    lic = []
    for x in res["licitacoes"]["maiores"]:
        quando = _txt(x.get("data")) or _txt(x.get("mes"))
        visto = _txt(x.get("visto_em"))
        nova = bool(visto and visto >= sete and quando >= sete)
        lic.append({"uf": uf, "chave": _txt(x.get("id")) or f"{uf}{len(lic)}", "data": quando, "mes": _txt(x.get("mes")),
                    "cidade": x["municipio"], "tipo": x["cat"], "objeto": " ".join((x["objeto"] or "").split())[:220],
                    "valor": _limpa(x.get("valor")), "link": link_pncp(_txt(x.get("id"))), "nova": nova})
    t["licitacoes"] = lic

    meses_lidos = sorted({x["mes"] for x in lic if x["mes"]})
    meses_completos, meses_previstos = _cobertura_pncp(pncp, uf, hoje)
    cl = [c for c in (cliques or []) if c.get("uf", "MG") == uf]
    t["status"] = [{"uf": uf, "estado": NOMES_UF.get(uf, uf), "atualizado_em": datetime.now().isoformat(timespec="minutes"),
                    "solar_ate": res.get("solar_ate"),
                    "lic_desde": _mes_extenso(meses_lidos[0]) if meses_lidos else None,
                    "lic_ate": hoje.strftime("%d/%m/%Y"),
                    "lic_meses_completos": meses_completos, "lic_meses_previstos": meses_previstos,
                    "lic_total": len(lic), "lic_novas_7d": sum(1 for x in lic if x["nova"]),
                    "cliques_total": sum(c["cliques_total"] for c in cl), "cliques_cidades": len(cl)}]
    t["cliques"] = [{**c, "uf": uf} for c in cl]
    return t


def exportar(res, pncp: dict, pasta: Path, cliques: list[dict] | None = None, hoje: date | None = None) -> dict:
    """Grava as tabelas. res é o resultado de um estado ou uma lista deles (um por estado, MG primeiro)."""
    hoje = hoje or date.today()
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    lista = res if isinstance(res, list) else [res]
    juntas: dict[str, list[dict]] = {}
    for r in lista:
        for nome, rows in _tabelas(r, pncp, cliques, hoje).items():
            juntas.setdefault(nome, []).extend(rows)
    extras = {
        "regioes": "Demanda estimada = participação de cada região no potencial do seu estado (soma 100% em cada estado), "
                   "ponderada pela verba de cada serviço no plano. Fora de MG as regiões são as regiões intermediárias do IBGE.",
        "meses": "DEC mensal (horas sem luz por consumidor) ponderado pelo número de consumidores. A série sazonal usa apenas 2024 e 2025. "
                 "A série de 2026 inclui os meses com cobertura suficiente. A projeção mensal de 2027 reparte o total anual projetado "
                 "pelo perfil mensal observado. O ajuste anual é limitado entre -25% e +25%.",
        "dec_regioes": "Horas sem luz por consumidor em cada região (ANEEL, conjuntos elétricos casados com os municípios). "
                       "2026 compara os mesmos meses de 2025 (janela_2026). Subiu = mais quedas de energia = mais procura por geradores. "
                       "2027 = 2026 completado pelo peso dos meses que faltam em 2025, mais a variação média dos dois anos (limite ±25%).",
        "licitacoes": "Pregões e dispensas publicados no PNCP por órgãos de cada estado, filtrados por palavras como gerador, "
                      "QTA e subestação. Licitações só de eventos (palco, som) ficam de fora.",
        "cliques": "Cliques reais por cidade, do relatório de locais da conta do Google Ads. 2026 vai até a data do relatório. "
                   "A projeção de 2027 aplica ao último ano a variação média dos anos anteriores.",
    }
    sizes = {}
    for nome, rows in juntas.items():
        meta = [{"label": "Fontes", "value": FONTES}, {"label": "Atualizado em", "value": hoje.isoformat()}]
        if nome in extras:
            meta.append({"label": "Observação", "value": extras[nome]})
        (pasta / f"{nome}.json").write_text(json.dumps({"rows": rows, "meta": meta}, ensure_ascii=False, allow_nan=False))
        sizes[nome] = len(rows)
    return sizes
