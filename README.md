# AutoScaleX - Production-Grade Service Autoscaling & Reliability System

## Overview

AutoScaleX is a custom Kubernetes autoscaling system designed to maintain 99.9% availability under burst traffic by scaling based on P99 latency and CPU cgroup metrics. The system includes comprehensive reliability guarantees including circuit breakers, graceful degradation, and backpressure handling.

## Architecture

```
┌─────────────────┐
│  Load Generator │ ────┐
└─────────────────┘     │
                        │
┌─────────────────┐     │     ┌──────────────────┐
│  Mock Service   │ ◄────┼─────│  Metrics Collector│
└─────────────────┘     │     │  (Python)        │
                        │     └──────────────────┘
┌─────────────────┐     │              │
│  Autoscaler     │ ◄────┘              │
│  (Go Controller)│                     │
└─────────────────┘                     │
         │                              │
         ▼                              ▼
┌─────────────────┐         ┌──────────────────┐
│  Kubernetes API │         │  CPU Cgroup Stats │
│  (client-go)    │         │  /sys/fs/cgroup   │
└─────────────────┘         └──────────────────┘
```

### Components

1. **Autoscaler Controller (Go)**: Core scaling logic with Kubernetes integration
2. **Metrics Collector (Python)**: Aggregates P99 latency and CPU metrics
3. **Load Generator**: High-concurrency traffic simulation
4. **Mock Service**: Test target for autoscaling validation

## Features

- **Intelligent Scaling**: Based on P99 latency and CPU cgroup utilization
- **Cooldown Windows**: Prevents thrashing during rapid changes
- **Circuit Breakers**: Automatic failure detection and recovery
- **Graceful Degradation**: Maintains service under overload
- **Backpressure Handling**: Prevents cascading failures
- **Burst Traffic Support**: Handles sudden traffic spikes

## Quick Start

### Prerequisites

- Kubernetes cluster (minikube, kind, or cloud)
- Go 1.21+
- Python 3.9+
- kubectl configured

### Installation

```bash
# Build autoscaler
cd autoscaler
go build -o autoscaler

# Install Python dependencies
cd metrics
pip install -r requirements.txt

# Deploy to Kubernetes
kubectl apply -f k8s/
```

## Performance Targets

- **Availability**: 99.9% uptime
- **Reaction Time**: < 5 seconds to traffic spikes
- **Latency Improvement**: ~40% reduction in tail latency under burst
- **Stability**: No service-wide outages during burst tests

## Project Structure

```
AutoScaleX/
├── autoscaler/          # Go-based scaling controller
├── metrics/             # Python metrics ingestion
├── loadgen/             # High-concurrency load generator
├── k8s/                 # Kubernetes manifests
└── docs/                # Architecture & performance docs
```

## License

MIT
