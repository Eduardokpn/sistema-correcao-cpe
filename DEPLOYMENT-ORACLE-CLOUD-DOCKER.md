# Deployment no Oracle Cloud Free Tier com Docker Compose

Este guia é a versão Docker do deploy do projeto. Ele mantém a configuração anterior em [DEPLOYMENT-ORACLE-CLOUD.md](DEPLOYMENT-ORACLE-CLOUD.md) intacta e oferece uma alternativa mais simples e robusta para Oracle Cloud.

## Quando usar esta abordagem

Use esta opção quando você quiser:

- evitar `systemd` e `venv` separados em `/home`
- rodar o backend em container isolado
- manter o deploy mais previsível e fácil de reiniciar
- reduzir problemas de SELinux, permissões e dependências do host

## Visão geral da arquitetura

- `api` → container do backend FastAPI
- banco → o PostgreSQL do corujao (serviço `atenadados`, schema `atenadados`),
  alcançado pela rede `cpe-proxy`; o corujao precisa estar rodando
- `grading-files` → volume com os arquivos de cada correção (planilha bruta e
  folhas marcadas)
- proxy reverso (Caddy, no repositório `deploy-servidor`) → publica a API em
  `/correcao-simulado/api/` pela rede `cpe-proxy`

A interface é a aba **Correção de Provas** da carteirinha_virtual (hospedada na
Vercel), que chama a API pelo navegador. Por isso a origem da carteirinha
precisa estar em `CPE_CORS_ORIGINS` (ver a Parte 5). O antigo front Streamlit
foi removido.

A estrutura fica assim:

- API publicada pelo proxy reverso em `https://DOMINIO/correcao-simulado/api/`
- dados no banco do corujao (alunos, simulados, resultados e respostas)

---

## Parte 1: Criar a instância Oracle Cloud

### 1. Criar a VM

1. Acesse o [Oracle Cloud Console](https://cloud.oracle.com)
2. Vá em **Compute** → **Instances**
3. Clique em **Create instance**
4. Configure:
   - **Name**: `correcao-cpe-docker`
   - **Image**: `Ubuntu 22.04` ou `Ubuntu 24.04` (recomendado)
   - **Shape**: `VM.Standard.E4.Flex` ou `VM.Standard.E3.Flex`
   - **OCPUs**: 1
   - **Memory**: 6 GB
   - **Networking**: VCN com IP público
   - **SSH keys**: gere ou carregue uma chave pública

### 2. Liberar as portas no firewall da instância

No painel da instância, acesse o **VCN** e depois a **Security List** padrão.

Adicione as regras de entrada:

- `SSH`:
  - TCP
  - 22
  - origem: `0.0.0.0/0`

- `HTTP`:
  - TCP
  - 80
  - origem: `0.0.0.0/0`

- `HTTPS` (opcional, se você for usar TLS):
  - TCP
  - 443
  - origem: `0.0.0.0/0`

---

## Parte 2: Conectar na VM

```bash
ssh -i ~/.ssh/oracle.pem ubuntu@PUBLIC_IP
```

Exemplo:

```bash
ssh -i ~/.ssh/oracle.pem ubuntu@150.136.123.456
```

---

## Parte 3: Instalar Docker no Ubuntu Server

Atualize o sistema:

```bash
sudo apt update && sudo apt upgrade -y
```

Instale os pacotes necessários:

```bash
sudo apt install -y ca-certificates curl gnupg lsb-release
```

Adicione a chave GPG oficial do Docker:

```bash
sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
sudo chmod a+r /etc/apt/keyrings/docker.gpg
```

Adicione o repositório do Docker:

```bash
echo \
  "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu \
  $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | \
  sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
```

Instale o Docker Engine e o plugin do Compose:

```bash
sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
```

Ative e inicie o serviço:

```bash
sudo systemctl enable --now docker
sudo systemctl status docker
```

Adicione seu usuário ao grupo `docker`:

```bash
sudo usermod -aG docker $USER
newgrp docker
```

Confirme:

```bash
docker --version
docker compose version
```

---

## Parte 4: Clonar o projeto

```bash
cd ~
git clone https://github.com/seu-usuario/sistema-correcao-cpe.git
cd sistema-correcao-cpe
```

Se o repositório já estiver no ambiente local, pode simplesmente entrar na pasta raiz do projeto.

---

## Parte 5: Subir o ambiente com Docker Compose

O banco é o do corujao: suba-o antes (no repositório do corujao,
`docker compose up -d --build`, sem o `compose.local.yaml`, para ele ficar na
rede `cpe-proxy`).

Na raiz deste projeto, crie o `.env` a partir do modelo e preencha:

```bash
cp .env.example .env
nano .env
```

- `DB_NAME`, `DB_APP_USER`, `DB_APP_PASSWORD`: **os mesmos valores do `.env`
  do corujao** (o usuário é o da aplicação, `atenadados_app`, nunca o admin).
- `CPE_CORS_ORIGINS`: a origem da carteirinha (várias origens separadas por
  vírgula, sem barra no final), por exemplo `https://URL-DA-CARTEIRINHA.vercel.app`.
  Sem ela, só `http://localhost:5173` é liberado e a aba Correção de Provas em
  produção não consegue falar com a API.

O `.env` guarda a senha do banco e não vai para o git.

Depois, execute:

```bash
docker compose up -d --build
```

Isso vai construir e iniciar o backend FastAPI.

Ao iniciar, o container roda `python -m db.check`: espera o banco do corujao
aceitar conexões e confere se as tabelas existem. Se algo estiver errado (uma
variável faltando, senha errada, corujao parado), o container para e
`docker compose logs api` mostra o motivo. As tabelas são do corujao; este
projeto não cria nem migra nada.

Cada imagem carrega o próprio código: depois de um `git pull`, é o `--build` que
leva o código novo para os containers.

Verifique os containers:

```bash
docker compose ps
```

Verifique os logs:

```bash
docker compose logs -f
```

Se quiser ver só o backend:

```bash
docker compose logs -f api
```

---

## Parte 6: Testar o deploy

### API

A API não é publicada no host, então o teste roda dentro do container:

```bash
docker compose exec api python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8001/health').read().decode())"
```

Resposta esperada:

```json
{"status":"ok"}
```

### Pelo proxy reverso

```bash
curl https://DOMINIO/correcao-simulado/api/health
```

### CORS

A resposta precisa trazer `access-control-allow-origin` com a origem da
carteirinha:

```bash
curl -si -H "Origin: https://URL-DA-CARTEIRINHA.vercel.app" https://DOMINIO/correcao-simulado/api/health | grep -i access-control
```

---

## Parte 7: Estrutura importante do projeto

Os arquivos relevantes já foram criados para a abordagem Docker:

- [docker-compose.yml](docker-compose.yml)
- [nginx-DEPRECATED.conf](nginx-DEPRECATED.conf) — não é mais usado; o proxy reverso do servidor acessa os containers pela rede `cpe-proxy`
- [back/Dockerfile](back/Dockerfile)
- [back/.dockerignore](back/.dockerignore)
- [back/docker-entrypoint.sh](back/docker-entrypoint.sh) — confere o banco do corujao antes de subir a API
- [.env.example](.env.example) — modelo do `.env` (banco e CORS)
- [docker-compose.dev.yml](docker-compose.dev.yml) — só para desenvolvimento (código montado do checkout, com reload)

Esses arquivos já deixam o projeto pronto para rodar em Docker sem depender de `systemd`.

---

## Parte 8: Reiniciar, atualizar e manter

### Reiniciar tudo

```bash
docker compose restart
```

### Atualizar o código

```bash
git pull

docker compose up -d --build
```

### Ver logs

```bash
docker compose logs -f --tail=200
```

### Parar tudo

```bash
docker compose down
```

### Remover volumes persistentes (cuidado)

```bash
docker compose down -v
```

---

## Parte 9: Dados e arquivos

Os dados (simulados, questões, resultados e respostas) ficam no banco do
corujao: o backup dele cobre a correção também.

Os arquivos de cada correção ficam no volume `grading-files`, montado em
`/var/lib/cpe`:

```text
/var/lib/cpe/gradings/<id do simulado>/   # ResultsByQuestion.csv e folhas marcadas (CPE_ARTIFACTS_DIR)
```

> Versões anteriores guardavam um banco SQLite próprio no volume `sqlite-data`.
> Ele não é mais usado nem apagado; para liberar o espaço, confira o nome com
> `docker volume ls` e remova com `docker volume rm`.

---

## Parte 10: HTTPS / SSL (opcional)

Se você quiser expor a aplicação com HTTPS, há duas opções boas:

### Opção A — Cloudflare + SSL externo

- use o Cloudflare DNS para apontar o domínio
- deixe o Cloudflare fazer o TLS
- mantenha o app atrás do proxy no port 80

### Opção B — Certbot no host, com Nginx externo

Se preferir terminar TLS no host em vez do container, publique a porta 8001 da API só em `127.0.0.1` e configure um Nginx no host como proxy reverso para ela.

Mas para deploy simples e rápido em Oracle Cloud, a abordagem recomendada é:

- manter o Docker Compose
- deixar o Nginx dentro do container
- usar Cloudflare ou um load balancer com TLS

---

## Troubleshooting

### `docker: permission denied while trying to connect to the Docker daemon socket`

```bash
sudo usermod -aG docker $USER
newgrp docker
```

### Container não sobe

```bash
docker compose logs -f
```

### Porta 80/443 não acessível

Verifique a Security List da VM e confirme que o VCN está liberando as portas.

### API não responde

```bash
docker compose logs -f api
```

### O container da API reinicia sem parar

Veja `docker compose logs api`. As mensagens de `[db.check]` dizem o problema:
variável `DB_*` faltando no `.env`, senha diferente da do corujao, ou o banco
inacessível (o corujao está rodando e na rede `cpe-proxy`?).

### A aba Correção de Provas não carrega os dados

Abra o console do navegador. Um erro de CORS significa que a origem da
carteirinha não está em `CPE_CORS_ORIGINS`: corrija o `.env` e rode
`docker compose up -d`.

---

## Vantagens desta abordagem em relação ao systemd

- menos problemas com SELinux
- menos risco de venv e permissões quebradas em `/home`
- processo de deploy mais repetível
- atualização fácil via `git pull` + `docker compose up -d --build`

---

## Recomendação final

Para Oracle Cloud Free Tier, a opção mais simples e estável é:

- VM Oracle Linux
- Docker + Docker Compose
- Caddy (repositório `deploy-servidor`) como proxy reverso
- banco PostgreSQL do corujao

Essa abordagem costuma ser bem mais confiável do que manter dois `systemd` separados e lidar com venvs e SELinux.

> Esta guia é a alternativa Docker da versão anterior em [DEPLOYMENT-ORACLE-CLOUD.md](DEPLOYMENT-ORACLE-CLOUD.md). Ambas podem coexistir: a antiga serve como referência de systemd, e esta serve como caminho recomendado para deploy moderno em containers.
