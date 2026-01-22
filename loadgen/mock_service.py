#!/usr/bin/env python3
"""
Mock service for testing AutoScaleX
Simulates a service that can be stressed and scaled.
"""

from flask import Flask, jsonify
import time
import random
import os

app = Flask(__name__)

# Simulate CPU-intensive work
def simulate_work(duration_ms: float):
    """Simulate CPU work for specified duration"""
    start = time.time()
    end_time = start + (duration_ms / 1000.0)
    
    # CPU-bound work
    while time.time() < end_time:
        _ = sum(range(1000))


@app.route('/')
def root():
    """Root endpoint"""
    return jsonify({
        'status': 'ok',
        'service': 'mock-service',
        'version': '1.0.0'
    })


@app.route('/health')
def health():
    """Health check endpoint"""
    return jsonify({'status': 'healthy'}), 200


@app.route('/work')
def work():
    """Simulate work with configurable latency"""
    # Random latency between 10ms and 200ms
    latency_ms = random.uniform(10, 200)
    
    # Occasionally inject high latency (simulating overload)
    if random.random() < 0.1:  # 10% chance
        latency_ms = random.uniform(500, 1000)
    
    simulate_work(latency_ms)
    
    return jsonify({
        'status': 'ok',
        'latency_ms': round(latency_ms, 2),
        'timestamp': time.time()
    })


@app.route('/slow')
def slow():
    """Intentionally slow endpoint for testing"""
    latency_ms = random.uniform(500, 2000)
    simulate_work(latency_ms)
    return jsonify({
        'status': 'ok',
        'latency_ms': round(latency_ms, 2)
    })


@app.route('/error')
def error():
    """Error endpoint for testing error handling"""
    error_rate = float(os.environ.get('ERROR_RATE', '0.1'))
    if random.random() < error_rate:
        return jsonify({'error': 'simulated error'}), 500
    return jsonify({'status': 'ok'})


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 8000))
    host = os.environ.get('HOST', '0.0.0.0')
    
    print(f"Starting mock service on {host}:{port}")
    app.run(host=host, port=port, debug=False, threaded=True)
