# OpsRecon

[English version](README.en.md)

Conciliação diária de arquivos operacionais na AWS, sem servidores. Um arquivo chega ao S3, o fluxo valida, compara o lado interno com o do custodiante, grava o resultado em Parquet e envia por e-mail um relatório com as divergências.

Projeto de portfólio. Todos os dados são fictícios e gerados por script.

## Veja funcionando em um minuto

Não precisa de conta na AWS, porque o S3 e o SNS são simulados. Requer Python 3.13.

```bash
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python scripts/demo_local.py
```

Abra `data/demo/report.html`. Para publicar na sua conta, siga o [guia de instalação](docs/SETUP.md).

## Como funciona

```mermaid
flowchart LR
    A[Arquivo diário<br/>CSV ou JSON] --> B[(S3<br/>incoming/)]
    B -->|Object Created| C[EventBridge]
    C --> D

    subgraph D[Step Functions]
        direction LR
        V[Validar] -->|válido| R[Conciliar]
        R --> S[Resumir<br/>opcional]
        S --> N[Notificar]
        V -->|inválido| N
    end

    V -.-> Q[(S3<br/>quarantine/)]
    R -.-> P[(S3<br/>processed/)]
    S -.-> K[Bedrock<br/>Claude]
    N --> E[SNS<br/>e-mail com link]
    D -->|falha| F[SQS<br/>fila de erros]
    F --> W[CloudWatch<br/>alarme]
```

1. O EventBridge percebe o arquivo em `incoming/AAAA-MM-DD/` e inicia o fluxo.
2. **Validar** confere formato, colunas e valores. Um arquivo fora do contrato vai para `quarantine/`, junto com a lista de erros.
3. **Conciliar** compara os dois lados com pandas e grava o resultado em `processed/`.
4. **Resumir** descreve as divergências em texto, com o Claude no Bedrock. Vem desligado (`enable_ai_summary`).
5. **Notificar** gera o relatório em HTML e envia um link temporário pelo SNS.
6. Uma falha em qualquer etapa obrigatória vai para a fila de erros e dispara um alarme.

## Contrato do arquivo

Um único arquivo traz os dois lados da operação, diferenciados pela coluna `source`. O CSV usa vírgula e UTF-8. O JSON é uma lista de objetos com os mesmos campos.

| Coluna | Formato | Exemplo |
|---|---|---|
| `operation_id` | até 64 letras, números, `_`, `.` ou `-` | `OP-20261217-000001` |
| `source` | `INTERNAL` ou `CUSTODIAN` | `INTERNAL` |
| `trade_date` | `AAAA-MM-DD` | `2026-12-17` |
| `account_id` | até 32 letras, números, `_`, `.` ou `-` | `ACC0042` |
| `asset` | até 32 letras maiúsculas, números, `_`, `.` ou `-` | `ALFA3` |
| `side` | `BUY` ou `SELL` | `BUY` |
| `quantity`, `unit_price`, `gross_amount` | maior que zero, ponto decimal, até 8 casas | `1050.00` |
| `currency` | três letras maiúsculas | `BRL` |

## Tipos de divergência

| Tipo | Significado |
|---|---|
| `MISSING_IN_CUSTODIAN`, `MISSING_IN_INTERNAL` | A operação só existe de um lado |
| `DUPLICATED` | A operação aparece mais de uma vez no mesmo lado |
| `QUANTITY_MISMATCH`, `PRICE_MISMATCH`, `AMOUNT_MISMATCH` | Os números diferem além da tolerância |
| `ASSET_`, `SIDE_`, `ACCOUNT_ID_`, `TRADE_DATE_`, `CURRENCY_MISMATCH` | O cadastro da operação difere |

O impacto é a diferença entre os valores brutos dos dois lados. Ele é somado por moeda, nunca entre moedas.

## Decisões de projeto

| Decisão | Motivo | O que se perde |
|---|---|---|
| Step Functions, em vez de uma Lambda chamar a outra | Tentativas, tratamento de erro e histórico ficam no orquestrador | Mais um serviço para conhecer |
| `Decimal`, em vez de `float` | Tolerância de um centavo exige conta exata | Processamento mais lento |
| Arquivo inválido é recusado inteiro | Descartar só a linha ruim criaria uma falsa operação ausente | Um erro segura o arquivo do dia |
| Cada execução lê a versão exata do objeto que a iniciou | Um reenvio no meio do caminho não mistura dados | Exige versionamento no bucket |
| Chaves de saída fixas por data e arquivo | Reprocessar substitui o resultado, sem duplicar | A versão anterior fica só no histórico do S3 |
| O resumo por IA não bloqueia o fluxo | Se o modelo falhar, o relatório sai sem o texto | O leitor pode receber um relatório sem resumo |

## Segurança

- **Sem chave fixa.** O GitHub Actions assume papéis temporários por OIDC. A confiança usa os IDs imutáveis do dono e do repositório.
- **Plan e apply separados.** Pull requests usam um papel que lê a conta e só escreve o arquivo de trava do estado (`*.tflock`). Só o ambiente `production` assume o papel que altera recursos.
- **Um papel por Lambda.** Cada função acessa apenas as pastas de que precisa.
- **Limite de permissões.** Os papéis criados pela pipeline têm um teto, então ela não consegue criar um administrador.
- **Dados.** O bucket é privado, criptografado e só aceita TLS. Os tópicos SNS usam uma chave KMS da conta. O modelo de IA não recebe contas de clientes.

O papel de apply usa curingas por serviço (`lambda:*`, por exemplo), restritos aos recursos com prefixo `opsrecon-`. Numa conta de produção, o próximo passo seria trocá-los pelas ações registradas no CloudTrail.

## Operação

- Logs em JSON, com o nome da execução em cada linha.
- Métricas de negócio no namespace `OpsRecon`: divergências, taxa de conciliação e quarentena.
- Painel no CloudWatch e quatro alarmes.
- [Runbook de incidentes](docs/RUNBOOK.md)
- [Como destruir tudo](docs/DESTROY.md)

Nenhum recurso é cobrado por hora ligada. Há um alerta de orçamento em US$ 5 por mês, que avisa mas não bloqueia gastos.

## Limitações

- O fluxo não avisa quando o arquivo do dia **não** chega.
- A entrega é "pelo menos uma vez". Em casos raros, o mesmo relatório pode ser enviado duas vezes.
- Arquivos acima de 20 MB vão para a quarentena. Volumes maiores pedem Glue ou ECS.
- O link do relatório vale até uma hora e pode expirar antes, junto com a sessão da Lambda.

## Estrutura

```
src/opsrecon/       código das Lambdas
tests/              testes com a AWS simulada (moto)
scripts/            gerador de dados e demonstração local
infra/bootstrap/    estado remoto, OIDC e papéis da pipeline (aplicado uma vez)
infra/main/         aplicação (aplicada pela pipeline)
.github/workflows/  lint, testes, plan e apply
docs/               instalação, runbook e destruição
```
