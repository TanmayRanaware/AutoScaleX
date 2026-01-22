.PHONY: build test deploy clean

# Build the autoscaler
build-autoscaler:
	cd autoscaler && go build -o autoscaler .

# Build all components
build: build-autoscaler
	@echo "Build complete"

# Run tests
test:
	cd autoscaler && go test ./...
	cd metrics && python -m pytest tests/ || echo "No tests yet"
	cd loadgen && python -m pytest tests/ || echo "No tests yet"

# Deploy to Kubernetes
deploy:
	kubectl apply -f k8s/namespace.yaml
	kubectl apply -f k8s/mock-service.yaml
	kubectl apply -f k8s/metrics-collector.yaml
	kubectl apply -f k8s/autoscaler.yaml

# Clean build artifacts
clean:
	rm -f autoscaler/autoscaler
	rm -f loadgen/loadgen
	find . -type d -name __pycache__ -exec rm -r {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete

# Install Python dependencies
install-deps:
	pip install -r metrics/requirements.txt
	pip install -r loadgen/requirements.txt

# Run local development setup
dev-setup: install-deps build
	@echo "Development environment ready"

# Format code
format:
	cd autoscaler && go fmt ./...
	cd metrics && black *.py || echo "black not installed"
	cd loadgen && black *.py || echo "black not installed"

# Lint code
lint:
	cd autoscaler && golangci-lint run || echo "golangci-lint not installed"
	cd metrics && pylint *.py || echo "pylint not installed"
	cd loadgen && pylint *.py || echo "pylint not installed"
