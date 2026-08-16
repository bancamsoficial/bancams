# CrediFlow

Plataforma web multiempresa para gestão de empréstimos, clientes, contratos e recebimentos. O sistema usa FastAPI, SQLAlchemy e PostgreSQL no Railway, com uma interface responsiva para computador, tablet e celular.

## Funcionalidades

### Acesso e cadastro

- Login por e-mail e senha com sessão segura.
- Cadastro público de empresa e administrador em um único fluxo.
- Validação imediata de CPF ou CNPJ: máscara, dígitos verificadores, bloqueio de sequências inválidas e mensagem de erro no campo.
- Bloqueio de CPF/CNPJ e e-mail duplicados na plataforma.
- A empresa e o administrador são criados juntos; o administrador é autenticado automaticamente após o cadastro.
- Toda empresa nova recebe uma avaliação gratuita de 8 dias. Após esse prazo, o acesso é bloqueado automaticamente sem excluir os dados; a tela orienta o contato com o suporte via WhatsApp `(71) 99337-2960` para negociação e ativação do plano.

> A validação local confirma a estrutura oficial de CPF/CNPJ. A confirmação de titularidade em bases governamentais exige integração com um provedor autorizado e conformidade com a LGPD.

### Operação financeira

- Dashboard com indicadores, gráficos, vencimentos e alertas.
- Cadastro, pesquisa e acompanhamento de clientes.
- Criação de empréstimos com contratos identificados por UUID.
- Registro de pagamentos, descontos e encargos por atraso calculados pelo servidor.
- Contrato de empréstimo individual em duas vias, com cronograma de parcelas e campos para assinatura do cliente e duas testemunhas.
- Recibo individual imprimível para cada pagamento, com cliente, contrato, forma de pagamento, encargos e descontos.
- Prévia do valor de quitação antes do lançamento, incluindo parcela e encargos oficiais.
- Estorno auditado do último pagamento ativo de cada contrato, com restauração das parcelas e preservação do histórico.
- Atualização automática de parcelas quitadas e status do contrato.
- Simulador de empréstimos, ranking de clientes e relatórios para impressão.
- Configurações persistentes de juros, multa e juros diários por empresa.

### Multiempresa e administração

- Cada empresa possui um UUID exclusivo e dados isolados por `company_id`.
- Consultas de clientes, contratos, pagamentos e configurações são filtradas pela empresa da sessão.
- O perfil `admin` opera somente a própria empresa.
- O `admin` criado no cadastro inicial gerencia os funcionários da própria empresa, define permissões por módulo e consulta a auditoria.
- Funcionários têm o papel `employee` e recebem acesso somente aos módulos liberados: dashboard, clientes, empréstimos, pagamentos, simulador, relatórios, ranking e configurações.
- O perfil `superadmin` pode criar, ativar, bloquear, desbloquear e excluir empresas.
- O superadmin registra adesões mensais, semestrais ou anuais. Cada adesão tem início e vencimento calculado pelo sistema; após vencer, a empresa perde o acesso até a renovação.
- O bloqueio interrompe novos acessos sem apagar dados; a exclusão remove a empresa e seus dados relacionados.
- Cada sessão expira após 3 minutos sem atividade; a interface avisa 30 segundos antes do encerramento.
- A auditoria registra logins, logouts, expiração por inatividade e alterações operacionais com usuário, data/hora, módulo, operação, IP e dispositivo quando disponíveis.

## Regra financeira

Os novos contratos e o simulador aplicam juros simples únicos sobre o valor solicitado:

$$J = C \cdot i$$

$$M = C + J$$

Onde `C` é o principal, `i` é a taxa do contrato e `n` é a quantidade de parcelas. As parcelas regulares são calculadas por $M / n$ e arredondadas para centavos; a última parcela recebe o ajuste residual para que a soma seja exatamente igual ao total do contrato. Contratos existentes mantêm a fórmula aplicada no momento da contratação.

Em pagamentos vencidos, o servidor calcula uma multa única e juros diários sobre a parcela em aberto conforme as configurações da empresa. A prévia `GET /api/loans/{loan_id}/payment-quote` retorna o valor oficial para a data informada; o valor de multa enviado pelo navegador não é aceito como fonte de verdade.

## Financeiro

O módulo **Financeiro** é exclusivo do administrador da empresa. Os aportes de capital são persistidos por empresa e registrados na auditoria. O painel atualiza automaticamente com a operação:

- **Saldo disponível**: aportes de capital, menos os valores principais desembolsados nos contratos, mais pagamentos ativos recebidos.
- **Contas a pagar**: total desembolsado em empréstimos.
- **Contas a receber**: saldo das parcelas ainda abertas.
- **Lucro realizado**: recebimentos ativos menos o principal já recuperado nas parcelas pagas.

## API principal

| Método | Rota | Finalidade |
| --- | --- | --- |
| `GET` | `/api/health` | Healthcheck leve do processo, usado pelo Railway. |
| `GET` | `/api/readiness` | Confirma a conexão com o banco de dados. |
| `POST` | `/api/auth/register` | Cria empresa e administrador, valida CPF/CNPJ e inicia a sessão. |
| `POST` | `/api/auth/login` | Autentica um usuário. |
| `POST` | `/api/auth/logout` | Encerra a sessão atual. |
| `GET` | `/api/auth/me` | Retorna o usuário autenticado. |
| `GET`, `POST` | `/api/users` | Lista ou cria funcionários da empresa; exclusivo do administrador. |
| `PUT`, `DELETE` | `/api/users/{user_id}` | Edita ou exclui funcionário da empresa; exclusivo do administrador. |
| `PATCH` | `/api/users/{user_id}/status` | Bloqueia ou ativa um funcionário. |
| `POST` | `/api/users/{user_id}/reset-password` | Redefine a senha de um funcionário. |
| `GET` | `/api/audit-logs` | Retorna as 200 atividades mais recentes da empresa; exclusivo do administrador. |
| `GET` | `/api/data` | Retorna os dados operacionais da empresa autenticada. |
| `GET` | `/api/finance` | Consolida o painel financeiro; exclusivo do administrador. |
| `POST` | `/api/finance/capital` | Registra um aporte de capital; exclusivo do administrador. |
| `POST` | `/api/clients` | Cadastra um cliente na empresa da sessão. |
| `POST` | `/api/loans` | Cria um contrato de empréstimo. |
| `POST` | `/api/payments` | Registra pagamento e atualiza o contrato. |
| `GET` | `/api/loans/{loan_id}/payment-quote` | Calcula a parcela, os encargos de atraso e o total para a data de pagamento. |
| `POST` | `/api/payments/{payment_id}/reverse` | Estorna o último pagamento ativo do contrato com motivo obrigatório. |
| `PUT` | `/api/settings` | Atualiza regras financeiras da empresa. |
| `GET` | `/api/admin/companies` | Lista empresas para o superadmin. |
| `PUT` | `/api/admin/companies/{company_id}/subscription` | Ativa ou renova o plano mensal, semestral ou anual de uma empresa. |

## Executar localmente

Requer Python 3.12 ou superior.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
python sist_emprestimo.py
```

Abra `http://localhost:8000`. Sem `DATABASE_URL` - ou com a variável vazia - o projeto usa SQLite local para desenvolvimento.

### Seed de integração

Para validar o sistema sem alterar a base de desenvolvimento, execute:

```powershell
python scripts/seed_and_verify.py
```

O seed usa um SQLite temporário e o remove ao final. Ele valida cadastro, documentos inválidos e duplicados, autenticação, CSRF, funcionários com permissões, auditoria, isolamento entre empresas, clientes, contratos, juros, vencimentos mensais, encargos automáticos, estorno, ajuste de centavos na parcela final, configurações e operações de superadmin.

### Variáveis de ambiente

| Variável | Uso |
| --- | --- |
| `DATABASE_URL` | URL PostgreSQL de produção ou SQLite local. |
| `SESSION_SECRET` | Chave longa e aleatória para assinar sessões. |
| `SUPERADMIN_NAME` | Nome do administrador geral inicial. |
| `SUPERADMIN_EMAIL` | E-mail de acesso do superadmin. |
| `SUPERADMIN_PASSWORD` | Senha inicial forte do superadmin. |
| `PORT` | Porta do servidor, padrão `8000`. |
| `FRONTEND_ORIGIN` | Origens HTTPS adicionais autorizadas a acessar a API, separadas por vírgula. O domínio `https://credflow.up.railway.app` já é autorizado. |

## Deploy no Railway

1. Crie um projeto no Railway e adicione PostgreSQL.
2. Conecte este repositório ao serviço web.
3. Configure `DATABASE_URL=${{Postgres.DATABASE_URL}}`, uma `SESSION_SECRET` longa e aleatória, e as variáveis de superadmin. O serviço não inicia no Railway sem `SESSION_SECRET`.
4. Faça o deploy. O `railway.toml` inicia o Uvicorn e monitora `GET /api/health`. O domínio público `https://credflow.up.railway.app` já é permitido no CORS; para usar outro domínio de frontend, inclua-o em `FRONTEND_ORIGIN`.

O sistema normaliza URLs `postgres://` e `postgresql://` do Railway para o driver `psycopg`. As tabelas e o superadmin inicial são criados na inicialização quando necessário.

O `nixpacks.toml` instala Python 3.12 e Node.js 20 durante o build. Node valida o JavaScript estático; o PostgreSQL é fornecido pelo serviço gerenciado Railway e acessado pelo driver `psycopg`, portanto não deve ser instalado dentro do container web.

Para produção, configure `DATABASE_URL=${{Postgres.DATABASE_URL}}`. Uma `DATABASE_URL` vazia usa SQLite apenas como fallback de inicialização e não é adequada para dados persistentes em produção.

### GitHub Pages com API no Railway

O GitHub Pages hospeda apenas a interface estática; ele não executa FastAPI nem fornece PostgreSQL. Para usar o Pages como frontend, publique a API no Railway e configure:

1. No Railway, defina `FRONTEND_ORIGIN=https://crisprescrimed-ai.github.io`. Para mais de uma origem confiável, informe-as separadas por vírgula, sem espaço obrigatório.
2. Em `index.html`, defina `window.CREDIFLOW_API_URL` para a URL HTTPS pública do serviço Railway, sem barra ao final.
3. Faça commit e publique. Sem essa configuração, a tela mantém o layout e apresenta uma mensagem de conexão em vez de tentar acessar `/api` no GitHub Pages.

## Estrutura do projeto

| Caminho | Responsabilidade |
| --- | --- |
| `sist_emprestimo.py` | API FastAPI, regras financeiras, autenticação e persistência. |
| `index.html` | Estrutura das telas de acesso e operação. |
| `static/app.js` | Cliente da API, validações, gráficos e interações. |
| `static/style.css` | Sistema visual do dashboard. |
| `static/platform.css` | Login, cadastro, responsividade e ajustes de plataforma. |
| `requirements.txt` | Dependências Python. |
| `scripts/seed_and_verify.py` | Seed descartável e validação de integração. |
| `nixpacks.toml` | Versões de Python/Node usadas no build Railway. |
| `railway.toml` | Inicialização e health check no Railway. |

## Segurança

- Senhas são armazenadas com hash bcrypt.
- Sessões usam cookie `HttpOnly` do Starlette: `SameSite=Lax` no mesmo domínio e `SameSite=None` com HTTPS quando há um frontend externo autorizado.
- As informações são persistidas no PostgreSQL central do Railway e isoladas por empresa. Qualquer celular ou computador acessa os mesmos dados após entrar com um usuário autorizado; cada dispositivo mantém a própria sessão segura.
- Mutações autenticadas exigem o token CSRF de sessão enviado internamente pelo cliente no cabeçalho `X-CSRF-Token`.
- O prazo de inatividade é validado no servidor e não depende somente do aviso do navegador.
- A autorização é verificada em cada rota protegida.
- Senhas e tokens não são registrados na auditoria.
- Não versione `.env`, bancos SQLite locais ou capturas de tela com dados de teste.
