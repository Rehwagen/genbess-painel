"""Gerador de anúncios regionais com a Claude API + fila de aprovação.

Regra do plano: nenhum anúncio vai ao ar sem a aprovação da pessoa.
Nesta versão (modo observar) nem os aprovados são publicados: ficam prontos
para quando o robô ganhar permissão (fase 3 em diante).
"""

from __future__ import annotations

import json
from datetime import datetime

from pydantic import BaseModel, Field

from . import catalogo as cat
from .armazenamento import Banco
from .gatilho import Disparo

N_TITULOS, MAX_TITULO = 15, 30
N_DESCRICOES, MAX_DESCRICAO = 4, 90


class AnuncioRSA(BaseModel):
    """Anúncio responsivo de pesquisa do Google Ads."""

    titulos: list[str] = Field(description=f"Exatamente {N_TITULOS} títulos, cada um com no máximo {MAX_TITULO} caracteres")
    descricoes: list[str] = Field(description=f"Exatamente {N_DESCRICOES} descrições, cada uma com no máximo {MAX_DESCRICAO} caracteres")


def problemas_do_anuncio(a: AnuncioRSA) -> list[str]:
    p = []
    if len(a.titulos) != N_TITULOS:
        p.append(f"são {len(a.titulos)} títulos; precisam ser {N_TITULOS}")
    if len(a.descricoes) != N_DESCRICOES:
        p.append(f"são {len(a.descricoes)} descrições; precisam ser {N_DESCRICOES}")
    for t in a.titulos:
        if len(t) > MAX_TITULO:
            p.append(f"título com {len(t)} caracteres (máx. {MAX_TITULO}): '{t}'")
    for d in a.descricoes:
        if len(d) > MAX_DESCRICAO:
            p.append(f"descrição com {len(d)} caracteres (máx. {MAX_DESCRICAO}): '{d}'")
    if len({t.lower() for t in a.titulos}) != len(a.titulos):
        p.append("há títulos repetidos")
    for texto in a.titulos + a.descricoes:
        t = cat.normalizar(texto)
        for neg in cat.NEGATIVAS_OBRIGATORIAS:
            if f" {neg} " in f" {t} ":
                p.append(f"o texto cita '{neg}', que a GenBess não vende")
    return p


SISTEMA = (
    "Você escreve anúncios de pesquisa do Google Ads para a GenBess, empresa de Minas Gerais que vende "
    "grupos geradores diesel de 20 a 10.000 kVA, faz retrofit e manutenção de geradores, QTAs, "
    "eletrocentros, painéis de controle e peças, e aluga geradores a partir de 40 kVA. "
    "Atende todo o estado de MG, com atendimento 24h. "
    "Escreva em português do Brasil, direto e profissional, sem promessas que não dá para cumprir "
    "(nada de 'o mais barato', '100% garantido' ou preços). Nunca mencione geradores portáteis, a gasolina, "
    "inverter, pequenos ou para camping. Respeite rigorosamente os limites de caracteres do Google Ads."
)


def montar_pedido(d: Disparo, comentario: str = "") -> str:
    cidade = d.cidade or cat.REGIOES.get(d.regiao, {}).get("nome", d.regiao)
    kva = cat.potencia_kva(d.termo)
    linhas = [
        f"Termo pesquisado: \"{d.termo}\"",
        f"Cidade: {cidade} (região: {cat.REGIOES.get(d.regiao, {}).get('nome', d.regiao)})",
        f"Serviço: {cat.NOMES_SERVICO.get(d.servico, d.servico)}",
        f"Potência citada: {kva:g} kVA" if kva else "Potência: não citada",
        "",
        f"Escreva {N_TITULOS} títulos (máx. {MAX_TITULO} caracteres cada, contando espaços) e "
        f"{N_DESCRICOES} descrições (máx. {MAX_DESCRICAO} caracteres cada).",
        "Combine termo + cidade + serviço + potência quando couber. Varie os títulos: alguns com a cidade, "
        "alguns com a potência, alguns com benefício (atendimento 24h, todo o estado de MG, equipe técnica própria) "
        "e alguns com chamada para ação (Peça seu orçamento, Fale no WhatsApp).",
    ]
    if comentario:
        linhas += ["", f"A versão anterior foi recusada. Comentário da GenBess: {comentario}"]
    return "\n".join(linhas)


class GeradorAnuncios:
    def __init__(self, api_key: str, modelo: str = "claude-opus-5-5"):
        import anthropic  # importado aqui para o robô rodar sem a biblioteca quando não há chave

        self.client = anthropic.Anthropic(api_key=api_key)
        self.modelo = modelo

    def gerar(self, d: Disparo, comentario: str = "", tentativas: int = 3) -> AnuncioRSA:
        pedido = montar_pedido(d, comentario)
        mensagens = [{"role": "user", "content": pedido}]
        ultimo_erro: list[str] = []
        for _ in range(tentativas):
            resposta = self.client.beta.messages.parse(
                model=self.modelo,
                max_tokens=16000,
                system=SISTEMA,
                messages=mensagens,
                output_format=AnuncioRSA,
                output_config={"effort": "medium"},
                # se o modelo principal recusar, o próprio servidor tenta um modelo alternativo
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
            if resposta.stop_reason == "refusal" or resposta.parsed_output is None:
                raise RuntimeError("A Claude API não gerou o anúncio (recusa ou resposta vazia).")
            anuncio = resposta.parsed_output
            # corta espaços sobrando antes de validar
            anuncio.titulos = [t.strip() for t in anuncio.titulos]
            anuncio.descricoes = [x.strip() for x in anuncio.descricoes]
            ultimo_erro = problemas_do_anuncio(anuncio)
            if not ultimo_erro:
                return anuncio
            mensagens = [{
                "role": "user",
                "content": pedido
                + "\n\nUma tentativa anterior saiu assim:\n"
                + json.dumps(anuncio.model_dump(), ensure_ascii=False)
                + "\n\nCorrija estes problemas e devolva o anúncio completo:\n- "
                + "\n- ".join(ultimo_erro),
            }]
        raise RuntimeError("Anúncio fora das regras do Google Ads: " + "; ".join(ultimo_erro))


# ------------------------------------------------------------------ fila de aprovação

def enfileirar(banco: Banco, d: Disparo, disparo_id: int, hora_pico: int | None, agora: datetime,
               gerador: GeradorAnuncios | None) -> int:
    base = dict(
        criado_em=agora.isoformat(), disparo_id=disparo_id, termo=d.termo, regiao=d.regiao,
        cidade=d.cidade, servico=d.servico, campanha=d.campanha, hora_pico=hora_pico,
    )
    if gerador is None:
        return banco.inserir_anuncio(**base, status="aguardando_geracao",
                                     comentario="Claude API não configurada: anúncio ainda não foi escrito.")
    try:
        a = gerador.gerar(d)
    except Exception as e:  # o ciclo não pode parar por causa de um anúncio
        return banco.inserir_anuncio(**base, status="aguardando_geracao", comentario=f"Erro ao gerar: {e}")
    return banco.inserir_anuncio(
        **base, status="aguardando_aprovacao",
        titulos=json.dumps(a.titulos, ensure_ascii=False),
        descricoes=json.dumps(a.descricoes, ensure_ascii=False),
    )


def aprovar(banco: Banco, anuncio_id: int, agora: datetime) -> None:
    a = banco.anuncio(anuncio_id)
    if not a or a["status"] != "aguardando_aprovacao":
        raise ValueError("Só dá para aprovar anúncio que está aguardando aprovação.")
    banco.atualizar_anuncio(anuncio_id, status="aprovado", decidido_em=agora.isoformat())


def recusar(banco: Banco, anuncio_id: int, comentario: str, agora: datetime,
            gerador: GeradorAnuncios | None = None) -> int | None:
    """Recusa e, se houver Claude API, já pede uma nova versão com o comentário."""
    a = banco.anuncio(anuncio_id)
    if not a or a["status"] != "aguardando_aprovacao":
        raise ValueError("Só dá para recusar anúncio que está aguardando aprovação.")
    banco.atualizar_anuncio(anuncio_id, status="recusado", comentario=comentario, decidido_em=agora.isoformat())
    if gerador is None:
        return None
    d = Disparo(a["termo"], a["regiao"], a["cidade"], a["servico"], a["campanha"], 0, 0)
    novo = gerador.gerar(d, comentario=comentario)
    return banco.inserir_anuncio(
        criado_em=agora.isoformat(), disparo_id=a["disparo_id"], termo=a["termo"], regiao=a["regiao"],
        cidade=a["cidade"], servico=a["servico"], campanha=a["campanha"], hora_pico=a["hora_pico"],
        status="aguardando_aprovacao",
        titulos=json.dumps(novo.titulos, ensure_ascii=False),
        descricoes=json.dumps(novo.descricoes, ensure_ascii=False),
    )
