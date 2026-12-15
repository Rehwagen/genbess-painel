"""Configuração do robô.

Todos os segredos vêm de variáveis de ambiente (ou de um arquivo `.env` local,
que NUNCA vai para o Git). Veja `.env.example` e `docs/CONFIGURACAO.md`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent

# A versão 1 só observa. Nenhum outro modo é aceito.
MODOS_PERMITIDOS = ("observar",)


def carregar_env(caminho: Path | None = None) -> None:
    """Lê um arquivo .env simples (CHAVE=valor) sem sobrescrever o ambiente."""
    caminho = caminho or RAIZ / ".env"
    if not caminho.exists():
        return
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, valor = linha.split("=", 1)
        valor = valor.strip().strip('"').strip("'")
        os.environ.setdefault(chave.strip(), valor)


def _so_digitos(valor: str) -> str:
    return "".join(c for c in valor if c.isdigit())


@dataclass
class Config:
    modo: str = "observar"
    banco: Path = RAIZ / "dados" / "robo.db"

    # Google Ads (somente leitura nesta versão)
    google_ads_developer_token: str = ""
    google_ads_client_id: str = ""
    google_ads_client_secret: str = ""
    google_ads_refresh_token: str = ""
    google_ads_mcc: str = "6712644015"
    google_ads_conta: str = "3268134533"

    # Claude API
    anthropic_api_key: str = ""
    modelo_claude: str = "claude-opus-5-5"

    # Painel
    painel_host: str = "127.0.0.1"
    painel_porta: int = 8080
    painel_senha: str = ""

    # LGPD: o IP é guardado só como código (hash) e apagado depois deste prazo
    sal_ip: str = ""
    dias_retencao_ip: int = 30

    # Faixas de IP de servidores/VPN conhecidas (lista separada por vírgula)
    faixas_ip_datacenter: list[str] = field(default_factory=list)

    @property
    def google_ads_configurado(self) -> bool:
        return all(
            [
                self.google_ads_developer_token,
                self.google_ads_client_id,
                self.google_ads_client_secret,
                self.google_ads_refresh_token,
            ]
        )

    @property
    def claude_configurado(self) -> bool:
        return bool(self.anthropic_api_key)

    def validar(self) -> None:
        if self.modo not in MODOS_PERMITIDOS:
            raise ValueError(
                f"Modo '{self.modo}' não é permitido nesta versão. "
                "A versão 1 do robô funciona apenas no modo 'observar': "
                "ela coleta e analisa, mas nunca altera lances, verbas, anúncios ou campanhas."
            )


def carregar_config() -> Config:
    carregar_env()
    e = os.environ.get
    faixas = [f.strip() for f in e("ROBO_FAIXAS_IP_DATACENTER", "").split(",") if f.strip()]
    cfg = Config(
        modo=e("ROBO_MODO", "observar").strip().lower(),
        banco=Path(e("ROBO_BANCO", str(RAIZ / "dados" / "robo.db"))),
        google_ads_developer_token=e("GOOGLE_ADS_DEVELOPER_TOKEN", ""),
        google_ads_client_id=e("GOOGLE_ADS_CLIENT_ID", ""),
        google_ads_client_secret=e("GOOGLE_ADS_CLIENT_SECRET", ""),
        google_ads_refresh_token=e("GOOGLE_ADS_REFRESH_TOKEN", ""),
        google_ads_mcc=_so_digitos(e("GOOGLE_ADS_LOGIN_CUSTOMER_ID", "671-264-4015")),
        google_ads_conta=_so_digitos(e("GOOGLE_ADS_CUSTOMER_ID", "326-813-4533")),
        anthropic_api_key=e("ANTHROPIC_API_KEY", ""),
        modelo_claude=e("ROBO_MODELO_CLAUDE", "claude-opus-5-5"),
        painel_host=e("PAINEL_HOST", "127.0.0.1"),
        painel_porta=int(e("PAINEL_PORTA", "8080")),
        painel_senha=e("PAINEL_SENHA", ""),
        sal_ip=e("ROBO_SAL_IP", ""),
        dias_retencao_ip=int(e("ROBO_DIAS_RETENCAO_IP", "30")),
        faixas_ip_datacenter=faixas,
    )
    cfg.validar()
    return cfg
