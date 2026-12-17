# Runbook de incidentes

Antes de tudo, entre na AWS (`aws login`) e defina as variáveis:

```bash
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
REGION=us-east-1
BUCKET=opsrecon-prod-data-$ACCOUNT
MACHINE=arn:aws:states:$REGION:$ACCOUNT:stateMachine:opsrecon-prod-reconciliation
QUEUE=https://sqs.$REGION.amazonaws.com/$ACCOUNT/opsrecon-prod-errors
export AWS_REGION=$REGION
```

| O que aconteceu | Vá para |
|---|---|
| Alarme `execution-failed`, `execution-timed-out` ou `error-queue` | [Falha no fluxo](#falha-no-fluxo) |
| Alarme `file-quarantined` ou e-mail de quarentena | [Arquivo em quarentena](#arquivo-em-quarentena) |
| O arquivo foi enviado e nada aconteceu | [Nenhum e-mail chegou](#nenhum-e-mail-chegou) |
| O relatório veio sem o resumo por IA | [Resumo ausente](#resumo-ausente) |
| O link do relatório não abre | [Link expirado](#link-expirado) |

## Falha no fluxo

**1. Encontre a causa.**

```bash
aws stepfunctions list-executions --state-machine-arn $MACHINE --max-results 10
aws stepfunctions get-execution-history --execution-arn ARN_DA_EXECUCAO --reverse-order --max-results 5
aws sqs receive-message --queue-url $QUEUE --max-number-of-messages 10 --visibility-timeout 30
```

A mensagem da fila traz o erro e o evento original. Se ela tiver o campo `detail-type`, o EventBridge não conseguiu iniciar o fluxo.

**2. Veja os logs.** No CloudWatch Logs Insights, selecione os grupos `/aws/lambda/opsrecon-prod-*`:

```
fields @timestamp, step, message, exception
| filter execution = "NOME_DA_EXECUCAO"
| sort @timestamp asc
```

**3. Corrija.**

| Sinal | Causa provável | Ação |
|---|---|---|
| `AccessDenied` | Permissão faltando após uma mudança | Corrija no Terraform, por pull request |
| `Runtime.OutOfMemory` ou `signal: killed` | Arquivo grande demais para a memória | Aumente `memory` em `infra/main/lambda.tf` |
| `Task timed out` ou `States.Timeout` | Volume acima do esperado | Aumente `timeout` e investigue o volume |
| `Runtime.ImportModuleError` | Layer do pandas incompatível | Confira `pandas_layer_version` |
| Falha logo após um deploy | Regressão | Reverta o commit na `main` |

**4. Reprocesse.** Regravar o objeto gera um evento novo, e o resultado substitui o anterior.

```bash
KEY=incoming/AAAA-MM-DD/arquivo.csv
aws s3 cp s3://$BUCKET/$KEY s3://$BUCKET/$KEY --metadata-directive REPLACE
```

**5. Limpe a fila** depois de confirmar que o reprocessamento deu certo. O alarme volta ao normal sozinho. Apague só as mensagens que você tratou, usando o `ReceiptHandle` obtido no passo 1:

```bash
aws sqs delete-message --queue-url $QUEUE --receipt-handle "RECEIPT_HANDLE"
```

## Arquivo em quarentena

O fluxo funcionou e recusou um arquivo fora do contrato. Os dados do dia **não** foram conciliados.

O registro de erros fica ao lado da cópia, com o nome `<8 primeiros caracteres do etag>-<arquivo>.errors.json`. Exemplo: `a1b2c3d4-operacoes.csv.errors.json`.

```bash
aws s3 ls s3://$BUCKET/quarantine/AAAA-MM-DD/
aws s3 cp s3://$BUCKET/quarantine/AAAA-MM-DD/ETAG8-ARQUIVO.errors.json -
```

1. Leia os erros e avise quem gera o arquivo.
2. Peça um novo arquivo. Não edite os dados à mão, porque isso quebra a rastreabilidade.
3. Envie a versão corrigida para `incoming/AAAA-MM-DD/`.

## Nenhum e-mail chegou

Confira nesta ordem:

1. **O arquivo está no lugar certo?** O caminho é `incoming/AAAA-MM-DD/nome.csv`, e o nome precisa ter extensão.
2. **O fluxo rodou?** Use `aws stepfunctions list-executions --state-machine-arn $MACHINE --max-results 5`.
3. **A inscrição foi confirmada?** Se o resultado abaixo mostrar `PendingConfirmation`, procure o e-mail da AWS, inclusive no spam.

```bash
aws sns list-subscriptions-by-topic --topic-arn arn:aws:sns:$REGION:$ACCOUNT:opsrecon-prod-reports
```

## Resumo ausente

É o comportamento esperado quando o Bedrock falha. Os números do relatório continuam corretos, e não há urgência. Nos logs de `/aws/lambda/opsrecon-prod-summarize`, procure `step_failed`:

- `AccessDeniedException`: o modelo não foi liberado na conta. Veja o passo 7 do [guia de instalação](SETUP.md).
- `ThrottlingException`: limite de uso atingido. Reprocesse mais tarde.

O resumo também não aparece quando a opção está desligada ou não há divergências.

## Link expirado

Gere outro a partir do relatório já pronto:

```bash
aws s3 presign "s3://$BUCKET/reports/date=AAAA-MM-DD/file=ARQUIVO.csv/report.html" --expires-in 900
```

## Depois do incidente

Registre o que aconteceu, quando foi percebido, a causa e o que evitaria a repetição. Se o runbook não ajudou, corrija-o no mesmo pull request.
