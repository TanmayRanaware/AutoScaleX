# Kubernetes Deployment Guide

## Prerequisites

- Kubernetes cluster (minikube, kind, or cloud)
- kubectl configured
- Docker or container runtime

## Deployment Steps

### 1. Create Namespace

```bash
kubectl apply -f namespace.yaml
```

### 2. Deploy Mock Service

```bash
kubectl apply -f mock-service.yaml
```

### 3. Deploy Metrics Collector

First, create a ConfigMap with the actual collector script:

```bash
kubectl create configmap metrics-collector-script \
  --from-file=../metrics/collector.py \
  -n autoscalex
```

Then deploy:

```bash
kubectl apply -f metrics-collector.yaml
```

### 4. Deploy Autoscaler

Build and push the autoscaler image, or use a local build. For development:

```bash
# Build autoscaler binary
cd ../autoscaler
go build -o autoscaler

# Create a Docker image or use init container approach
```

Then deploy:

```bash
kubectl apply -f autoscaler.yaml
```

### 5. Verify Deployment

```bash
# Check all pods
kubectl get pods -n autoscalex

# Check autoscaler logs
kubectl logs -f deployment/autoscaler -n autoscalex

# Check metrics collector
kubectl logs -f deployment/metrics-collector -n autoscalex
```

## Configuration

Edit the autoscaler deployment to adjust:
- `--min-replicas`: Minimum number of replicas
- `--max-replicas`: Maximum number of replicas
- `--p99-threshold`: P99 latency threshold in milliseconds
- `--cpu-threshold`: CPU utilization threshold percentage
- `--check-interval`: How often to check metrics

## Testing

Run the load generator against the mock service:

```bash
# Port-forward to access services
kubectl port-forward svc/mock-service 8000:80 -n autoscalex
kubectl port-forward svc/metrics-collector 8080:8080 -n autoscalex

# Run load generator
cd ../loadgen
python loadgen.py --target=http://localhost:8000 \
  --metrics-url=http://localhost:8080 \
  --pattern=burst \
  --rate=100 \
  --burst-rate=1000 \
  --duration=300
```

## Troubleshooting

- Check autoscaler logs for scaling decisions
- Verify metrics collector is receiving data
- Ensure RBAC permissions are correct
- Check resource limits if pods are being evicted
