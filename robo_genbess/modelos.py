"""Estruturas de dados usadas pelo robô."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class Clique:
    """Um clique de anúncio que chegou ao site (dado em tempo real)."""

    momento: datetime
    termo: str
    cidade: str
    ip_hash: str  # nunca o IP puro (LGPD)
    gclid: str = ""
    campanha: str = ""
    user_agent: str = ""
    duracao_s: float | None = None
    rolou_pagina: bool | None = None
    automatizado: bool = False  # o script do site detectou navegador automatizado
    ip_datacenter: bool = False
    id: int | None = None
    regiao: str = ""


@dataclass
class AvaliacaoFraude:
    clique_id: int | None
    situacao: str  # "valido", "suspeito" ou "invalido"
    motivos: list[str] = field(default_factory=list)

    @property
    def conta_no_gatilho(self) -> bool:
        return self.situacao == "valido"


@dataclass
class Recomendacao:
    """Algo que o robô faria se tivesse permissão. Na versão 1 só fica registrado."""

    tipo: str  # excluir_ip, negativar_termo, ajustar_verba, ajustar_lance, pausar_grupo, alerta
    alvo: str
    detalhe: str
    valor: float | None = None
