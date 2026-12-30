"""Atualiza as fontes públicas e gera o painel em uma única rodada."""

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .fontes import MODALIDADES
from .site import gravar_json, ler_tabela, montar

RAIZ = Path(__file__).resolve().parents[2]
DADOS = RAIZ / "dados"
BASE_ORIGINAL = Path(__file__).with_name("base")
ESTADOS = "MG,ES,MT,MS,SP,RJ,GO,DF,BA"
ESTADOS_ENERGIA = "MG,ES,MT,MS"
BRT = timezone(timedelta(hours=-3))
LOG = logging.getLogger(__name__)


@contextmanager
def trava(caminho):
    with caminho.open("a+b") as arquivo:
        try:
            if os.name == "nt":
                import msvcrt
                arquivo.seek(0)
                msvcrt.locking(arquivo.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(arquivo, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("Já existe uma rodada em andamento.") from exc
        yield


def executar(args, ambiente, limite):
    resultado = subprocess.run(
        [sys.executable, *args], cwd=RAIZ, env=ambiente, text=True,
        encoding="utf-8", errors="replace", capture_output=True, timeout=limite,
    )
    if resultado.returncode:
        raise RuntimeError((resultado.stderr or resultado.stdout).strip()[-2200:])
    return json.loads(resultado.stdout.strip().splitlines()[-1])


def copiar_atomico(origem, destino):
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporario = destino.with_suffix(destino.suffix + ".novo")
    shutil.copyfile(origem, temporario)
    temporario.replace(destino)


def copiar_arquivos(origem, destino):
    for arquivo in origem.rglob("*"):
        if arquivo.is_file():
            copiar_atomico(arquivo, destino / arquivo.relative_to(origem))


def atualizar(agora, varrer, publicar):
    trabalho = DADOS / "atualizacao"
    trabalho.mkdir(parents=True, exist_ok=True)
    with trava(trabalho / "rodada.lock"), tempfile.TemporaryDirectory(dir=trabalho) as pasta:
        rodada = Path(pasta)
        exportacoes = DADOS / "analise"
        estado = trabalho / "coletas.json"
        coletas = ler_tabela(estado) if estado.exists() else {}
        cache = trabalho / "base"
        if not cache.is_dir():
            shutil.copytree(BASE_ORIGINAL, cache)
        base = rodada / "base"
        shutil.copytree(cache, base)
        ambiente = {**os.environ, "PYTHONUTF8": "1", "GENBESS_BASE_ANALISE": str(base)}
        dependencias = trabalho / "dependencias"
        if dependencias.is_dir():
            ambiente["PYTHONPATH"] = os.pathsep.join(filter(None, (str(dependencias), os.environ.get("PYTHONPATH"))))
        hist = rodada / "pncp.json"
        clima_hist = rodada / "clima.json"
        for arquivo in (hist, clima_hist):
            anterior = trabalho / arquivo.name
            legado = DADOS / arquivo.name
            if anterior.is_file() or legado.is_file():
                origem = anterior if anterior.is_file() else legado
                gravar_json(arquivo, ler_tabela(origem))
        analise = rodada / "analise"
        analise.mkdir()
        coleta_houve_falha = False

        def etapa(nome, acao, *, diaria=False):
            nonlocal coleta_houve_falha
            status = coletas.setdefault(nome, {})
            if diaria and status.get("tentativa", "")[:10] == agora.date().isoformat():
                return
            status["tentativa"] = agora.isoformat(timespec="seconds")
            LOG.info("Iniciando %s", nome)
            try:
                obs = acao()
                status.update(estado="parcial" if obs else "ok", detalhe=obs or "")
                status["sucesso"] = datetime.now(BRT).isoformat(timespec="seconds")
                LOG.info("%s: %s", nome, obs or "ok")
            except Exception:
                coleta_houve_falha = True
                status.update(estado="erro", detalhe="Últimos dados disponíveis mantidos.")
                LOG.exception("Falha em %s. Dados anteriores preservados.", nome)
            gravar_json(estado, coletas)

        def comando(passo, *extras, limite=600, ufs=ESTADOS, saida=analise):
            return executar(
                ["-m", "robo_genbess.analise", passo, "--historico", str(hist),
                 "--saida", str(saida), "--ufs", ufs, *extras],
                ambiente, limite,
            )

        def pncp():
            resultado = comando("recentes", "--dias", "2", "--limite", "240", limite=370)
            recentes = resultado["recentes"]
            completos = sum(x["completo"] for x in recentes.values())
            novos = sum(x["novos"] for x in recentes.values())
            paginas = sum(x["paginas_lidas"] for x in recentes.values())
            copiar_atomico(hist, trabalho / hist.name)
            if not completos and not paginas:
                raise RuntimeError("O PNCP não retornou nenhuma página válida nesta rodada.")
            esperados = len(ESTADOS.split(",")) * len(MODALIDADES)
            if completos < esperados:
                return (f"{completos} de {esperados} combinações de estado e modalidade concluídas. "
                        f"{paginas} página(s) lida(s) e {novos} registro(s) novo(s).")

        def preencher():
            resultado = comando("preencher", "--limite", "180", limite=310)
            copiar_atomico(hist, trabalho / hist.name)
            progresso = resultado["preencher"]
            if isinstance(progresso, dict) and not progresso.get("completo"):
                return "O histórico continua na próxima rodada de carga."

        def atualizar_dec():
            resultado = executar(
                ["-c", "import json, sys; from pathlib import Path; "
                 "from robo_genbess.analise.aneel_dec import atualizar; "
                 "print(json.dumps(atualizar(tuple(sys.argv[1].split(',')), Path(sys.argv[2]))))",
                 ESTADOS, str(trabalho / "downloads" / "dec")], ambiente, 530,
            )
            if resultado["atualizado"]:
                copiar_arquivos(base, cache)
            LOG.info("Publicação DEC da ANEEL: %s", resultado["publicado_em"])

        def consolidar():
            resultado = comando("calcular", limite=250)
            if not resultado["tabelas"]["municipios"]:
                raise RuntimeError("Exportação de municípios vazia.")
            for arquivo in analise.glob("*.json"):
                if arquivo.name != "cliques.json" or not (exportacoes / arquivo.name).exists():
                    copiar_atomico(arquivo, exportacoes / arquivo.name)
            LOG.info("Demanda recalculada para %s", ", ".join(resultado["estados"]))

        def inmet():
            saida = rodada / "inmet"
            resultado = comando("clima", "--historico-clima", str(clima_hist), limite=850, saida=saida)
            falhas = resultado.get("falhas_previsao", [])
            if falhas:
                LOG.warning("Previsões indisponíveis: %s", "; ".join(falhas))
                if (exportacoes / "clima_previsao.json").exists() or not resultado["tabelas"]["clima_previsao"]:
                    raise RuntimeError("A coleta de previsões ficou incompleta.")
            copiar_arquivos(saida, exportacoes)
            copiar_atomico(clima_hist, trabalho / clima_hist.name)
            if falhas:
                return "Previsões parciais nesta primeira coleta."

        def energia():
            saida = rodada / "energia"
            resultado = executar(
                ["-c", "import json, sys; from pathlib import Path; "
                 "from robo_genbess.analise.energia import rodar, atualizar_bases; "
                 "ufs = tuple(sys.argv[1].split(',')); "
                 "atualizar_bases(ufs, Path(sys.argv[4])); "
                 "hist = json.loads(Path(sys.argv[2]).read_text()) if Path(sys.argv[2]).exists() else {'achados': []}; "
                 "print(json.dumps(rodar(ufs, hist, Path(sys.argv[3]), atualizar=False)))",
                 ESTADOS_ENERGIA, str(hist), str(saida), str(trabalho / "downloads" / "energia")],
                ambiente, 700,
            )
            copiar_arquivos(base, cache)
            if resultado["avisos"]:
                raise RuntimeError("; ".join(resultado["avisos"]))
            copiar_arquivos(saida, exportacoes)

        if varrer:
            etapa("pncp", pncp)
            etapa("historico_pncp", preencher, diaria=True)
            etapa("aneel_dec", atualizar_dec, diaria=True)
            # Se o DEC falhou após gravar um estado, descarte as mudanças incompletas.
            if coletas["aneel_dec"]["estado"] == "erro":
                shutil.rmtree(base)
                shutil.copytree(cache, base)
            etapa("demanda", consolidar)
            etapa("inmet", inmet)
            etapa("energia", energia, diaria=True)

        pacote = rodada / "painel"
        montar(exportacoes, pacote, {
            "versao": datetime.now(BRT).isoformat(timespec="microseconds"),
            "fontes": coletas,
        }, base=base)
        destino = DADOS / "painel-web"
        marcador = pacote / "dados" / "coletas.json"
        for arquivo in pacote.rglob("*"):
            if arquivo.is_file() and arquivo != marcador:
                copiar_atomico(arquivo, destino / arquivo.relative_to(pacote))
        copiar_atomico(marcador, destino / marcador.relative_to(pacote))
        if publicar:
            wrangler = shutil.which("npx.cmd" if os.name == "nt" else "npx")
            subprocess.run([wrangler, "--yes", "wrangler@4", "deploy", "--config", "wrangler.toml",
                            "--assets", str(pacote)],
                           cwd=RAIZ, check=True, timeout=240)
        return coleta_houve_falha


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--somente-gerar", action="store_true", help="gera com as exportações existentes, sem acessar as fontes")
    parser.add_argument("--publicar", action="store_true", help="publica no Cloudflare depois de gerar o painel")
    parser.add_argument("--log", type=Path, help="salva o registro da rodada em arquivo")
    args = parser.parse_args()
    if args.publicar and not all(os.environ.get(k) for k in ("CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN")):
        parser.error("Configure CLOUDFLARE_ACCOUNT_ID e CLOUDFLARE_API_TOKEN no ambiente.")
    if args.publicar and not shutil.which("npx.cmd" if os.name == "nt" else "npx"):
        parser.error("Instale Node.js com npx para publicar.")
    handlers = [logging.StreamHandler()]
    if args.log:
        args.log.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(RotatingFileHandler(args.log, encoding="utf-8", maxBytes=1_000_000, backupCount=3))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=handlers)
    LOG.info("Início da atualização do painel")
    try:
        falha = atualizar(datetime.now(BRT), not args.somente_gerar, args.publicar)
    except Exception:
        LOG.exception("A rodada não foi concluída.")
        return 1
    LOG.info("Painel gerado em %s", DADOS / "painel-web")
    return 2 if falha else 0


if __name__ == "__main__":
    sys.exit(main())
