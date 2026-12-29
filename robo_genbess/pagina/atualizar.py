"""Monta o dados.json da página a partir das fontes públicas e do robô.

O fluxo de uma atualização é o mesmo que o painel original esperava, só que agora roda de verdade:

1. lê os últimos dias do PNCP e completa um pedaço do histórico (sem repetir o que já foi lido);
2. recalcula a demanda por município para MG, ES, MT e MS;
3. lê o clima do INMET (alertas e previsão de 5 dias);
4. lê a carga diária do ONS com as bases da ANEEL já guardadas;
5. junta as tabelas, o mapa, as contas de prioridade e o robô num único JSON.

Nada aqui altera lances, campanhas ou anúncios. A rede é opcional: sem internet a página continua
com os últimos dados bons (ou com a semente que vem com o projeto).
"""

from __future__ import annotations

import gzip
import json
import os
import time
from datetime import datetime
from pathlib import Path

from ..analise import fontes

UFS = ("MG", "ES", "MT", "MS")
RAIZ = Path(__file__).resolve().parents[2]
PASTA_ANALISE = RAIZ / "dados" / "analise"
PASTA_PAGINA = RAIZ / "dados" / "pagina"
SAIDA = PASTA_PAGINA / "dados.json"
HISTORICO = PASTA_ANALISE / "historico_pncp.json"
CLIMA_HISTORICO = PASTA_PAGINA / "clima_acumulado.json"
SEMENTE = Path(__file__).with_name("semente.json")

TABELAS = [
    "regioes", "cidades", "municipios", "servicos", "meses", "dec_regioes", "licitacoes", "status", "cliques",
    "energia_regioes", "energia_cidades", "energia_estado", "energia_mensal",
    "clima_regioes", "clima_alertas", "clima_previsao", "clima_historico",
]


def _ler(caminho: Path, padrao=None):
    try:
        return json.loads(Path(caminho).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError):
        return padrao


def _gravar(caminho: Path, dados) -> None:
    """Grava primeiro num arquivo temporário e só depois troca: o servidor nunca lê JSON pela metade."""
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    temp = caminho.with_name(f".{caminho.name}.{os.getpid()}.tmp")
    temp.write_text(json.dumps(dados, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    os.replace(temp, caminho)


def _meta_dict(meta) -> dict:
    if isinstance(meta, dict):
        return dict(meta)
    saida = {}
    for item in meta or []:
        if isinstance(item, dict) and "label" in item:
            saida[str(item["label"])] = item.get("value")
    return saida


def _ler_tabela(pasta: Path, nome: str) -> tuple[list, dict]:
    bruto = _ler(pasta / f"{nome}.json", {"rows": [], "meta": []}) or {"rows": [], "meta": []}
    return list(bruto.get("rows") or []), _meta_dict(bruto.get("meta"))


def _csv_de_cliques(raiz: Path) -> Path | None:
    """Relatório de locais do Google Ads, se alguém tiver colocado em dados/ ou apontado em ROBO_CLIQUES_CSV."""
    candidatos = []
    if os.environ.get("ROBO_CLIQUES_CSV"):
        candidatos.append(Path(os.environ["ROBO_CLIQUES_CSV"]))
    bases = raiz / "dados"
    for nome in ("cliques.csv", "locais.csv", "cliques_google_ads.csv", "google_ads_locais.csv"):
        candidatos.append(bases / nome)
        candidatos.append(bases / "analise" / nome)
    for c in candidatos:
        if c.is_file():
            return c
    return None


def _arredondar(v, casas: int = 3):
    if isinstance(v, float):
        return round(v, casas)
    if isinstance(v, list):
        return [_arredondar(x, casas) for x in v]
    return v


def _malha(raiz: Path, ufs) -> dict:
    """GeoJSON dos municípios no formato compacto que a página usa ({i: IBGE, t: tipo, c: coordenadas})."""
    saida = {}
    for uf in ufs:
        arq = raiz / "robo_genbess" / "analise" / "base" / uf / "malha.json.gz"
        if not arq.exists():
            continue
        try:
            with gzip.open(arq, "rt", encoding="utf-8") as f:
                geo = json.load(f)
            feats = []
            for ft in geo.get("features", []):
                geom = ft.get("geometry") or {}
                feats.append({"i": str((ft.get("properties") or {}).get("codarea")),
                              "t": geom.get("type"), "c": _arredondar(geom.get("coordinates"))})
            saida[uf] = feats
        except Exception:
            continue
    return saida


def _robo(raiz: Path, agora: datetime, incluir: bool):
    if not incluir:
        return None
    try:
        from ..armazenamento import Banco
        from ..painel import dados as painel_dados
        banco = Banco(raiz / "dados" / "robo.db")
        return painel_dados.montar(banco, agora)
    except Exception:
        return None


def _semear(raiz: Path, saida: Path, log) -> dict | None:
    s = _ler(SEMENTE)
    if s:
        _gravar(saida, s)
        log(f"Sem dados calculados; usei a semente {SEMENTE.name}.")
        return s
    return None


def atualizar(*, agora: datetime | None = None, rede: bool = True, clima: bool = True, energia: bool = True,
              atualizar_aneel: bool = False, limite_pncp: int = 180, preencher: bool = True,
              incluir_robo: bool = True, raiz: Path | None = None, log=print) -> dict:
    """Executa uma rodada completa e devolve um resumo do que foi atualizado."""
    t0 = time.monotonic()
    agora = agora or datetime.now()
    raiz = Path(raiz or RAIZ).resolve()
    pasta_analise = raiz / "dados" / "analise"
    pasta_pagina = raiz / "dados" / "pagina"
    saida = pasta_pagina / "dados.json"
    historico = pasta_analise / "historico_pncp.json"
    clima_hist = pasta_pagina / "clima_acumulado.json"
    resumo: dict = {"inicio": agora.isoformat(timespec="seconds"), "avisos": [], "etapas": {}}
    pasta_analise.mkdir(parents=True, exist_ok=True)
    pasta_pagina.mkdir(parents=True, exist_ok=True)

    hist = _ler(historico, None) or fontes.historico_vazio()
    hist.setdefault("achados", [])
    hist.setdefault("totais", {})

    # 1) PNCP (últimos 10 dias + um mês antigo por rodada)
    if rede:
        try:
            r = fontes.atualizar_recentes(hist, dias=10, limite_segundos=max(20, min(int(limite_pncp), 600)), ufs=UFS)
            resumo["etapas"]["pncp_recentes"] = r
            log(f"PNCP recentes: {sum(v.get('novos', 0) for v in r.values())} novos em {len(r)} pares UF/modalidade.")
        except Exception as e:  # portal fora do ar não derruba a página
            resumo["avisos"].append(f"PNCP recentes: {e}")
            log(f"PNCP recentes falhou: {e}")
        if preencher:
            try:
                r = fontes.preencher_um_mes(hist, limite_segundos=max(15, min(60, int(limite_pncp))), ufs=UFS)
                resumo["etapas"]["pncp_historico"] = r or "histórico completo"
                log(f"PNCP histórico: {r or 'completo'}.")
            except Exception as e:
                resumo["avisos"].append(f"PNCP histórico: {e}")
                log(f"PNCP histórico falhou: {e}")
        try:
            _gravar(historico, hist)
        except Exception as e:
            resumo["avisos"].append(f"Gravar histórico do PNCP: {e}")

    # 2) demanda por estado
    from ..analise.demanda import calcular

    resultados = []
    cliques = []
    csv = _csv_de_cliques(raiz)
    for uf in UFS:
        try:
            res, base = calcular(hist, uf=uf)
            resultados.append(res)
            if csv is not None:
                try:
                    from ..analise.cliques import tabela_cliques
                    linhas, sem_par = tabela_cliques(csv, base, uf=uf)
                    cliques += [{**x, "uf": uf} for x in linhas]
                    log(f"Cliques do Google Ads em {uf}: {len(linhas)} cidades ({len(sem_par)} sem par).")
                except Exception as e:
                    resumo["avisos"].append(f"Cliques {uf}: {e}")
            log(f"Demanda calculada para {uf}.")
        except Exception as e:
            resumo["avisos"].append(f"Demanda {uf}: {e}")
            log(f"Demanda de {uf} falhou: {e}")
    if not resultados:
        raise RuntimeError("não foi possível calcular a demanda de nenhum estado; mantendo os dados anteriores")
    resumo["etapas"]["demanda"] = [r.get("uf") for r in resultados]

    from ..analise.exportar import exportar
    try:
        resumo["etapas"]["tabelas"] = exportar(resultados, hist, pasta_analise, cliques if cliques else None, hoje=agora.date())
        log("Tabelas de demanda exportadas.")
    except Exception as e:
        resumo["avisos"].append(f"Exportar tabelas: {e}")
        log(f"Exportar tabelas falhou: {e}")

    # 3) clima (INMET) — é o dado que mais muda de uma hora para outra
    if clima and rede:
        try:
            from ..analise.clima import rodar as rodar_clima
            r = rodar_clima(UFS, hist, pasta_analise, clima_hist)
            resumo["etapas"]["clima"] = r
            log(f"Clima atualizado: {r.get('tabelas')}.")
        except Exception as e:
            resumo["avisos"].append(f"Clima (INMET): {e}")
            log(f"Clima falhou: {e}")

    # 4) energia (ONS todo dia; ANEEL só quando pedido, para não escrever na base fixa da aplicação)
    if energia:
        try:
            from ..analise.energia import rodar as rodar_energia
            r = rodar_energia(UFS, hist, pasta_analise, atualizar=bool(atualizar_aneel and rede))
            resumo["etapas"]["energia"] = {"ons_ate": r.get("ons_ate"), "avisos": r.get("avisos", [])}
            log(f"Energia atualizada: ONS até {r.get('ons_ate')}.")
        except Exception as e:
            resumo["avisos"].append(f"Energia: {e}")
            log(f"Energia falhou: {e}")

    dados = montar_dados(raiz, agora, incluir_robo, log, resumo["avisos"])
    resumo["gerado_em"] = dados["gerado_em"]
    resumo["tabelas"] = {k: len(v) for k, v in dados["tabelas"].items()}
    resumo["duracao_s"] = round(time.monotonic() - t0, 1)
    resumo["ok"] = True
    log(f"Página atualizada em {resumo['duracao_s']}s: {saida}")
    return resumo


def montar_dados(raiz: Path, agora: datetime, incluir_robo: bool, log=print, avisos=None) -> dict:
    """Empacota as tabelas já calculadas para a visualização original."""
    from . import cruzamento

    pasta_analise = raiz / "dados" / "analise"
    saida = raiz / "dados" / "pagina" / "dados.json"
    tabelas, metas = {}, {}
    for nome in TABELAS:
        linhas, meta = _ler_tabela(pasta_analise, nome)
        tabelas[nome] = linhas
        metas[nome] = meta
    tabelas["cruzamento_regioes"] = []
    tabelas["cruzamento_acoes"] = []
    tabelas["cruzamento_2027"] = []
    tabelas["cruzamento_produtos"] = []
    tabelas["cruzamento_meses"] = []

    try:
        cruz = cruzamento.construir(tabelas, agora, {"clima_regioes": tabelas.get("clima_regioes", [])})
        for nome in ("cruzamento_regioes", "cruzamento_acoes", "cruzamento_2027", "cruzamento_produtos", "cruzamento_meses"):
            tabelas[nome] = cruz[nome]
        metas.update(cruzamento.metadados(cruz["_sinais_usados"], agora))
        log("Notas de prioridade calculadas.")
    except Exception as e:
        if avisos is not None:
            avisos.append(f"Notas de prioridade: {e}")
        log(f"Notas de prioridade falharam: {e}")

    # se esta rodada falhou em algum pedaço, aproveita a tabela cruzada da semente para não deixar buracos
    dados_antigos = _ler(saida, None)
    if dados_antigos and dados_antigos.get("tabelas"):
        antigas = dados_antigos["tabelas"]
        for nome in ("cruzamento_regioes", "cruzamento_acoes", "cruzamento_2027", "cruzamento_produtos", "cruzamento_meses"):
            if not tabelas.get(nome) and antigas.get(nome):
                tabelas[nome] = antigas[nome]
                metas.setdefault(nome, (dados_antigos.get("meta") or {}).get(nome, {}))

    malha = _malha(raiz, UFS)
    robo = _robo(raiz, agora, incluir_robo)
    dados = {
        "gerado_em": agora.isoformat(timespec="seconds"),
        "ufs": [uf for uf in UFS if any(r.get("uf") == uf for r in tabelas.get("status", []))] or list(UFS),
        "tabelas": tabelas,
        "meta": metas,
        "malha": malha,
        "robo": robo,
    }
    _gravar(saida, dados)
    return dados


def garantir_dados(raiz: Path | None = None, log=print) -> bool:
    """Cria o dados.json se ainda não existir (semente ou primeira rodada rápida)."""
    raiz = Path(raiz or RAIZ).resolve()
    saida = raiz / "dados" / "pagina" / "dados.json"
    if saida.exists():
        return True
    if _semear(raiz, saida, log):
        return True
    try:
        atualizar(raiz=raiz, rede=False, clima=False, energia=False, preencher=False, log=log)
        return saida.exists()
    except Exception as e:
        log(f"Não consegui criar os dados iniciais: {e}")
        return False


def main(argv=None) -> None:
    import argparse

    ap = argparse.ArgumentParser(prog="python -m robo_genbess.pagina", description="Atualiza a página de inteligência comercial")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("atualizar")
    a.add_argument("--sem-rede", action="store_true", help="recalcula só com as bases e o histórico já guardados")
    a.add_argument("--sem-clima", action="store_true")
    a.add_argument("--sem-energia", action="store_true")
    a.add_argument("--sem-robo", action="store_true")
    a.add_argument("--limite-pncp", type=int, default=180)
    a.add_argument("--sem-preencher", action="store_true", help="não lê um mês antigo do PNCP nesta rodada")
    a.add_argument("--atualizar-aneel", action="store_true", help="confere e baixa bases novas da ANEEL (mensal)")
    args = ap.parse_args(argv)
    try:
        r = atualizar(rede=not args.sem_rede, clima=not args.sem_clima, energia=not args.sem_energia,
                      atualizar_aneel=args.atualizar_aneel, limite_pncp=args.limite_pncp,
                      preencher=not args.sem_preencher, incluir_robo=not args.sem_robo)
        print(json.dumps({"ok": True, **{k: v for k, v in r.items() if k in ("gerado_em", "duracao_s", "avisos")}},
                         ensure_ascii=False))
    except Exception as e:
        print(json.dumps({"ok": False, "erro": str(e)}, ensure_ascii=False))
        raise SystemExit(1)


if __name__ == "__main__":
    main()
