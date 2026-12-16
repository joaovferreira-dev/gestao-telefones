# Sistema de Gestão e Classificação de Telefones

Sistema web que cruza uma base de telefones com planilhas atualizadas
diariamente: importa a planilha nova, sincroniza com os registros de
telefonia, classifica produtividade e mostra dashboard com percentuais.

Inclui backend FastAPI, PostgreSQL, interface React/Vite, importação de
CSV/XLSX/XLSB e documentação de implantação.

> Versão demonstrativa para portfólio: nenhum dado real, dump de banco ou
> segredo acompanha este repositório. Use a planilha de exemplo em
> `exemplos/` com dados fictícios para testar a importação.

> **Atenção:** este é um scaffold inicial para desenvolvimento e testes. Antes de usar dados reais, implemente/revise testes automatizados, política de retenção, controles de acesso, gestão de segredos, backup/restauração, TLS, VPN e avaliação de segurança. Não exponha o PostgreSQL à internet.


## Identidade visual do projeto

![Logo João Vitor Ferreira — TI, IA, Desenvolvimento & Automação](docs/assets/logo-joao-ferreira.png)

**Responsável pelo projeto:** João Vitor Ferreira — TI • IA • Desenvolvimento & Automação.

A identidade visual também está aplicada na tela de login, na navegação lateral, no rodapé da aplicação e no ícone da aba do navegador.

## Arquitetura

- `backend/`: API Python/FastAPI e modelos SQLAlchemy.
- `frontend/`: interface React/Vite.
- `database/`: SQL de referência e índices.
- `deploy/windows/`: instruções e scripts auxiliares para Windows.
- `docs/`: regras de classificação e checklist de implantação.

## Requisitos de desenvolvimento

- Python 3.11+
- Node.js LTS
- PostgreSQL 15+
- Git recomendado

## Inicialização local — backend

1. Instale o PostgreSQL e crie um banco/usuário dedicados.
2. Abra PowerShell na pasta `backend`.
3. Crie e ative um ambiente virtual:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

4. Edite `.env` com a conexão e uma chave secreta forte.
5. Inicie em modo de desenvolvimento:

```powershell
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Documentação da API: `http://127.0.0.1:8000/docs`.

O scaffold usa `Base.metadata.create_all()` para facilitar o primeiro teste. Para produção, substitua por migrações Alembic antes de receber dados reais.

## Inicialização local — frontend

Em outro PowerShell:

```powershell
cd frontend
npm install
Copy-Item .env.example .env
npm run dev
```

Abra o endereço informado pelo Vite. A API deve estar disponível em `http://127.0.0.1:8000`.

## Primeiro administrador

A criação de usuários não é aberta pela API pública nesta base. Para evitar credenciais padrão, o próximo passo de implementação deve incluir um comando administrativo seguro para criar o primeiro usuário, com senha definida interativamente e armazenada com hash Argon2. Não crie usuários diretamente por SQL com senha em texto puro.

## Importação

O endpoint de importação aceita CSV ou XLSX e espera uma coluna de telefone (`telefone` ou `phone`). Colunas opcionais: `nome`/`name`, `status_localizacao`/`location_status`. Ele faz validação básica e evita duplicar o mesmo telefone normalizado. O endpoint é restrito a `admin` e `operator`.

## Classificação

- `Localizado confirmado`: localização validada por um operador autorizado.
- `Alta taxa de atendimento`: atendimentos humanos / tentativas válidas > 50%.
- `Prioritário`: localização confirmada, taxa > 50% e mínimo configurável de tentativas.
- Tentativas inválidas, falhas técnicas e números inválidos não devem ser contados como tentativas válidas no denominador.

A confirmação de localização não é inferida pela taxa de atendimento.

## Implantação em Windows Server

Veja `deploy/windows/INSTALACAO.md`. Para acesso remoto, use VPN corporativa e HTTPS em proxy reverso/IIS ou gateway aprovado pela TI. Nunca exponha a porta do PostgreSQL à internet.

## Limitações conhecidas da versão inicial

- A autenticação e autorização por perfil estão no backend, mas a criação segura do primeiro administrador e o fluxo completo de recuperação de senha precisam ser concluídos antes de produção.
- A interface é um protótipo funcional e precisa de refinamento visual, tratamento de erros e testes de usabilidade.
- Não inclui integração com telefonia.
- Não inclui processamento assíncrono de planilhas grandes; dimensione e teste antes de importar grandes volumes.


## Exportação seletiva para mailing

O endpoint `GET /api/exports/mailing` gera CSV somente para `admin` e `operator`.
Parâmetros:
- `min_rate`: percentual mínimo; exporta apenas taxa **estritamente acima** do limite (padrão 50).
- `min_attempts`: mínimo de tentativas válidas (padrão 5).
- `confirmed_only`: exige localização confirmada (padrão `true`).

Exemplo, após autenticação, usando o token Bearer:
`GET /api/exports/mailing?min_rate=50&min_attempts=5&confirmed_only=true`

A taxa usa `answered / tentativas válidas`; `answered`, `no_answer`, `busy` e `voicemail` compõem o total válido. Números inválidos e falhas técnicas ficam fora do cálculo. A exportação não deve ser usada para contatos sem autorização ou fora da finalidade permitida. Antes de produção, adicione limites de volume, auditoria específica de exportação e controles contra exportação excessiva.


## Documentação com identidade visual

- `docs/Visao_Geral_Gestao_de_Telefones_Joao_Vitor_Ferreira.docx` — visão geral editável em Word.
- `docs/Visao_Geral_Gestao_de_Telefones_Joao_Vitor_Ferreira.pdf` — versão em PDF para apresentação e compartilhamento.
- `docs/Modelo_Relatorio_Operacional_Gestao_Telefones.docx` — modelo de relatório operacional editável.
- `docs/IDENTIDADE_VISUAL.md` — referência da identidade visual do projeto.
