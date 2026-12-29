"""Monta uma cópia publicável do painel a partir das exportações do robô."""

import argparse
import gzip
import json
import shutil
from pathlib import Path

from .base_estados import BASE
from .exportar import NOMES_UF

PAGINA = Path(__file__).resolve().parents[2] / "site" / "painel"
TABELAS = (
    "status", "regioes", "cidades", "municipios", "servicos", "meses",
    "dec_regioes", "licitacoes", "cliques", "energia_estado", "energia_regioes",
    "energia_cidades", "energia_mensal", "clima_regioes", "clima_alertas",
    "clima_previsao", "clima_historico", "buscas",
)


def ler_tabela(arquivo):
    bruto = arquivo.read_bytes()
    try:
        return json.loads(bruto.decode("utf-8-sig"))
    except UnicodeDecodeError:
        return json.loads(bruto.decode("cp1252"))


def gravar_json(arquivo, dados):
    temporario = arquivo.with_suffix(".tmp")
    temporario.write_text(
        json.dumps(dados, ensure_ascii=False, allow_nan=False, separators=(",", ":")),
        encoding="utf-8",
    )
    temporario.replace(arquivo)


def montar(origem, destino, coletas=None, *, base=BASE, somente_fontes_publicas=False):
    destino = destino.resolve()
    origem = origem.resolve()
    if destino in (PAGINA, origem):
        raise ValueError("Escolha uma pasta de saída diferente do código e das exportações.")
    tabelas = {
        nome: ler_tabela(origem / f"{nome}.json")
        for nome in TABELAS if (origem / f"{nome}.json").is_file()
        and (not somente_fontes_publicas or nome not in {"cliques", "buscas"})
    }
    municipios = tabelas.get("municipios", {}).get("rows", [])
    ufs = dict.fromkeys(linha.get("uf", "MG") for linha in municipios)
    if not ufs:
        raise ValueError(f"Nenhum município em {origem}. Execute primeiro o passo calcular.")
    if any(not isinstance(uf, str) or len(uf) != 2 or not uf.isascii() or not uf.isupper()
           or not uf.isalpha() for uf in ufs):
        raise ValueError("A exportação contém uma sigla de estado inválida.")

    dados = destino / "dados"
    dados.mkdir(parents=True, exist_ok=True)
    uf_por_ibge = {str(linha["ibge"]): linha.get("uf", "MG") for linha in municipios}
    estados = []
    for uf in ufs:
        pacote = {}
        for nome, tabela in tabelas.items():
            linhas = [
                linha for linha in tabela["rows"]
                if linha.get("uf", uf_por_ibge.get(str(linha.get("ibge")), "MG")) == uf
            ]
            if somente_fontes_publicas and nome == "status":
                linhas = [{k: v for k, v in linha.items() if k not in {"cliques_total", "cliques_cidades"}}
                          for linha in linhas]
            pacote[nome] = {"rows": linhas, "meta": tabela.get("meta", [])}
        malha = base / uf / "malha.json.gz"
        if malha.is_file():
            with gzip.open(malha, "rt", encoding="utf-8") as arquivo:
                pacote["malha"] = json.load(arquivo)
        estado = (pacote.get("status", {}).get("rows") or [{}])[0]
        estados.append({"uf": uf, "nome": estado.get("estado") or NOMES_UF.get(uf, uf)})
        gravar_json(dados / f"{uf}.json", pacote)

    for nome in ("index.html", "painel.css", "painel.js", "_headers"):
        shutil.copyfile(PAGINA / nome, destino / nome)
    gravar_json(dados / "estados.json", estados)
    if coletas is not None or not (dados / "coletas.json").exists():
        gravar_json(dados / "coletas.json", coletas or {"fontes": {}})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dados", type=Path, default=Path("dados/analise"))
    parser.add_argument("--saida", type=Path, default=Path("dados/painel-web"))
    parser.add_argument("--somente-fontes-publicas", action="store_true")
    args = parser.parse_args()
    try:
        montar(args.dados, args.saida, somente_fontes_publicas=args.somente_fontes_publicas)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
    print(f"Painel pronto em {args.saida.resolve()}")


if __name__ == "__main__":
    main()
