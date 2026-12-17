.PHONY: install lint test demo data

install: ## Instala as dependências de desenvolvimento
	pip install -r requirements-dev.txt

lint: ## Lint do Python e do Terraform
	ruff check .
	ruff format --check .
	terraform fmt -check -recursive infra

test: ## Testes com a AWS simulada
	pytest --cov

demo: ## Fluxo completo local, sem conta na AWS
	python scripts/demo_local.py

data: ## Gera um arquivo diário fictício em data/incoming/
	python scripts/generate_data.py
