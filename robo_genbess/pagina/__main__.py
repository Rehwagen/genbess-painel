"""Linha de comando da página: atualizar os dados ou subir o servidor."""

from __future__ import annotations

import sys


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("site", "servir", "servidor"):
        from .servidor import main as servir
        return servir(argv[1:])
    if not argv or argv[0] not in ("atualizar", "-h", "--help"):
        argv = ["atualizar", *argv]
    from .atualizar import main as atualizar
    return atualizar(argv)


if __name__ == "__main__":
    main()
