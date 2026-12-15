# Como deixar o robô rodando o tempo todo num servidor

Tempo estimado: cerca de 1 hora, uma única vez. Você vai copiar e colar
comandos, sem precisar programar.

No fim você terá:
- o robô rodando 24 horas por dia, que volta sozinho se o servidor reiniciar;
- a página de inteligência comercial e o painel do robô num endereço com cadeado (HTTPS),
  por exemplo `https://robo.genbess.com.br`, protegidos por usuário e senha;
- o endereço que o site usa para avisar os cliques;
- uma cópia de segurança diária dos dados.

## 1. Contratar o servidor

Qualquer provedor serve. Escolha **Ubuntu 24.04** e o plano mais simples
(1 processador e 1 a 2 GB de memória já bastam). Exemplos: Hetzner, DigitalOcean,
Vultr, AWS Lightsail, Magalu Cloud ou Locaweb. Confira o preço atual no site de cada um.

Prefira um servidor no Brasil ou nos EUA, e ative o backup do próprio provedor, se houver.

Ao criar, o provedor mostra o **endereço IP** do servidor (ex.: `203.0.113.10`).
Anote esse número. Para entrar, use a opção de **chave SSH** se o provedor oferecer;
se for por senha, escolha uma senha forte.

## 2. Criar o endereço (domínio)

No painel onde está o domínio da GenBess (Registro.br, Cloudflare, etc.), crie um registro:

| Tipo | Nome | Valor |
|---|---|---|
| A | `robo` | o IP do servidor |

Assim o robô fica em `robo.genbess.com.br` (ou no domínio que vocês usam). Pode levar
alguns minutos para começar a funcionar.

## 3. Entrar no servidor e baixar o código

No Windows, abra o **PowerShell**; no Mac, o **Terminal**. Digite (trocando o IP):

```bash
ssh root@203.0.113.10
```

O repositório é privado, então o servidor precisa de uma "chave de leitura":

```bash
ssh-keygen -t ed25519 -N "" -f ~/.ssh/id_ed25519
cat ~/.ssh/id_ed25519.pub
```

Copie a linha que aparecer. No GitHub, abra o repositório → **Settings** →
**Deploy keys** → **Add deploy key**, cole a linha, dê o nome "servidor do robô" e
**deixe desmarcado** "Allow write access" (o servidor só lê). Depois:

```bash
apt-get update -y && apt-get install -y git
git clone git@github.com:Genbess/Inteligencia-Comercial-Genbess.git /opt/robo-genbess
```

(Responda `yes` se perguntar se confia no github.com.)

## 4. Rodar o instalador

Troque o endereço pelo que você criou no passo 2:

```bash
bash /opt/robo-genbess/deploy/instalar.sh robo.genbess.com.br
```

Ele instala tudo, cria o arquivo de senhas, liga o firewall (deixa abertos só o
acesso remoto e o HTTPS) e programa a cópia de segurança diária.

## 5. Preencher as senhas

```bash
nano /opt/robo-genbess/.env
```

Preencha as chaves novas (veja `docs/CONFIGURACAO.md`). Para salvar: `Ctrl+O`, `Enter`, `Ctrl+X`.
O `ROBO_SAL_IP` já foi preenchido sozinho; **não troque**.

As senhas ficam só neste arquivo, que apenas o usuário do robô consegue ler.
Guarde uma cópia delas no seu gerenciador de senhas.

## 6. Criar a senha do painel

```bash
caddy hash-password
```

Digite a senha que você quer usar no painel (duas vezes). Copie o texto que aparecer
(começa com `$2a$`) e cole no lugar de `SENHA_CRIPTOGRAFADA`:

```bash
nano /etc/caddy/Caddyfile
```

O usuário do painel é `genbess`.

## 7. Ligar

```bash
systemctl restart caddy
systemctl start robo-genbess
systemctl status robo-genbess --no-pager
```

Se aparecer **active (running)** em verde, está funcionando. Abra
`https://robo.genbess.com.br` no navegador, entre com `genbess` e a senha do passo 6.

Na primeira hora o painel fica vazio: o robô roda o primeiro ciclo e vai enchendo
conforme os cliques chegam.

## 8. Ligar o site ao robô

No arquivo `site/rastreio.js`, troque o endereço por:

```
https://robo.genbess.com.br/api/clique
```

e coloque o script em todas as páginas do site. Configure também o "Sufixo do URL final"
no Google Ads (veja `docs/CONFIGURACAO.md`, item 4).

## Comandos do dia a dia

| Para quê | Comando |
|---|---|
| Ver se está rodando | `systemctl status robo-genbess --no-pager` |
| Ver o que o robô fez nos últimos minutos | `journalctl -u robo-genbess -n 50 --no-pager` |
| Reiniciar depois de mudar o `.env` | `systemctl restart robo-genbess` |
| Atualizar para a versão nova do código | `cd /opt/robo-genbess && git pull && .venv/bin/pip install -r requirements.txt && chown -R robo:robo . && systemctl restart robo-genbess` |
| Ver as cópias de segurança | `ls /opt/robo-genbess/dados/backup` |

## Segurança

- Só o endereço `/api/clique` fica aberto ao público, porque o site precisa dele.
  Ele só recebe avisos de clique e não mostra nada.
- O painel inteiro pede usuário e senha, e aprovar ou recusar anúncios pede também a
  senha do painel (`PAINEL_SENHA`).
- O robô roda com um usuário próprio, sem poder de administrador.
- Mantenha o servidor atualizado: uma vez por mês, rode `apt-get update && apt-get upgrade -y`.
