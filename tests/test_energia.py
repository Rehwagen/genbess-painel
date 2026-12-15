import pandas as pd

from robo_genbess.analise import energia


def _base():
    b = pd.DataFrame({"nome": ["Cuiabá", "Várzea Grande", "Sinop"], "regiao": ["Cuiabá", "Cuiabá", "Sinop"],
                      "potencial_pct": [50.0, 20.0, 30.0]}, index=["5103403", "5108402", "5107909"])
    b.attrs["conj_ibge"] = {1: "5103403", 3: "5107909"}
    return b


def _cm():
    linhas = []
    for ano, fator in ((2024, 1.0), (2025, 1.02), (2026, 1.05)):
        for mes in range(1, 13 if ano < 2026 else 11):
            linhas += [{"IdeConjUndConsumidoras": 1, "DscConjUndConsumidoras": "Cuiabá 1", "AnoIndice": ano, "NumPeriodoIndice": mes, "NumCon": 1000 * fator},
                       {"IdeConjUndConsumidoras": 2, "DscConjUndConsumidoras": "CRISTO REI", "AnoIndice": ano, "NumPeriodoIndice": mes, "NumCon": 500},
                       {"IdeConjUndConsumidoras": 3, "DscConjUndConsumidoras": "Sinop", "AnoIndice": ano, "NumPeriodoIndice": mes, "NumCon": 800 * fator ** 2}]
    return pd.DataFrame(linhas)


def _samp():
    meses = [f"{a}-{m:02d}" for a in (2024, 2025, 2026) for m in range(1, 13) if f"{a}-{m:02d}" <= "2026-09"]
    return pd.DataFrame([{"mes": m, "cnpj": "1", "classe": c, "mwh": v * (1.1 if m > "2025-09" else 1.0)}
                         for m in meses for c, v in (("industrial", 100.0), ("comercial", 50.0))])


def test_samp_usa_energia_consumida_de_quem_tem_solar_e_ignora_refaturamento():
    s = pd.DataFrame([
        {"NumCNPJAgenteDistribuidora": 3467321000199, "NomTipoMercado": "Regular", "DscClasseConsumoMercado": "Industrial",
         "DscDetalheMercado": "Energia TUSD (kWh)", "DatCompetencia": "2026-01-01", "VlrMercado": 1000.0},
        {"NumCNPJAgenteDistribuidora": 3467321000199, "NomTipoMercado": "Sistema de Compensação GD I", "DscClasseConsumoMercado": "Industrial",
         "DscDetalheMercado": "Energia TUSD (kWh)", "DatCompetencia": "2026-01-01", "VlrMercado": 300.0},
        {"NumCNPJAgenteDistribuidora": 3467321000199, "NomTipoMercado": "Sistema de Compensação GD I", "DscClasseConsumoMercado": "Industrial",
         "DscDetalheMercado": "Energia Consumida (kWh)", "DatCompetencia": "2026-01-01", "VlrMercado": 2000.0},
        {"NumCNPJAgenteDistribuidora": 3467321000199, "NomTipoMercado": "Refaturamento - Regular", "DscClasseConsumoMercado": "Industrial",
         "DscDetalheMercado": "Energia TUSD (kWh)", "DatCompetencia": "2026-01-01", "VlrMercado": 9999.0},
    ])
    r = energia.resumir_samp(s, {"3467321000199": "MT"})
    assert r["MT"].mwh.sum() == 3.0  # 1.000 kWh da rede + 2.000 kWh consumidos por quem tem solar


def test_analisar_regioes_com_bairro_e_consumo_do_estado():
    al = pd.DataFrame([{"conj": 1, "mes": "2026-10", "alimentadores": 10, "soma_pct": 700.0, "acima_80": 3},
                       {"conj": 1, "mes": "2025-10", "alimentadores": 10, "soma_pct": 600.0, "acima_80": 1}])
    ons = energia.resumo_ons(pd.Series([100.0] * 500 + [110.0] * 300, index=pd.date_range("2024-10-01", periods=800)))
    t = energia.analisar("MT", _base(), _cm(), al, _samp(), ons)
    reg = {r["regiao"]: r for r in t["energia_regioes"]}
    # Cristo Rei é bairro de Várzea Grande: entra na região de Cuiabá
    assert reg["Cuiabá"]["consumidores"] == 1550
    assert reg["Sinop"]["cresc_consumidores_pct"] > reg["Cuiabá"]["cresc_consumidores_pct"]
    assert reg["Cuiabá"]["rede"] == "No limite" and reg["Cuiabá"]["alimentadores_acima_80_pct"] == 30.0
    assert reg["Cuiabá"]["var_carregamento_pp"] == 10.0
    est = t["energia_estado"][0]
    assert est["cresc_total_pct"] == 10.0 and est["consumo_ate"] == "2026-09"
    assert reg["Sinop"]["nivel"] == "Forte alta" and reg["Sinop"]["crescimento_pct"] == reg["Sinop"]["cresc_energia_pct"]
    assert "Sinop" in reg["Sinop"]["palavras"]
    assert t["energia_mensal"][-1]["var_anual_pct"] == 10.0
    assert est["ons_var_30d_pct"] == 10.0
    assert est["regioes_forte_alta"] == sum(1 for r in reg.values() if r["nivel"] == "Forte alta")
    assert est["regioes_em_alta"] == sum(1 for r in reg.values() if r["nivel"] in ("Forte alta", "Alta"))
