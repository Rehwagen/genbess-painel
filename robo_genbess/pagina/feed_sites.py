"""Empacota a rodada validada para GitHub Pages e ChatGPT Sites."""

import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from ..analise.aneel_dec import UFS
from ..analise.atualizar import BRT
from ..analise.site import ler_tabela, montar
from .atualizar import RAIZ, montar_dados


def main():
    dados = RAIZ / "dados"
    site = RAIZ / "_site"
    meta = ler_tabela(dados / "painel-web" / "dados" / "coletas.json")
    meta["feed_schema"] = 1
    with tempfile.TemporaryDirectory() as pasta:
        pacote = Path(pasta)
        montar(dados / "analise", pacote, meta,
               base=dados / "atualizacao" / "base", somente_fontes_publicas=True)
        estados = ler_tabela(pacote / "dados" / "estados.json")
        if {x["uf"] for x in estados} != set(UFS):
            raise ValueError("A rodada não tem os nove estados.")
        for uf in UFS:
            d = ler_tabela(pacote / "dados" / f"{uf}.json")
            meses = d["meses"]["rows"]
            if len(meses) != 12 or any(x["dec_2024"] is None or x["dec_2025"] is None for x in meses):
                raise ValueError(f"Histórico DEC de 2024 e 2025 incompleto para {uf}.")
            if not any(x["dec_2026"] is not None for x in meses):
                raise ValueError(f"Série DEC de 2026 indisponível para {uf}.")
        shutil.copytree(pacote / "dados", site / "painel-chatgpt" / "dados", dirs_exist_ok=True)

    montar_dados(RAIZ, datetime.now(BRT), incluir_robo=True)
    for nome in ("index.html", "extra.js"):
        shutil.copyfile(Path(__file__).with_name(nome), site / nome)
    shutil.copyfile(dados / "pagina" / "dados.json", site / "dados.json")


if __name__ == "__main__":
    main()
