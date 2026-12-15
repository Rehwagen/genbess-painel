"""Servidor do painel (só biblioteca padrão do Python).

GET  /                         painel
GET  /api/painel               números do painel (JSON)
POST /api/clique               aviso de clique enviado pelo site (site/rastreio.js)
POST /api/anuncios/<id>/aprovar   (exige a senha do painel)
POST /api/anuncios/<id>/recusar   (exige a senha do painel; corpo: {"comentario": "..."})
"""

from __future__ import annotations

import hmac
import json
import logging
import re
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ..armazenamento import Banco
from ..config import Config
from ..fontes.site import carregar_geo, clique_do_evento
from . import dados

log = logging.getLogger("robo_genbess.painel")
HTML = Path(__file__).with_name("index.html")
ROTA_ANUNCIO = re.compile(r"^/api/anuncios/(\d+)/(aprovar|recusar)$")
TAMANHO_MAX = 16_000


def criar_servidor(cfg: Config, banco: Banco, gerador=None) -> ThreadingHTTPServer:
    trava = threading.Lock()  # SQLite: uma escrita por vez
    geo = carregar_geo()

    class Handler(BaseHTTPRequestHandler):
        server_version = "RoboGenBess/0.1"

        def log_message(self, fmt, *args):  # não grava IP de visitante no log (LGPD)
            log.debug("%s %s", self.command, self.path)

        # ---------------------------------------------------------- utilidades
        def _json(self, status: int, corpo: dict) -> None:
            dados_ = json.dumps(corpo, ensure_ascii=False, default=str).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self._cors()
            self.send_header("Content-Length", str(len(dados_)))
            self.end_headers()
            self.wfile.write(dados_)

        def _cors(self) -> None:
            if self.path == "/api/clique":
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")

        def _ler_json(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if n > TAMANHO_MAX:
                raise ValueError("corpo grande demais")
            bruto = self.rfile.read(n) if n else b"{}"
            return json.loads(bruto or b"{}")

        def _ip(self) -> str:
            encaminhado = self.headers.get("X-Forwarded-For", "")
            return encaminhado.split(",")[0].strip() if encaminhado else self.client_address[0]

        def _senha_ok(self) -> bool:
            enviada = self.headers.get("X-Senha-Painel", "")
            return bool(cfg.painel_senha) and hmac.compare_digest(enviada, cfg.painel_senha)

        # ---------------------------------------------------------- rotas
        def do_OPTIONS(self):
            self.send_response(204)
            self._cors()
            self.end_headers()

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                corpo = HTML.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(corpo)))
                self.end_headers()
                self.wfile.write(corpo)
            elif self.path == "/api/painel":
                with trava:
                    self._json(200, dados.montar(banco))
            else:
                self._json(404, {"erro": "não encontrado"})

        def do_POST(self):
            try:
                corpo = self._ler_json()
            except (ValueError, json.JSONDecodeError):
                return self._json(400, {"erro": "JSON inválido"})

            if self.path == "/api/clique":
                try:
                    clique = clique_do_evento(corpo, self._ip(), cfg, geo)
                except ValueError as e:
                    return self._json(400, {"erro": str(e)})
                with trava:
                    banco.inserir_clique(clique)
                return self._json(202, {"ok": True})

            m = ROTA_ANUNCIO.match(self.path)
            if m:
                if not self._senha_ok():
                    return self._json(403, {"erro": "senha do painel incorreta ou não configurada"})
                anuncio_id, acao = int(m.group(1)), m.group(2)
                try:
                    with trava:
                        if acao == "aprovar":
                            from ..anuncios import aprovar
                            aprovar(banco, anuncio_id, datetime.now())
                            return self._json(200, {"ok": True})
                        from ..anuncios import recusar
                        comentario = str(corpo.get("comentario") or "").strip()
                        if not comentario:
                            return self._json(400, {"erro": "escreva o motivo da recusa"})
                        novo = recusar(banco, anuncio_id, comentario, datetime.now(), gerador)
                        return self._json(200, {"ok": True, "nova_versao": novo})
                except ValueError as e:
                    return self._json(409, {"erro": str(e)})
                except ImportError as e:
                    return self._json(503, {"erro": f"dependência opcional ausente para decidir anúncios: {e}"})
                except Exception as e:
                    return self._json(502, {"erro": f"recusado, mas a nova versão falhou: {e}"})

            return self._json(404, {"erro": "não encontrado"})

    return ThreadingHTTPServer((cfg.painel_host, cfg.painel_porta), Handler)
