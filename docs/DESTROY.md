# Como destruir tudo

**Apaga todos os dados e relatórios, sem volta.** Baixe antes o que quiser guardar.

Faça isso da sua máquina. O papel da pipeline não pode apagar dados, de propósito.

## 1. Pausar a pipeline

Sem essa variável, um push não recria os recursos:

```bash
gh variable delete AWS_ACCOUNT_ID --repo lisanogueira/OpsRecon
```

## 2. Entrar na AWS

```bash
aws login
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
eval "$(aws configure export-credentials --format env)"
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
```

## 3. Destruir a aplicação

```bash
cd infra/main
cp terraform.tfvars.example terraform.tfvars   # preencha com os valores usados no deploy
terraform init \
  -backend-config="bucket=opsrecon-tfstate-$ACCOUNT" \
  -backend-config="region=us-east-1"

# Primeiro libera a exclusão do bucket com dados, depois destrói.
terraform apply -var force_destroy=true
terraform destroy -var force_destroy=true
cd ../..
```

Só siga em frente se o `destroy` terminar sem erros. O próximo passo apaga o estado, e sem ele o Terraform não sabe mais o que existe.

## 4. Destruir o bootstrap

Em `infra/bootstrap/main.tf`, altere o bucket do estado:

```hcl
resource "aws_s3_bucket" "state" {
  bucket        = local.state_bucket
  force_destroy = true

  lifecycle {
    prevent_destroy = false
  }
}
```

Se o provedor OIDC do GitHub é usado por outros projetos, preserve-o antes com `terraform state rm aws_iam_openid_connect_provider.github`.

```bash
cd infra/bootstrap
terraform apply
terraform destroy
```

Não envie essa alteração para o Git.

## 5. Conferir

```bash
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
aws s3 ls | grep opsrecon
aws lambda list-functions --query "Functions[?starts_with(FunctionName,'opsrecon')].FunctionName"
aws logs describe-log-groups --log-group-name-prefix /aws/lambda/opsrecon --query "logGroups[].logGroupName"
aws iam list-roles --query "Roles[?starts_with(RoleName,'opsrecon')].RoleName"
```

Todas as respostas devem vir vazias. Confira o faturamento no dia seguinte, porque a AWS leva algumas horas para atualizar os custos.
