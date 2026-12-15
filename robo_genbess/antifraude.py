"""Varredura antifraude (seção 3 do plano).

Roda antes de qualquer contagem: clique suspeito ou inválido não entra no
gatilho de 3 a 5 cliques nem na temperatura da região.

No modo observar o robô só REGISTRA o que faria (excluir IP, pausar grupo...).
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from .modelos import AvaliacaoFraude, Clique, Recomendacao

# Faixas de exemplo de provedores de nuvem. A lista real deve ser carregada
# das listas oficiais publicadas por cada provedor (ver docs/CONFIGURACAO.md).
FAIXAS_DATACENTER_PADRAO = [
    "3.0.0.0/9",        # AWS (parte)
    "34.64.0.0/10",     # Google Cloud (parte)
    "35.184.0.0/13",    # Google Cloud (parte)
    "20.0.0.0/11",      # Microsoft Azure (parte)
    "104.16.0.0/13",    # Cloudflare
    "159.89.0.0/16",    # DigitalOcean (parte)
]

PALAVRAS_ROBO_UA = ("bot", "crawler", "spider", "headless", "phantomjs", "selenium", "puppeteer", "playwright", "python-requests", "curl/")


def anonimizar_ip(ip: str, sal: str) -> str:
    """LGPD: guarda só um código do IP (HMAC). Sem o 'sal' não dá para voltar ao IP."""
    if not sal:
        raise ValueError("Defina ROBO_SAL_IP no .env para anonimizar os IPs.")
    return hmac.new(sal.encode(), ip.strip().encode(), hashlib.sha256).hexdigest()[:32]


def ip_de_datacenter(ip: str, faixas: list[str] | None = None) -> bool:
    try:
        end = ipaddress.ip_address(ip.strip())
    except ValueError:
        return False
    for faixa in faixas or FAIXAS_DATACENTER_PADRAO:
        try:
            if end in ipaddress.ip_network(faixa, strict=False):
                return True
        except ValueError:
            continue
    return False


def user_agent_de_robo(ua: str) -> bool:
    ua = (ua or "").lower()
    return not ua or any(p in ua for p in PALAVRAS_ROBO_UA)


class VarreduraAntifraude:
    """Avalia cliques novos olhando o histórico dos últimos 7 dias."""

    LIMITE_MESMO_IP_24H = 3
    DIAS_CONCORRENTE = 3
    VISITA_RELAMPAGO_S = 2.0
    RAJADA_JANELA_MIN = 10
    RAJADA_MINIMO = 6
    RAJADA_MULTIPLO = 3.0

    def __init__(self, historico: list[Clique], agora: datetime):
        self.agora = agora
        self.historico = [c for c in historico if c.momento >= agora - timedelta(days=7)]
        self.recomendacoes: list[Recomendacao] = []
        self._por_ip: dict[str, list[Clique]] = defaultdict(list)
        for c in self.historico:
            self._por_ip[c.ip_hash].append(c)
        # média de cliques por (região, hora do dia) nos últimos 7 dias
        cont = Counter((c.regiao, c.momento.hour) for c in self.historico)
        self._media_hora = {k: v / 7 for k, v in cont.items()}
        self._rajadas_avisadas: set[str] = set()
        self._ips_recomendados: set[str] = set()

    def avaliar(self, clique: Clique) -> AvaliacaoFraude:
        invalidos: list[str] = []
        suspeitos: list[str] = []

        if clique.automatizado or user_agent_de_robo(clique.user_agent):
            invalidos.append("navegador automatizado (robô)")

        if clique.ip_datacenter:
            invalidos.append("clique vindo de servidor, data center, VPN ou proxy")
            self._recomendar_ip(clique, "excluir a faixa de IP de servidor/VPN")

        mesmo_ip = [c for c in self._por_ip.get(clique.ip_hash, []) if c.id != clique.id]
        ultimas_24h = [c for c in mesmo_ip if c.momento >= clique.momento - timedelta(hours=24) and c.momento <= clique.momento]
        if len(ultimas_24h) + 1 >= self.LIMITE_MESMO_IP_24H:
            invalidos.append(f"mesmo IP clicou {len(ultimas_24h) + 1} vezes em 24h")
            self._recomendar_ip(clique, "excluir o IP na campanha (cliques repetidos)")
        elif len(ultimas_24h) == 1:
            suspeitos.append("mesmo IP clicou 2 vezes em 24h")

        dias = {c.momento.date() for c in mesmo_ip} | {clique.momento.date()}
        if len(dias) >= self.DIAS_CONCORRENTE:
            invalidos.append(f"mesmo IP clicando em {len(dias)} dias diferentes (possível concorrente)")
            self._recomendar_ip(clique, "excluir o IP e registrar no relatório de concorrentes")

        if clique.duracao_s is not None and clique.duracao_s <= self.VISITA_RELAMPAGO_S and not clique.rolou_pagina:
            anteriores_relampago = [
                c for c in mesmo_ip
                if c.duracao_s is not None and c.duracao_s <= self.VISITA_RELAMPAGO_S and not c.rolou_pagina
            ]
            if anteriores_relampago:
                invalidos.append("visitas de 0 a 2 segundos repetidas, sem rolar a página")
            else:
                suspeitos.append("visita de 0 a 2 segundos, sem rolar a página")

        rajada = self._rajada(clique)
        if rajada:
            suspeitos.append(rajada)

        if invalidos:
            return AvaliacaoFraude(clique.id, "invalido", invalidos + suspeitos)
        if suspeitos:
            return AvaliacaoFraude(clique.id, "suspeito", suspeitos)
        return AvaliacaoFraude(clique.id, "valido", [])

    def _rajada(self, clique: Clique) -> str | None:
        inicio = clique.momento - timedelta(minutes=self.RAJADA_JANELA_MIN)
        na_janela = [c for c in self.historico if c.regiao == clique.regiao and inicio <= c.momento <= clique.momento]
        n = len(na_janela)
        media = self._media_hora.get((clique.regiao, clique.momento.hour), 0.0)
        madrugada = 0 <= clique.momento.hour < 6
        if n >= self.RAJADA_MINIMO and (madrugada or n >= self.RAJADA_MULTIPLO * max(media, 1.0)):
            chave = f"{clique.regiao}|{clique.momento:%Y-%m-%d %H}"
            if chave not in self._rajadas_avisadas:
                self._rajadas_avisadas.add(chave)
                self.recomendacoes.append(
                    Recomendacao(
                        "pausar_grupo",
                        f"{clique.regiao} / {clique.campanha or 'campanha'}",
                        f"Rajada de {n} cliques em {self.RAJADA_JANELA_MIN} min "
                        f"(média da hora: {media:.1f}). Pausar o grupo por algumas horas e avisar.",
                    )
                )
            return f"rajada de {n} cliques em {self.RAJADA_JANELA_MIN} min na região"
        return None

    def _recomendar_ip(self, clique: Clique, acao: str) -> None:
        if clique.ip_hash in self._ips_recomendados:
            return
        self._ips_recomendados.add(clique.ip_hash)
        self.recomendacoes.append(
            Recomendacao("excluir_ip", f"IP {clique.ip_hash[:10]}…", f"{acao} ({clique.campanha or 'campanha'})")
        )
