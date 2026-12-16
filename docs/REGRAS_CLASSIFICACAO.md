# Regras de classificação

## Status de localização
- `confirmed`: operador autorizado confirmou que o telefone pertence ao contato procurado.
- `unconfirmed`: ainda não há confirmação confiável.
- `incorrect`: número incorreto ou não relacionado ao contato.

A taxa de atendimento não determina o status de localização.

## Tentativas válidas para a taxa
Entram no denominador: `answered`, `no_answer`, `busy`, `voicemail`.
Não entram: `invalid_number` e `failed`.

## Taxa
`taxa = atendimentos humanos / tentativas válidas * 100`

O resultado `answered` representa atendimento humano confirmado pela regra operacional da empresa. Se a telefonia não distinguir pessoa, caixa postal e URA, documentar essa limitação.

## Prioritário
Um contato é prioritário quando:
1. `location_status == confirmed`;
2. tem pelo menos `MIN_ATTEMPTS_FOR_PRIORITY` tentativas válidas;
3. taxa de atendimento estritamente maior que 50%.

A quantidade mínima deve ser aprovada pela área usuária. O valor inicial sugerido é 5.

## Exportação para mailing
A exportação padrão inclui apenas localização confirmada, no mínimo 5 tentativas válidas e taxa estritamente superior a 50%. Os limites podem ser ajustados por parâmetros do endpoint. Restringir a função a usuários autorizados e observar a finalidade e a base legal do uso dos dados.
