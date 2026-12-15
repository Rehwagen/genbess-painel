"""Comandos do robô.

    python -m robo_genbess ciclo            roda um ciclo agora
    python -m robo_genbess rodar            roda um ciclo a cada hora (deixar ligado)
    python -m robo_genbess painel           abre o painel e roda o ciclo de hora em hora
    python -m robo_genbess demo             preenche o banco com dados de demonstração
    python -m robo_genbess verba [mes]      mostra a divisão da verba do mês
    python -m robo_genbess negativas        mostra as listas de palavras negativas por campanha
    python -m robo_genbess importar-geo CSV importa as cidades de MG da tabela de localizações do Google
"""

from __future__ import annotations

import argparse
import logging
import threading
import time
from datetime import datetime, timedelta

from . import catalogo as cat
from .armazenamento import Banco
from .ciclo import executar_ciclo
from .config import carregar_config
from .negativas import lista_negativa_da_campanha
from .orcamento import brl, plano_mensal


def _gerador(cfg):
    if not cfg.claude_configurado:
        return None
    from .anuncios import GeradorAnuncios
    return GeradorAnuncios(cfg.anthropic_api_key, cfg.modelo_claude)


def _ads(cfg):
    if not cfg.google_ads_configurado:
        return None
    from .fontes.google_ads import GoogleAdsSomenteLeitura
    try:
        return GoogleAdsSomenteLeitura(cfg)
    except Exception as e:
        logging.warning("Google Ads não conectou: %s", e)
        return None


def _laco_horario(cfg, parar: threading.Event | None = None) -> None:
    banco = Banco(cfg.banco)  # conexão própria desta linha de execução
    gerador, ads = _gerador(cfg), _ads(cfg)
    while not (parar and parar.is_set()):
        try:
            executar_ciclo(banco, cfg, datetime.now(), gerador, ads)
        except Exception:
            logging.exception("Erro no ciclo; o robô tenta de novo na próxima hora.")
        agora = datetime.now()
        proxima = (agora + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
        espera = (proxima - agora).total_seconds()
        if parar:
            parar.wait(espera)
        else:
            time.sleep(espera)


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    p = argparse.ArgumentParser(prog="robo_genbess", description="Robô de tráfego pago GenBess (modo observar)")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("ciclo")
    c.add_argument("--semanal", action="store_true", help="faz também a revisão de crescimento/retração")
    sub.add_parser("rodar")
    pa = sub.add_parser("painel")
    pa.add_argument("--sem-ciclo", action="store_true", help="só abre o painel, sem rodar o ciclo de hora em hora")
    ps = sub.add_parser("site", help="página de inteligência comercial com atualização automática de hora em hora")
    ps.add_argument("--host", default=None)
    ps.add_argument("--porta", type=int, default=None)
    ps.add_argument("--sem-robo", action="store_true")
    ps.add_argument("--sem-agendador", action="store_true")
    ps.add_argument("--intervalo-min", type=int, default=None)
    sub.add_parser("demo")
    v = sub.add_parser("verba")
    v.add_argument("mes", nargs="?", type=int, default=datetime.now().month)
    sub.add_parser("negativas")
    g = sub.add_parser("importar-geo")
    g.add_argument("csv")
    a = p.parse_args(argv)

    if a.cmd == "verba":
        plano = plano_mensal(a.mes)
        for k, val in sorted(plano.items(), key=lambda kv: -kv[1]):
            print(f"{cat.NOMES_CAMPANHA[k]:<28} {brl(val):>12}")
        print(f"{'Total':<28} {brl(sum(plano.values())):>12}")
        return
    if a.cmd == "negativas":
        for k in cat.CAMPANHAS:
            print(f"\n{cat.CAMPANHAS[k][0]}\n  " + ", ".join(lista_negativa_da_campanha(k)))
        return
    if a.cmd == "importar-geo":
        from .fontes.site import importar_geotargets
        print(f"{importar_geotargets(a.csv)} cidades de MG importadas.")
        return
    if a.cmd == "site":
        from .pagina.servidor import main as servir_pagina
        args = []
        if a.host:
            args += ["--host", a.host]
        if a.porta:
            args += ["--porta", str(a.porta)]
        if a.sem_robo:
            args.append("--sem-robo")
        if a.sem_agendador:
            args.append("--sem-agendador")
        if a.intervalo_min:
            args += ["--intervalo-min", str(a.intervalo_min)]
        servir_pagina(args)
        return

    cfg = carregar_config()
    banco = Banco(cfg.banco)

    if a.cmd == "demo":
        from .fontes import demo
        print(demo.gerar(banco, datetime.now()))
        print(executar_ciclo(banco, cfg, datetime.now(), _gerador(cfg), None, forcar_semanal=True))
    elif a.cmd == "ciclo":
        print(executar_ciclo(banco, cfg, datetime.now(), _gerador(cfg), _ads(cfg), forcar_semanal=a.semanal))
    elif a.cmd == "rodar":
        _laco_horario(cfg)
    elif a.cmd == "painel":
        from .painel.servidor import criar_servidor
        if not a.sem_ciclo:
            threading.Thread(target=_laco_horario, args=(cfg,), daemon=True).start()
        srv = criar_servidor(cfg, banco, _gerador(cfg))
        print(f"Painel em http://{cfg.painel_host}:{cfg.painel_porta}  (Ctrl+C para sair)")
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
