"""Dados fixos do plano V4: campanhas, verbas, regiões, palavras e sazonalidade.

Tudo aqui é ponto de partida e pode ser revisto na revisão semanal.
"""

from __future__ import annotations

import re
import unicodedata

VERBA_MENSAL_TOTAL = 30_000.0
VERBA_LOCACAO_FIXA = 2_000.0

# ---------------------------------------------------------------- campanhas
# chave -> (nome no Google Ads, verba base R$/mês)
CAMPANHAS: dict[str, tuple[str, float]] = {
    "venda": ("GB | Pesquisa | Venda de geradores – MG", 10_500.0),
    "manutencao": ("GB | Pesquisa | Manutenção e retrofit – MG", 7_000.0),
    "qta_paineis_pecas": ("GB | Pesquisa | QTA, painéis e peças – MG", 3_600.0),
    "remarketing": ("GB | Remarketing e testes", 3_000.0),
    "eletrocentros": ("GB | Pesquisa | Eletrocentros – MG", 2_400.0),
    "locacao": ("GB | Pesquisa | Locação – MG", VERBA_LOCACAO_FIXA),
    "marca": ("GB | Pesquisa | Marca", 1_500.0),
}

NOMES_CAMPANHA = {
    "venda": "Venda de geradores",
    "manutencao": "Manutenção e retrofit",
    "qta_paineis_pecas": "QTA, painéis e peças",
    "remarketing": "Remarketing e testes",
    "eletrocentros": "Eletrocentros",
    "locacao": "Locação de geradores",
    "marca": "Marca GenBess",
}

# Divisão sazonal (% do total). A locação é sempre R$ 2.000 fixos.
# Os percentuais somam 93%; o robô distribui os R$ 28.000 restantes
# proporcionalmente a eles, para fechar exatamente R$ 30.000.
SAZONALIDADE: dict[str, dict[str, float]] = {
    "jan_mar": {"venda": 40, "manutencao": 18, "qta_paineis_pecas": 12, "eletrocentros": 8, "remarketing": 10, "marca": 5},
    "abr_jul": {"venda": 30, "manutencao": 24, "qta_paineis_pecas": 14, "eletrocentros": 15, "remarketing": 5, "marca": 5},
    "ago_set": {"venda": 27, "manutencao": 33, "qta_paineis_pecas": 12, "eletrocentros": 6, "remarketing": 10, "marca": 5},
    "out_dez": {"venda": 40, "manutencao": 18, "qta_paineis_pecas": 12, "eletrocentros": 8, "remarketing": 10, "marca": 5},
}


def estacao_do_mes(mes: int) -> str:
    if mes <= 3:
        return "jan_mar"
    if mes <= 7:
        return "abr_jul"
    if mes <= 9:
        return "ago_set"
    return "out_dez"


# ---------------------------------------------------------------- regiões
REGIOES: dict[str, dict] = {
    "grande_bh": {
        "nome": "Grande BH",
        "verba_pct": 45,
        "cidades": ["Belo Horizonte", "Betim", "Contagem", "Sete Lagoas", "Nova Lima", "Santa Luzia"],
    },
    "triangulo": {
        "nome": "Triângulo e Alto Paranaíba",
        "verba_pct": 20,
        "cidades": ["Uberlândia", "Uberaba", "Araxá", "Patos de Minas", "Araguari"],
    },
    "sul_de_minas": {
        "nome": "Sul de Minas",
        "verba_pct": 15,
        "cidades": ["Extrema", "Pouso Alegre", "Poços de Caldas", "Varginha"],
    },
    "vale_aco_quadrilatero": {
        "nome": "Vale do Aço e Quadrilátero",
        "verba_pct": 15,
        "cidades": ["Ipatinga", "Congonhas", "Itabira", "Itabirito", "Ouro Preto"],
    },
    "zona_mata_centro_oeste": {
        "nome": "Zona da Mata e Centro-Oeste",
        "verba_pct": 0,  # entra no bloco "demais regiões" até a fase 5
        "cidades": ["Juiz de Fora", "Divinópolis"],
    },
    "norte_noroeste": {
        "nome": "Norte e Noroeste",
        "verba_pct": 0,
        "cidades": ["Montes Claros", "Paracatu"],
    },
    "demais": {"nome": "Demais regiões", "verba_pct": 5, "cidades": []},
}


def normalizar(texto: str) -> str:
    """Minúsculas, sem acento e com espaços simples."""
    texto = unicodedata.normalize("NFKD", texto or "")
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", texto.lower()).strip()


_CIDADE_PARA_REGIAO = {
    normalizar(cidade): chave for chave, r in REGIOES.items() for cidade in r["cidades"]
}
_CIDADE_PARA_REGIAO["bh"] = "grande_bh"


def regiao_da_cidade(cidade: str) -> str:
    return _CIDADE_PARA_REGIAO.get(normalizar(cidade), "demais")


def cidade_no_termo(termo: str) -> str | None:
    t = f" {normalizar(termo)} "
    for cidade_norm in sorted(_CIDADE_PARA_REGIAO, key=len, reverse=True):
        if f" {cidade_norm} " in t:
            return cidade_norm
    return None


# ---------------------------------------------------------------- serviços
# Ordem importa: o primeiro que bater define o serviço/campanha do termo.
_SERVICOS: list[tuple[str, str, list[str]]] = [
    ("marca", "marca", ["genbess", "gen bess"]),
    ("locacao", "locacao", ["aluguel", "alugar", "locacao", "locar", "loca gerador"]),
    ("retrofit", "manutencao", ["retrofit", "reforma", "recondicionamento", "modernizacao", "overhaul", "revisao geral"]),
    ("manutencao", "manutencao", ["manutencao", "assistencia tecnica", "conserto", "nao liga", "nao parte", "corretiva", "preventiva"]),
    ("qta", "qta_paineis_pecas", ["qta", "transferencia automatica", "usca"]),
    ("eletrocentro", "eletrocentros", ["eletrocentro", "subestacao modular", "casa de comando", "skid eletrico"]),
    ("painel", "qta_paineis_pecas", ["painel", "ccm", "centro de controle de motores", "sincronismo", "paralelismo"]),
    ("pecas", "qta_paineis_pecas", ["peca", "pecas", "modulo de controle", "regulador de tensao", "avr", "governador", "atuador", "filtro", "radiador", "motor de arranque", "alternador", "disjuntor", "contator", "deep sea", "comap", "woodward"]),
    ("venda", "venda", ["gerador", "grupo gerador", "usina de geradores", "geradores"]),
]

NOMES_SERVICO = {
    "marca": "Marca GenBess",
    "locacao": "Locação de geradores",
    "retrofit": "Retrofit de geradores",
    "manutencao": "Manutenção de geradores",
    "qta": "QTA",
    "eletrocentro": "Eletrocentros",
    "painel": "Painéis de controle",
    "pecas": "Peças para geradores e painéis",
    "venda": "Venda de grupos geradores diesel",
}


def classificar_servico(termo: str) -> tuple[str, str] | None:
    """Devolve (serviço, campanha) do termo, ou None se não for do nosso negócio."""
    t = f" {normalizar(termo)} "
    for servico, campanha, palavras in _SERVICOS:
        for p in palavras:
            if f" {p}" in t:
                return servico, campanha
    return None


_KVA = re.compile(r"(\d+(?:[.,]\d+)?)\s*(kva|mva)\b")


def potencia_kva(termo: str) -> float | None:
    m = _KVA.search(normalizar(termo))
    if not m:
        return None
    valor = float(m.group(1).replace(",", "."))
    return valor * 1000 if m.group(2) == "mva" else valor


# ---------------------------------------------------------------- negativas
NEGATIVAS_OBRIGATORIAS = [
    "gerador portatil", "portatil", "gerador a gasolina", "gasolina", "gerador gasolina",
    "gerador pequeno", "pequeno", "gerador inverter", "inverter", "gerador camping",
    "camping", "gerador para casa barato",
]
NEGATIVAS_GERAIS = [
    "mercado livre", "olx", "emprego", "vagas", "curso", "apostila", "pdf", "manual",
    "como fazer", "caseiro", "esquema", "simbologia", "o que e",
]
NEGATIVAS_AVALIAR = ["usado"]  # o plano diz "avaliar": vira sugestão, não bloqueio
NEGATIVAS_SO_VENDA = ["aluguel", "locar", "locacao"]
NEGATIVAS_SO_LOCACAO = [
    "residencial", "para casa", "comprar", "venda", "a venda", "preco de gerador novo",
]
CAMPANHAS_DE_VENDA = {"venda", "manutencao", "qta_paineis_pecas", "eletrocentros"}

VENDA_KVA_MIN, VENDA_KVA_MAX = 20, 10_000
LOCACAO_KVA_MIN = 40
