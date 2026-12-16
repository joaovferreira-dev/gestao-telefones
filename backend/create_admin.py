"""Cria o primeiro usuário administrador por prompt interativo.
Execute na pasta backend depois de configurar o arquivo .env.
"""
import getpass
from sqlalchemy import select
from app.db import Base, engine, SessionLocal
from app.models import User
from app.security import hash_password


def main():
    Base.metadata.create_all(bind=engine)
    name = input('Nome do administrador: ').strip()
    email = input('E-mail corporativo: ').strip().lower()
    if not name or not email:
        raise SystemExit('Nome e e-mail são obrigatórios.')
    password = getpass.getpass('Senha (mínimo 12 caracteres): ')
    confirm = getpass.getpass('Confirme a senha: ')
    if password != confirm:
        raise SystemExit('As senhas não conferem.')
    try:
        hashed = hash_password(password)
    except ValueError as exc:
        raise SystemExit(str(exc))
    with SessionLocal() as db:
        if db.scalar(select(User).where(User.email == email)):
            raise SystemExit('Já existe usuário com esse e-mail.')
        user = User(name=name, email=email, password_hash=hashed, role='admin', active=True)
        db.add(user)
        db.commit()
        print(f'Administrador criado com sucesso: {email}')
        print('Guarde a senha em um gerenciador corporativo. Ela não foi gravada em texto puro.')

if __name__ == '__main__':
    main()
