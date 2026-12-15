"""Mantém a falta de luz mês a mês (ANEEL) em dia sem depender de um commit novo.

A ANEEL republica o arquivo de continuidade (DEC/FEC) mais ou menos uma vez por mês. A cada rodada:

    python -m robo_genbess.analise.aneel_dec atualizar

consulta a data da última publicação (uma chamada pequena). Se for mais nova que a base do repositório
(base/aneel_dec.json), baixa o arquivo (cerca de 50 MB, uns 10 segundos) e recalcula dec_mensal e dec_conj_mensal
dos estados antes do `calcular`. Para parar de baixar, atualize a base no repositório uma vez com o mesmo comando
e faça commit dos arquivos de base/<UF>/ e de base/aneel_dec.json.
"""

from __future__ import annotations

import argparse
import json
import urllib.request
from pathlib import Path

from .base_estados import BASE, atualizar_dec

CKAN = "https://dadosabertos.aneel.gov.br/api/3/action/package_show?id=indicadores-coletivos-de-continuidade-dec-e-fec"
RECURSO = "indicadores-continuidade-coletivos-2020-2029.parquet"
CARIMBO = BASE / "aneel_dec.json"
UFS = ("MG", "ES", "MT", "MS")


def _carimbo_repo() -> str:
    return json.loads(CARIMBO.read_text()).get("publicado_em", "") if CARIMBO.exists() else ""


def publicacao_aneel() -> tuple[str, str]:
    """(data da última publicação, url) do arquivo de continuidade 2020-2029 em parquet."""
    with urllib.request.urlopen(CKAN, timeout=60) as r:
        pkg = json.loads(r.read())["result"]
    for res in pkg["resources"]:
        if res.get("name") == RECURSO or str(res.get("url", "")).endswith("/" + RECURSO):
            return res.get("last_modified") or res.get("metadata_modified") or "", res["url"]
    raise RuntimeError("arquivo de continuidade não encontrado na ANEEL")


def atualizar(ufs=UFS, pasta: Path = Path("/home/user/aneel")) -> dict:
    publicado, url = publicacao_aneel()
    atual = _carimbo_repo()
    if publicado <= atual:
        return {"atualizado": False, "publicado_em": publicado, "base": atual}
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / "cont.parquet"
    req = urllib.request.Request(url, headers={"User-Agent": "robo-genbess/1.0"})
    with urllib.request.urlopen(req, timeout=600) as r, open(destino, "wb") as f:
        while bloco := r.read(1 << 20):
            f.write(bloco)
    meses = {uf: atualizar_dec(uf, destino)["meses_2026"] for uf in ufs}
    CARIMBO.write_text(json.dumps({"publicado_em": publicado}))
    return {"atualizado": True, "publicado_em": publicado, "meses_2026": meses}


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m robo_genbess.analise.aneel_dec")
    ap.add_argument("passo", choices=["atualizar"])
    ap.add_argument("--ufs", default=",".join(UFS))
    a = ap.parse_args(argv)
    ufs = tuple(u.strip().upper() for u in a.ufs.split(",") if u.strip())
    r = atualizar(ufs)
    print(json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    main()
