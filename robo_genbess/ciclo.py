"""O ciclo de cada hora (fluxograma da seção 1 do plano), no modo observar.

1. Apaga IPs antigos (LGPD)
2. Lê o Google Ads (se o acesso já estiver liberado)
3. Varredura antifraude nos cliques novos
4. Gatilho de 3 a 5 cliques válidos -> Claude escreve o anúncio -> fila de aprovação
5. Palavras negativas sugeridas
6. Crescimento/retração (uma vez por semana) e tetos de verba
7. Tudo que seria uma alteração no Google Ads vira RECOMENDAÇÃO registrada
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from . import catalogo as cat
from .antifraude import VarreduraAntifraude
from .armazenamento import Banco
from .config import Config
from .crescimento import tendencias_por
from .gatilho import GatilhoAdaptativo, hora_de_pico
from .modelos import Recomendacao
from .negativas import verificar_termo
from .orcamento import alertas_de_verba, brl, plano_regional_inicial, redistribuir_regioes

if TYPE_CHECKING:  # evita exigir pydantic para rodar o ciclo quando não há anúncio a gerar
    from .anuncios import GeradorAnuncios

log = logging.getLogger("robo_genbess")

META_TOPO = {"marca": 0.90, "central": 0.70}


def _recomendar(banco: Banco, r: Recomendacao, agora: datetime, janela: timedelta = timedelta(days=1)) -> bool:
    """Registra a recomendação, sem repetir a mesma dentro da janela."""
    if banco.recomendacao_recente(r.tipo, r.alvo, agora - janela):
        return False
    banco.registrar_recomendacao(r, agora)
    return True


def executar_ciclo(banco: Banco, cfg: Config, agora: datetime | None = None,
                   gerador: GeradorAnuncios | None = None, ads=None, forcar_semanal: bool = False) -> dict:
    cfg.validar()  # garante modo observar
    agora = agora or datetime.now()
    ciclo_id = banco.abrir_ciclo(agora)
    resumo: dict = {"modo": cfg.modo, "avisos": []}

    # 1. LGPD
    resumo["ips_apagados"] = banco.apagar_ips_antigos(cfg.dias_retencao_ip, agora)

    # 2. Google Ads (leitura)
    termos_ads: list[dict] = []
    if ads is not None:
        try:
            termos_ads = ads.termos_pesquisados()
            for camp in ads.campanhas_do_mes():
                chave = _chave_campanha(camp["campanha"])
                if chave:
                    banco.gravar_gasto(agora.strftime("%Y-%m"), chave, camp["gasto"])
                    _checar_topo(banco, chave, camp, agora)
        except Exception as e:
            resumo["avisos"].append(f"Google Ads indisponível neste ciclo: {e}")
    else:
        resumo["avisos"].append("Google Ads ainda não conectado (token de desenvolvedor pendente).")

    # 3. Antifraude
    varredura = VarreduraAntifraude(banco.cliques_desde(agora - timedelta(days=7)), agora)
    pendentes = banco.cliques_pendentes()
    cont = {"valido": 0, "suspeito": 0, "invalido": 0}
    for c in pendentes:
        a = varredura.avaliar(c)
        banco.gravar_avaliacao(a)
        cont[a.situacao] += 1
    for r in varredura.recomendacoes:
        _recomendar(banco, r, agora)
    resumo["cliques_avaliados"] = cont

    # 4. Gatilho
    gatilho = GatilhoAdaptativo(banco)
    validos_semana = banco.cliques_desde(agora - timedelta(days=7), situacao="valido")
    disparos = gatilho.verificar(validos_semana, agora)
    for d in disparos:
        from .anuncios import enfileirar
        pico = hora_de_pico(validos_semana, d.regiao)
        disparo_id = banco.inserir_disparo(
            momento=agora.isoformat(), termo=d.termo, regiao=d.regiao, cidade=d.cidade, servico=d.servico,
            campanha=d.campanha, cliques_validos=d.cliques_validos, limiar=d.limiar, hora_pico=pico,
        )
        gatilho.registrar_disparo(d, agora)
        anuncio_id = enfileirar(banco, d, disparo_id, pico, agora, gerador)
        banco.con.execute("UPDATE disparos SET anuncio_id=? WHERE id=?", (anuncio_id, disparo_id))
        banco.con.commit()
    resumo["disparos"] = [f"{d.termo} / {d.regiao} ({d.cliques_validos} cliques, limiar {d.limiar})" for d in disparos]
    resumo["limiares_reduzidos"] = gatilho.relaxar(agora)

    # 5. Negativas
    termos = {(c.termo, _campanha_do_clique(c.campanha, c.termo)) for c in banco.cliques_desde(agora - timedelta(hours=1))}
    termos |= {(t["termo"], _chave_campanha(t["campanha"]) or _campanha_do_termo(t["termo"])) for t in termos_ads}
    n_neg = 0
    for termo, campanha in termos:
        if not campanha:
            continue
        v = verificar_termo(termo, campanha)
        if v.bloquear or v.avaliar:
            tipo = "negativar_termo" if v.bloquear else "avaliar_negativa"
            n_neg += _recomendar(
                banco, Recomendacao(tipo, f"{termo} → {cat.NOMES_CAMPANHA.get(campanha, campanha)}", v.motivo),
                agora, timedelta(days=7),
            )
    resumo["negativas_sugeridas"] = n_neg

    # 6. Crescimento e retração: toda segunda-feira às 7h (ou quando pedido)
    if forcar_semanal or (agora.weekday() == 0 and agora.hour == 7):
        metricas = banco.metricas_semanais()
        t_reg = tendencias_por(metricas, "regiao")
        atual = plano_regional_inicial()
        proposto = redistribuir_regioes(atual, t_reg)
        for regiao, valor in proposto.items():
            if abs(valor - atual[regiao]) >= 1:
                nome = cat.REGIOES[regiao]["nome"]
                t = t_reg.get(regiao)
                _recomendar(banco, Recomendacao(
                    "ajustar_verba", f"região {nome}",
                    f"{_rotulo(t.situacao if t else 'sem_dados')}: de {brl(atual[regiao])} para {brl(valor)} por mês",
                    valor), agora, timedelta(days=6))
        for servico, t in tendencias_por(metricas, "servico").items():
            if t.ajuste_lance:
                _recomendar(banco, Recomendacao(
                    "ajustar_lance", f"serviço {cat.NOMES_SERVICO.get(servico, servico)}",
                    f"{_rotulo(t.situacao)} ({t.variacao:+.0%}): lance {t.ajuste_lance:+.0%}", t.ajuste_lance),
                    agora, timedelta(days=6))
        resumo["revisao_semanal"] = True

    for alerta in alertas_de_verba(banco.gasto_do_mes(agora.strftime("%Y-%m")), agora.date()):
        _recomendar(banco, Recomendacao("alerta", "verba do mês", alerta), agora)

    banco.fechar_ciclo(ciclo_id, agora, resumo)
    log.info("Ciclo concluído: %s", resumo)
    return resumo


def _rotulo(situacao: str) -> str:
    return {"em_alta": "Em alta", "estavel": "Estável", "em_queda": "Em queda"}.get(situacao, "Sem dados")


def _chave_campanha(nome: str) -> str | None:
    for chave, (nome_ads, _) in cat.CAMPANHAS.items():
        if nome and cat.normalizar(nome) == cat.normalizar(nome_ads):
            return chave
    return None


def _campanha_do_termo(termo: str) -> str | None:
    classe = cat.classificar_servico(termo)
    return classe[1] if classe else None


def _campanha_do_clique(nome_campanha: str, termo: str) -> str | None:
    return _chave_campanha(nome_campanha) or _campanha_do_termo(termo)


def _checar_topo(banco: Banco, chave: str, camp: dict, agora: datetime) -> None:
    topo = camp.get("topo_absoluto")
    if topo is None:
        return
    meta = META_TOPO["marca"] if chave == "marca" else META_TOPO["central"]
    if chave in ("marca", "venda", "manutencao") and topo < meta:
        _recomendar(banco, Recomendacao(
            "alerta", f"topo – {cat.NOMES_CAMPANHA[chave]}",
            f"Parcela no topo absoluto em {topo:.0%}, abaixo da meta de {meta:.0%}. Concorrente pode estar à frente.",
            topo), agora)
