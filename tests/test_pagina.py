from datetime import datetime, timedelta, timezone
from pathlib import Path

from robo_genbess.config import Config
from robo_genbess.pagina import cruzamento
from robo_genbess.pagina.servidor import Agendador

AGORA = datetime(2026, 12, 15, 19, 0, tzinfo=timezone(timedelta(hours=-3)))
PASTA_TEMP = Path(__file__).resolve().parents[1] / ".tmp" / "testes-pagina"


def _pasta_temporaria():
    PASTA_TEMP.mkdir(parents=True, exist_ok=True)
    return PASTA_TEMP


def _meses(uf, base_dec):
    return [{"uf": uf, "mes": m, "n": i + 1, "chave": f"{uf}|{i + 1}", "dec_h": round(base_dec + (i % 3) * 0.1, 2)}
            for i, m in enumerate(["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"])]


def _tabelas():
    servicos = ["Venda de geradores", "Manutenção e retrofit", "QTA, painéis e peças", "Eletrocentros", "Locação"]
    regioes = []
    for uf, nomes, pib in (("MG", ["Grande BH", "Norte"], 1000.0), ("ES", ["Vitória", "Sul"], 200.0)):
        for i, nome in enumerate(nomes):
            regioes.append({"uf": uf, "regiao": nome, "chave": f"{uf}|{nome}",
                            "demanda_pct": 70.0 if i == 0 else 30.0, "municipios": 10 + i, "dec_mediana_h": 8.0 + i,
                            "licitacoes": 0, "pib": pib / len(nomes),
                            "cresc_pib": 10.0 + i, "cresc_emprego": 5.0 + i,
                            **{s: 60.0 - i * 10 for s in servicos}})
    meses = _meses("MG", 0.9) + _meses("ES", 0.6)
    dec = []
    for uf in ("MG", "ES"):
        for i, r in enumerate([x for x in regioes if x["uf"] == uf]):
            dec.append({"uf": uf, "regiao": r["regiao"], "chave": r["chave"], "ano_2025": 8.0 + i, "estimado_2026": 8.5 + i,
                        "previsto_2027": 8.0 + i, "var_25_24": -2.0, "var_26_25": 3.0 if i == 0 else -4.0,
                        "var_27_26": 1.0 if i == 0 else -3.0})
    energia = [{"uf": r["uf"], "regiao": r["regiao"], "chave": r["chave"], "crescimento_pct": 1.0 + i * 2.0}
               for i, r in enumerate(regioes)]
    cidades = [{"uf": r["uf"], "cidade": f"Cidade {i}", "regiao": r["regiao"], "demanda_pct": r["demanda_pct"]}
               for i, r in enumerate(regioes)]
    return {"regioes": regioes, "meses": meses, "dec_regioes": dec, "energia_regioes": energia, "cidades": cidades,
            "cliques": [], "licitacoes": []}, servicos


def test_percentil_empates_e_extremos():
    p = cruzamento.percentil({"a": 10.0, "b": 20.0, "c": 20.0, "d": 40.0})
    assert p["a"] == 0.0 and p["d"] == 100.0
    assert p["b"] == p["c"] == 50.0


def test_cruzamento_sem_cliques_e_sem_compras_reduz_pesos_sem_quebrar():
    tabelas, _ = _tabelas()
    saida = cruzamento.construir(tabelas, AGORA)
    linhas = saida["cruzamento_regioes"]
    assert len(linhas) == 4 and all(0 <= r["nota"] <= 100 for r in linhas)
    assert all(r["s_compras"] is None and r["s_anuncios"] is None for r in linhas)
    assert all(r["sinais"] == 4 for r in linhas)
    assert abs(sum(r["verba_pct"] for r in linhas) - 100.0) < 0.15
    assert [r["posicao"] for r in linhas] == [1, 2, 3, 4]
    assert linhas[0]["nota_agora"] >= linhas[-1]["nota_agora"]
    # nota = média ponderada dos quatro sinais disponíveis (25+15+10+10 = 60)
    r = linhas[0]
    esperada = (25 * r["s_mercado"] + 15 * r["s_falta_luz"] + 10 * r["s_crescimento"] + 10 * r["s_energia"]) / 60
    assert r["nota"] == round(esperada, 1)
    assert set(saida["cruzamento_meses"][0]) == {"uf", "mes", "n", "chave", "indice", "ajuste_verba", "posicao"}
    assert len(saida["cruzamento_meses"]) == 24 and len(saida["cruzamento_produtos"]) == 8
    assert saida["cruzamento_acoes"][0]["chave"] == linhas[0]["chave"]


def test_cruzamento_usa_compras_e_cliques_quando_existem():
    tabelas, _ = _tabelas()
    tabelas["regioes"][0]["licitacoes"] = 8
    tabelas["regioes"][2]["licitacoes"] = 3
    tabelas["cliques"] = [{"uf": "MG", "regiao": "Grande BH", "cliques_total": 100, "projecao_2027": 150},
                          {"uf": "ES", "regiao": "Vitória", "cliques_total": 20, "projecao_2027": 25},
                          {"uf": "MG", "regiao": "Norte", "cliques_total": 10, "projecao_2027": 12},
                          {"uf": "ES", "regiao": "Sul", "cliques_total": 5, "projecao_2027": 4}]
    linhas = cruzamento.construir(tabelas, AGORA)["cruzamento_regioes"]
    assert all(r["sinais"] == 6 for r in linhas)
    assert all(r["s_compras"] is not None and r["s_anuncios"] is not None for r in linhas)
    assert linhas[0]["s_compras"] is not None and linhas[0]["s_anuncios"] is not None


def test_sinal_parcial_nao_favorece_quem_ja_foi_lido():
    tabelas, _ = _tabelas()
    tabelas["regioes"][0]["licitacoes"] = 8          # só MG tem compras lidas
    tabelas["cliques"] = [{"uf": "MG", "regiao": "Grande BH", "cliques_total": 100, "projecao_2027": 150}]
    linhas = cruzamento.construir(tabelas, AGORA)["cruzamento_regioes"]
    assert all(r["s_compras"] is None and r["s_anuncios"] is None for r in linhas)
    assert all(r["sinais"] == 4 for r in linhas)


def test_poucos_editais_nao_distorcem_o_calendario():
    tabelas, _ = _tabelas()
    tabelas["licitacoes"] = [{"uf": "MG", "mes": "2026-12", "chave": "x"}] * 5
    meses = [m for m in cruzamento.construir(tabelas, AGORA)["cruzamento_meses"] if m["uf"] == "MG"]
    assert max(m["indice"] for m in meses) <= 1.4


def test_meses_aumentar_reduzir_e_posicao():
    tabelas, _ = _tabelas()
    meses = [m for m in cruzamento.construir(tabelas, AGORA)["cruzamento_meses"] if m["uf"] == "MG"]
    assert [m["posicao"] for m in sorted(meses, key=lambda x: -x["indice"])] == list(range(1, 13))
    assert all(m["ajuste_verba"] in ("aumentar", "manter", "reduzir") for m in meses)


def test_agendador_mira_nos_cinco_minutos_de_cada_hora():
    cfg = Config()
    pasta = _pasta_temporaria()
    ag = Agendador(cfg, raiz=pasta, ao_iniciar=False, intervalo_min=60)
    base = datetime(2026, 12, 15, 19, 6, tzinfo=timezone(timedelta(hours=-3)))
    assert ag.proxima(base) == base.replace(minute=5, second=0, microsecond=0) + timedelta(hours=1)
    assert ag.proxima(base.replace(minute=5)) == base.replace(minute=5) + timedelta(hours=1)
    assert ag.proxima(datetime(2026, 12, 15, 19, 4, tzinfo=base.tzinfo)).hour == 19
    assert ag.estado()["intervalo_min"] == 60


def test_agendador_intervalo_customizado():
    pasta = _pasta_temporaria()
    ag = Agendador(Config(), raiz=pasta, ao_iniciar=False, intervalo_min=30)
    base = datetime(2026, 12, 15, 19, 6, tzinfo=timezone(timedelta(hours=-3)))
    assert ag.proxima(base) == base + timedelta(minutes=30)
