# NetWatch Event Schema

## Event Types

### 1. Connection Lifecycle Events

#### `CONN_START`
Emitted when a TCP connection is initiated (socket creation).

```python
{
    "event_type": "CONN_START",
    "timestamp_ns": 1234567890123456789,
    "node_id": "node-1",
    "connection_id": "hash(5-tuple)",
    "src_ip": "192.168.1.1",
    "dst_ip": "10.0.0.1",
    "src_port": 54321,
    "dst_port": 80,
    "protocol": "TCP"
}
```

#### `CONN_SYN_SENT`
Emitted when SYN packet is sent.

```python
{
    "event_type": "CONN_SYN_SENT",
    "timestamp_ns": 1234567890123456790,
    "connection_id": "hash(5-tuple)",
    "seq": 1234567890
}
```

#### `CONN_SYN_RECV`
Emitted when SYN-ACK is received.

```python
{
    "event_type": "CONN_SYN_RECV",
    "timestamp_ns": 1234567890123456800,
    "connection_id": "hash(5-tuple)",
    "seq": 1234567890,
    "ack": 9876543210
}
```

#### `CONN_ESTABLISHED`
Emitted when TCP connection is fully established (after ACK).

```python
{
    "event_type": "CONN_ESTABLISHED",
    "timestamp_ns": 1234567890123456810,
    "connection_id": "hash(5-tuple)",
    "rtt_us": 150  # Estimated RTT in microseconds
}
```

#### `CONN_CLOSE`
Emitted when connection is closed.

```python
{
    "event_type": "CONN_CLOSE",
    "timestamp_ns": 1234567890123457000,
    "connection_id": "hash(5-tuple)",
    "close_reason": "FIN"  # or "RST", "TIMEOUT"
}
```

### 2. Packet Loss Events

#### `RETRANSMIT`
Emitted when a packet is retransmitted.

```python
{
    "event_type": "RETRANSMIT",
    "timestamp_ns": 1234567890123456900,
    "connection_id": "hash(5-tuple)",
    "seq": 1234567890,
    "retransmit_count": 1,
    "rtt_us": 200
}
```

#### `PACKET_DROP`
Emitted when a packet is dropped.

```python
{
    "event_type": "PACKET_DROP",
    "timestamp_ns": 1234567890123456950,
    "connection_id": "hash(5-tuple)",
    "drop_reason": "congestion_window"  # or "buffer_full", "timeout"
}
```

### 3. Latency Events

#### `LATENCY_BREAKDOWN`
Emitted after connection close with full latency decomposition.

```python
{
    "event_type": "LATENCY_BREAKDOWN",
    "timestamp_ns": 1234567890123457000,
    "connection_id": "hash(5-tuple)",
    "dns_latency_us": 5000,      # DNS resolution time
    "tcp_handshake_us": 150,     # TCP handshake latency
    "tls_latency_us": 2000,      # TLS negotiation (if detected)
    "app_latency_us": 50000,     # Application response time
    "total_latency_us": 57150,   # Total connection latency
    "packet_loss_count": 0,
    "retransmit_count": 0
}
```

## Connection ID Generation

The connection ID is a hash of the 5-tuple:
```python
import hashlib

def generate_connection_id(src_ip, dst_ip, src_port, dst_port, protocol):
    key = f"{src_ip}:{src_port}:{dst_ip}:{dst_port}:{protocol}"
    return hashlib.sha256(key.encode()).hexdigest()[:16]
```

## Correlation Windows

Events are correlated within a time window:
- **Default window**: 60 seconds
- **Clock skew tolerance**: ±5 seconds
- **Event timeout**: If no matching event found within window, emit partial breakdown
