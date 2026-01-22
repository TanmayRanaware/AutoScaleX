#!/usr/bin/env python3
"""
High-concurrency load generator for AutoScaleX
Simulates burst traffic patterns with configurable ramp-up/ramp-down and latency injection.
"""

import asyncio
import aiohttp
import argparse
import time
import random
import json
from typing import Optional
from collections import defaultdict
import numpy as np


class LoadGenerator:
    def __init__(self, target_url: str, metrics_url: Optional[str] = None):
        self.target_url = target_url
        self.metrics_url = metrics_url
        self.stats = {
            'total_requests': 0,
            'successful_requests': 0,
            'failed_requests': 0,
            'latencies': [],
            'errors': defaultdict(int),
            'start_time': None,
            'end_time': None,
        }
        self.running = False
        self.session: Optional[aiohttp.ClientSession] = None

    async def make_request(self, session: aiohttp.ClientSession, inject_latency: bool = False):
        """Make a single HTTP request and record metrics"""
        start = time.time()
        is_error = False
        
        try:
            # Inject random latency if requested
            if inject_latency:
                delay = random.uniform(0.01, 0.5)  # 10ms to 500ms
                await asyncio.sleep(delay)
            
            timeout = aiohttp.ClientTimeout(total=5)
            async with session.get(self.target_url, timeout=timeout) as response:
                latency_ms = (time.time() - start) * 1000
                
                if response.status >= 400:
                    is_error = True
                    self.stats['errors'][response.status] += 1
                else:
                    self.stats['successful_requests'] += 1
                
                # Record metrics if metrics URL is provided
                if self.metrics_url:
                    try:
                        async with session.post(
                            self.metrics_url + '/record',
                            json={'latency_ms': latency_ms, 'is_error': is_error},
                            timeout=aiohttp.ClientTimeout(total=1)
                        ) as _:
                            pass
                    except:
                        pass  # Don't fail if metrics recording fails
                
                self.stats['latencies'].append(latency_ms)
                self.stats['total_requests'] += 1
                
        except asyncio.TimeoutError:
            is_error = True
            latency_ms = (time.time() - start) * 1000
            self.stats['errors']['timeout'] += 1
            self.stats['failed_requests'] += 1
            self.stats['total_requests'] += 1
            self.stats['latencies'].append(latency_ms)
            
        except Exception as e:
            is_error = True
            latency_ms = (time.time() - start) * 1000
            self.stats['errors'][str(type(e).__name__)] += 1
            self.stats['failed_requests'] += 1
            self.stats['total_requests'] += 1
            self.stats['latencies'].append(latency_ms)

    async def worker(self, rate: float, duration: float, inject_latency: bool = False):
        """Worker coroutine that maintains request rate"""
        interval = 1.0 / rate if rate > 0 else 0
        end_time = time.time() + duration
        
        while time.time() < end_time and self.running:
            start_req = time.time()
            await self.make_request(self.session, inject_latency)
            elapsed = time.time() - start_req
            
            # Rate limiting
            if interval > elapsed:
                await asyncio.sleep(interval - elapsed)

    async def ramp_worker(self, start_rate: float, end_rate: float, duration: float, 
                         inject_latency: bool = False):
        """Worker that ramps rate from start_rate to end_rate over duration"""
        end_time = time.time() + duration
        start_time = time.time()
        
        while time.time() < end_time and self.running:
            elapsed = time.time() - start_time
            progress = min(elapsed / duration, 1.0)
            current_rate = start_rate + (end_rate - start_rate) * progress
            
            await self.make_request(self.session, inject_latency)
            
            # Rate limiting based on current rate
            interval = 1.0 / current_rate if current_rate > 0 else 0
            await asyncio.sleep(interval)

    async def burst_pattern(self, base_rate: float, burst_rate: float, 
                          burst_duration: float, total_duration: float,
                          inject_latency: bool = False):
        """Generate burst traffic pattern"""
        end_time = time.time() + total_duration
        burst_end = time.time() + burst_duration
        
        while time.time() < end_time and self.running:
            if time.time() < burst_end:
                # Burst phase
                rate = burst_rate
            else:
                # Normal phase
                rate = base_rate
            
            await self.make_request(self.session, inject_latency)
            interval = 1.0 / rate if rate > 0 else 0
            await asyncio.sleep(interval)

    def calculate_percentile(self, values: list, percentile: float) -> float:
        """Calculate percentile from latency values"""
        if not values:
            return 0.0
        sorted_values = sorted(values)
        index = int(len(sorted_values) * percentile / 100.0)
        if index >= len(sorted_values):
            index = len(sorted_values) - 1
        return sorted_values[index]

    def print_stats(self):
        """Print performance statistics"""
        if not self.stats['latencies']:
            print("No requests completed")
            return
        
        latencies = self.stats['latencies']
        total_time = self.stats['end_time'] - self.stats['start_time']
        
        print("\n" + "="*60)
        print("LOAD GENERATOR STATISTICS")
        print("="*60)
        print(f"Total Requests:     {self.stats['total_requests']:,}")
        print(f"Successful:         {self.stats['successful_requests']:,}")
        print(f"Failed:             {self.stats['failed_requests']:,}")
        print(f"Error Rate:         {self.stats['failed_requests']/self.stats['total_requests']*100:.2f}%")
        print(f"Duration:           {total_time:.2f}s")
        print(f"Throughput:         {self.stats['total_requests']/total_time:.2f} req/s")
        print(f"\nLatency Percentiles:")
        print(f"  P50:              {self.calculate_percentile(latencies, 50):.2f} ms")
        print(f"  P95:              {self.calculate_percentile(latencies, 95):.2f} ms")
        print(f"  P99:              {self.calculate_percentile(latencies, 99):.2f} ms")
        print(f"  P99.9:            {self.calculate_percentile(latencies, 99.9):.2f} ms")
        print(f"  Max:              {max(latencies):.2f} ms")
        print(f"  Min:              {min(latencies):.2f} ms")
        print(f"  Mean:             {sum(latencies)/len(latencies):.2f} ms")
        
        if self.stats['errors']:
            print(f"\nError Breakdown:")
            for error_type, count in self.stats['errors'].items():
                print(f"  {error_type}: {count}")
        print("="*60 + "\n")

    async def run_constant_load(self, rate: float, duration: float, 
                               concurrency: int = 100, inject_latency: bool = False):
        """Run constant load test"""
        self.running = True
        self.stats['start_time'] = time.time()
        
        async with aiohttp.ClientSession() as session:
            self.session = session
            workers = [
                self.worker(rate / concurrency, duration, inject_latency)
                for _ in range(concurrency)
            ]
            await asyncio.gather(*workers)
        
        self.stats['end_time'] = time.time()
        self.print_stats()

    async def run_ramp_load(self, start_rate: float, end_rate: float, duration: float,
                           concurrency: int = 100, inject_latency: bool = False):
        """Run ramp-up/ramp-down load test"""
        self.running = True
        self.stats['start_time'] = time.time()
        
        async with aiohttp.ClientSession() as session:
            self.session = session
            workers = [
                self.ramp_worker(start_rate / concurrency, end_rate / concurrency, 
                               duration, inject_latency)
                for _ in range(concurrency)
            ]
            await asyncio.gather(*workers)
        
        self.stats['end_time'] = time.time()
        self.print_stats()

    async def run_burst_load(self, base_rate: float, burst_rate: float,
                           burst_duration: float, total_duration: float,
                           concurrency: int = 100, inject_latency: bool = False):
        """Run burst traffic pattern"""
        self.running = True
        self.stats['start_time'] = time.time()
        
        async with aiohttp.ClientSession() as session:
            self.session = session
            workers = [
                self.burst_pattern(base_rate / concurrency, burst_rate / concurrency,
                                 burst_duration, total_duration, inject_latency)
                for _ in range(concurrency)
            ]
            await asyncio.gather(*workers)
        
        self.stats['end_time'] = time.time()
        self.print_stats()


async def main():
    parser = argparse.ArgumentParser(description='AutoScaleX Load Generator')
    parser.add_argument('--target', required=True, help='Target service URL')
    parser.add_argument('--metrics-url', help='Metrics collector URL')
    parser.add_argument('--rate', type=float, default=100, help='Request rate (req/s)')
    parser.add_argument('--duration', type=float, default=60, help='Test duration (seconds)')
    parser.add_argument('--concurrency', type=int, default=100, help='Number of concurrent workers')
    parser.add_argument('--pattern', choices=['constant', 'ramp', 'burst'], 
                       default='constant', help='Load pattern')
    parser.add_argument('--start-rate', type=float, help='Start rate for ramp pattern')
    parser.add_argument('--end-rate', type=float, help='End rate for ramp pattern')
    parser.add_argument('--burst-rate', type=float, default=1000, 
                       help='Burst rate for burst pattern')
    parser.add_argument('--burst-duration', type=float, default=10,
                       help='Burst duration (seconds)')
    parser.add_argument('--inject-latency', action='store_true',
                       help='Inject random latency (10-500ms)')
    
    args = parser.parse_args()
    
    generator = LoadGenerator(args.target, args.metrics_url)
    
    print(f"Starting load generator")
    print(f"  Target: {args.target}")
    print(f"  Pattern: {args.pattern}")
    print(f"  Concurrency: {args.concurrency}")
    print(f"  Duration: {args.duration}s")
    
    try:
        if args.pattern == 'constant':
            await generator.run_constant_load(
                args.rate, args.duration, args.concurrency, args.inject_latency
            )
        elif args.pattern == 'ramp':
            start = args.start_rate or args.rate
            end = args.end_rate or (args.rate * 5)
            await generator.run_ramp_load(
                start, end, args.duration, args.concurrency, args.inject_latency
            )
        elif args.pattern == 'burst':
            await generator.run_burst_load(
                args.rate, args.burst_rate, args.burst_duration, args.duration,
                args.concurrency, args.inject_latency
            )
    except KeyboardInterrupt:
        print("\nInterrupted by user")
        generator.running = False
        generator.print_stats()


if __name__ == '__main__':
    asyncio.run(main())
