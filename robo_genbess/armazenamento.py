"""Banco de dados local (SQLite). Guarda cliques, análises, disparos, anúncios e o registro de tudo."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from .modelos import AvaliacaoFraude, Clique, Recomendacao

ESQUEMA = """
CREATE TABLE IF NOT EXISTS cliques (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    momento TEXT NOT NULL,
    termo TEXT NOT NULL,
    cidade TEXT NOT NULL,
    regiao TEXT NOT NULL,
    ip_hash TEXT NOT NULL,
    gclid TEXT,
    campanha TEXT,
    user_agent TEXT,
    duracao_s REAL,
    rolou_pagina INTEGER,
    automatizado INTEGER DEFAULT 0,
    ip_datacenter INTEGER DEFAULT 0,
    situacao TEXT DEFAULT 'pendente',
    motivos TEXT DEFAULT '[]',
    demo INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_cliques_momento ON cliques(momento);
CREATE INDEX IF NOT EXISTS ix_cliques_ip ON cliques(ip_hash);

CREATE TABLE IF NOT EXISTS gatilho_estado (
    chave TEXT PRIMARY KEY,           -- regiao|servico
    limiar INTEGER NOT NULL,
    ultimo_disparo TEXT,
    ultima_mudanca TEXT
);

CREATE TABLE IF NOT EXISTS disparos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    momento TEXT NOT NULL,
    termo TEXT NOT NULL,
    regiao TEXT NOT NULL,
    cidade TEXT,
    servico TEXT NOT NULL,
    campanha TEXT NOT NULL,
    cliques_validos INTEGER NOT NULL,
    limiar INTEGER NOT NULL,
    hora_pico INTEGER,
    anuncio_id INTEGER
);

CREATE TABLE IF NOT EXISTS anuncios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    criado_em TEXT NOT NULL,
    disparo_id INTEGER,
    termo TEXT, regiao TEXT, cidade TEXT, servico TEXT, campanha TEXT,
    titulos TEXT, descricoes TEXT,
    status TEXT NOT NULL,             -- aguardando_geracao, aguardando_aprovacao, aprovado, recusado
    comentario TEXT,
    decidido_em TEXT,
    hora_pico INTEGER
);

CREATE TABLE IF NOT EXISTS recomendacoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    momento TEXT NOT NULL,
    tipo TEXT NOT NULL,
    alvo TEXT NOT NULL,
    detalhe TEXT NOT NULL,
    valor REAL,
    executada INTEGER DEFAULT 0       -- sempre 0 no modo observar
);

CREATE TABLE IF NOT EXISTS metricas_semanais (
    semana TEXT NOT NULL,             -- segunda-feira da semana (AAAA-MM-DD)
    regiao TEXT NOT NULL,
    servico TEXT NOT NULL,
    buscas REAL DEFAULT 0,
    cliques REAL DEFAULT 0,
    leads REAL DEFAULT 0,
    custo REAL DEFAULT 0,
    demo INTEGER DEFAULT 0,
    PRIMARY KEY (semana, regiao, servico)
);

CREATE TABLE IF NOT EXISTS gasto_mensal (
    mes TEXT NOT NULL,                -- AAAA-MM
    campanha TEXT NOT NULL,
    gasto REAL NOT NULL,
    demo INTEGER DEFAULT 0,
    PRIMARY KEY (mes, campanha)
);

CREATE TABLE IF NOT EXISTS ciclos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    inicio TEXT NOT NULL,
    fim TEXT,
    resumo TEXT
);
"""


class Banco:
    def __init__(self, caminho: Path | str):
        self.caminho = str(caminho)
        if self.caminho != ":memory:":
            Path(self.caminho).parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(self.caminho, check_same_thread=False, timeout=30)
        self.con.row_factory = sqlite3.Row
        self.con.executescript(ESQUEMA)
        self.con.commit()

    # ------------------------------------------------------------ cliques
    def inserir_clique(self, c: Clique, demo: bool = False) -> int:
        cur = self.con.execute(
            """INSERT INTO cliques (momento, termo, cidade, regiao, ip_hash, gclid, campanha, user_agent,
               duracao_s, rolou_pagina, automatizado, ip_datacenter, demo)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                c.momento.isoformat(), c.termo, c.cidade, c.regiao, c.ip_hash, c.gclid, c.campanha,
                c.user_agent, c.duracao_s,
                None if c.rolou_pagina is None else int(c.rolou_pagina),
                int(c.automatizado), int(c.ip_datacenter), int(demo),
            ),
        )
        self.con.commit()
        return int(cur.lastrowid)

    def _linha_para_clique(self, r: sqlite3.Row) -> Clique:
        return Clique(
            id=r["id"], momento=datetime.fromisoformat(r["momento"]), termo=r["termo"],
            cidade=r["cidade"], regiao=r["regiao"], ip_hash=r["ip_hash"], gclid=r["gclid"] or "",
            campanha=r["campanha"] or "", user_agent=r["user_agent"] or "", duracao_s=r["duracao_s"],
            rolou_pagina=None if r["rolou_pagina"] is None else bool(r["rolou_pagina"]),
            automatizado=bool(r["automatizado"]), ip_datacenter=bool(r["ip_datacenter"]),
        )

    def cliques_pendentes(self) -> list[Clique]:
        rows = self.con.execute("SELECT * FROM cliques WHERE situacao='pendente' ORDER BY momento").fetchall()
        return [self._linha_para_clique(r) for r in rows]

    def cliques_desde(self, desde: datetime, situacao: str | None = None) -> list[Clique]:
        sql = "SELECT * FROM cliques WHERE momento >= ?"
        args: list = [desde.isoformat()]
        if situacao:
            sql += " AND situacao = ?"
            args.append(situacao)
        rows = self.con.execute(sql + " ORDER BY momento", args).fetchall()
        return [self._linha_para_clique(r) for r in rows]

    def gravar_avaliacao(self, a: AvaliacaoFraude) -> None:
        self.con.execute(
            "UPDATE cliques SET situacao=?, motivos=? WHERE id=?",
            (a.situacao, json.dumps(a.motivos, ensure_ascii=False), a.clique_id),
        )
        self.con.commit()

    def apagar_ips_antigos(self, dias: int, agora: datetime) -> int:
        """LGPD: depois do prazo, o código do IP é apagado (o clique fica, sem IP)."""
        limite = (agora - timedelta(days=dias)).isoformat()
        cur = self.con.execute(
            "UPDATE cliques SET ip_hash='apagado' WHERE momento < ? AND ip_hash != 'apagado'", (limite,)
        )
        self.con.commit()
        return cur.rowcount

    # ------------------------------------------------------------ gatilho
    def estado_gatilho(self, chave: str) -> sqlite3.Row | None:
        return self.con.execute("SELECT * FROM gatilho_estado WHERE chave=?", (chave,)).fetchone()

    def salvar_estado_gatilho(self, chave: str, limiar: int, ultimo_disparo: str | None, ultima_mudanca: str | None) -> None:
        self.con.execute(
            """INSERT INTO gatilho_estado (chave, limiar, ultimo_disparo, ultima_mudanca) VALUES (?,?,?,?)
               ON CONFLICT(chave) DO UPDATE SET limiar=excluded.limiar,
               ultimo_disparo=excluded.ultimo_disparo, ultima_mudanca=excluded.ultima_mudanca""",
            (chave, limiar, ultimo_disparo, ultima_mudanca),
        )
        self.con.commit()

    def todos_estados_gatilho(self) -> list[sqlite3.Row]:
        return self.con.execute("SELECT * FROM gatilho_estado").fetchall()

    def disparos_desde(self, desde: datetime, regiao: str | None = None, servico: str | None = None) -> list[sqlite3.Row]:
        sql = "SELECT * FROM disparos WHERE momento >= ?"
        args: list = [desde.isoformat()]
        if regiao:
            sql += " AND regiao=?"
            args.append(regiao)
        if servico:
            sql += " AND servico=?"
            args.append(servico)
        return self.con.execute(sql + " ORDER BY momento DESC", args).fetchall()

    def ja_disparou(self, termo: str, regiao: str, desde: datetime) -> bool:
        r = self.con.execute(
            "SELECT 1 FROM disparos WHERE termo=? AND regiao=? AND momento >= ? LIMIT 1",
            (termo, regiao, desde.isoformat()),
        ).fetchone()
        return r is not None

    def inserir_disparo(self, **d) -> int:
        cols = ",".join(d)
        cur = self.con.execute(f"INSERT INTO disparos ({cols}) VALUES ({','.join('?' * len(d))})", list(d.values()))
        self.con.commit()
        return int(cur.lastrowid)

    # ------------------------------------------------------------ anúncios
    def inserir_anuncio(self, **d) -> int:
        cols = ",".join(d)
        cur = self.con.execute(f"INSERT INTO anuncios ({cols}) VALUES ({','.join('?' * len(d))})", list(d.values()))
        self.con.commit()
        return int(cur.lastrowid)

    def atualizar_anuncio(self, anuncio_id: int, **d) -> None:
        sets = ",".join(f"{k}=?" for k in d)
        self.con.execute(f"UPDATE anuncios SET {sets} WHERE id=?", [*d.values(), anuncio_id])
        self.con.commit()

    def anuncio(self, anuncio_id: int) -> sqlite3.Row | None:
        return self.con.execute("SELECT * FROM anuncios WHERE id=?", (anuncio_id,)).fetchone()

    def anuncios(self, status: str | None = None, limite: int = 50) -> list[sqlite3.Row]:
        if status:
            return self.con.execute(
                "SELECT * FROM anuncios WHERE status=? ORDER BY id DESC LIMIT ?", (status, limite)
            ).fetchall()
        return self.con.execute("SELECT * FROM anuncios ORDER BY id DESC LIMIT ?", (limite,)).fetchall()

    # ------------------------------------------------------------ recomendações
    def registrar_recomendacao(self, r: Recomendacao, agora: datetime) -> int:
        cur = self.con.execute(
            "INSERT INTO recomendacoes (momento, tipo, alvo, detalhe, valor, executada) VALUES (?,?,?,?,?,0)",
            (agora.isoformat(), r.tipo, r.alvo, r.detalhe, r.valor),
        )
        self.con.commit()
        return int(cur.lastrowid)

    def recomendacao_recente(self, tipo: str, alvo: str, desde: datetime) -> bool:
        r = self.con.execute(
            "SELECT 1 FROM recomendacoes WHERE tipo=? AND alvo=? AND momento >= ? LIMIT 1",
            (tipo, alvo, desde.isoformat()),
        ).fetchone()
        return r is not None

    def recomendacoes(self, limite: int = 100) -> list[sqlite3.Row]:
        return self.con.execute("SELECT * FROM recomendacoes ORDER BY id DESC LIMIT ?", (limite,)).fetchall()

    # ------------------------------------------------------------ métricas
    def gravar_metrica_semanal(self, semana: str, regiao: str, servico: str, demo: bool = False, **v) -> None:
        self.con.execute(
            """INSERT INTO metricas_semanais (semana, regiao, servico, buscas, cliques, leads, custo, demo)
               VALUES (?,?,?,?,?,?,?,?)
               ON CONFLICT(semana, regiao, servico) DO UPDATE SET buscas=excluded.buscas,
               cliques=excluded.cliques, leads=excluded.leads, custo=excluded.custo, demo=excluded.demo""",
            (semana, regiao, servico, v.get("buscas", 0), v.get("cliques", 0), v.get("leads", 0), v.get("custo", 0), int(demo)),
        )
        self.con.commit()

    def metricas_semanais(self) -> list[sqlite3.Row]:
        return self.con.execute("SELECT * FROM metricas_semanais ORDER BY semana").fetchall()

    def gravar_gasto(self, mes: str, campanha: str, gasto: float, demo: bool = False) -> None:
        self.con.execute(
            """INSERT INTO gasto_mensal (mes, campanha, gasto, demo) VALUES (?,?,?,?)
               ON CONFLICT(mes, campanha) DO UPDATE SET gasto=excluded.gasto, demo=excluded.demo""",
            (mes, campanha, gasto, int(demo)),
        )
        self.con.commit()

    def gasto_do_mes(self, mes: str) -> dict[str, float]:
        rows = self.con.execute("SELECT campanha, gasto FROM gasto_mensal WHERE mes=?", (mes,)).fetchall()
        return {r["campanha"]: r["gasto"] for r in rows}

    def tem_dados_demo(self) -> bool:
        r = self.con.execute(
            "SELECT (SELECT COUNT(*) FROM cliques WHERE demo=1) + (SELECT COUNT(*) FROM metricas_semanais WHERE demo=1)"
        ).fetchone()
        return bool(r[0])

    # ------------------------------------------------------------ ciclos
    def abrir_ciclo(self, inicio: datetime) -> int:
        cur = self.con.execute("INSERT INTO ciclos (inicio) VALUES (?)", (inicio.isoformat(),))
        self.con.commit()
        return int(cur.lastrowid)

    def fechar_ciclo(self, ciclo_id: int, fim: datetime, resumo: dict) -> None:
        self.con.execute(
            "UPDATE ciclos SET fim=?, resumo=? WHERE id=?",
            (fim.isoformat(), json.dumps(resumo, ensure_ascii=False), ciclo_id),
        )
        self.con.commit()

    def ultimo_ciclo(self) -> sqlite3.Row | None:
        return self.con.execute("SELECT * FROM ciclos ORDER BY id DESC LIMIT 1").fetchone()
