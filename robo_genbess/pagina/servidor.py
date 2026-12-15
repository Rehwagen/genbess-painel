"""Servidor da página de inteligência comercial + agendador de hora em hora.

Rotas públicas:
  GET  /               página (mesma cara da página original do Claude)
  GET  /dados.json     dados calculados
  GET  /api/status     situação da atualização e próximo horário
  GET  /robo           painel do robô de tráfego (proxy interno, com aprovação de anúncios)
  POST /api/atualizar  dispara uma rodada agora (senha do painel; em loopback sem senha)
  POST /api/clique     aviso de clique do site (repassado ao robô)
"""

from __future__ import annotations

import argparse
import dataclasses
import hmac
import http.client
import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from ..config import Config, carregar_config
from . import atualizar as pagina_atualizar

log = logging.getLogger("robo_genbess.pagina")
PASTA = Path(__file__).resolve().parent
HTML = PASTA / "index.html"
EXTRA = PASTA / "extra.js"
TAMANHO_MAX_POST = 1_000_000


def _agora_local() -> datetime:
    return datetime.now().astimezone()


def _iso(d: datetime) -> str:
    return d.isoformat(timespec="seconds")


def _porta_livre() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])
    finally:
        s.close()


class Agendador:
    """Roda o atualizador em segundo plano, de hora em hora (aos 5 minutos), sem travar a página."""

    def __init__(self, cfg: Config, intervalo_min: int | None = None, raiz: Path | None = None,
                 ao_iniciar: bool | None = None):
        self.cfg = cfg
        self.raiz = Path(raiz or pagina_atualizar.RAIZ).resolve()
        pasta = self.raiz / "dados" / "pagina"
        self.arquivo_status = pasta / "status.json"
        self.arquivo_log = pasta / "atualizacao.log"
        self.arquivo_dados = pasta / "dados.json"
        self.intervalo = max(1, int(intervalo_min if intervalo_min is not None
                                      else os.environ.get("PAGINA_INTERVALO_MIN", "60")))
        env_ao_iniciar = os.environ.get("PAGINA_ATUALIZAR_AO_INICIAR")
        if ao_iniciar is None:
            if env_ao_iniciar in ("1", "true", "sim"):
                ao_iniciar = True
            elif env_ao_iniciar in ("0", "false", "nao"):
                ao_iniciar = False
            else:
                ao_iniciar = self._dados_velhos()
        self.ao_iniciar = bool(ao_iniciar)
        self._trava = threading.Lock()
        self._parar = threading.Event()
        self._thread: threading.Thread | None = None
        self._processo: subprocess.Popen | None = None
        self._executando = False
        self._manual_pendente = False
        self._estado = self._carregar()
        self._gravar()

    # ---------------------------------------------------------------- estado
    def _carregar(self) -> dict:
        base = {"rodando": False, "ultimo_inicio": None, "ultimo_sucesso": None, "ultimo_erro": None,
                "gerado_em": None, "proxima_atualizacao": None, "intervalo_min": self.intervalo, "etapa": None}
        try:
            salvo = json.loads(self.arquivo_status.read_text(encoding="utf-8"))
            base.update({k: salvo.get(k) for k in base})
        except (OSError, ValueError):
            pass
        if base.get("rodando"):
            base["rodando"] = False
            base["ultimo_erro"] = base.get("ultimo_erro") or "a rodada anterior foi interrompida"
        base["intervalo_min"] = self.intervalo
        if not base.get("gerado_em") and self.arquivo_dados.is_file():
            try:
                base["gerado_em"] = json.loads(self.arquivo_dados.read_text(encoding="utf-8")).get("gerado_em")
            except (OSError, ValueError):
                pass
        return base

    def _gravar(self) -> None:
        with self._trava:
            copia = dict(self._estado)
        self.arquivo_status.parent.mkdir(parents=True, exist_ok=True)
        temp = self.arquivo_status.with_name(f".{self.arquivo_status.name}.{os.getpid()}.tmp")
        try:
            temp.write_text(json.dumps(copia, ensure_ascii=False), encoding="utf-8")
            os.replace(temp, self.arquivo_status)
        except OSError:
            pass

    def _definir(self, **campos) -> None:
        with self._trava:
            self._estado.update(campos)
        self._gravar()

    def estado(self) -> dict:
        with self._trava:
            copia = dict(self._estado)
        if not copia.get("proxima_atualizacao") and not copia.get("rodando"):
            copia["proxima_atualizacao"] = _iso(self.proxima(_agora_local()))
        return copia

    def _dados_velhos(self) -> bool:
        # Prefere a data de geração gravada no JSON: uma semente copiada agora pode estar vencida.
        try:
            gerado = json.loads(self.arquivo_dados.read_text(encoding="utf-8")).get("gerado_em")
            quando = datetime.fromisoformat(gerado)
            if quando.tzinfo is None:
                quando = quando.astimezone()
            return (_agora_local() - quando).total_seconds() >= self.intervalo * 60
        except (OSError, ValueError, TypeError):
            pass
        try:
            idade = time.time() - self.arquivo_dados.stat().st_mtime
        except OSError:
            return True
        return idade >= self.intervalo * 60

    # ---------------------------------------------------------------- horário
    def proxima(self, agora: datetime | None = None) -> datetime:
        agora = agora or _agora_local()
        if self.intervalo == 60:
            alvo = agora.replace(minute=5, second=0, microsecond=0)
            if alvo <= agora:
                alvo += timedelta(hours=1)
            return alvo
        return agora + timedelta(minutes=self.intervalo)

    # ---------------------------------------------------------------- execução
    def _comando(self) -> list[str]:
        cmd = [sys.executable, "-m", "robo_genbess.pagina", "atualizar",
               "--limite-pncp", os.environ.get("PAGINA_LIMITE_PNCP", "180")]
        if os.environ.get("PAGINA_SEM_REDE") in ("1", "true", "sim"):
            cmd += ["--sem-rede", "--sem-clima", "--sem-energia"]
        if os.environ.get("PAGINA_PREENCHER") in ("0", "false", "nao"):
            cmd.append("--sem-preencher")
        if os.environ.get("PAGINA_ANEEL") in ("1", "true", "sim"):
            cmd.append("--atualizar-aneel")
        return cmd

    def _executar(self) -> bool:
        with self._trava:
            if self._executando:
                self._manual_pendente = False
                return False
            self._executando = True
            self._manual_pendente = False
        inicio = _agora_local()
        self._definir(rodando=True, ultimo_inicio=_iso(inicio), etapa="iniciando")
        self.arquivo_log.parent.mkdir(parents=True, exist_ok=True)
        try:
            if self.arquivo_log.exists() and self.arquivo_log.stat().st_size > 2_000_000:
                self.arquivo_log.unlink()
            ambiente = os.environ.copy()
            ambiente["PYTHONUTF8"] = "1"
            ambiente["PYTHONIOENCODING"] = "utf-8"
            ambiente["PYTHONPATH"] = str(self.raiz) + os.pathsep + ambiente.get("PYTHONPATH", "")
            with open(self.arquivo_log, "ab") as saida:
                saida.write(("\n===== atualização " + _iso(inicio) + " =====\n").encode("utf-8"))
                saida.flush()
                kwargs = {}
                if os.name == "nt":
                    kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                proc = subprocess.Popen(self._comando(), cwd=str(self.raiz), env=ambiente, stdout=saida,
                                        stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **kwargs)
                self._processo = proc
                self._definir(etapa="atualizando dados")
                limite = max(60, int(os.environ.get("PAGINA_TIMEOUT_MIN", "45")) * 60)
                codigo = proc.wait(timeout=limite)
            if codigo != 0:
                raise RuntimeError(f"o atualizador terminou com código {codigo}")
            gerado = None
            try:
                gerado = json.loads(self.arquivo_dados.read_text(encoding="utf-8")).get("gerado_em")
            except (OSError, ValueError):
                pass
            self._definir(rodando=False, ultimo_sucesso=_iso(_agora_local()), ultimo_erro=None,
                          gerado_em=gerado, etapa="concluída")
            log.info("Dados da página atualizados com sucesso.")
            return True
        except Exception as e:
            log.warning("Falha na atualização da página: %s", e)
            self._definir(rodando=False, ultimo_erro=str(e)[:500], etapa="falhou")
            return False
        finally:
            with self._trava:
                self._executando = False
                self._processo = None

    def disparar_agora(self) -> bool:
        with self._trava:
            if self._executando or self._manual_pendente:
                return False
            self._manual_pendente = True
        threading.Thread(target=self._executar, name="pagina-atualizar-agora", daemon=True).start()
        return True

    def _laco(self) -> None:
        if self.ao_iniciar:
            self._executar()
        while not self._parar.is_set():
            alvo = self.proxima(_agora_local())
            self._definir(rodando=self._executando, proxima_atualizacao=_iso(alvo))
            espera = (alvo - _agora_local()).total_seconds()
            if espera > 0 and self._parar.wait(min(espera, 3600)):
                break
            if self._parar.is_set():
                break
            if _agora_local() >= alvo:
                self._executar()

    def iniciar(self) -> None:
        self._parar.clear()
        self._thread = threading.Thread(target=self._laco, name="pagina-agendador", daemon=True)
        self._thread.start()

    def parar(self) -> None:
        self._parar.set()
        with self._trava:
            proc = self._processo
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass


# ------------------------------------------------------------------------- robô
def _criar_gerador(cfg: Config):
    if not cfg.claude_configurado:
        return None
    try:
        from ..anuncios import GeradorAnuncios
        return GeradorAnuncios(cfg.anthropic_api_key, cfg.modelo_claude)
    except Exception as e:
        log.warning("Claude API não conectou: %s", e)
        return None


def _criar_ads(cfg: Config):
    if not cfg.google_ads_configurado:
        return None
    try:
        from ..fontes.google_ads import GoogleAdsSomenteLeitura
        return GoogleAdsSomenteLeitura(cfg)
    except Exception as e:
        log.warning("Google Ads não conectou: %s", e)
        return None


def iniciar_robo(cfg: Config):
    """Sobe o painel do robô num porto interno e devolve o número da porta (ou None)."""
    try:
        from ..armazenamento import Banco
        from ..painel.servidor import criar_servidor
        banco = Banco(cfg.banco)
        cfg_interno = dataclasses.replace(cfg, painel_host="127.0.0.1", painel_porta=_porta_livre())
        srv = criar_servidor(cfg_interno, banco, _criar_gerador(cfg))
    except Exception as e:
        log.warning("Painel do robô não subiu: %s", e)
        return None
    threading.Thread(target=srv.serve_forever, name="pagina-robo-http", daemon=True).start()
    porta = int(srv.server_address[1])
    log.info("Painel do robô disponível em /robo (interno 127.0.0.1:%s)", porta)
    return porta


def iniciar_ciclo_robo(cfg: Config) -> None:
    """Roda o ciclo do robô na hora e depois a cada hora, como o comando "painel" faz."""
    def laco():
        try:
            from ..armazenamento import Banco
            from ..ciclo import executar_ciclo
        except Exception as e:
            log.warning("Ciclo do robô desligado: %s", e)
            return
        banco = Banco(cfg.banco)
        gerador, ads = _criar_gerador(cfg), _criar_ads(cfg)
        while True:
            try:
                executar_ciclo(banco, cfg, datetime.now(), gerador, ads)
            except Exception:
                log.exception("Erro no ciclo do robô; tenta de novo na próxima hora.")
            agora = datetime.now()
            proxima = (agora + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
            time.sleep(max(5.0, (proxima - agora).total_seconds()))
    threading.Thread(target=laco, name="pagina-robo-ciclo", daemon=True).start()


# ------------------------------------------------------------------------- HTTP
def criar_servidor(cfg: Config, agendador: Agendador, robot_porta: int | None = None) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        server_version = "GenBessPagina/1.0"

        def log_message(self, fmt, *args):
            log.debug("%s %s", self.command, self.path)

        # ------------------------------------------------------------ respostas
        def _enviar(self, status: int, corpo: bytes, tipo: str, cache: str = "no-cache", extras=None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(corpo)))
            self.send_header("Cache-Control", cache)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
            for chave, valor in (extras or {}).items():
                self.send_header(chave, valor)
            self.end_headers()
            if corpo and self.command != "HEAD":
                self.wfile.write(corpo)

        def _json(self, status: int, corpo: dict) -> None:
            dados = json.dumps(corpo, ensure_ascii=False, default=str).encode("utf-8")
            self._enviar(status, dados, "application/json; charset=utf-8", cache="no-store")

        def _arquivo(self, caminho: Path, tipo: str, cache: str = "no-cache") -> None:
            try:
                corpo = caminho.read_bytes()
            except OSError:
                return self._json(404, {"erro": "arquivo não encontrado"})
            self._enviar(200, corpo, tipo, cache)

        def _rota(self) -> str:
            return urlsplit(self.path).path

        def _senha_ok(self) -> bool:
            return bool(cfg.painel_senha) and hmac.compare_digest(self.headers.get("X-Senha-Painel", ""), cfg.painel_senha)

        def _pode_disparar(self) -> bool:
            if cfg.painel_senha:
                return self._senha_ok()
            origem = self.client_address[0] if self.client_address else ""
            return origem in ("127.0.0.1", "::1", "::ffff:127.0.0.1") and not self.headers.get("X-Forwarded-For")

        # ------------------------------------------------------------ proxy do robô
        def _proxy(self, metodo: str, rota: str) -> None:
            if not robot_porta:
                return self._json(503, {"erro": "painel do robô não está disponível"})
            corpo = b""
            if metodo == "POST":
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    return self._json(400, {"erro": "Content-Length inválido"})
                if n > TAMANHO_MAX_POST:
                    return self._json(413, {"erro": "corpo grande demais"})
                corpo = self.rfile.read(n) if n > 0 else b""
            cabecalhos = {}
            for chave in ("Content-Type", "X-Senha-Painel", "X-Forwarded-For", "Origin", "Accept", "Access-Control-Request-Headers"):
                valor = self.headers.get(chave)
                if valor:
                    cabecalhos[chave] = valor
            if corpo:
                cabecalhos["Content-Length"] = str(len(corpo))
            conexao = http.client.HTTPConnection("127.0.0.1", robot_porta, timeout=30)
            try:
                conexao.request(metodo, rota, body=corpo or None, headers=cabecalhos)
                resp = conexao.getresponse()
                dados = resp.read()
                self.send_response(resp.status)
                for chave in ("Content-Type", "Cache-Control", "Access-Control-Allow-Origin", "Access-Control-Allow-Headers"):
                    valor = resp.getheader(chave)
                    if valor:
                        self.send_header(chave, valor)
                self.send_header("Content-Length", str(len(dados)))
                self.end_headers()
                if dados and self.command != "HEAD":
                    self.wfile.write(dados)
            except Exception:
                self._json(503, {"erro": "painel do robô indisponível"})
            finally:
                conexao.close()

        # ------------------------------------------------------------ rotas
        def do_OPTIONS(self):
            rota = self._rota()
            if rota.startswith("/api/clique"):
                return self._proxy("OPTIONS", rota)
            self.send_response(204)
            self.end_headers()

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            rota = self._rota()
            if rota in ("/", "/index.html"):
                return self._arquivo(HTML, "text/html; charset=utf-8")
            if rota in ("/extra.js", "/app.js"):
                return self._arquivo(EXTRA, "text/javascript; charset=utf-8")
            if rota == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
                return
            if rota == "/dados.json":
                caminho = agendador.raiz / "dados" / "pagina" / "dados.json"
                if not caminho.is_file():
                    return self._json(503, {"erro": "os dados ainda não foram gerados"})
                return self._arquivo(caminho, "application/json; charset=utf-8", cache="no-store")
            if rota in ("/api/status", "/status"):
                return self._json(200, agendador.estado())
            if rota in ("/saude", "/healthz"):
                return self._json(200, {"ok": True, "hora": _iso(_agora_local()), "gerado_em": agendador.estado().get("gerado_em")})
            if rota in ("/robo", "/robo/") or rota.startswith(("/api/painel", "/api/clique", "/api/anuncios")):
                return self._proxy("GET", "/" if rota in ("/robo", "/robo/") else rota)
            return self._json(404, {"erro": "não encontrado"})

        def do_POST(self):
            rota = self._rota()
            if rota == "/api/atualizar":
                try:  # drena um eventual corpo pequeno para não resetar a conexão do cliente
                    n = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    n = 0
                if 0 < n <= 65_536:
                    self.rfile.read(n)
                if not self._pode_disparar():
                    return self._json(403, {"erro": "informe a senha do painel para atualizar agora"})
                if agendador.disparar_agora():
                    return self._json(202, {"ok": True, "mensagem": "atualização iniciada"})
                return self._json(409, {"erro": "já existe uma atualização em andamento"})
            if rota.startswith(("/api/clique", "/api/anuncios")):
                return self._proxy("POST", rota)
            return self._json(404, {"erro": "não encontrado"})

    srv = ThreadingHTTPServer((cfg.painel_host, cfg.painel_porta), Handler)
    srv.daemon_threads = True
    return srv


def main(argv=None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(prog="python -m robo_genbess.pagina site",
                                 description="Sobe a página GenBess com atualização automática de hora em hora")
    ap.add_argument("--host", default=None, help="padrão: PAINEL_HOST (.env); 0.0.0.0 aceita acesso externo")
    ap.add_argument("--porta", type=int, default=None, help="padrão: PAINEL_PORTA (.env)")
    ap.add_argument("--sem-robo", action="store_true", help="não sobe o painel/ciclo do robô")
    ap.add_argument("--sem-agendador", action="store_true", help="só serve os dados atuais, sem atualizar sozinho")
    ap.add_argument("--intervalo-min", type=int, default=None, help="intervalo em minutos (padrão 60)")
    a = ap.parse_args(argv)

    cfg = carregar_config()
    if a.host:
        cfg.painel_host = a.host
    if a.porta:
        cfg.painel_porta = a.porta

    pagina_atualizar.garantir_dados()
    agendador = Agendador(cfg, intervalo_min=a.intervalo_min)
    robot_porta = None
    if not a.sem_robo:
        robot_porta = iniciar_robo(cfg)
        if robot_porta:
            iniciar_ciclo_robo(cfg)
    try:
        srv = criar_servidor(cfg, agendador, robot_porta)
    except OSError as e:
        print(f"Não consegui abrir {cfg.painel_host}:{cfg.painel_porta}: {e}")
        print("Outra aplicação pode estar usando essa porta. Rode com --porta 8090 ou mude PAINEL_PORTA no .env.")
        raise SystemExit(1)
    if not a.sem_agendador:
        agendador.iniciar()
    print(f"Central GenBess em http://{cfg.painel_host}:{cfg.painel_porta}  (Ctrl+C para sair)")
    if robot_porta:
        print(f"Painel do robô: http://{cfg.painel_host}:{cfg.painel_porta}/robo")
    print(f"Atualização dos dados: {'desligada' if a.sem_agendador else f'a cada {agendador.intervalo} min (próxima: {agendador.estado().get('proxima_atualizacao') or 'em instantes'})'}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        agendador.parar()
        srv.server_close()


if __name__ == "__main__":
    main()
