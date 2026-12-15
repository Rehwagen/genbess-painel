"""Volume de pesquisas por cidade de MG (Google e Bing) pelo DataForSEO, que lê o Planejador de palavras-chave.

Só leitura. Não cria nem altera anúncios. Precisa de DATAFORSEO_LOGIN e DATAFORSEO_SENHA no ambiente
(nunca no código nem no chat). Custo aproximado: US$ 0,06 a 0,09 por cidade consultada, por rodada.
O volume de pesquisas muda uma vez por mês, então a consulta completa só precisa rodar mensalmente.
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
import unicodedata
import urllib.request
from collections import defaultdict
from datetime import date

API = "https://api.dataforseo.com/v3"

# Palavras do ramo, por serviço (sem marcas de concorrentes). Variações de escrita entram separadas,
# porque o Google às vezes soma termos parecidos.
PALAVRAS = {
    "Venda de geradores": ["gerador de energia", "grupo gerador", "gerador diesel", "comprar gerador", "gerador industrial",
                           "gerador trifasico", "gerador 100 kva", "gerador 500 kva", "gerador silenciado", "preço gerador de energia"],
    "Manutenção e retrofit": ["manutenção de gerador", "manutenção grupo gerador", "conserto de gerador", "revisão gerador diesel",
                              "retrofit gerador", "assistência técnica gerador"],
    "QTA, painéis e peças": ["qta", "quadro de transferência automática", "painel qta", "usca gerador", "peças para gerador",
                             "painel de transferência gerador"],
    "Eletrocentros": ["eletrocentro", "subestação compacta", "casa de força", "skid elétrico"],
    "Locação": ["locação de gerador", "aluguel de gerador", "aluguel gerador diesel", "locação grupo gerador",
                "gerador para evento", "aluguel gerador industrial"],
}


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", "".join(c for c in s if not unicodedata.combining(c)).lower()).split())


class DataForSEO:
    def __init__(self, login: str | None = None, senha: str | None = None, transporte=None):
        login = login or os.environ.get("DATAFORSEO_LOGIN")
        senha = senha or os.environ.get("DATAFORSEO_SENHA")
        if not login or not senha:
            raise RuntimeError("Faltam DATAFORSEO_LOGIN e DATAFORSEO_SENHA nas configurações do ambiente.")
        self._auth = "Basic " + base64.b64encode(f"{login}:{senha}".encode()).decode()
        self._transporte = transporte or self._http

    def _http(self, metodo: str, caminho: str, corpo=None) -> dict:
        req = urllib.request.Request(API + caminho, method=metodo, headers={"Authorization": self._auth, "Content-Type": "application/json"},
                                     data=json.dumps(corpo).encode() if corpo is not None else None)
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read())

    def chamar(self, metodo: str, caminho: str, corpo=None) -> list[dict]:
        for tentativa in range(4):
            d = self._transporte(metodo, caminho, corpo)
            if d.get("status_code") == 20000:
                return [t for t in d.get("tasks", []) if t.get("status_code") == 20000]
            if d.get("status_code") in (40202, 50000):  # limite por minuto / erro temporário
                time.sleep(10 * (tentativa + 1))
                continue
            raise RuntimeError(f"DataForSEO: {d.get('status_code')} {d.get('status_message')}")
        raise RuntimeError("DataForSEO não respondeu")

    def cidades_mg(self) -> list[dict]:
        """Cidades de MG que o Google Ads aceita como local (nome e código)."""
        tarefas = self.chamar("GET", "/keywords_data/google_ads/locations/br")
        locais = [x for t in tarefas for x in (t.get("result") or [])]
        return [{"codigo": x["location_code"], "nome": x["location_name"].split(",")[0]} for x in locais
                if x.get("location_type") == "City" and "Minas Gerais" in x.get("location_name", "")]

    def volume_google(self, palavras: list[str], local: int, desde: date) -> list[dict]:
        corpo = [{"keywords": palavras, "location_code": local, "language_code": "pt", "date_from": desde.isoformat()}]
        tarefas = self.chamar("POST", "/keywords_data/google_ads/search_volume/live", corpo)
        return [x for t in tarefas for x in (t.get("result") or [])]

    def volume_bing(self, palavras: list[str], local_nome: str = "Brazil") -> list[dict]:
        corpo = [{"keywords": palavras, "location_name": local_nome, "language_code": "pt"}]
        tarefas = self.chamar("POST", "/keywords_data/bing/search_volume/live", corpo)
        return [x for t in tarefas for x in (t.get("result") or [])]


def por_ano(resultados: list[dict]) -> dict[str, dict[str, float]]:
    """{palavra: {"2024": soma, "2025": soma, "2026": soma, "meses_2026": n}} a partir de monthly_searches."""
    saida: dict[str, dict[str, float]] = {}
    for r in resultados:
        anos: dict[str, float] = defaultdict(float)
        for m in r.get("monthly_searches") or []:
            if m.get("year") and m.get("search_volume") is not None and m["year"] >= 2024:
                anos[str(m["year"])] += m["search_volume"]
                if m["year"] == 2026:
                    anos["meses_2026"] += 1
        saida[r["keyword"]] = dict(anos)
    return saida


def mapear(cliente: DataForSEO, municipios: dict[str, str], desde: date = date(2024, 1, 1), limite: int | None = None,
           pausa: float = 5.5) -> tuple[list[dict], list[str]]:
    """Consulta as palavras do ramo em cada cidade de MG. Devolve linhas por cidade e cidades sem par no IBGE.

    pausa: o DataForSEO aceita 12 consultas por minuto nesse serviço.
    """
    from .cliques import projetar_2027
    palavra_servico = {p: s for s, ps in PALAVRAS.items() for p in ps}
    todas = list(palavra_servico)
    por_nome = {_norm(n): ib for ib, n in municipios.items()}
    linhas, sem_par = [], []
    for c in cliente.cidades_mg()[:limite]:
        ib = por_nome.get(_norm(c["nome"]))
        if not ib:
            sem_par.append(c["nome"])
            continue
        anos = por_ano(cliente.volume_google(todas, c["codigo"], desde))
        tot = defaultdict(float)
        serv = defaultdict(float)
        n26 = 0
        for p, a in anos.items():
            for k in ("2024", "2025", "2026"):
                if k in a:
                    tot[k] += a[k]
            serv[palavra_servico.get(p, "outros")] += sum(a.get(k, 0) for k in ("2024", "2025", "2026"))
            n26 = max(n26, a.get("meses_2026", 0))
        proj = projetar_2027({k: v for k, v in tot.items()}, (n26 / 12) if n26 else 1.0)
        linhas.append({"ibge": ib, "cidade": municipios[ib], "buscas_total": round(sum(tot.values())),
                       **{f"buscas_{k}": round(v) for k, v in tot.items()},
                       "projecao_2027": round(proj) if proj is not None else None,
                       **{f"servico_{s}": round(v) for s, v in serv.items()}})
        time.sleep(pausa)
    linhas.sort(key=lambda r: -r["buscas_total"])
    for i, r in enumerate(linhas):
        r["posicao"] = i + 1
    return linhas, sem_par
