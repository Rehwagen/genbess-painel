"""Rodada do modo análise (sem anúncios, sem Google Ads).

    python -m robo_genbess.analise recentes  --historico H   busca compras públicas dos últimos 10 dias
    python -m robo_genbess.analise preencher --historico H   lê um mês antigo que ainda falta (um por rodada)
    python -m robo_genbess.analise calcular  --historico H --saida PASTA [--cliques CSV]   recalcula tudo
        CSV = relatório de locais (cidades) baixado da conta do Google Ads, com os cliques reais

    python -m robo_genbess.analise clima     --historico H --saida PASTA [--historico-clima HC]
        alertas e previsão do INMET por região, cruzados com a demanda e a falta de luz do mês; HC acumula o que viu

    python -m robo_genbess.analise energia   --historico H --saida PASTA
        aumento da demanda de energia por região (ANEEL: consumidores, rede e consumo por classe; ONS: carga diária)

    python -m robo_genbess.analise buscas    --historico H --saida PASTA   pesquisas no Google por cidade (DataForSEO, pago)

H é o arquivo com o histórico de compras públicas. Se não existir, começa vazio.
--ufs escolhe os estados (padrão: MG,ES,MT,MS). Cada estado precisa da base fixa em base/<UF>/,
montada uma vez com `python -m robo_genbess.analise.base_estados <UF> --aneel PASTA`.
Cada passo cabe em menos de 10 minutos, para rodar numa tarefa agendada.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import fontes

ESTADOS = ("MG", "ES", "MT", "MS")


def _ler(h: Path) -> dict:
    if h.exists():
        d = json.loads(h.read_text())
        d.setdefault("totais", {})
        return d
    return fontes.historico_vazio()


def _gravar(h: Path, d: dict) -> None:
    h.parent.mkdir(parents=True, exist_ok=True)
    h.write_text(json.dumps(d, ensure_ascii=False))


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m robo_genbess.analise")
    ap.add_argument("passo", choices=["recentes", "preencher", "calcular", "buscas", "clima", "energia"])
    ap.add_argument("--historico", type=Path, required=True)
    ap.add_argument("--saida", type=Path, default=Path("dados/analise"))
    ap.add_argument("--dias", type=int, default=10)
    ap.add_argument("--cliques", type=Path, help="CSV de locais (cidades) exportado do Google Ads")
    ap.add_argument("--bases-locais", action="store_true", help="no passo energia, usa as bases da ANEEL disponíveis em disco")
    ap.add_argument("--limite", type=float, default=480, help="segundos no máximo para buscar no PNCP")
    ap.add_argument("--historico-clima", type=Path, help="arquivo onde o robô acumula o clima de cada rodada")
    ap.add_argument("--ufs", default=",".join(ESTADOS), help="estados separados por vírgula, ex.: MG,SP,RJ")
    a = ap.parse_args(argv)
    if a.bases_locais and a.passo != "energia":
        ap.error("--bases-locais é uma opção do passo energia")
    ufs = tuple(u.strip().upper() for u in a.ufs.split(",") if u.strip())
    hist = _ler(a.historico)

    if a.passo == "recentes":
        r = fontes.atualizar_recentes(hist, a.dias, a.limite, ufs)
        _gravar(a.historico, hist)
        print(json.dumps({"recentes": r, "total_no_historico": len(hist["achados"])}, ensure_ascii=False))
    elif a.passo == "preencher":
        r = fontes.preencher_um_mes(hist, a.limite, ufs)
        _gravar(a.historico, hist)
        print(json.dumps({"preencher": r or "histórico completo", "total_no_historico": len(hist["achados"])}, ensure_ascii=False))
    elif a.passo == "clima":
        from .clima import rodar
        print(json.dumps(rodar(ufs, hist, a.saida, a.historico_clima), ensure_ascii=False))
    elif a.passo == "energia":
        from .energia import rodar as rodar_energia
        print(json.dumps(rodar_energia(ufs, hist, a.saida, atualizar=not a.bases_locais,
                                      consultar_ons=not a.bases_locais), ensure_ascii=False))
    elif a.passo == "buscas":
        from .buscas import DataForSEO, mapear
        from .demanda import calcular
        _, base = calcular(hist, uf=ufs[0])
        linhas, sem_par = mapear(DataForSEO(), base.nome.to_dict())
        a.saida.mkdir(parents=True, exist_ok=True)
        meta = [{"label": "Fonte", "value": "Planejador de palavras-chave do Google Ads, via DataForSEO; pesquisas mensais de 2024 em diante"}]
        (a.saida / "buscas.json").write_text(json.dumps({"rows": linhas, "meta": meta}, ensure_ascii=False))
        print(json.dumps({"cidades": len(linhas), "sem_par": sem_par[:20]}, ensure_ascii=False))
    else:
        from .demanda import calcular
        from .exportar import exportar
        resultados, cl, sem_par = [], [], None
        for uf in ufs:
            res, base = calcular(hist, uf=uf)
            resultados.append(res)
            if a.cliques:
                from .cliques import tabela_cliques
                linhas, sem = tabela_cliques(a.cliques, base, uf=uf)
                cl += [{**x, "uf": uf} for x in linhas]
                sem_par = set(sem) if sem_par is None else sem_par & set(sem)
        if sem_par:
            print(json.dumps({"cidades_sem_par": sorted(sem_par)[:30]}, ensure_ascii=False))
        print(json.dumps({"estados": list(ufs), "tabelas": exportar(resultados, hist, a.saida, cl if a.cliques else None),
                          "saida": str(a.saida.resolve())}, ensure_ascii=False))


if __name__ == "__main__":
    main()
