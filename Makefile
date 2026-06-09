.PHONY: install dev test lint format serve clean docker-build docker-run

VENV := .venv/bin
PYTHON := $(VENV)/python
PIP := $(VENV)/pip

# --- Development ---

install:  ## Install production dependencies
	$(PIP) install -r requirements.txt

dev:  ## Install all dependencies including dev tools
	$(PIP) install -e ".[dev]"

# --- Server ---

serve:  ## Start the workflow console server
	$(PYTHON) -m uvicorn src.review.server:app --host 0.0.0.0 --port 8000 --reload

serve-prod:  ## Start in production mode
	ENV=production $(VENV)/uvicorn src.review.server:app --host 0.0.0.0 --port 8000 --workers 4

# --- Quality ---

test:  ## Run all tests
	$(PYTHON) -m pytest tests/ -v

test-cov:  ## Run tests with coverage report
	$(PYTHON) -m pytest tests/ -v --cov=src --cov-report=term-missing

lint:  ## Run linter
	$(VENV)/ruff check src/ tests/

format:  ## Format code
	$(VENV)/ruff format src/ tests/
	$(VENV)/ruff check --fix src/ tests/

typecheck:  ## Run type checker
	$(VENV)/mypy src/

# --- Docker ---

docker-build:  ## Build Docker image
	docker build -t langgraph-hitl:latest .

docker-run:  ## Run container (requires .env file)
	docker run --rm -p 8000:8000 --env-file .env langgraph-hitl:latest

# --- Utilities ---

clean:  ## Remove build artifacts
	rm -rf __pycache__ .pytest_cache .mypy_cache .ruff_cache dist/ build/ *.egg-info
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true

help:  ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-15s\033[0m %s\n", $$1, $$2}'

.DEFAULT_GOAL := help
