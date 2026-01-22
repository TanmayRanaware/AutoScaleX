# AutoScaleX Architecture

## System Overview

AutoScaleX is a custom Kubernetes autoscaling system designed to maintain high availability under burst traffic conditions. The system monitors P99 latency and CPU cgroup metrics to make intelligent scaling decisions.

## Component Architecture

### 1. Autoscaler Controller (Go)

**Location**: `autoscaler/`

**Responsibilities**:
- Poll metrics from the metrics collector
- Make scaling decisions based on P99 latency and CPU thresholds
- Apply scaling changes via Kubernetes API
- Implement circuit breaker logic for reliability
- Enforce cooldown windows to prevent thrashing

**Key Features**:
- **Scaling Logic**: 
  - Scale up when P99 > threshold OR CPU > threshold
  - Scale down when metrics are consistently below thresholds
  - Rate-limited scaling (max replicas per action)
  - Cooldown periods between scaling actions
  
- **Circuit Breaker**:
  - Opens after 5 consecutive failures
  - Half-open state for recovery testing
  - 30-second reset timeout

- **Safety Guards**:
  - Minimum/maximum replica bounds
  - Historical metric analysis for scale-down decisions
  - Prevents rapid oscillation

### 2. Metrics Collector (Python)

**Location**: `metrics/`

**Responsibilities**:
- Collect latency samples from load generator/service
- Read CPU cgroup metrics from `/sys/fs/cgroup`
- Calculate P99 latency using sliding window
- Aggregate error rates and throughput
- Expose metrics via HTTP API

**Key Features**:
- **Sliding Window**: Maintains last 10,000 latency samples
- **Percentile Calculation**: Efficient P99 calculation
- **CPU Metrics**: Reads from cgroup v1 or v2, falls back to psutil
- **Thread-Safe**: Uses locks for concurrent access

**API Endpoints**:
- `GET /metrics`: Get aggregated metrics for autoscaler
- `POST /record`: Record latency/error metrics
- `GET /health`: Health check
- `POST /reset`: Reset metrics (for testing)

### 3. Load Generator (Python)

**Location**: `loadgen/`

**Responsibilities**:
- Generate high-concurrency traffic patterns
- Simulate burst traffic, ramp-up/ramp-down
- Inject randomized latency
- Measure tail latency (P95, P99, P99.9)
- Record metrics to metrics collector

**Key Features**:
- **Async I/O**: Uses aiohttp for high concurrency
- **Traffic Patterns**:
  - Constant load
  - Ramp-up/ramp-down
  - Burst patterns
- **Latency Injection**: Configurable random latency (10-500ms)
- **Statistics**: Comprehensive latency percentiles and error tracking

### 4. Mock Service (Python)

**Location**: `loadgen/mock_service.py`

**Responsibilities**:
- Simulate a service that can be stressed
- CPU-intensive work simulation
- Configurable latency and error rates
- Health check endpoints

## Data Flow

```
1. Load Generator → Mock Service
   - Generates HTTP requests
   - Measures latency

2. Load Generator → Metrics Collector
   - POST /record with latency and error data

3. Autoscaler → Metrics Collector
   - GET /metrics every 5 seconds
   - Receives: P99 latency, CPU usage, error rate, throughput

4. Autoscaler → Kubernetes API
   - GET deployment to check current replicas
   - PATCH deployment to scale replicas

5. Kubernetes → Pods
   - Creates/destroys pods based on replica count
```

## Scaling Decision Logic

### Scale-Up Conditions

1. **P99 Latency > Threshold** (default: 500ms)
2. **CPU Usage > Threshold** (default: 80%)

When either condition is met:
- Calculate scale amount based on severity
- Normal: Add `scale-up-rate` replicas (default: 2)
- Emergency (2x threshold): Add `scale-up-rate * 2` replicas
- Respect maximum replica limit
- Apply cooldown after scaling

### Scale-Down Conditions

1. **Sustained Low Metrics**: Last 3 samples all below thresholds
2. **Current Metrics**: P99 < 60% threshold AND CPU < 60% threshold
3. **Above Minimum**: Current replicas > min-replicas

When conditions are met:
- Remove `scale-down-rate` replicas (default: 1)
- Apply longer cooldown (60s vs 30s for scale-up)

### No Scaling

- Metrics within acceptable range
- In cooldown period
- Already at min/max replicas
- Circuit breaker is open

## Reliability Features

### Circuit Breaker

- **Closed**: Normal operation, all requests proceed
- **Open**: Too many failures, requests blocked
- **Half-Open**: Testing recovery, limited requests allowed

**Configuration**:
- Failure threshold: 5 consecutive failures
- Reset timeout: 30 seconds

### Graceful Degradation

- When circuit breaker opens, autoscaler pauses scaling decisions
- Metrics collection continues but scaling is suspended
- Automatic recovery when metrics endpoint recovers

### Backpressure Handling

- Rate-limited scaling prevents rapid changes
- Cooldown windows prevent thrashing
- Historical analysis prevents premature scale-down

## Performance Characteristics

### Target Metrics

- **Reaction Time**: < 5 seconds to traffic spikes
- **Availability**: 99.9% uptime
- **Latency Improvement**: ~40% reduction in tail latency under burst
- **Stability**: No service-wide outages during burst tests

### Optimization Strategies

1. **Efficient Metrics Collection**: Sliding window with fixed-size deque
2. **Async Load Generation**: High concurrency with asyncio
3. **Minimal API Calls**: Batch operations, efficient polling
4. **Smart Scaling**: Historical analysis prevents unnecessary actions

## Failure Scenarios

### Sudden Traffic Spike

1. Load generator increases rate
2. P99 latency rises above threshold
3. Autoscaler detects within 5 seconds
4. Scales up aggressively (emergency mode)
5. Service recovers as new pods come online

### Pod Crash

1. Kubernetes detects pod failure
2. Replica count drops
3. Remaining pods see increased load
4. Metrics show high CPU/latency
5. Autoscaler scales up to compensate

### CPU Starvation

1. CPU usage exceeds threshold
2. Autoscaler scales up
3. New pods distribute load
4. CPU usage normalizes

### Metrics Collector Failure

1. Autoscaler fails to fetch metrics
2. Circuit breaker records failure
3. After 5 failures, circuit opens
4. Scaling paused, but service continues
5. When metrics recover, circuit closes
6. Normal scaling resumes

## Future Enhancements

- Predictive scaling based on traffic patterns
- Multi-metric aggregation (memory, network)
- Horizontal Pod Autoscaler (HPA) integration
- Custom metrics from Prometheus
- Machine learning-based threshold optimization
- Multi-cluster support
