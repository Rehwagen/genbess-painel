# Como configurar o robô (passo a passo)

Este guia é para quem não programa. Ele explica onde conseguir cada senha/chave
e onde guardar cada uma com segurança.

## Regra de ouro: senhas nunca vão para o GitHub

- Todas as senhas e chaves ficam num arquivo chamado `.env`, no computador ou
  servidor onde o robô roda. Esse arquivo já está bloqueado para não subir ao GitHub.
- Para criar o `.env`, copie o arquivo `.env.example` com o nome `.env` e preencha.
- Nunca cole senhas no chat, em e-mail, no WhatsApp ou em documentos compartilhados.
- Se o robô rodar num servidor na nuvem, use a área de "variáveis de ambiente" ou
  "secrets" do próprio servidor, com os mesmos nomes do `.env.example`.
- Guarde uma cópia das chaves num gerenciador de senhas (ex.: Bitwarden, 1Password).

## 1. Trocar as chaves que foram expostas (fazer primeiro)

As chaves antigas apareceram em conversas e devem ser consideradas vazadas.

**Claude API**
1. Entre em https://console.anthropic.com → *API Keys*.
2. Apague (*Delete*) todas as chaves antigas.
3. Crie uma chave nova, copie e cole no `.env` em `ANTHROPIC_API_KEY=`.
4. Em *Billing → Limits*, coloque um limite de gasto mensal (ex.: US$ 50) por segurança.

**Segredo do OAuth do Google (client secret)**
1. Entre em https://console.cloud.google.com → *APIs e serviços* → *Credenciais*.
2. Abra o cliente OAuth usado para o Google Ads.
3. Clique em *Adicionar secret* (ou *Reset secret*), copie o novo e **desative/apague o antigo**.
4. Cole no `.env` em `GOOGLE_ADS_CLIENT_SECRET=` e o ID do cliente em `GOOGLE_ADS_CLIENT_ID=`.

**Token de desenvolvedor do Google Ads**
- Fica em Google Ads (conta MCC 671-264-4015) → *Ferramentas* → *Central da API*.
- Ainda aguarda aprovação do Google. Se ele também foi exposto, use *Redefinir token*
  na mesma tela. Depois cole no `.env` em `GOOGLE_ADS_DEVELOPER_TOKEN=`.

**Refresh token (autorização da conta)**
- Gerado uma vez, depois que o client ID/secret novos existirem, com o script oficial
  `generate_user_credentials.py` da biblioteca `google-ads` (escopo
  `https://www.googleapis.com/auth/adwords`). Faça login com um usuário que tenha
  acesso à conta. Cole o resultado em `GOOGLE_ADS_REFRESH_TOKEN=`.
- Para o robô, basta acesso de **leitura** (perfil "Somente leitura" na conta).

## 2. Outras configurações do `.env`

| Nome | O que colocar |
|---|---|
| `ROBO_MODO` | Deixe `observar`. A versão 1 não aceita outro valor. |
| `GOOGLE_ADS_LOGIN_CUSTOMER_ID` | `671-264-4015` (MCC) |
| `GOOGLE_ADS_CUSTOMER_ID` | `326-813-4533` (conta GenBess) |
| `PAINEL_SENHA` | Uma senha forte só para aprovar/recusar anúncios no painel |
| `ROBO_SAL_IP` | Um texto aleatório longo (gere com o comando no `.env.example`). Não troque depois, senão a contagem de IPs repetidos recomeça |
| `ROBO_DIAS_RETENCAO_IP` | Por quantos dias o código do IP fica guardado (padrão 30) |

## 3. Instalar e ligar

Precisa do Python 3.11 ou mais novo.

```bash
pip install -r requirements.txt -r requirements-analise.txt
python -m robo_genbess site      # abre a página e o robô; atualiza os dados de hora em hora
```

Abra http://127.0.0.1:8080 no navegador. A página principal fica em `/` e o painel do robô em `/robo`. Para ver o robô com dados de demonstração, rode `python -m robo_genbess demo` uma vez (os dados ficam marcados como demonstração no painel).

Outros comandos úteis:

```bash
python -m robo_genbess ciclo --semanal   # roda um ciclo agora, com a revisão semanal
python -m robo_genbess verba 4           # divisão da verba de abril
python -m robo_genbess negativas         # listas de palavras negativas por campanha
```

Antes de usar dados reais, apague o arquivo `dados/robo.db` para tirar os dados de demonstração. O comando `python -m robo_genbess painel` continua existindo para abrir só o painel antigo do robô.

## 4. Ligar o site ao robô (cliques em tempo real)

O Google Ads entrega os dados com algumas horas de atraso. Para o gatilho de 3 a 5
cliques funcionar na hora, o site avisa o robô a cada visita vinda de anúncio.

1. No Google Ads, em *Configurações da conta* → *Opções de URL de conta* →
   *Sufixo do URL final*, coloque:
   `gb_termo={keyword}&gb_loc={loc_physical_ms}&gb_camp={campaignid}`
2. Coloque o arquivo `site/rastreio.js` em todas as páginas do site, trocando
   `ENDERECO_DO_ROBO` pelo endereço público do robô.
3. Baixe a tabela de localizações do Google em
   https://developers.google.com/google-ads/api/data/geotargets e rode
   `python -m robo_genbess importar-geo arquivo.csv` para o robô reconhecer as cidades de MG.
4. Atualize a política de privacidade do site dizendo que IPs são usados, de forma
   anonimizada e por pouco tempo, para proteção contra fraude de cliques (LGPD).

Para o site conseguir falar com o robô, o painel precisa estar num servidor com
endereço público e HTTPS. O passo a passo completo está em [SERVIDOR.md](SERVIDOR.md). Nessa hora, troque
`PAINEL_HOST` para `0.0.0.0` e coloque o robô atrás de um proxy com HTTPS e login (ex.: Cloudflare Access), deixando aberto ao público só o endereço `/api/clique`.

## 5. O que esta versão faz e não faz

Faz: coleta, varredura antifraude, gatilho adaptativo de 3 a 5 cliques, anúncios
escritos pelo Claude para aprovação, sugestões de palavras negativas, regra de
crescimento/retração, conta da verba (R$ 30 mil, locação fixa em R$ 2 mil), painel.

Não faz (por segurança, nesta fase): não muda lance, verba, anúncio, campanha
nem palavra negativa no Google Ads. Tudo o que ele faria aparece no painel em
"O que o robô faria", para você conferir antes de darmos essa permissão.

Pontos que ainda dependem de liberação:
- Consultas ao Google Ads: dependem do token de desenvolvedor aprovado.
  As consultas foram escritas pela documentação oficial e serão conferidas no primeiro uso real.
- Excluir IP no Google Ads exige o IP verdadeiro, mas o robô só guarda o código
  anonimizado. Quando a exclusão automática for ligada (fase 4), vamos definir com
  você como guardar o IP por poucas horas, de forma segura.
- Fontes públicas (Google Trends, ANEEL, ONS, INMET, CNPJ, CAGED, PNCP etc.) entram nas próximas versões.
- Aviso de anúncio por WhatsApp/e-mail: nesta versão a aprovação é feita no painel.
