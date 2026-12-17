# Instalação

Reserve cerca de 30 minutos. Nenhuma chave fixa da AWS é criada. Você entra pelo navegador uma vez, e depois a pipeline usa credenciais temporárias.

## Antes de começar

- Conta na AWS, com MFA ativo e um usuário de acesso administrativo. Evite usar o usuário root.
- [AWS CLI](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html) 2.32 ou mais recente.
- [Terraform](https://developer.hashicorp.com/terraform/install) 1.10 ou mais recente.
- [GitHub CLI](https://cli.github.com/), com `gh auth login` feito.

Os comandos são para bash. No Windows, use o WSL.

## 1. Conferir o repositório

O repositório é `lisanogueira/OpsRecon`, com essa capitalização. O `sub` do OIDC distingue maiúsculas de minúsculas. Os IDs imutáveis abaixo já são o padrão do bootstrap (`repository_owner_id` e `repository_id`).

```bash
gh api repos/lisanogueira/OpsRecon --jq '"github_owner_id = \"\(.owner.id)\"\ngithub_repository_id = \"\(.id)\""'
```

O resultado esperado é `119270950` e `1501072175`. O `sub` de um pull request fica `repo:lisanogueira@119270950/OpsRecon@1501072175:pull_request`. O apply, no ambiente `production`, termina em `:environment:production`.

## 2. Entrar na AWS

```bash
aws login
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
eval "$(aws configure export-credentials --format env)"
aws sts get-caller-identity
```

Confira se a conta mostrada é a certa. As linhas do meio entregam a credencial temporária ao Terraform. Ela dura poucos minutos. Se expirar, repita as duas.

## 3. Aplicar o bootstrap

```bash
cd infra/bootstrap
cp terraform.tfvars.example terraform.tfvars   # preencha a conta e os dois IDs
terraform init
terraform plan
terraform apply
cd ../..
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
```

O `unset` descarta a credencial temporária, e a AWS CLI volta a usar a sessão do `aws login`.

Guarde o arquivo `infra/bootstrap/terraform.tfstate` em local seguro. Ele não vai para o Git, e você precisará dele para destruir tudo.

Se o erro for `EntityAlreadyExists` no provedor OIDC, a conta já confia no GitHub. Importe o provedor e aplique de novo:

```bash
terraform import aws_iam_openid_connect_provider.github \
  arn:aws:iam::SUA_CONTA:oidc-provider/token.actions.githubusercontent.com
```

Nesse caso, outros projetos usam o mesmo provedor. Não o destrua no fim.

## 4. Configurar o GitHub

```bash
REPO=lisanogueira/OpsRecon
gh variable set AWS_ACCOUNT_ID --repo $REPO --body "SUA_CONTA"
gh variable set AWS_REGION --repo $REPO --body "us-east-1"
gh secret set NOTIFICATION_EMAIL --repo $REPO   # o valor é pedido na tela
```

Enquanto `AWS_ACCOUNT_ID` ou `NOTIFICATION_EMAIL` não existirem, `pipeline.yml` termina em verde e avisa que o Terraform foi pulado. O `ci.yml` não usa a AWS.

Crie o ambiente `production` e aceite deploys só da `main`:

```bash
gh api -X PUT repos/$REPO/environments/production --input - <<'JSON'
{"deployment_branch_policy": {"protected_branches": false, "custom_branch_policies": true}}
JSON
gh api -X POST repos/$REPO/environments/production/deployment-branch-policies -f name=main
```

Não pule essa parte. Sem ela, qualquer branch poderia assumir o papel que altera a conta.

## 5. Enviar uma alteração

Trabalhe numa branch e abra um pull request. O `ci.yml` roda lint, testes e `terraform validate`. O `pipeline.yml` publica o `terraform plan` no pull request e aplica no push da `main`, ou com `gh workflow run pipeline.yml --ref main`.

Os `.terraform.lock.hcl` já estão no repositório. Gere de novo só se mudar o provedor:

```bash
for stack in bootstrap main; do
  terraform -chdir=infra/$stack init -backend=false
  terraform -chdir=infra/$stack providers lock -platform=linux_amd64 -platform=darwin_arm64
done
```

O `.gitignore` deixa de fora `terraform.tfstate`, `terraform.tfvars` e `.terraform/`. Antes de commitar, `git status` não pode listar esses arquivos. O estado do bootstrap continua só na sua máquina.

O merge na `main` inicia o apply. Acompanhe com `gh run watch`.

Chegam dois e-mails da AWS pedindo confirmação, um para relatórios e outro para alertas. **Confirme os dois**, ou nenhum aviso será entregue.

## 6. Testar de verdade

```bash
python scripts/generate_data.py
BUCKET=opsrecon-prod-data-SUA_CONTA
aws s3 cp data/incoming/ s3://$BUCKET/incoming/ --recursive
```

O e-mail com o relatório deve chegar em um ou dois minutos. Teste também a quarentena:

```bash
python scripts/generate_data.py --invalid
aws s3 cp data/incoming/ s3://$BUCKET/incoming/ --recursive --exclude "*" --include "*_invalido*"
```

## 7. Ligar o resumo por IA (opcional)

1. No console do Bedrock, na mesma região, abra o Claude Haiku 5.5 no playground e envie uma mensagem. Se a AWS pedir dados de uso, preencha. Isso libera o modelo na conta.
2. Ligue a opção e rode a pipeline:

```bash
gh variable set ENABLE_AI_SUMMARY --repo $REPO --body "true"
gh workflow run pipeline.yml --repo $REPO --ref main
```

O modelo padrão usa um perfil `global.`, que pode processar a chamada em qualquer região da AWS. Com dados reais, avalie antes as regras de residência de dados e troque `bedrock_model_id` se precisar.

## Como mudar algo depois

Crie uma branch e abra um pull request. O `terraform plan` aparece como comentário, e o merge na `main` aplica.
