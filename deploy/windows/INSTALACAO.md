# Instalação inicial no Windows Server

![Logo João Vitor Ferreira — TI, IA, Desenvolvimento & Automação](../../docs/assets/logo-joao-ferreira.png)

**Responsável pelo projeto:** João Vitor Ferreira — TI • IA • Desenvolvimento & Automação.


Este roteiro é para desenvolvimento/homologação. A produção exige hardening e checklist em `docs/CHECKLIST_PRODUCAO.md`.

## 1. PostgreSQL
1. Instale uma versão suportada do PostgreSQL.
2. Crie um banco `phone_registry` e um usuário exclusivo `phone_app`.
3. Conceda apenas os privilégios necessários ao banco/esquema.
4. Configure o firewall para não permitir conexões de internet ao PostgreSQL.
5. Faça backup inicial e documente como restaurar.

## 2. Backend
No PowerShell, entre na pasta `backend`:
```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env
```
Preencha `DATABASE_URL` e gere um `JWT_SECRET` aleatório com pelo menos 32 bytes de entropia. Não compartilhe nem versione `.env`.

Para teste local:
```powershell
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## 3. Frontend
```powershell
cd ..\frontend
npm install
Copy-Item .env.example .env
npm run build
```
Publique a pasta `dist` em servidor web aprovado, ou sirva via proxy reverso. Não exponha o servidor Vite de desenvolvimento à rede corporativa.

## 4. Acesso interno/remoto
- Acesso interno: publique a aplicação somente na rede autorizada.
- Acesso remoto: VPN corporativa + HTTPS com certificado válido.
- Restrinja portas por firewall e use contas individuais.
- Nunca exponha `/docs` publicamente em produção.

## 5. Execução como serviço
Para produção, use o mecanismo corporativo aprovado para serviços Windows (por exemplo, serviço gerenciado pelo time de infraestrutura ou wrapper revisado), com conta de serviço de privilégio mínimo, logs rotacionados e reinício controlado. Não use `--reload` em produção.
