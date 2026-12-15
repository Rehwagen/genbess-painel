# Modo análise (sem anúncios)

O robô mapeia onde está a demanda por geradores em Minas Gerais, Espírito Santo, Mato Grosso e
Mato Grosso do Sul usando só dados públicos. No mapa, um seletor escolhe o estado e mostra todas
as regiões e todas as cidades dele.
Não usa o Google Ads e não gasta nada com anúncios.

## O que roda toda manhã

Uma tarefa agendada no Claude Code (na nuvem) executa, nesta ordem:

```bash
pip install -r requirements-analise.txt
python -m robo_genbess.analise recentes  --historico H   # compras públicas dos últimos 10 dias (PNCP)
python -m robo_genbess.analise preencher --historico H   # completa um mês antigo do histórico
python -m robo_genbess.analise calcular  --historico H --saida dados/analise [--cliques locais.csv]   # recálculo
```

`H` é o histórico de compras públicas. Ele fica guardado junto com o painel, para a rodada
seguinte continuar de onde parou. Depois a tarefa envia as tabelas de `dados/analise/` para o painel.

## Clima e falta de luz (de hora em hora)

```bash
python -m robo_genbess.analise.aneel_dec atualizar   # baixa a falta de luz da ANEEL só quando há publicação nova
python -m robo_genbess.analise clima --historico H --saida dados/analise --historico-clima HC
```

O passo `clima` lê os alertas do INMET (ativos e já emitidos para os próximos dias) e a previsão de 5 dias da maior
cidade de cada região, cruza com a parte da demanda de cada região e com a falta de luz típica do mês e grava
`clima_regioes`, `clima_alertas`, `clima_previsao` e `clima_historico`. Cada região recebe um índice e um nível
(Reforçar já, Atenção ou Normal), uma sugestão para os anúncios e palavras-chave. `HC` acumula o que o robô viu em
cada rodada (o pior índice do dia por região e cada alerta uma vez), para cruzar depois com cliques e pedidos.
O robô não mexe nos anúncios: só sugere. A conta está explicada no início de `robo_genbess/analise/clima.py`.

```
python -m robo_genbess.analise energia --historico H --saida dados/analise
```

O passo `energia` mostra o aumento da demanda de energia em todas as regiões e grava `energia_regioes`,
`energia_cidades`, `energia_estado` e `energia_mensal`. O aumento estimado do consumo de cada região (% ao ano) é o
crescimento dos consumidores ligados na região em 12 meses (ANEEL, consumidores de cada conjunto elétrico) mais a
variação do consumo por consumidor no estado (ANEEL SAMP, energia consumida por classe, incluindo quem tem energia
solar). A rede de cada região (ANEEL INDGER, carregamento dos alimentadores) fica "No limite" quando 15% ou mais dos
alimentadores passam de 80% da capacidade. A carga diária do ONS (Sudeste/Centro-Oeste) mostra o momento.
Os arquivos da ANEEL só são baixados quando há publicação nova (`base/energia.json`); para gravar uma base nova no
repositório: `python -m robo_genbess.analise.energia atualizar` e commit de `base/<UF>/energia_*.csv.gz`.

A falta de luz vai de 2024 a 2026 (até o último mês publicado pela ANEEL) com previsão de 2027, por mês e por
região (`dec_regioes`, com a variação ano a ano: subiu ou caiu).

## Fontes

| Dado | Fonte | Atualiza |
|---|---|---|
| Compras públicas com gerador, QTA, subestação | PNCP (pregões e dispensas de órgãos de MG) | todo dia |
| Cliques por cidade (2024 a 2026) | relatório de locais exportado da conta do Google Ads | quando a pessoa envia um novo |
| Empregos por setor em 2024 | IBGE CEMPRE (fixos em `robo_genbess/analise/base/`) | uma vez por ano |
| Falta de luz mês a mês (DEC 2024 a 2026) | ANEEL (base em `robo_genbess/analise/base/`, atualizada pela rodada quando a ANEEL publica) | todo mês |
| Energia solar dos últimos 12 meses, DEC/FEC anual por conjunto | ANEEL (fixos em `robo_genbess/analise/base/`) | uma vez por ano |
| Alertas e previsão do tempo | INMET (apiprevmet3.inmet.gov.br) | toda rodada |

Só entram dados de 2024 em diante. A projeção de 2027 aplica ao último ano de cliques de cada cidade a variação
média dos anos anteriores, limitada entre -50% e +100% (`robo_genbess/analise/cliques.py`).

## Como enviar os cliques por cidade (sem token)

No Google Ads: *Campanhas → Insights e relatórios → Onde os anúncios foram mostrados*, visão *Local do usuário*
por cidade, de 01/01/2024 até hoje, com a coluna de ano (segmentar por ano) se possível, e baixar em CSV.
O robô entende o arquivo em português ou inglês e ignora cidades de outros estados.

O cálculo da demanda está explicado no início de `robo_genbess/analise/demanda.py`.
O modelo da página do painel está em `robo_genbess/analise/painel.html`. A versão publicada pela aplicação é `robo_genbess/pagina/index.html`, servida por `python -m robo_genbess site`; nela o PNCP, o clima e a energia são atualizados de hora em hora (veja [HOSPEDAGEM.md](HOSPEDAGEM.md)).

## Estados

Cada estado tem a sua base fixa em `robo_genbess/analise/base/<UF>/` (municípios, PIB, empregos por setor,
energia solar, falta de luz e contornos). Para incluir um estado novo ou atualizar os números uma vez por ano:

```bash
pip install pyarrow
# baixe da ANEEL (dados abertos) empreendimento-geracao-distribuida.parquet -> PASTA/gd.parquet
# e indicadores-continuidade-coletivos-2020-2029.parquet -> PASTA/cont.parquet
python -m robo_genbess.analise.base_estados PR SC --aneel PASTA
```

Depois acrescente a sigla em `ESTADOS` (`robo_genbess/analise/__main__.py`) ou passe `--ufs` nos comandos.
As partes (%) somam 100% dentro de cada estado. Fora de MG, as regiões são as regiões intermediárias do IBGE.
As compras públicas de cada estado entram aos poucos: cada rodada lê os últimos 10 dias dos estados lidos há
mais tempo e um pedaço do histórico; um mês grande demais continua na rodada seguinte, da página onde parou.
