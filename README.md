# job-hunter

Robô que **procura vagas nos sites de carreiras das empresas, escolhe as que combinam com o seu currículo e preenche os formulários de candidatura para você**. Ele para antes de enviar: **quem revisa e clica em "Enviar" é sempre você**.

- Busca vagas recentes em ~150 empresas (Nubank, iFood, Itaú, BTG, C6, Stone, Airbnb, Stripe…).
- Dá uma nota de 0 a 100 para cada vaga conforme suas skills, senioridade e localização.
- Abre o navegador com várias vagas ao mesmo tempo, já preenchidas (dados pessoais, currículo, perguntas).
- Uma **IA** (local e grátis com Ollama, ou Claude) responde as perguntas abertas com base no **seu** currículo.
- Guarda numa planilha o que foi enviado e aprende com as respostas que você corrige.
- **Não usa LinkedIn, Indeed nem nenhum agregador** (risco de bloqueio de conta): só os sites de carreiras das empresas.

> Cada pessoa usa com os **próprios dados**. Nada pessoal faz parte do projeto: o `python run.py init` cria o seu perfil, e ele fica só no seu computador (ver [Privacidade](#privacidade)).

---

## Sumário

1. [Como funciona](#como-funciona)
2. [Requisitos](#requisitos)
3. [Instalação](#instalação)
4. [Primeira configuração](#primeira-configuração)
5. [Uso diário](#uso-diário)
6. [Comandos](#comandos)
7. [O arquivo profile.yaml](#o-arquivo-profileyaml)
8. [Empresas monitoradas](#empresas-monitoradas)
9. [IA para responder as perguntas](#ia-para-responder-as-perguntas)
10. [Memória de respostas](#memória-de-respostas)
11. [Privacidade](#privacidade)
12. [Limitações](#limitações)
13. [Solução de problemas](#solução-de-problemas)
14. [Uso responsável](#uso-responsável)
15. [Estrutura do projeto](#estrutura-do-projeto)

---

## Como funciona

```
 discover            rank                     fill                        você
┌──────────┐   ┌──────────────────┐   ┌──────────────────────────┐   ┌────────────────┐
│ APIs dos │   │ filtra e pontua  │   │ abre 10 abas, preenche:  │   │ revisa, ajusta │
│ sites de │──▶│ (idade, título,  │──▶│ dados → memória → IA     │──▶│ e clica em     │
│ carreiras│   │ local, skills)   │   │ para antes de enviar     │   │ Enviar (ou não)│
└──────────┘   └──────────────────┘   └──────────────────────────┘   └────────────────┘
                                                                            │
                                    data/tracker.csv  ◀── enviada / pulada ─┘
```

1. **discover** — consulta as APIs públicas de vagas de Greenhouse, Lever, Ashby e SmartRecruiters, e as páginas de carreiras da Gupy (`<empresa>.gupy.io`) das empresas em `config/companies.yaml`.
2. **rank** — descarta vagas antigas, de títulos fora do seu foco, de locais que você não aceita ou que não citam suas skills; dá nota e monta a lista do dia.
3. **fill** — abre o Chrome do robô em lotes de 10 abas. Em cada formulário:
   - **dados exatos** do seu perfil (nome, e-mail, telefone, LinkedIn, GitHub, cidade, CPF, salário);
   - **memória** (respostas que você já deu em formulários anteriores);
   - **IA** para todo o resto (perguntas abertas, listas, "anos de experiência com X"…);
   - campos que ninguém soube responder ficam **destacados em amarelo**.
4. **Você** revisa cada aba, completa o amarelo, clica em Enviar se aprovar e **fecha a aba**. Quando todas as abas do lote fecham, abre o próximo lote.

Currículo e carta vão em **português** se alguma pergunta do formulário estiver em português; senão, em inglês. Vagas no Brasil recebem pretensão em **R$ (CLT)**; vagas no exterior, em **USD**.

---

## Requisitos

| Item | Detalhe |
|---|---|
| **Python 3.10+** | [python.org/downloads](https://www.python.org/downloads/) — no Windows, marque *"Add Python to PATH"* na instalação |
| **Espaço em disco** | ~1 GB para o navegador do robô; +5 GB (modelo 7b) ou +9 GB (modelo 14b) se usar Ollama |
| **Currículo em PDF** | de preferência um em português e um em inglês |
| **IA (opcional, recomendado)** | **Ollama** (grátis, roda no seu PC — idealmente com GPU de 8 GB+ ou 16 GB de RAM) **ou** uma chave da **API da Anthropic** (Claude, pago) |
| Sistemas | Windows, macOS ou Linux |

Dependências Python (instaladas pelo `requirements.txt`): `playwright` (controla o navegador), `pyyaml` (configuração), `pypdf` (lê seu currículo para a IA) e `anthropic` (só se usar Claude).

---

## Instalação

### 1. Baixe o projeto

Pelo Git (`git clone <url-do-repositório>`) ou descompactando o `.zip` que você recebeu. Entre na pasta `job-hunter`.

### 2. Ambiente Python e dependências

**Windows (PowerShell):**
```powershell
cd job-hunter
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m playwright install chromium
```
> Se o `Activate.ps1` reclamar de "execução de scripts desabilitada", rode uma vez
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` e tente de novo.
> Alternativa sem ativar: use `.venv\Scripts\python.exe` no lugar de `python` em todos os comandos.

**macOS / Linux:**
```bash
cd job-hunter
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install chromium
```

Sempre que abrir um terminal novo, **ative o ambiente** de novo (o prompt mostra `(.venv)`).

### 3. IA local com Ollama (recomendado e grátis)

1. Instale o Ollama: [ollama.com/download](https://ollama.com/download) e abra o aplicativo.
2. Baixe um modelo:
   ```bash
   ollama pull qwen2.5:7b     # ~5 GB, roda bem com 8 GB de VRAM/RAM livre
   ollama pull qwen2.5:14b    # ~9 GB, respostas melhores (16 GB de VRAM/RAM)
   ```
3. Pouco espaço no disco C:? Guarde os modelos em outro disco: crie a variável de ambiente do usuário
   `OLLAMA_MODELS=E:\ollama\models` (Windows) ou `export OLLAMA_MODELS=/caminho` (macOS/Linux), feche e reabra o Ollama, e só então rode o `ollama pull`.

Prefere Claude? Veja [IA para responder as perguntas](#ia-para-responder-as-perguntas). Sem IA nenhuma também funciona (`ai.provider: off`), só que as perguntas abertas ficam para você.

---

## Primeira configuração

### 1. Crie o seu perfil

```bash
python run.py init
```
Ele pergunta nome, e-mail, telefone, cidade, LinkedIn, GitHub, empresa/cargo e os caminhos dos seus currículos, cria **`config/profile.yaml`** (só seu) e copia os PDFs para `config/curriculo_pt.pdf` e `config/curriculo_en.pdf`.

### 2. Revise o `config/profile.yaml`

O `init` preenche o básico; **o resto é com você** — principalmente:

- **`answers.salary_expectation`** — sua pretensão (R$ e USD, mensal). Sem ela, os campos de salário ficam para você.
- **`search.keywords`** — as **suas** skills e pesos. É o que mais influencia quais vagas aparecem.
- **`search.target_titles` / `exclude_titles`** — cargos que você quer e não quer (senioridade, stacks que não usa).
- **`search.locations`** — sua cidade (presencial/híbrido aceito) e **`premium_locations`** (cidades onde aceita híbrido).
- **`ai.extra_context`** — fatos que não estão no currículo, **sobretudo a tabela de anos por tecnologia**.

Detalhes de cada campo em [O arquivo profile.yaml](#o-arquivo-profileyaml).

### 3. Confira a instalação

```bash
python run.py doctor
```
Mostra `OK` ou `XX` para Python, perfil, currículos, navegador, IA e espaço em disco — com a correção de cada problema.

### 4. Primeira rodada

```bash
python run.py daily
```

**Gupy:** na primeira vaga da Gupy, clique em "Candidatar-se" e faça login na sua conta de candidato. O navegador do robô guarda o login para as próximas.

---

## Uso diário

```bash
python run.py daily               # vagas no Brasil (remotas no Brasil + suas cidades) — R$/CLT
python run.py daily --worldwide   # só vagas remotas no exterior (LATAM, global, Américas) — USD
python run.py daily --all         # as duas juntas
```

O que acontece:

1. Coleta as vagas e monta a lista do dia (até `daily_limit`, padrão 50, somando os modos).
2. Abre o Chrome do robô. A **primeira aba é um painel** que mostra o lote, quantas abas faltam e o que fazer.
3. Cada aba de vaga tem um aviso no canto com a nota e os campos pendentes (em amarelo).
4. Para cada aba: **revise** (principalmente as respostas da IA), complete o amarelo, clique em **Enviar** se aprovar e **feche a aba**. Não quer a vaga? Só feche.
5. Fechadas todas as abas do lote, o próximo abre sozinho.
6. **Gupy:** clique em "Candidatar-se"; a cada etapa nova o robô preenche o que souber em ~3 s. Os botões Continuar/Finalizar são seus.
7. Para parar: feche a janela do navegador ou `Ctrl+C` no terminal — o progresso é salvo.

Quer revisar a lista antes de abrir os formulários? Rode em etapas:
```bash
python run.py discover
python run.py rank                # mostra a lista; edite data/shortlist_brasil.json para tirar vagas
python run.py fill
```

### Planilha de acompanhamento — `data/tracker.csv`

Abre no Excel/Google Sheets.

| status | significado |
|---|---|
| `enviada` | o robô viu a tela de confirmação depois do seu envio |
| `enviada?` | você clicou em Enviar, mas ele não viu confirmação — confira |
| `pulada` | você fechou a aba sem enviar (não volta para a fila) |
| `preenchida` | a rodada foi interrompida com a aba aberta — volta na próxima rodada |

Corrigir status: `python run.py pendentes` (lista numerada) e `python run.py mark enviada 1 3` / `python run.py mark pulada 2`.

---

## Comandos

| Comando | O que faz |
|---|---|
| `python run.py init` | cria o seu `config/profile.yaml` (primeira vez; `--force` recria, `--yes` sem perguntas) |
| `python run.py doctor` | confere instalação e configuração |
| `python run.py daily [--worldwide\|--all] [--batch 10]` | discover + rank + fill |
| `python run.py discover` | coleta as vagas de todas as empresas (`data/jobs.json`) |
| `python run.py rank [--worldwide\|--all] [--top 50]` | pontua e mostra a lista do dia |
| `python run.py fill [--worldwide\|--all] [--batch 10]` | abre e preenche os formulários da lista |
| `python run.py status` | resumo da planilha |
| `python run.py pendentes` | vagas sem status final, numeradas |
| `python run.py mark enviada\|pulada <números>` | corrige o status (ou `todas`) |
| `python run.py add <url>` | adiciona uma empresa pela URL da página de vagas |
| `python run.py check [--prune]` | testa as empresas de `companies.yaml` (`--prune` remove as que não existem mais) |
| `python run.py pacote` | gera um `.zip` do projeto para compartilhar, **sem dados pessoais** |
| `python tests/test_e2e.py` | teste automático com formulários simulados |

---

## O arquivo profile.yaml

Criado pelo `init` a partir de `config/profile.example.yaml` (o modelo comentado). Seções:

| Seção | Para que serve |
|---|---|
| `personal` | nome, contato, CPF (opcional), cidade, links, empresa/cargo atual. Preenchidos **direto**, sem IA. |
| `resumes` | caminhos dos PDFs em português (`pt`) e inglês (`en`). |
| `answers` | pretensão e salário atual (R$/USD, faixa, CLT/PJ), disponibilidade, autorização de trabalho, nível de inglês, preferências de local, empresas onde já trabalhou, diversidade (opcional). |
| `cover_letter` | carta de apresentação (usada só com a IA desligada). |
| `ai` | provedor (`ollama`/`claude`/`off`), modelo e `extra_context` (fatos extras + anos por tecnologia). |
| `custom_rules` | respostas fixas por regex (ex.: autorização de trabalho nos EUA = No). |
| `search` | critérios das vagas: idade, limite diário, nota mínima, títulos, skills (`keywords`), locais, empresas prioritárias, vagas afirmativas a excluir e ajustes do modo `--worldwide`. |

Dicas:
- YAML usa **espaços** (nunca tab) e a indentação importa. Depois de editar, rode `python run.py doctor`.
- `keywords` aceita regex: `Node.js: ["node(\\.?js)?", 2]` = procura "node" ou "nodejs" na descrição, peso 2.
- **Vagas demais/ruins?** aumente `min_score` ou `min_keyword_hits`, ou adicione termos em `exclude_titles`.
- **Vagas de menos?** aumente `max_age_days`, reduza `min_keyword_hits` para 1, ou adicione empresas.
- **Diversidade** é opcional: listas vazias = "prefiro não responder".

---

## Empresas monitoradas

Em `config/companies.yaml`, agrupadas pelo sistema de recrutamento:

| Sistema | URL de vagas | Observação |
|---|---|---|
| `greenhouse` | `job-boards.greenhouse.io/<slug>` | preenchimento automático |
| `lever` | `jobs.lever.co/<slug>` | preenchimento automático (alguns têm hCaptcha) |
| `ashby` | `jobs.ashbyhq.com/<slug>` | preenchimento automático |
| `smartrecruiters` | `jobs.smartrecruiters.com/<slug>` | o robô abre; preencha manualmente |
| `gupy` | `<slug>.gupy.io` | você faz login e clica em "Candidatar-se"; o robô preenche as etapas |

Adicionar empresa: `python run.py add https://job-boards.greenhouse.io/empresa` (ou edite o arquivo).
Descobrir o sistema de uma empresa: abra uma vaga no site dela e veja para onde aponta o botão "Candidatar-se".
A lista é compartilhada entre todos; **empresas prioritárias** (nota maior) ficam no seu `profile.yaml`.

---

## IA para responder as perguntas

A IA recebe cada pergunta **como aparece na tela** (rótulo, texto de ajuda, tipo do campo e opções), o texto dos seus currículos, as preferências do `profile.yaml` e a descrição da vaga — numa chamada por tela — e sugere a resposta no idioma da pergunta. Quando a resposta não está nos seus dados, **deixa em branco em vez de inventar**.

| `ai.provider` | Custo | Qualidade | Observações |
|---|---|---|---|
| `ollama` | grátis | boa (14b) / razoável (7b) | roda no seu PC; ~8–15 s por tela |
| `claude` | pago por uso | a melhor | defina a variável `ANTHROPIC_API_KEY`; modelo padrão `claude-opus-5-5` (`claude-sonnet-5-5` / `claude-haiku-5-5` são mais baratos). Estimativa (não medida) com Opus: ~US$ 0,08–0,10 por formulário |
| `off` | — | — | só dados do perfil, memória e regras simples |

O que **não** vai para a IA: CPF e documentos, nome/contato/links (preenchidos direto) e salário (calculado pelo código).
Tudo o que a IA respondeu, com o motivo, fica em `data/ia_respostas.jsonl` — dá para auditar.

---

## Memória de respostas

Quando você clica em Enviar (ou Continuar, na Gupy), o robô guarda as respostas que você **digitou ou corrigiu** em `config/respostas_aprendidas.yaml` e as usa da próxima vez que a mesma pergunta aparecer. O arquivo pode ser editado ou apagado à vontade. Não entram: salário, códigos de verificação, termos de consentimento e textos que citam o nome da empresa.

---

## Privacidade

Tudo roda no seu computador. Os únicos dados que saem dele são: as consultas de vagas aos sites das empresas, os formulários que **você** envia, e — se usar `ai.provider: claude` — as perguntas + seu currículo para a API da Anthropic (com Ollama, nada sai do PC).

Arquivos pessoais — **ficam só com você** (estão no `.gitignore` e o `python run.py pacote` não os inclui):

| Arquivo | Conteúdo |
|---|---|
| `config/profile.yaml` | seus dados, salário, CPF, preferências |
| `config/*.pdf` | seus currículos |
| `config/respostas_aprendidas.yaml` | memória das suas respostas (pode ter CPF) |
| `data/` | vagas coletadas, planilha de candidaturas, logs da IA e o **navegador do robô com seus logins** (ex.: Gupy) |

**Para compartilhar o projeto** com outras pessoas:
- **Git:** os arquivos acima já estão no `.gitignore`.
- **Zip:** rode `python run.py pacote` — ele gera `../job-hunter-compartilhar.zip` só com o código e os modelos, e **se recusa a gerar** se encontrar seus dados (e-mail, telefone, CPF, sobrenome, links) em algum arquivo do pacote.
- **Nunca** compacte a pasta inteira na mão: ela contém o seu perfil, currículos e logins.

---

## Limitações

- **Volume:** dezenas de vagas compatíveis por semana, conforme o seu filtro — não centenas por dia. Para mais, adicione empresas ou afrouxe os filtros.
- **Sites não suportados** (o robô não coleta vagas): LinkedIn, Indeed, Workday, Oracle (PicPay), InHire (Olist, Loggi), Amazon, Google, Microsoft, Mercado Livre e sites totalmente próprios.
- **CAPTCHA** (ex.: hCaptcha no Lever): você resolve na hora de enviar; alguns sites podem bloquear navegadores automatizados (a CI&T saiu da lista por isso).
- **Gupy:** exige login de candidato; a busca geral do portal da Gupy não é usada — só as páginas das empresas listadas.
- **Formulários muito customizados** podem ter campos que o robô não consegue preencher: ficam em amarelo.
- **IA local pequena** pode errar: revise as respostas abertas antes de enviar.

---

## Solução de problemas

| Problema | Solução |
|---|---|
| `ModuleNotFoundError: No module named 'yaml'` (ou playwright) | o ambiente não está ativo ou faltou instalar: ative a `.venv` e rode `python -m pip install -r requirements.txt` |
| `Executable doesn't exist` / navegador não abre | `python -m playwright install chromium` |
| "Parece travado" depois de abrir as abas | ele está esperando você: **feche todas as abas do lote** (veja o painel na 1ª aba) |
| `Nada para preencher` | você já tratou todas as vagas compatíveis, ou atingiu o limite diário. Rode `python run.py rank` para ver; para mais vagas, veja as dicas em [O arquivo profile.yaml](#o-arquivo-profileyaml) |
| `IA indisponível ... usando regras` | o Ollama não está aberto (abra o app) ou o modelo não foi baixado (`ollama pull <modelo>`). `python run.py doctor` mostra qual |
| `There is not enough space on the disk` no `ollama pull` | mova os modelos para outro disco com `OLLAMA_MODELS` (ver [Instalação](#instalação)) |
| Erro ao ler `profile.yaml` | indentação com tab ou aspas faltando; compare com `config/profile.example.yaml` |
| Currículo errado anexado | confira `resumes:` no perfil; vai o PT se houver qualquer pergunta em português |
| Campo de telefone/CPF cortado | o robô tenta de novo só com os números; se persistir, ajuste à mão |
| Resposta errada da IA que se repete | corrija à mão e envie: a memória passa a usar a sua resposta. Ou ajuste `ai.extra_context` |

---

## Uso responsável

- **Revise cada candidatura antes de enviar.** O robô preenche; a responsabilidade pelo que é enviado é sua.
- Candidate-se a vagas que façam sentido para você — volume sem foco atrapalha você e os recrutadores.
- Respeite os termos de uso dos sites. O robô não envia nada sozinho e não usa LinkedIn de propósito.
- Mantenha `daily_limit` num valor razoável.

---

## Estrutura do projeto

```
job-hunter/
├── run.py                      # linha de comando (todos os comandos)
├── requirements.txt
├── config/
│   ├── profile.example.yaml    # modelo de perfil (compartilhado)
│   ├── companies.yaml          # empresas monitoradas (compartilhado)
│   ├── profile.yaml            # SEU perfil (gerado pelo init, não compartilhado)
│   └── respostas_aprendidas.yaml  # SUA memória (gerada pelo uso, não compartilhada)
├── jobhunter/
│   ├── discover.py             # coleta de vagas (Greenhouse, Lever, Ashby, SmartRecruiters, Gupy)
│   ├── score.py                # filtros, nota e modo Brasil x exterior
│   ├── fill.py                 # preenchimento dos formulários (Playwright), memória, painel
│   ├── ai.py                   # IA (Ollama / Claude)
│   └── tracker.py              # planilha data/tracker.csv
├── tests/                      # teste ponta a ponta com formulários simulados
└── data/                       # gerado pelo uso (não compartilhado)
```

Teste rápido depois de mexer no código: `python tests/test_e2e.py` (deve terminar com `OK`).
