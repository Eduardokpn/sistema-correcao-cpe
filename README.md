# sistema-correcao-cpe

Correção automática de provas por OMR (Optical Mark Recognition) e dashboards de
desempenho para professores. O sistema lê folhas de resposta escaneadas, corrige
contra o gabarito, guarda tudo em um banco de dados e mostra o desempenho por
aluno, turma, área e ao longo do tempo.

## Arquitetura

Três camadas, com fronteiras claras:

```
┌──────────────────┐  HTTP/JSON  ┌──────────────────────────────┐
│ carteirinha_     │ ──────────> │            back/             │
│ virtual (React)  │             │                              │
│ aba "Correção    │ <────────── │  api/     FastAPI (HTTP)     │
│ de Provas"       │  long rows  │  grading/ pipeline OMR +     │
└──────────────────┘             │           ingestão           │
                                 │  db/      SQLAlchemy + banco │
                                 │  omrchecker/  motor OMR      │
                                 └────────────────┬─────────────┘
                                                  │
                                           ┌──────┴───────┐
                                           │ PostgreSQL   │
                                           │ do corujao   │
                                           │ (schema      │
                                           │  atenadados) │
                                           └──────────────┘
``

- **Interface** — a aba **Correção de Provas** do painel da
  [carteirinha_virtual](https://github.com/brininha/carteirinha_virtual)
  (`src/correcao/`), visível só para os papéis `admin` e `admin_ped`. Não
  acessa o banco direto: fala com o backend pela API HTTP. Tem as seções
  Correção, Dashboard (desempenho por área, taxa de acerto por questão,
  ranking por aluno), Evolução por turno e Dados e downloads. Ela
  substituiu o antigo front Streamlit (`front/`), que foi removido.
- **`back/api/`** — serviço FastAPI. Expõe correção, resultados em formato longo
  e as respostas para as perguntas dos professores.
- **`back/grading/`** — roda o pipeline OMR sobre as imagens e transforma a
  planilha `ResultsByQuestion` em registros do banco.
- **`back/db/`** — o mapeamento SQLAlchemy das tabelas do banco do corujao, a
  conexão e a camada de repositório. Não cria nem migra tabelas: elas são do
  corujao.
- **`back/omrchecker/`** — o motor OMR (cópia do OMRChecker), no layout original
  do projeto e praticamente intocado: código em `omrchecker/src/`, mais as
  amostras, a documentação e a licença dele. Só `back/grading/pipeline.py`
  importa o motor.

### Banco de dados

Os dados ficam no PostgreSQL do [corujao](https://github.com/cursinhoeachusp/corujao),
o backend central do cursinho, no schema `atenadados`. O sistema de correção usa
as tabelas que o corujao já cria (`corujao/docker/postgres/002-schema.sql`) e se
conecta com o usuário da aplicação (`atenadados_app`), que lê e grava linhas mas
não altera o schema:

| Tabela | Uso na correção |
| --- | --- |
| `alunos`, `usuarios` | O aluno de cada folha, achado pelo RA (`alunos.ra`) ou pelo nome (`usuarios.nome`). A correção nunca cria alunos. |
| `matriculas` | A "Turma" do dashboard é o turno da matrícula do aluno na data do simulado. |
| `avaliacoes` | Um simulado (`tipo = 'simulado'`), com nome, data de aplicação e quantidade de questões. |
| `questoes` | O gabarito de cada questão e a disciplina, mostrada como "Área". |
| `resultados` | A prova de um aluno num simulado; `nota` é o número de acertos. |
| `respostas` | A alternativa marcada em cada questão e o `status`: `acerto`, `erro` ou `em_branco`. |

O schema não tem subárea nem ordem do simulado: a evolução segue a data de
aplicação. Também não tem restrições de unicidade nessas tabelas, então a API
mantém sozinha um simulado por nome, uma questão por número e um resultado por
aluno e simulado (corrigir de novo substitui as respostas).

As perguntas frequentes dos professores viram consultas diretas:

| Pergunta | Endpoint |
| --- | --- |
| Desempenho de um aluno numa área | `GET /performance/student-subject` |
| Desempenho de um aluno num simulado | `GET /performance/student-exam` |
| Desempenho de um turno num simulado | `GET /performance/class-exam` |
| O turno está melhorando com o tempo? | `GET /trends/class/{turno}` |

## Como rodar

Pré-requisitos: Python 3.12 (a versão das imagens Docker e a usada nos testes) e o stack do OMRChecker (OpenCV etc.) para a correção
de imagens. Ver `back/omrchecker/README.md` para as dependências de sistema do OpenCV.

Os exemplos usam [`uv`](https://docs.astral.sh/uv/); com o `venv`
padrão do Python funciona igual (`python3 -m venv .venv` + `pip install`), desde
que o pacote `python3-venv` esteja instalado.

### 1. Banco (corujao)

Suba o banco do corujao seguindo o `how-to-run.md` dele. Para a API rodar fora do
Docker, publique a porta do serviço `atenadados` só para a sua máquina (o
"Passo E" do corujao), por exemplo `127.0.0.1:5432:5432`. Os alunos precisam
estar cadastrados lá: a correção só salva folhas de alunos existentes.

### 2. Backend (API)

```bash
cd back
uv venv .venv                       # cria o ambiente isolado (sem mexer no Python do sistema)
source .venv/bin/activate
uv pip install -r requirements.txt -r requirements-dev.txt

# O mesmo banco e usuário do .env do corujao
export DB_HOST=localhost DB_PORT=5432 DB_NAME=db
export DB_APP_USER=atenadados_app DB_APP_PASSWORD=app

python -m db.check   # confere a conexão e as tabelas

# Sobe a API em http://localhost:8001 (porta padrão do projeto)
python -m api.app
# ou, escolhendo a porta explicitamente:
#   uvicorn api.app:app --reload --port 8001
```

Com Docker, o `docker-compose.dev.yml` roda a API na rede `cpe-proxy`, onde ela
encontra o serviço `atenadados` do corujao (suba o corujao com o `compose.yaml`
dele, sem o `compose.local.yaml`). Copie o `.env.example` para `.env` antes.

### 3. Interface (carteirinha_virtual)

A API precisa liberar a origem da interface no CORS:

```bash
export CPE_CORS_ORIGINS="http://localhost:5173"   # antes de python -m api.app
```

Na carteirinha_virtual, aponte `VITE_CORRECAO_API_URL` para a API (padrão
`http://localhost:8001`), rode `npm run dev` e entre com um usuário `admin` ou
`admin_ped`. A aba **Correção de Provas** fica no painel, com as seções
**Correção** (enviar o gabarito e as imagens das provas), **Dashboard**
(desempenho do simulado escolhido), **Evolução** (um turno ao longo dos
simulados) e **Dados e downloads** (tabelas, exportações, incluindo o
`ResultsByQuestion.csv` bruto, e as folhas com a leitura marcada).

## Como corrigir uma prova

1. **Gabarito:** envie uma planilha `.csv` ou `.xlsx` com uma coluna de questão e
   outra de resposta correta. As colunas são reconhecidas pelo nome:
   - questão: o nome deve conter `Questão`, `question`, `nº` ou `número`;
   - resposta: o nome deve conter `Gabarito`, `resposta`, `correta` ou `answer`.

   Os valores da coluna de questão precisam ser **`q1`, `q2`, `q3`…**, os mesmos
   rótulos do template. Uma coluna `Área` (ou `Disciplina`) é guardada na
   questão e aproveitada no dashboard; uma coluna de subárea é ignorada, porque
   o banco não tem onde guardá-la.

   | Questão | Gabarito | Área |
   |---|---|---|
   | q1 | E | Matemática |
   | q2 | B | Física |

2. **Tamanho da prova:** escolha **72, 80 ou 90 questões**. O app já sugere a
   opção que bate com o número de linhas do gabarito enviado.

   | Opção | Folha impressa | Exemplo |
   |---|---|---|
   | 72 questões | folha de 90, lida só até a q72 | UNICAMP 1ª fase |
   | 80 questões | folha de 80 | FUVEST |
   | 90 questões | folha de 90 | UNESP 1ª fase |

   Se o gabarito tiver questões que a folha escolhida não tem (por exemplo,
   `q85` numa prova de 80, ou números sem o `q`), o app mostra o erro e bloqueia
   a correção (a API também recusa, com 422). Se a folha tiver questões que
   faltam no gabarito, o app só avisa.

3. **Provas escaneadas:** envie as imagens das folhas em `.jpg`, `.jpeg` ou
   `.png`. Cada folha é salva para um aluno já cadastrado no corujao, achado
   pelo **RA** ou pelo **nome completo** (sem diferença de acentos ou
   maiúsculas). O valor vem do nome do arquivo (`2026001.jpg` → RA 2026001,
   `Beatriz_Venancio_Bezerra.jpg` → "Beatriz Venancio Bezerra") e pode ser
   corrigido na tabela antes de corrigir. Nomear os arquivos pelo RA é o mais
   seguro. Uma folha cujo aluno não é encontrado, ou cujo nome é de mais de um
   aluno, **não é salva** e aparece num aviso; se nenhuma for salva, a correção
   inteira é recusada.
4. Clique em **Corrigir provas** e veja o resultado em **Dashboard** e **Dados e
   downloads**.

### Cuidados no scan

Antes de ler as bolhas, o sistema localiza os **4 marcadores pretos em forma de
"L" nos cantos da folha** e alinha a imagem por eles. Por isso, o mesmo template
funciona mesmo que a folha saia deslocada, girada ou com tamanho diferente no
scanner.

- **Os 4 marcadores dos cantos precisam aparecer inteiros na imagem.** Se o scan
  cortar algum, a folha não é corrigida e o log da correção traz
  `Corner marks not found`. Nesse caso, escaneie a folha de novo.
- Use uma resolução de pelo menos 150 dpi. Tons de cinza ou colorido funcionam.
- Rabiscos ou manchas perto dos cantos podem atrapalhar a localização dos
  marcadores.

### Se o modelo da folha mudar

Os templates em [back/folha-cpe/](back/folha-cpe/) (`template_72.json`,
`template_80.json`, `template_90.json` e o `config.json`) descrevem onde ficam
as bolhas, com coordenadas medidas a partir dos marcadores dos cantos. Medidas
assim, as folhas de 80 e de 90 têm as bolhas nas mesmas posições; a de 90 só
acrescenta o bloco 81–90. Eles valem para qualquer scan **destas** folhas e só
precisam ser refeitos se o layout impresso mudar.

Para um tamanho novo de prova que use uma das folhas atuais, crie um
`template_N.json` com os blocos certos e acrescente `N` em `QUESTION_COUNTS`, em
[back/grading/sheets.py](back/grading/sheets.py) e em
`src/correcao/utils.js` da carteirinha_virtual.

O alinhamento pelos cantos é feito pelo pré-processador
[CropOnCornerMarks](back/omrchecker/src/processors/CropOnCornerMarks.py), ativado no
template pela seção `preProcessors`. Para conferir um template, rode a correção
pela linha de comando (em `back/omrchecker/`: `python main.py -i pasta -o saida`, com o template
copiado para a pasta como `template.json`) e abra as imagens de
`saida/CheckedOMRs/`: cada marcação lida deve ficar sobre a bolha correspondente.

## Variáveis de ambiente

| Variável | Onde | Padrão | Para quê |
| --- | --- | --- | --- |
| `DB_HOST` | back | (obrigatória) | Host do PostgreSQL do corujao (no Docker: `atenadados`) |
| `DB_PORT` | back | `5432` | Porta do banco |
| `DB_NAME` | back | (obrigatória) | Nome do banco (o mesmo do corujao) |
| `DB_APP_USER` | back | (obrigatória) | Usuário da aplicação (`atenadados_app`), nunca o admin |
| `DB_APP_PASSWORD` | back | (obrigatória) | Senha do usuário da aplicação |
| `CPE_DATABASE_URL` | back | vazio | URL SQLAlchemy completa que substitui as `DB_*` (os testes usam SQLite em memória) |
| `CPE_ARTIFACTS_DIR` | back | `back/outputs/gradings` | Onde ficam o `ResultsByQuestion.csv` e as folhas marcadas de cada simulado |
| `CPE_API_HOST` | back | `127.0.0.1` | Host em que a API escuta (`python -m api.app`) |
| `CPE_API_PORT` | back | `8001` | Porta em que a API escuta (`python -m api.app`) |
| `CPE_CORS_ORIGINS` | back | vazio (nenhuma) | Origens do navegador liberadas no CORS, separadas por vírgula (ex.: a URL da carteirinha na Vercel) |
| `VITE_CORRECAO_API_URL` | carteirinha_virtual | `http://localhost:8001` | URL da API que a aba Correção de Provas consome |

> **Segurança:** a API ainda não tem autenticação. A aba só aparece para
> `admin` e `admin_ped` na carteirinha, mas quem souber a URL da API consegue
> chamá-la diretamente (inclusive para apagar simulados). O CORS só impede que
> *outros sites* a chamem pelo navegador. Como a carteirinha já usa o Supabase
> Auth, o próximo passo é a aba enviar o token da sessão e a API validá-lo
> (e o cargo em `usuarios.role`) antes de responder.

## Testes

Com o venv do backend ativado (ver acima):

Os testes do backend não precisam do banco do corujao: rodam num SQLite em
memória criado a partir do mesmo mapeamento das tabelas.

```bash
# Backend (banco, grading, api)
cd back && python -m pytest

# Suite do motor OMR (precisa do stack OpenCV; roda de dentro da pasta dele)
cd back/omrchecker && python -m pytest
```

> As amostras em `back/omrchecker/src/tests/test_all_samples.py` comparam a saída do pipeline com
> snapshots (`syrupy`). O nome dos arquivos de saída inclui a hora local, então
> `src/tests/conftest.py` fixa o fuso em que os snapshots foram gravados. Depois
> de uma mudança intencional no formato de saída, regrave com
> `python -m pytest --snapshot-update` (em `back/omrchecker/`) e revise o diff.

## Banco na inicialização

O container roda `python -m db.check` antes de subir a API: ele espera o banco
aceitar conexões e confere se as tabelas do schema `atenadados` existem. Se uma
variável `DB_*` faltar, a senha estiver errada ou o schema não existir, o
container para com a mensagem do problema (veja `docker compose logs api`).
Não há migrações neste projeto: mudanças nessas tabelas são feitas no corujao.
