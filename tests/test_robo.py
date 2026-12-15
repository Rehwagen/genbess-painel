from datetime import datetime, timedelta

import pytest

from robo_genbess import catalogo as cat
from robo_genbess.anuncios import AnuncioRSA, aprovar, enfileirar, problemas_do_anuncio, recusar
from robo_genbess.antifraude import VarreduraAntifraude, anonimizar_ip, ip_de_datacenter
from robo_genbess.armazenamento import Banco
from robo_genbess.ciclo import executar_ciclo
from robo_genbess.config import Config
from robo_genbess.crescimento import classificar
from robo_genbess.fontes import demo
from robo_genbess.fontes.site import clique_do_evento
from robo_genbess.gatilho import Disparo, GatilhoAdaptativo
from robo_genbess.modelos import Clique
from robo_genbess.negativas import verificar_termo
from robo_genbess.orcamento import limitar_lance, plano_mensal, plano_regional_inicial, redistribuir_regioes
from robo_genbess.crescimento import Tendencia
from robo_genbess.painel import dados

AGORA = datetime(2027, 3, 10, 14, 30)


@pytest.fixture
def banco():
    return Banco(":memory:")


@pytest.fixture
def cfg():
    return Config(sal_ip="sal-de-teste")


def clique(ip="a", minutos=10, termo="gerador de energia bh", cidade="Belo Horizonte", **kw):
    return Clique(
        momento=AGORA - timedelta(minutes=minutos), termo=termo, cidade=cidade,
        regiao=cat.regiao_da_cidade(cidade), ip_hash=ip, user_agent=kw.pop("user_agent", "Mozilla/5.0 Chrome"),
        duracao_s=kw.pop("duracao_s", 60), rolou_pagina=kw.pop("rolou_pagina", True), **kw,
    )


# ------------------------------------------------------------------ modo observar
def test_so_aceita_modo_observar():
    with pytest.raises(ValueError):
        Config(modo="automatico").validar()
    Config(modo="observar").validar()


def test_google_ads_so_aceita_consultas():
    from robo_genbess.fontes.google_ads import GoogleAdsSomenteLeitura

    obj = GoogleAdsSomenteLeitura.__new__(GoogleAdsSomenteLeitura)
    with pytest.raises(PermissionError):
        obj.consultar("mutate campaign budget")
    metodos = [m for m in dir(GoogleAdsSomenteLeitura) if not m.startswith("_")]
    assert not any(p in m for m in metodos for p in ("mutate", "alterar", "publicar", "atualizar"))


# ------------------------------------------------------------------ catálogo e negativas
def test_classificacao_de_servico():
    assert cat.classificar_servico("aluguel de gerador 100 kva")[1] == "locacao"
    assert cat.classificar_servico("retrofit de gerador")[1] == "manutencao"
    assert cat.classificar_servico("quadro de transferência automática")[0] == "qta"
    assert cat.classificar_servico("eletrocentro para mineração")[1] == "eletrocentros"
    assert cat.classificar_servico("grupo gerador diesel 500 kva")[1] == "venda"
    assert cat.classificar_servico("receita de bolo") is None


def test_potencia():
    assert cat.potencia_kva("gerador 2 mva") == 2000
    assert cat.potencia_kva("aluguel de gerador 40 kva") == 40


def test_negativas_obrigatorias_em_todas_as_campanhas():
    for camp in cat.CAMPANHAS:
        assert verificar_termo("gerador portátil a gasolina", camp).bloquear
        assert verificar_termo("gerador inverter", camp).bloquear


def test_venda_nao_bloqueia_potencias_e_manda_aluguel_para_locacao():
    for kva in (20, 100, 1000, 2000, 10000):
        assert not verificar_termo(f"gerador {kva} kva", "venda").bloquear
    assert verificar_termo("aluguel de gerador 100 kva", "venda").bloquear


def test_locacao_a_partir_de_40_kva_sem_bloquear_acima_de_1000():
    assert verificar_termo("aluguel de gerador 30 kva", "locacao").bloquear
    assert not verificar_termo("aluguel de gerador 40 kva", "locacao").bloquear
    assert not verificar_termo("aluguel de gerador 1500 kva", "locacao").bloquear
    assert not verificar_termo("aluguel de gerador 2 mva", "locacao").bloquear
    assert verificar_termo("comprar gerador", "locacao").bloquear


def test_usado_vira_sugestao_e_nao_bloqueio():
    v = verificar_termo("gerador usado 100 kva", "venda")
    assert not v.bloquear and v.avaliar


# ------------------------------------------------------------------ antifraude
def test_ip_anonimizado_e_estavel():
    h = anonimizar_ip("200.1.2.3", "s")
    assert h == anonimizar_ip("200.1.2.3", "s") and "200" not in h
    with pytest.raises(ValueError):
        anonimizar_ip("200.1.2.3", "")


def test_ip_de_datacenter():
    assert ip_de_datacenter("34.70.1.1")
    assert not ip_de_datacenter("177.10.10.10")


def test_mesmo_ip_varias_vezes_e_invalido(banco):
    cs = [clique("x", m) for m in (40, 30, 20)]
    for c in cs:
        c.id = banco.inserir_clique(c)
    v = VarreduraAntifraude(cs, AGORA)
    assert v.avaliar(cs[0]).situacao == "valido"
    assert v.avaliar(cs[1]).situacao == "suspeito"
    assert v.avaliar(cs[2]).situacao == "invalido"
    assert any(r.tipo == "excluir_ip" for r in v.recomendacoes)


def test_robo_e_visita_relampago(banco):
    robo = clique("r1", user_agent="HeadlessChrome")
    rapido = clique("r2", duracao_s=1, rolou_pagina=False)
    for c in (robo, rapido):
        c.id = banco.inserir_clique(c)
    v = VarreduraAntifraude([robo, rapido], AGORA)
    assert v.avaliar(robo).situacao == "invalido"
    assert v.avaliar(rapido).situacao == "suspeito"


def test_rajada_de_madrugada(banco):
    noite = AGORA.replace(hour=3)
    cs = []
    for i in range(7):
        c = clique(f"ip{i}")
        c.momento = noite - timedelta(minutes=i)
        c.id = banco.inserir_clique(c)
        cs.append(c)
    v = VarreduraAntifraude(cs, noite)
    assert v.avaliar(cs[0]).situacao == "suspeito"
    assert any(r.tipo == "pausar_grupo" for r in v.recomendacoes)


# ------------------------------------------------------------------ gatilho
def test_gatilho_precisa_de_cliques_distintos(banco):
    g = GatilhoAdaptativo(banco)
    mesmos = [clique("a", m) for m in (5, 10, 15, 20)]
    assert g.verificar(mesmos, AGORA) == []
    distintos = [clique(f"p{i}", 5 + i) for i in range(3)]
    d = g.verificar(distintos, AGORA)
    assert len(d) == 1 and d[0].regiao == "grande_bh" and d[0].limiar == 3


def test_gatilho_so_olha_a_ultima_hora(banco):
    antigos = [clique(f"p{i}", 70 + i) for i in range(5)]
    assert GatilhoAdaptativo(banco).verificar(antigos, AGORA) == []


def test_gatilho_ignora_termo_negativado(banco):
    cs = [clique(f"p{i}", 5, termo="gerador portatil") for i in range(5)]
    assert GatilhoAdaptativo(banco).verificar(cs, AGORA) == []


def test_gatilho_adaptativo_sobe_e_desce(banco):
    g = GatilhoAdaptativo(banco)
    for i in range(4):
        d = Disparo(f"termo {i}", "grande_bh", "Belo Horizonte", "venda", "venda", 5, g.limiar("grande_bh", "venda"))
        banco.inserir_disparo(momento=AGORA.isoformat(), termo=d.termo, regiao=d.regiao, cidade=d.cidade,
                              servico=d.servico, campanha=d.campanha, cliques_validos=5, limiar=d.limiar)
        g.registrar_disparo(d, AGORA)
    assert g.limiar("grande_bh", "venda") == 5  # nunca acima de 5
    g.relaxar(AGORA + timedelta(days=8))
    assert g.limiar("grande_bh", "venda") == 4
    g.relaxar(AGORA + timedelta(days=16))
    g.relaxar(AGORA + timedelta(days=30))
    assert g.limiar("grande_bh", "venda") == 3  # nunca abaixo de 3


# ------------------------------------------------------------------ verba
@pytest.mark.parametrize("mes", range(1, 13))
def test_verba_mensal_fecha_30_mil_com_locacao_fixa(mes):
    p = plano_mensal(mes)
    assert round(sum(p.values()), 2) == 30_000
    assert p["locacao"] == 2_000


def test_redistribuicao_respeita_teto_e_regras():
    inicial = plano_regional_inicial()
    t = {
        "grande_bh": Tendencia("grande_bh", 0.3, 0.2, "em_alta"),
        "vale_aco_quadrilatero": Tendencia("vale_aco_quadrilatero", -0.3, -0.2, "em_queda"),
        "sul_de_minas": Tendencia("sul_de_minas", 0.0, 0.0, "estavel"),
    }
    novo = redistribuir_regioes(inicial, t)
    assert round(sum(novo.values()), 2) == 30_000
    assert novo["vale_aco_quadrilatero"] == inicial["vale_aco_quadrilatero"] * 0.8
    assert inicial["grande_bh"] < novo["grande_bh"] <= inicial["grande_bh"] * 1.2
    assert novo["sul_de_minas"] == inicial["sul_de_minas"]


def test_lance_nao_sobe_mais_de_30_por_cento():
    assert limitar_lance(10.0, 20.0) == pytest.approx(13.0)
    assert limitar_lance(10.0, 11.0) == 11.0


# ------------------------------------------------------------------ crescimento
def _semanas(valores):
    return [{"buscas": v, "cliques": v / 10, "leads": v / 100} for v in valores]


def test_crescimento():
    assert classificar("x", _semanas([100] * 4 + [120] * 4)).situacao == "em_alta"
    assert classificar("x", _semanas([100] * 8)).situacao == "estavel"
    # queda só conta se vier por 2 semanas seguidas
    assert classificar("x", _semanas([100] * 8 + [40])).situacao == "estavel"
    assert classificar("x", _semanas([100] * 6 + [70] * 4)).situacao == "em_queda"
    assert classificar("x", _semanas([100] * 5)).situacao == "sem_dados"


# ------------------------------------------------------------------ anúncios
def _anuncio_valido():
    return AnuncioRSA(titulos=[f"Gerador Diesel BH {i}" for i in range(15)],
                      descricoes=["Geradores diesel de 20 a 10.000 kVA em Minas Gerais."] * 4)


def test_validacao_do_anuncio():
    assert problemas_do_anuncio(_anuncio_valido()) == []
    ruim = AnuncioRSA(titulos=["x" * 31] + [f"t{i}" for i in range(13)], descricoes=["gerador portátil barato"])
    p = problemas_do_anuncio(ruim)
    assert any("títulos" in x for x in p) and any("31 caracteres" in x for x in p)
    assert any("descrições" in x for x in p) and any("portatil" in x for x in p)


class GeradorFalso:
    def __init__(self):
        self.comentarios = []

    def gerar(self, d, comentario=""):
        self.comentarios.append(comentario)
        return _anuncio_valido()


def test_fluxo_de_aprovacao(banco):
    d = Disparo("gerador de energia bh", "grande_bh", "Belo Horizonte", "venda", "venda", 3, 3)
    g = GeradorFalso()
    aid = enfileirar(banco, d, 1, 10, AGORA, g)
    assert banco.anuncio(aid)["status"] == "aguardando_aprovacao"
    novo = recusar(banco, aid, "citar atendimento 24h", AGORA, g)
    assert banco.anuncio(aid)["status"] == "recusado"
    assert g.comentarios[-1] == "citar atendimento 24h"
    aprovar(banco, novo, AGORA)
    assert banco.anuncio(novo)["status"] == "aprovado"
    with pytest.raises(ValueError):
        aprovar(banco, novo, AGORA)


def test_sem_claude_o_anuncio_fica_aguardando(banco):
    d = Disparo("qta gerador", "grande_bh", "Betim", "qta", "qta_paineis_pecas", 3, 3)
    aid = enfileirar(banco, d, 1, None, AGORA, None)
    assert banco.anuncio(aid)["status"] == "aguardando_geracao"


# ------------------------------------------------------------------ site
def test_evento_do_site_nao_guarda_ip(cfg):
    c = clique_do_evento({"termo": "aluguel de gerador 100 kva", "loc_id": "123"}, "200.1.2.3", cfg,
                         geo={"123": "Uberlândia"}, agora=AGORA)
    assert c.regiao == "triangulo" and "200.1.2.3" not in c.ip_hash
    with pytest.raises(ValueError):
        clique_do_evento({}, "1.1.1.1", cfg)


# ------------------------------------------------------------------ ciclo completo
def test_ciclo_com_dados_de_demonstracao(banco, cfg):
    demo.gerar(banco, AGORA)
    r = executar_ciclo(banco, cfg, AGORA, gerador=GeradorFalso(), forcar_semanal=True)
    assert r["cliques_avaliados"]["invalido"] >= 5
    assert any("gerador de energia bh" in d for d in r["disparos"])
    assert not any("aluguel de gerador 100 kva" in d for d in r["disparos"])  # fraude não dispara
    assert r["negativas_sugeridas"] >= 2
    recs = banco.recomendacoes()
    assert recs and all(x["executada"] == 0 for x in recs)  # nada executado no modo observar
    painel = dados.montar(banco, AGORA)
    assert painel["demo"] and painel["kpis"]["anuncios_aguardando"] == 1
    assert round(sum(r["verba_proposta"] or 0 for r in painel["regioes"]), 2) == 30_000


def test_ciclo_nao_repete_recomendacoes(banco, cfg):
    demo.gerar(banco, AGORA)
    executar_ciclo(banco, cfg, AGORA, forcar_semanal=True)
    n = len(banco.recomendacoes(limite=1000))
    executar_ciclo(banco, cfg, AGORA + timedelta(hours=1))
    assert len(banco.recomendacoes(limite=1000)) == n


def test_pedido_para_claude_api():
    """Confere o formato do pedido à Claude API, sem chamar a internet."""
    import json

    anthropic = pytest.importorskip("anthropic")
    httpx = pytest.importorskip("httpx2")
    from robo_genbess.anuncios import GeradorAnuncios

    enviado = {}

    def responder(req):
        enviado["corpo"] = json.loads(req.content)
        enviado["beta"] = req.headers.get("anthropic-beta")
        texto = json.dumps(_anuncio_valido().model_dump())
        return httpx.Response(200, json={
            "id": "m", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
            "content": [{"type": "text", "text": texto}], "stop_reason": "end_turn",
            "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}})

    g = GeradorAnuncios("chave-falsa")
    g.client = anthropic.Anthropic(api_key="chave-falsa", http_client=httpx.Client(transport=httpx.MockTransport(responder)))
    a = g.gerar(Disparo("gerador de energia bh", "grande_bh", "Belo Horizonte", "venda", "venda", 3, 3))
    assert len(a.titulos) == 15
    assert enviado["corpo"]["model"] == "claude-opus-5-5"
    assert enviado["corpo"]["output_config"]["format"]["type"] == "json_schema"
    assert "server-side-fallback" in enviado["beta"]
