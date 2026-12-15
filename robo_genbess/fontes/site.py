"""Cliques em tempo real que chegam ao site (fonte 4 do plano).

O site envia um aviso para o painel (POST /api/clique) a cada visita vinda de
anúncio. O termo pesquisado vem do parâmetro {keyword} do Google Ads e a
localização de {loc_physical_ms}. Veja site/rastreio.js e docs/CONFIGURACAO.md.
"""

from __future__ import annotations

import csv
import json
from datetime import datetime
from pathlib import Path

from .. import catalogo as cat
from ..antifraude import anonimizar_ip, ip_de_datacenter
from ..config import RAIZ, Config
from ..modelos import Clique

ARQUIVO_GEO = RAIZ / "dados" / "geo_mg.json"


def carregar_geo() -> dict[str, str]:
    if ARQUIVO_GEO.exists():
        return json.loads(ARQUIVO_GEO.read_text(encoding="utf-8"))
    return {}


def importar_geotargets(csv_google: Path) -> int:
    """Lê a tabela pública de localizações do Google Ads e guarda as cidades de MG.

    Baixe o CSV em https://developers.google.com/google-ads/api/data/geotargets
    """
    mapa = {}
    with open(csv_google, encoding="utf-8") as f:
        for linha in csv.DictReader(f):
            canonico = linha.get("Canonical Name", "")
            if linha.get("Target Type") == "City" and ",State of Minas Gerais," in canonico:
                mapa[linha["Criteria ID"]] = linha["Name"]
    ARQUIVO_GEO.parent.mkdir(parents=True, exist_ok=True)
    ARQUIVO_GEO.write_text(json.dumps(mapa, ensure_ascii=False, indent=1), encoding="utf-8")
    return len(mapa)


def clique_do_evento(evento: dict, ip: str, cfg: Config, geo: dict[str, str] | None = None,
                     agora: datetime | None = None) -> Clique:
    """Converte o aviso enviado pelo site em um Clique (com IP já anonimizado)."""
    termo = str(evento.get("termo") or "").strip()[:200]
    if not termo:
        raise ValueError("evento sem termo pesquisado")
    cidade = str(evento.get("cidade") or "").strip()
    loc = str(evento.get("loc_id") or "").strip()
    if not cidade and loc:
        cidade = (geo if geo is not None else carregar_geo()).get(loc, "")
    if not cidade:
        cidade = cat.cidade_no_termo(termo) or "desconhecida"
    duracao = evento.get("duracao_s")
    rolou = evento.get("rolou_pagina")
    return Clique(
        momento=agora or datetime.now(),
        termo=termo,
        cidade=cidade,
        regiao=cat.regiao_da_cidade(cidade),
        ip_hash=anonimizar_ip(ip, cfg.sal_ip),
        gclid=str(evento.get("gclid") or "")[:200],
        campanha=str(evento.get("campanha") or "")[:200],
        user_agent=str(evento.get("user_agent") or "")[:400],
        duracao_s=float(duracao) if duracao is not None else None,
        rolou_pagina=bool(rolou) if rolou is not None else None,
        automatizado=bool(evento.get("automatizado", False)),
        ip_datacenter=ip_de_datacenter(ip, cfg.faixas_ip_datacenter or None),
    )
