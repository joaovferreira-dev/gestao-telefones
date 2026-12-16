# Checklist antes de produção

- [ ] Definir proprietário do sistema e finalidade legal do tratamento.
- [ ] Validar base legal, transparência, retenção e atendimento aos direitos aplicáveis da LGPD.
- [ ] Criar procedimento seguro para primeiro administrador; não usar credenciais padrão.
- [ ] Ativar MFA para administradores e acesso remoto.
- [ ] Migrar de `create_all()` para Alembic e versionar migrações.
- [ ] Configurar HTTPS com certificado válido e VPN corporativa.
- [ ] Restringir firewall; PostgreSQL acessível apenas pelo backend.
- [ ] Armazenar segredos em cofre/variáveis protegidas, nunca no repositório.
- [ ] Implementar rate limiting, bloqueio progressivo de login e expiração/revogação de sessões.
- [ ] Revisar CORS para domínios reais; não usar origens amplas.
- [ ] Proteger uploads, validar tamanho e conteúdo, manter arquivos fora da webroot e remover temporários.
- [ ] Revisar auditoria para evitar registrar dados pessoais desnecessários.
- [ ] Criar backup criptografado e testar restauração.
- [ ] Testar autorização por perfil e tentativas de acesso indevido.
- [ ] Testes automatizados unitários, integração, importação e carga.
- [ ] Definir monitoramento, alertas, atualização de dependências e resposta a incidentes.
- [ ] Testar em homologação com dados fictícios antes de dados reais.
