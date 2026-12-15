"""Leitura do Google Ads (fonte 1 do plano) – SOMENTE LEITURA.

Esta classe só sabe fazer consultas (SELECT). Não existe aqui nenhum método
para alterar lances, verbas, anúncios ou campanhas.

Precisa do token de desenvolvedor aprovado pelo Google. Enquanto ele estiver
pendente, o robô funciona só com os cliques do site e com dados de demonstração.

As consultas abaixo seguem a documentação da Google Ads API e devem ser
conferidas no primeiro uso real (o Google muda campos entre versões).
"""

from __future__ import annotations

from ..config import Config

CONSULTA_TERMOS = """
SELECT
  search_term_view.search_term,
  campaign.name,
  ad_group.name,
  segments.date,
  metrics.impressions,
  metrics.clicks,
  metrics.cost_micros,
  metrics.conversions
FROM search_term_view
WHERE segments.date DURING LAST_7_DAYS
"""

CONSULTA_CIDADE_HORA = """
SELECT
  campaign.name,
  segments.geo_target_city,
  segments.date,
  segments.hour,
  metrics.impressions,
  metrics.clicks,
  metrics.cost_micros,
  metrics.conversions
FROM geographic_view
WHERE segments.date DURING LAST_7_DAYS
"""

CONSULTA_CAMPANHAS_MES = """
SELECT
  campaign.name,
  campaign.status,
  campaign_budget.amount_micros,
  metrics.cost_micros,
  metrics.clicks,
  metrics.conversions,
  metrics.search_absolute_top_impression_share,
  metrics.search_impression_share
FROM campaign
WHERE segments.date DURING THIS_MONTH
"""


class GoogleAdsSomenteLeitura:
    def __init__(self, cfg: Config):
        if not cfg.google_ads_configurado:
            raise RuntimeError(
                "Google Ads ainda não configurado (falta token de desenvolvedor ou OAuth). "
                "Veja docs/CONFIGURACAO.md."
            )
        from google.ads.googleads.client import GoogleAdsClient  # biblioteca oficial 'google-ads'

        self.conta = cfg.google_ads_conta
        self.client = GoogleAdsClient.load_from_dict(
            {
                "developer_token": cfg.google_ads_developer_token,
                "client_id": cfg.google_ads_client_id,
                "client_secret": cfg.google_ads_client_secret,
                "refresh_token": cfg.google_ads_refresh_token,
                "login_customer_id": cfg.google_ads_mcc,
                "use_proto_plus": True,
            }
        )
        self._servico = self.client.get_service("GoogleAdsService")

    def consultar(self, gaql: str) -> list:
        if not gaql.strip().upper().startswith("SELECT"):
            raise PermissionError("Modo observar: o robô só pode fazer consultas de leitura no Google Ads.")
        linhas = []
        for lote in self._servico.search_stream(customer_id=self.conta, query=gaql):
            linhas.extend(lote.results)
        return linhas

    def termos_pesquisados(self) -> list[dict]:
        return [
            {
                "termo": r.search_term_view.search_term,
                "campanha": r.campaign.name,
                "grupo": r.ad_group.name,
                "data": r.segments.date,
                "impressoes": r.metrics.impressions,
                "cliques": r.metrics.clicks,
                "custo": r.metrics.cost_micros / 1_000_000,
                "conversoes": r.metrics.conversions,
            }
            for r in self.consultar(CONSULTA_TERMOS)
        ]

    def cidade_e_hora(self) -> list[dict]:
        return [
            {
                "campanha": r.campaign.name,
                "cidade_geo": r.segments.geo_target_city,  # ex.: geoTargetConstants/1001773
                "data": r.segments.date,
                "hora": r.segments.hour,
                "impressoes": r.metrics.impressions,
                "cliques": r.metrics.clicks,
                "custo": r.metrics.cost_micros / 1_000_000,
                "conversoes": r.metrics.conversions,
            }
            for r in self.consultar(CONSULTA_CIDADE_HORA)
        ]

    def campanhas_do_mes(self) -> list[dict]:
        return [
            {
                "campanha": r.campaign.name,
                "status": r.campaign.status.name,
                "verba_diaria": r.campaign_budget.amount_micros / 1_000_000,
                "gasto": r.metrics.cost_micros / 1_000_000,
                "cliques": r.metrics.clicks,
                "conversoes": r.metrics.conversions,
                "topo_absoluto": r.metrics.search_absolute_top_impression_share,
                "parcela_impressoes": r.metrics.search_impression_share,
            }
            for r in self.consultar(CONSULTA_CAMPANHAS_MES)
        ]
