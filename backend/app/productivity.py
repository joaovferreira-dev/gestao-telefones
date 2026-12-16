"""Regras de classificação e produtividade do Dump de Chamadas."""

import re
import unicodedata
from datetime import date, datetime


def cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat(sep=" ", timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def normalize_status(value) -> str:
    """Normaliza acentos, caixa, espaços e separadores."""
    text = unicodedata.normalize("NFKD", cell_text(value))
    plain = "".join(
        char for char in text
        if not unicodedata.combining(char)
    ).upper()
    return re.sub(r"[^A-Z0-9]+", " ", plain).strip()


# Categorias e status originais aprovados.
DUMP_STATUS_CATEGORIES = {
    "1. Número inválido": {
        "Numero Invalido",
    },
    "2. Mensagem automática / Caixa postal": {
        "Anunciadora",
        "Mensagem de Operadora",
        "SECRETARIA ELETRONICA OU CAIXA POSTAL",
    },
    "3. Não atende / Ocupado": {
        "Nao Atende",
        "Ocupado",
    },
    "4. Falha técnica / Ligação sem áudio": {
        "Silencio",
        "Falha da Operadora",
        "LIGACAO MUDA",
        "LIGACAO RUIM",
    },
    "5. Contato interrompido / Retorno solicitado": {
        "HangUp",
        "LIGACAO INTERROMPIDA",
        "CONTATO DESLIGOU",
        "CONTATO DESLIGOU CPC",
        "SOLICITA CONTATO EM OUTRO DIA_HORA_CPC",
    },
    "6. Sem classificação": {
        "Sem Tabula ao",
        "Sem Tabula‡ao",
        "TEMPO DE TABULACAO EXCEDIDA",
        "NoDisposition",
    },
    "7. Recado": {
        "RECADO",
        "RECADO COM RETORNO NO DIA_HORA COM",
        "RECADO NA RESIDENCIA COM",
    },
    "8. Cliente não localizado / Óbito": {
        "DESCONHECE O CLIENTE_ALTO ATRITO",
        "INFORMACAO_Obito",
        "perderam contato com o cliente",
    },
    "9. Sem acordo / Pendência / Contestação": {
        "SEM PREVISAO DE PAGAMENTO_Sem Condicoes",
        "INFORMACAO_Se recusa a confirmar dados",
        "INFORMACAO_Outros",
        "INFORMACAO_Sem divida disponivel",
        "INFORMACAO_Alega Pagamento cedente",
        "INFORMACAO_Alega Fraude",
        "INFORMACAO_Desconhece Divida",
    },
    "10. Promessa de pagamento / Entrega amigável": {
        "ENTREGA AMIGAVEL",
        "Promessa de pagamento",
    },
}


# Categorias 2 a 5 são classificadas como Produtivo.
# Categorias 7, 9 e 10 são classificadas como CPC.
# Categorias 1, 6 e 8 ficam em Outros.
PRODUCTIVE_CATEGORIES = {
    "2. Mensagem automática / Caixa postal",
    "3. Não atende / Ocupado",
    "4. Falha técnica / Ligação sem áudio",
    "5. Contato interrompido / Retorno solicitado",
}
CPC_CATEGORIES = {
    "7. Recado",
    "9. Sem acordo / Pendência / Contestação",
    "10. Promessa de pagamento / Entrega amigável",
}

OTHER_CATEGORIES = {
    "1. Número inválido",
    "6. Sem classificação",
    "8. Cliente não localizado / Óbito",
}

_STATUS_CATEGORY_LOOKUP = {
    normalize_status(status): category
    for category, statuses in DUMP_STATUS_CATEGORIES.items()
    for status in statuses
}

# Mantido para compatibilidade com código que utilize esta constante.
PRODUCTIVE_DUMP_STATUSES = {
    status
    for category, statuses in DUMP_STATUS_CATEGORIES.items()
    if category in PRODUCTIVE_CATEGORIES
    for status in statuses
}

PRODUCTIVE_DUMP_STATUS_KEYS = {
    normalize_status(status)
    for status in PRODUCTIVE_DUMP_STATUSES
}


def classify_dump_status(value) -> str:
    """Retorna a categoria aprovada ou 'Desconhecido'."""
    normalized = normalize_status(value)
    return _STATUS_CATEGORY_LOOKUP.get(normalized, "Desconhecido")
def classify_dump_group(value) -> str:
    """Classifica o registro em Produtivo, CPC ou Outros."""
    category = classify_dump_status(value)

    if category in PRODUCTIVE_CATEGORIES:
        return "Produtivo"

    if category in CPC_CATEGORIES:
        return "CPC"

    return "Outros"

def is_productive_dump_status(value) -> bool:
    """Indica se o resultado conta como produtivo na taxa geral."""
    return classify_dump_status(value) in PRODUCTIVE_CATEGORIES

def classify_telephony_record(classification_filter, operational_class) -> str:
    """Classificação operacional exclusiva da planilha diária."""

    classification = normalize_status(classification_filter)
    operational = normalize_status(operational_class)

    # Black List sempre tem prioridade.
    if operational == "BLACKLIST":
        return "BLACKLIST"

    # CPC é um grupo independente de Produtivo.
    if classification == "CPC" or operational == "CPC":
        return "CPC"

    # Alô conta como Produtivo, exceto nos casos já tratados acima.
    if classification == "ALO":
        return "PRODUTIVO"

    # Respeita a classificação operacional oficial.
    if operational == "PRODUTIVO":
        return "PRODUTIVO"

    return "OUTROS"