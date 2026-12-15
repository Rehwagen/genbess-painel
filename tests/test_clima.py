from datetime import datetime

import pandas as pd

from robo_genbess.analise import clima
from robo_genbess.analise.demanda import _tendencia, tendencia_dec


def _base():
    return pd.DataFrame({"nome": ["Belo Horizonte", "Contagem", "Uberlândia"],
                         "regiao": ["Grande BH", "Grande BH", "Triângulo"],
                         "potencial_pct": [40.0, 20.0, 40.0]}, index=["3106200", "3118601", "3170206"])


def _avisos():
    tempestade = {"id_aviso": "1", "id_sequencia": "1", "descricao": "Tempestade", "severidade": "Perigo",
                  "aviso_cor": "#F96602", "inicio": "2026-12-12 00:00", "fim": "2026-12-12 23:59",
                  "geocodes": "3106200,3118601,4100103", "riscos": "['Ventos intensos.']"}
    umidade = {**tempestade, "id_aviso": "2", "descricao": "Baixa Umidade", "severidade": "Perigo Potencial",
               "geocodes": "3170206"}
    futuro = {**tempestade, "id_aviso": "3", "severidade": "Perigo Potencial", "inicio": "2026-12-14 00:00",
              "fim": "2026-12-14 23:59", "geocodes": "3170206"}
    return {"hoje": [tempestade, umidade], "futuro": [tempestade, futuro]}


def test_alertas_do_estado_sem_repetir_e_so_do_estado():
    al = clima.alertas_do_estado(_avisos(), "MG", _base(), datetime(2026, 12, 12).date())
    assert len(al) == 3  # a tempestade aparece em hoje e futuro, mas entra uma vez
    t = al[0]
    assert t["tipo"] == "Tempestade" and t["agora"] and t["nivel"] == "laranja"
    assert t["municipios"] == 2 and t["demanda_atingida_pct"] == 60.0  # o município do PR fica de fora
    assert t["regioes"] == "Grande BH"


def test_resumir_previsao_marca_trovoada_e_rajadas():
    prev = {"12/12/2026": {"manha": {"resumo": "Muitas nuvens", "int_vento": "Fracos", "temp_max": 30, "temp_min": 18},
                           "tarde": {"resumo": "Pancadas de chuva e trovoadas", "int_vento": "Moderados com Rajadas",
                                     "temp_max": 31, "temp_min": 19}},
            "13/12/2026": {"resumo": "Poucas nuvens", "int_vento": "Fracos", "temp_max": 29, "temp_min": 17}}
    d = clima.resumir_previsao(prev)
    assert [x["dia"] for x in d] == ["2026-12-12", "2026-12-13"]
    assert d[0]["trovoada"] and d[0]["rajadas"] and d[0]["temp_max"] == 31 and d[0]["risco"] > 1
    assert not d[1]["trovoada"] and d[1]["risco"] == 0


def test_analisar_prioriza_regiao_com_tempestade_hoje():
    dm = pd.DataFrame({"2024": [1.0] * 12, "2025": [1.0] * 12}, index=range(1, 13))
    prev = {"Grande BH": [{"dia": "2026-12-12", "resumo": "Trovoadas", "trovoada": True, "chuva_forte": False, "risco": 1.0}],
            "Triângulo": [{"dia": "2026-12-12", "resumo": "Sol", "trovoada": False, "chuva_forte": False, "risco": 0.0}]}
    r = clima.analisar(_avisos(), prev, "MG", _base(), dm, datetime(2026, 12, 12, 10, tzinfo=clima.BRT))
    reg = {x["regiao"]: x for x in r["clima_regioes"]}
    assert reg["Grande BH"]["indice"] > reg["Triângulo"]["indice"]
    assert r["clima_regioes"][0]["regiao"] == "Grande BH"
    assert "Tempestade" in reg["Grande BH"]["tipos"]
    assert "Baixa Umidade" not in reg["Triângulo"]["tipos"]  # baixa umidade não derruba a rede
    assert "Belo Horizonte" in reg["Grande BH"]["palavras"]
    assert len(r["clima_alertas"]) == 3 and "_regioes" not in r["clima_alertas"][0]


def test_historico_guarda_o_pior_do_dia():
    hc = {}
    agora = datetime(2026, 12, 12, 10, tzinfo=clima.BRT)
    linha = {"chave": "MG|Grande BH", "indice": 2.0, "nivel": "Atenção", "tipos": "", "alertas_agora": 1}
    clima.guardar_historico(hc, {"clima_regioes": [linha], "clima_alertas": []}, agora)
    clima.guardar_historico(hc, {"clima_regioes": [{**linha, "indice": 3.5, "nivel": "Reforçar já"}], "clima_alertas": []}, agora)
    clima.guardar_historico(hc, {"clima_regioes": [{**linha, "indice": 1.0}], "clima_alertas": []}, agora)
    t = clima.tabela_historico(hc)
    assert hc["rodadas"] == 3 and len(t) == 1
    assert t[0]["dias_reforcar"] == 1 and t[0]["indice_medio"] == 3.5 and t[0]["mes"] == "2026-12"


def test_tendencia_dec_e_previsao_2027():
    dm = pd.DataFrame({"2024": [1.0] * 12, "2025": [1.1] * 12, "2026": [1.21] * 10 + [float("nan")] * 2},
                      index=range(1, 13))
    t = tendencia_dec(dm)
    assert t["var_25_24"] == 10.0 and t["var_26_25"] == 10.0 and t["meses_2026"] == 10 and t["ate_mes_2026"] == 10
    assert abs(t["estimado_2026"] - 14.52) < 0.01 and t["var_27_26"] == 10.0
    assert _tendencia(10, 20, 10, 20, [1])["var_27_26"] == 25.0  # limitada a +25%
