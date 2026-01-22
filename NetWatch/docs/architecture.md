# NetWatch Architecture

## Overview

NetWatch is a low-overhead network observability tool that uses eBPF to trace kernel-level TCP/IP events and provides real-time latency analysis for distributed systems.

## Design Principles

1. **Minimal Overhead**: Sub-1% CPU overhead under load
2. **Real-time Processing**: Near-real-time event streaming
3. **Distributed Correlation**: Multi-node event aggregation with clock skew tolerance
4. **Fail-safe Operation**: Graceful degradation if eBPF programs fail to load

## Architecture Components

### 1. Kernel-Level Tracing (eBPF)

**Location**: `ebpf/`

- **tcp_lifecycle.c**: Traces TCP connection lifecycle events
  - `tcp_connect`, `tcp_v4_connect`, `tcp_finish_connect`, `tcp_close`
- **tcp_retransmit.c**: Detects packet loss and retransmissions
  - `tcp_retransmit_skb`, `tcp_drop`
- **rtt_estimation.c**: Estimates round-trip time

**Key Design Decisions**:
- Use kprobes for maximum compatibility
- Ring buffers for efficient event streaming
- Minimal map lookups to reduce overhead
- Sampling support for high-traffic environments

### 2. Event Schema

Each event contains:
- **Timestamp**: Nanosecond precision (kernel time)
- **Event Type**: Connection lifecycle, retransmission, drop, etc.
- **5-tuple**: Source IP, dest IP, source port, dest port, protocol
- **Connection ID**: Hash of 5-tuple for correlation
- **Sequence Numbers**: For retransmission detection
- **RTT Estimate**: Round-trip time in microseconds
- **Node ID**: For distributed correlation

### 3. Latency Decomposition Model

Latency is decomposed into:
- **DNS Resolution**: Time from DNS query to response (inferred from socket creation timing)
- **TCP Handshake**: SYN → SYN-ACK → ACK (measured at kernel level)
- **TLS Negotiation**: Time from TCP established to first application data (inferred)
- **Application Response**: Time from request sent to response received

**Timeline**:
```
T0: Socket creation (DNS resolution start)
T1: SYN sent
T2: SYN-ACK received
T3: ACK sent (TCP established)
T4: First payload sent
T5: First payload received
T6: Connection close

DNS Latency = T1 - T0 (best effort)
TCP Handshake = T3 - T1
TLS Latency = T4 - T3 (if TLS detected)
Application Latency = T5 - T4
Total Latency = T6 - T1
```

### 4. Userspace Pipeline (Python)

**Location**: `collector/`

- **event_collector.py**: Consumes eBPF events via BCC
- **event_processor.py**: Correlates events into logical requests
- **buffer_manager.py**: Manages ring buffer consumption

**Location**: `analyzer/`

- **latency_decomposer.py**: Breaks down latency into components
- **anomaly_detector.py**: Identifies tail latency spikes
- **metrics_aggregator.py**: Computes P95/P99, packet loss rates

### 5. Distributed Observability

**Location**: `distributed/`

- **node_agent.py**: Runs on each node, emits structured events
- **aggregator.py**: Central aggregator that merges timelines
- **correlation_engine.py**: Correlates events across nodes using request IDs or 5-tuple hashing
- **clock_sync.py**: Handles clock skew between nodes

## Performance Optimizations

1. **Ring Buffers**: Zero-copy event streaming from kernel to userspace
2. **Sampling**: Configurable sampling rate for high-traffic environments
3. **Map Contention Reduction**: Per-CPU maps where possible
4. **Event Batching**: Batch processing in userspace to reduce context switches

## Failure Modes

1. **eBPF Program Load Failure**: Fall back to userspace-only monitoring
2. **Ring Buffer Overflow**: Log warning, continue with sampling
3. **Clock Skew**: Use relative timestamps and correlation windows
4. **Partial Event Loss**: Use timeout-based correlation windows

## Success Metrics

- Accurately detects packet loss and retransmissions
- Identifies tail latency spikes (P95/P99)
- Breaks down latency into DNS/TCP/TLS/App phases
- CPU overhead < 1% under load
- Enables fast root-cause analysis
