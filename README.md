# Inteligência Comercial GenBess

Página web de inteligência comercial (demanda por região, energia, falta de luz, clima e prioridade de verba) e robô de tráfego pago em **modo observar**.

**Página publicada:** https://rehwagen.github.io/genbess-painel/ (somente leitura; atualizada de hora em hora pelo GitHub Actions). O painel completo do robô, com aprovação de anúncios, roda no servidor local em `/robo`.

## O que está no ar

- **Página principal** (`/`): a página original do Claude, agora servida pela aplicação, com as abas Demanda, Onde investir, Energia, Falta de luz, Clima, Robô de tráfego e Outras fontes.
- **Tabelas classificáveis:** clique no título de qualquer coluna para ordenar (crescente → decrescente → ordem original). O indicador ↕/▲/▼ mostra a ordenação ativa; também funciona pelo teclado (Tab e Enter/Espaço).
- **Atualização automática a cada 1 hora** (aos 5 minutos de cada hora): PNCP, INMET (alertas e previsão), ONS, demanda, notas de prioridade e verba sugerida. A página busca os dados novos sozinha, sem recarregar.
- **Painel do robô** (`/robo`): aprovação de anúncios, recomendações, conexões e o ciclo do robô. Aprovar ou recusar exige a senha do painel (`PAINEL_SENHA`).
- **Segurança:** nada no Google Ads é alterado. A página apenas lê fontes públicas e o banco local; o site não recebe senhas nem chaves.

## Rodar no seu computador

Pré-requisito: Python 3.11 ou mais novo. No Windows, se o comando `python` for antigo, use `py -3.12` no lugar.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt -r requirements-analise.txt
cp .env.example .env      # opcional para só ler a página; necessário para aprovar anúncios
python -m robo_genbess site
```

Abra **http://127.0.0.1:8080**. Se a porta estiver ocupada, use `python -m robo_genbess site --porta 8090`.

Na primeira vez, a página já aparece com a semente que acompanha o projeto e a primeira rodada busca os dados públicos. A partir daí, uma nova rodada roda a cada hora. Para forçar uma atualização agora:

```bash
python -m robo_genbess.pagina atualizar
# ou, com o servidor no ar (de outra máquina, com a senha do painel):
curl -X POST http://127.0.0.1:8080/api/atualizar -H "X-Senha-Painel: SUA_SENHA"
```

Em `http://127.0.0.1:8080/api/status` ficam o último sucesso, o erro da última rodada, o horário da próxima atualização e se há uma rodada em andamento.

## O que cada aba mostra

| Aba | Conteúdo |
|---|---|
| Demanda | Mapa por município, participação por região, falta de luz mês a mês, cidades, serviços, compras públicas e cliques do Google Ads (quando o relatório é enviado). |
| Onde investir | Nota de 0 a 100 por região, calendário de verba, ação sugerida, previsão para 2027 e melhores regiões por produto. |
| Energia | Crescimento do consumo por região (ANEEL), situação da rede e cidades que mais ganharam consumidores. |
| Falta de luz | Horas sem luz por consumidor (DEC) por região, com variação ano a ano e previsão para 2027. |
| Clima | Alertas ativos e previsão de 5 dias do INMET, risco por região, sugestões e palavras-chave. É a parte que mais muda de uma hora para outra. |
| Robô de tráfego | Cliques, verba, serviços, gatilho e anúncios escritos pelo Claude; o link para aprovar/recusar fica no painel `/robo`. |
| Outras fontes | Situação das fontes, método e observações. |

Os dados públicos (PNCP, INMET, ANEEL, ONS, IBGE) não precisam de credencial. Google Ads e Claude API são opcionais e só são usados pelo robô quando configurados no `.env`.

## Onde ficam os dados

- `dados/pagina/dados.json`: tudo o que a página mostra, gerado de forma atômica.
- `dados/pagina/status.json` e `atualizacao.log`: situação e histórico das rodadas.
- `dados/analise/`: tabelas parciais, histórico do PNCP e acúmulo do clima.
- `dados/robo.db`: banco do robô (cliques, anúncios, recomendações).
- `robo_genbess/pagina/semente.json`: cópia inicial para a página abrir mesmo antes da primeira rodada.

Não há dados de demonstração por padrão. Para começar do zero, apague `dados/robo.db`; os dados públicos são recalculados nas fontes.

## Hospedar na rede local ou na nuvem

Veja [docs/HOSPEDAGEM.md](docs/HOSPEDAGEM.md). Para servidor Ubuntu com HTTPS e senha, use [docs/SERVIDOR.md](docs/SERVIDOR.md). Para configurar as chaves, [docs/CONFIGURACAO.md](docs/CONFIGURACAO.md). O robô e as fontes estão descritos em [docs/ANALISE.md](docs/ANALISE.md).

## Testes

```bash
python -m pytest
```

## Estrutura

| Arquivo | O que faz |
|---|---|
| `robo_genbess/pagina/` | Página, servidor, agendador horário e contas de prioridade (`index.html`, `extra.js`, `servidor.py`, `atualizar.py`, `cruzamento.py`) |
| `robo_genbess/painel/` | Painel do robô e dados de cliques, anúncios e recomendações |
| `robo_genbess/painel/servidor.py` | Servidor do robô (embutido em `/robo`) |
| `robo_genbess/analise/` | Demanda, clima, energia, PNCP, DEC e exportação |
| `robo_genbess/catalogo.py` | Campanhas, verbas, regiões, cidades, palavras e sazonalidade do plano |
| `robo_genbess/antifraude.py` | Varredura antifraude e anonimização de IP (LGPD) |
| `robo_genbess/gatilho.py` | Gatilho adaptativo de 3 a 5 cliques |
| `robo_genbess/negativas.py` | Palavras negativas por campanha |
| `robo_genbess/crescimento.py` | Regra de crescimento e retração |
| `robo_genbess/orcamento.py` | Verba mensal, redistribuição por região e tetos |
| `robo_genbess/anuncios.py` | Anúncios pela Claude API e fila de aprovação |
| `robo_genbess/ciclo.py` | O ciclo de cada hora |
| `robo_genbess/fontes/` | Google Ads (só leitura), cliques do site e dados de demonstração |
| `site/rastreio.js` | Script para o site avisar o robô dos cliques |
| `deploy/` | Instalador do servidor, serviço que mantém o robô ligado e HTTPS com senha |
| `Dockerfile` / `docker-compose.yml` | Subir a aplicação em contêiner |
