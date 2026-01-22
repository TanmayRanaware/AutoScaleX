#!/usr/bin/env python3
"""
Metrics Collector for AutoScaleX
Collects P99 latency, CPU cgroup metrics, and aggregates them for the autoscaler.
"""

import json
import os
import time
from collections import deque
from datetime import datetime
from flask import Flask, jsonify, request
from threading import Lock
import psutil

app = Flask(__name__)

# Metrics storage
latency_samples = deque(maxlen=10000)  # Sliding window for latency
cpu_samples = deque(maxlen=100)  # CPU samples
error_count = 0
request_count = 0
start_time = time.time()

# Thread-safe locks
metrics_lock = Lock()


def get_cpu_cgroup_usage():
    """Read CPU cgroup usage from /sys/fs/cgroup"""
    try:
        # Try cgroup v2 first
        cpu_stat_path = "/sys/fs/cgroup/cpu.stat"
        if not os.path.exists(cpu_stat_path):
            # Fallback to cgroup v1
            cpu_stat_path = "/sys/fs/cgroup/cpu/cpu.stat"
        
        if os.path.exists(cpu_stat_path):
            with open(cpu_stat_path, 'r') as f:
                for line in f:
                    if line.startswith('usage_usec'):
                        usage_usec = int(line.split()[1])
                        # Convert to percentage (simplified - in real system would track over time)
                        return min(100.0, usage_usec / 1000000.0)  # Rough approximation
        
        # Fallback to psutil if cgroup not available
        return psutil.cpu_percent(interval=0.1)
    except Exception as e:
        print(f"Error reading CPU cgroup: {e}")
        return psutil.cpu_percent(interval=0.1)


def calculate_percentile(values, percentile):
    """Calculate percentile from a list of values"""
    if not values:
        return 0.0
    sorted_values = sorted(values)
    index = int(len(sorted_values) * percentile / 100.0)
    if index >= len(sorted_values):
        index = len(sorted_values) - 1
    return sorted_values[index]


@app.route('/record', methods=['POST'])
def record_metric():
    """Record latency and error metrics from load generator or service"""
    global error_count, request_count
    
    try:
        data = json.loads(request.data)
        latency_ms = data.get('latency_ms', 0)
        is_error = data.get('is_error', False)
        
        with metrics_lock:
            latency_samples.append(latency_ms)
            request_count += 1
            if is_error:
                error_count += 1
        
        return jsonify({'status': 'ok'}), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/metrics', methods=['GET'])
def get_metrics():
    """Get aggregated metrics for autoscaler"""
    global error_count, request_count, start_time
    
    with metrics_lock:
        # Calculate P99 latency
        p99_latency = calculate_percentile(list(latency_samples), 99) if latency_samples else 0.0
        
        # Get CPU usage
        cpu_usage = get_cpu_cgroup_usage()
        cpu_samples.append(cpu_usage)
        avg_cpu = sum(cpu_samples) / len(cpu_samples) if cpu_samples else cpu_usage
        
        # Calculate error rate
        elapsed = time.time() - start_time
        error_rate = (error_count / request_count * 100) if request_count > 0 else 0.0
        
        # Calculate throughput
        throughput = request_count / elapsed if elapsed > 0 else 0.0
        
        metrics = {
            'p99_latency_ms': round(p99_latency, 2),
            'cpu_usage_percent': round(avg_cpu, 2),
            'error_rate': round(error_rate, 2),
            'throughput_rps': round(throughput, 2),
            'timestamp': datetime.utcnow().isoformat(),
            'sample_count': len(latency_samples)
        }
    
    return jsonify(metrics), 200


@app.route('/health', methods=['GET'])
def health():
    """Health check endpoint"""
    return jsonify({'status': 'healthy'}), 200


@app.route('/reset', methods=['POST'])
def reset_metrics():
    """Reset metrics (for testing)"""
    global latency_samples, cpu_samples, error_count, request_count, start_time
    
    with metrics_lock:
        latency_samples.clear()
        cpu_samples.clear()
        error_count = 0
        request_count = 0
        start_time = time.time()
    
    return jsonify({'status': 'reset'}), 200


if __name__ == '__main__':
    import sys
    
    port = int(os.environ.get('PORT', 8080))
    host = os.environ.get('HOST', '0.0.0.0')
    
    print(f"Starting metrics collector on {host}:{port}")
    print("Endpoints:")
    print("  GET  /metrics - Get aggregated metrics")
    print("  POST /record  - Record latency/error metrics")
    print("  GET  /health  - Health check")
    print("  POST /reset   - Reset metrics")
    
    app.run(host=host, port=port, debug=False)
