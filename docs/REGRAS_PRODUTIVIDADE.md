# Regras de produtividade aprovadas

## Base sistema externo
Todos os registros importados da Base sistema externo recebem `productive = true`. O indicador de telefones sistema externo conta números normalizados distintos, não o número de linhas sistema externo.

## Dump de Chamadas
Somente estes status são produtivos (normalização de caixa, acentos e espaços é aplicada antes da comparação):

- `CONTATO DESLIGOU`
- `CONTATO DESLIGOU CPC`
- `DESCONHECE O CLIENTE _ALTO ATRITO`
- `ENTREGA AMIGAVEL`
- `HangUp`
- `INFORMACAO_Alega Fraude`
- `INFORMACAO_Alega Pagamento cedente`
- `INFORMACAO_Desconhece Divida`
- `INFORMACAO_Obito`
- `INFORMACAO_Outros`
- `INFORMACAO_Se recusa a confirmar dados`
- `INFORMACAO_Sem divida disponivel`
- `LIGACAO INTERROMPIDA`
- `LIGACAO RUIM`
- `perderam contato com o cliente`
- `Promessa de pagamento`
- `RECADO`
- `RECADO COM RETORNO NO DIA_HORA COM`
- `RECADO NA RESIDENCIA COM`
- `SEM PREVISAO DE PAGAMENTO_Sem Condicoes`
- `SOLICITA CONTATO EM OUTRO DIA_HORA_CPC`
- `TEMPO DE TABULACAO EXCEDIDA`

Os outros status encontrados no Dump são preservados como `productive = false`, não apagados. A contagem de produtividade é calculada como tentativas com `productive = true` divididas pelo total de tentativas importadas no Dump.
