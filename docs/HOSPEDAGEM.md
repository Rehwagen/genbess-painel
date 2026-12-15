# Como hospedar a página GenBess

A aplicação é um servidor Python. A página fica em `/`, o painel do robô em `/robo` e os dados são atualizados de hora em hora pelo próprio servidor. Não é preciso banco externo nem serviço pago para ler as fontes públicas (PNCP, INMET, ANEEL, ONS, IBGE).

## 1. No seu computador (mais simples)

Requisito: Python 3.11 ou mais novo.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt -r requirements-analise.txt
cp .env.example .env
python -m robo_genbess site
```

Abra `http://127.0.0.1:8080`. Se a porta estiver ocupada, rode `python -m robo_genbess site --porta 8090`.

Na primeira vez, a página usa a semente que vem no projeto (`robo_genbess/pagina/semente.json`) e a primeira rodada busca os dados públicos em segundo plano. As próximas rodadas acontecem aos 5 minutos de cada hora. Para forçar uma rodada ao ligar, use `PAGINA_ATUALIZAR_AO_INICIAR=1`.

Sem internet, a página continua abrindo com a semente ou com os últimos dados guardados; o `/api/status` mostra o erro da última tentativa.

### Senha do painel

Para aprovar ou recusar anúncios em `/robo`, e para disparar atualização manual de outra máquina, defina uma senha forte em `PAINEL_SENHA` no `.env`. A leitura da página não precisa de senha. Sem `PAINEL_SENHA`, o disparo manual só funciona a partir do próprio computador (loopback).

## 2. Acessar de outros aparelhos da mesma rede

No `.env` (ou no comando) use:

```
PAINEL_HOST=0.0.0.0
PAINEL_PORTA=8080
```

Libere a porta no firewall do computador (no Windows, permita Python em redes privadas) e abra `http://IP-DO-COMPUTADOR:8080` no celular ou em outro PC. Na rede local não há HTTPS; use só em rede confiável. Para exposição na internet, prefira HTTPS (item 3).

## 3. Na nuvem com contêiner (VPS, Render, Railway, Fly.io etc.)

O projeto inclui `Dockerfile` e `docker-compose.yml`. Para testar localmente:

```bash
docker compose up --build
```

Variáveis importantes no painel do provedor:

| Nome | Valor |
|---|---|
| `PAINEL_HOST` | `0.0.0.0` |
| `PAINEL_PORTA` | a porta que o provedor esperar (muitas vezes `8080`) |
| `PAINEL_SENHA` | senha forte para aprovar anúncios e atualizar manualmente |
| `PAGINA_INTERVALO_MIN` | `60` (padrão) |
| `PAGINA_ATUALIZAR_AO_INICIAR` | `1` para rodar uma atualização já na subida |

Guarde `dados/` num volume persistente (no `docker-compose.yml` já existe um volume) para conservar o banco do robô, o histórico do PNCP e o acúmulo do clima. Sem volume, os dados públicos são recalculados na subida e o banco do robô começa vazio.

Para provisionar, o provedor vai pedir uma conta e, conforme o caso, um token de API ou acesso SSH. Essas credenciais são suas e não ficam no projeto.

### VPS Ubuntu com HTTPS e senha

Siga [SERVIDOR.md](SERVIDOR.md). O serviço usa `python -m robo_genbess site`; o instalador já instala as duas listas de requisitos.

## 4. GitHub Pages (página estática, sem servidor)

O fluxo `.github/workflows/publicar-pagina.yml` recalcula os dados de hora em hora e publica a página e o `dados.json` no GitHub Pages. Endereço publicado atual: **https://rehwagen.github.io/genbess-painel/** (repositório `Rehwagen/genbess-painel`). É a opção mais barata, mas:

- o repositório precisa ser público (ou a conta ter plano que permita Pages em repositório privado);
- a página fica somente para leitura: aprovar/recusar anúncios e o ciclo ao vivo do robô continuam dependendo de um servidor com `/robo`.

Ative em **Settings → Pages → Build and deployment → GitHub Actions**. O agendamento do GitHub Actions é de hora em hora, mas pode atrasar alguns minutos em horários de pico.

## 5. Horários, logs e atualização manual

| O que | Onde |
|---|---|
| Última atualização, próxima e erros | `GET /api/status` |
| Forçar atualização (loopback ou com senha) | `POST /api/atualizar` |
| Log das rodadas | `dados/pagina/atualizacao.log` |
| Dados servidos | `dados/pagina/dados.json` |

```bash
# no próprio computador/servidor, sem senha configurada
curl -X POST http://127.0.0.1:8080/api/atualizar
# de outra máquina, com a senha do painel
curl -X POST https://seu-endereco/api/atualizar -H "X-Senha-Painel: SUA_SENHA"
```

Não há duas rodadas ao mesmo tempo: se uma estiver em andamento, o pedido manual responde `409`. O arquivo de dados é trocado de uma vez (gravação atômica), então a página nunca lê um JSON pela metade.

Variáveis da atualização (opcionais):

| Nome | Para que serve |
|---|---|
| `PAGINA_INTERVALO_MIN` | intervalo em minutos; padrão `60` (aos 5 min de cada hora) |
| `PAGINA_LIMITE_PNCP` | segundos máximos para a leitura do PNCP por rodada; padrão `180` |
| `PAGINA_PREENCHER` | `0` desliga a leitura de um mês antigo do PNCP por rodada |
| `PAGINA_ANEEL` | `1` confere publicações novas da ANEEL (recomendado uma vez por dia/semana, não a cada hora) |
| `PAGINA_SEM_REDE` | `1` recalcula só com o que já está guardado |
| `PAGINA_TIMEOUT_MIN` | tempo máximo de uma rodada; padrão `45` |
| `ROBO_CLIQUES_CSV` | caminho de um relatório de locais do Google Ads para ativar a aba de cliques |

## 6. Segurança e privacidade

- O `.env` nunca deve ser versionado nem enviado por mensagem; o `.gitignore` já o bloqueia.
- Sem `PAINEL_SENHA`, qualquer pessoa que alcance `/robo` na internet consegue ler o painel e os endpoints de decisão ficam bloqueados, mas o ideal em nuvem é definir a senha e colocar HTTPS na frente.
- Se o site da GenBess for avisar cliques em `/api/clique`, exponha só esse caminho ou mantenha o painel protegido; o aviso de clique foi feito para ser público.
- A página não grava IP de visitante. O robô guarda apenas o código anonimizado do IP e o apaga depois do prazo configurado (LGPD).
- Fontes públicas podem ficar fora do ar. Nesse caso a última versão boa continua no ar e o aviso aparece em `/api/status` e na linha de atualização da página.
