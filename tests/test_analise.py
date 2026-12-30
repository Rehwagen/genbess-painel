import json
from datetime import date
from io import BytesIO
from unittest.mock import patch
from urllib.error import HTTPError

from robo_genbess.analise import fontes


def test_pncp_respeita_retry_after_e_preserva_pagina_anterior():
    primeira = {"data": [{"objetoCompra": "Grupo gerador", "numeroControlePNCP": "01"}],
                "totalPaginas": 2, "totalRegistros": 92}

    class Resposta(BytesIO):
        status = 200

    limite = HTTPError("https://pncp.gov.br/", 429, "Too Many Requests", {"Retry-After": "120"}, None)
    with (patch.object(fontes.urllib.request, "urlopen", side_effect=[Resposta(json.dumps(primeira).encode()), limite]) as abrir,
          patch.object(fontes.time, "sleep") as esperar):
        achados, total, completo, seguinte = fontes.buscar_pncp(date(2026, 12, 28), date(2026, 12, 29), 6, 45)
    assert (total, completo, seguinte) == (92, False, 2)
    assert [r["id"] for r in achados] == ["01"]
    assert abrir.call_count == 2
    assert [x.args[0] for x in esperar.call_args_list] == [0.3]


def test_pncp_roda_primeiro_os_pares_que_ainda_nao_foram_tentados():
    hist = fontes.historico_vazio()
    hist["recentes_tentativas_em"] = {"MG|6": "2026-12-29T18:00:00"}
    with patch.object(fontes, "buscar_pncp", return_value=([], 10, False, 2)) as buscar:
        r = fontes.atualizar_recentes(hist, ufs=("MG",))
    assert list(r) == ["MG|8", "MG|6"]
    assert all(x["paginas_lidas"] == 1 for x in r.values())
    assert hist["recentes_em"] == {}
    assert len(hist["recentes_tentativas_em"]) == buscar.call_count == 2


def test_link_pncp():
    assert fontes.link_pncp("21040001000130-1-000235/2025") == "https://pncp.gov.br/app/editais/21040001000130/2025/235"
    assert fontes.link_pncp(None) is None


def test_juntar_sem_repetir():
    h = fontes.historico_vazio()
    assert fontes.juntar(h, [{"id": "a", "objeto": "gerador"}, {"id": "a", "objeto": "gerador"}]) == 1
    assert fontes.juntar(h, [{"id": "a"}, {"id": "b"}]) == 1
    assert len(h["achados"]) == 2


def test_proximo_mes_faltando_vai_do_mais_recente_ao_mais_antigo():
    h = fontes.historico_vazio()
    assert fontes.proximo_mes_faltando(h, date(2026, 3, 15)) == ("2026-02", 6)
    h["totais"].update({"6|2026-02": 1, "8|2026-02": 1, "6|2026-01": 1})
    assert fontes.proximo_mes_faltando(h, date(2026, 3, 15)) == ("2026-01", 8)
    h["totais"].update({"8|2026-01": 1, "6|2025-12": 1, "8|2025-12": 1})
    assert fontes.proximo_mes_faltando(h, date(2026, 3, 15)) == ("2025-11", 6)
    assert fontes.proximo_mes_faltando(fontes.historico_vazio(), date(2024, 1, 20)) is None


def test_proximo_mes_faltando_com_varios_estados():
    h = fontes.historico_vazio()
    h["totais"].update({"6|2026-02": 1, "8|2026-02": 1})
    assert fontes.proximo_mes_faltando(h, date(2026, 3, 15), ("MG", "SP")) == ("2026-02", 6, "SP")
    assert fontes.chave("SP", 6, "2026-02") == "SP|6|2026-02" and fontes.chave("MG", 8, "2026-02") == "8|2026-02"


def test_preencher_continua_de_onde_parou(monkeypatch):
    chamadas = []

    def falso(ini, fim, mod, limite, uf, pag):
        chamadas.append(pag)
        return ([], 500, False, 7) if pag == 1 else ([{"id": "x", "objeto": "gerador"}], 500, True, 11)

    monkeypatch.setattr(fontes, "buscar_pncp", falso)
    h = fontes.historico_vazio()
    r1 = fontes.preencher_um_mes(h, 1, ("SP",))
    assert r1["completo"] is False and h["parcial"][fontes.chave("SP", r1["mod"], r1["mes"])] == 7
    r2 = fontes.preencher_um_mes(h, 1, ("SP",))
    assert r2["completo"] and chamadas == [1, 7] and fontes.chave("SP", r2["mod"], r2["mes"]) in h["totais"]


def test_calculo_com_historico_vazio():
    import pytest
    pytest.importorskip("pandas")
    from robo_genbess.analise.demanda import calcular
    comex = {"data": {"list": [{"coNcm": "85021110", "year": "2025", "monthNumber": "01", "metricFOB": "1000"}]}}
    res, base = calcular(fontes.historico_vazio())
    assert len(base) == 853
    assert abs(sum(r["potencial_pct"] for r in res["regioes"]) - 100) < 0.1


def test_calculo_outros_estados():
    import pytest
    pytest.importorskip("pandas")
    from robo_genbess.analise.demanda import calcular
    for uf, n in (("SP", 645), ("RJ", 92), ("ES", 78), ("GO", 246), ("DF", 1), ("BA", 417)):
        res, base = calcular(fontes.historico_vazio(), uf=uf)
        assert len(base) == n and res["uf"] == uf
        assert abs(sum(r["potencial_pct"] for r in res["regioes"]) - 100) < 0.1
        assert base.dec.notna().all()


RELATORIO = """Relatório de locais de usuário
1 de janeiro de 2024 - 10 de dezembro de 2026
Cidade;Ano;Cliques;Impr.;Custo
"Belo Horizonte, Minas Gerais, Brasil";2024;120;3.400;"R$ 1.234,50"
"Belo Horizonte, Minas Gerais, Brasil";2025;180;4.100;"R$ 1.900,00"
"Rio de Janeiro, Rio de Janeiro, Brasil";2025;50;900;"R$ 400,00"
"Cidade Inventada, Minas Gerais, Brasil";2025;5;90;"R$ 40,00"
Total;;355;8.490;"R$ 3.574,50"
"""


def test_relatorio_google_ads(tmp_path):
    from robo_genbess.analise import cliques
    f = tmp_path / "locais.csv"
    f.write_text(RELATORIO, encoding="utf-16")
    linhas = cliques.ler_relatorio(f)
    assert len(linhas) == 4 and linhas[0]["impressoes"] == 3400 and linhas[0]["custo"] == 1234.5
    agr, sem = cliques.casar_municipios(linhas, {"3106200": "Belo Horizonte", "3304557": "Outro"})
    assert agr["3106200"]["2024"] == 120 and agr["3106200"]["2025"] == 180
    assert sem == ["Cidade Inventada, Minas Gerais, Brasil"]  # Rio de Janeiro fica de fora por ser de outro estado


def test_projecao_2027():
    from robo_genbess.analise.cliques import projetar_2027
    assert projetar_2027({"2024": 100, "2025": 150}) == 225
    assert projetar_2027({"2025": 80}) == 80
    assert projetar_2027({"2024": 100, "2025": 1000}) == 2000  # crescimento limitado a +100%
    assert projetar_2027({}) is None


def test_buscas_por_cidade_com_api_falsa():
    from robo_genbess.analise import buscas

    def falso(metodo, caminho, corpo=None):
        if caminho.endswith("/locations/br"):
            res = [{"location_code": 1, "location_name": "Belo Horizonte,State of Minas Gerais,Brazil", "location_type": "City"},
                   {"location_code": 2, "location_name": "Rio de Janeiro,State of Rio de Janeiro,Brazil", "location_type": "City"},
                   {"location_code": 3, "location_name": "Cidade X,State of Minas Gerais,Brazil", "location_type": "City"}]
        else:
            meses = [{"year": a, "month": m, "search_volume": 10 * (a - 2023)} for a in (2023, 2024, 2025) for m in range(1, 13)]
            res = [{"keyword": "grupo gerador", "monthly_searches": meses}, {"keyword": "locação de gerador", "monthly_searches": meses}]
        return {"status_code": 20000, "tasks": [{"status_code": 20000, "result": res}]}

    cli = buscas.DataForSEO("u", "s", transporte=falso)
    linhas, sem = buscas.mapear(cli, {"3106200": "Belo Horizonte"}, pausa=0)
    assert sem == ["Cidade X"]
    bh = linhas[0]
    assert bh["buscas_2024"] == 240 and bh["buscas_2025"] == 480  # 2 palavras x 12 meses x 10 e x 20
    assert bh["projecao_2027"] == 960
    assert bh["servico_Venda de geradores"] == 360 and bh["servico_Locação"] == 360


def test_buscas_sem_chave(monkeypatch):
    import pytest
    from robo_genbess.analise import buscas
    monkeypatch.delenv("DATAFORSEO_LOGIN", raising=False)
    monkeypatch.delenv("DATAFORSEO_SENHA", raising=False)
    with pytest.raises(RuntimeError):
        buscas.DataForSEO()
