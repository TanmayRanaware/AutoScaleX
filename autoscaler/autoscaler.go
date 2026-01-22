package main

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"sync"
	"time"

	appsv1 "k8s.io/api/apps/v1"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/apimachinery/pkg/types"
	"k8s.io/client-go/kubernetes"
	"k8s.io/klog/v2"
)

type MetricsResponse struct {
	P99Latency float64 `json:"p99_latency_ms"`
	CPUUsage   float64 `json:"cpu_usage_percent"`
	ErrorRate  float64 `json:"error_rate"`
	Throughput float64 `json:"throughput_rps"`
}

type AutoscalerConfig struct {
	MetricsURL        string
	Namespace         string
	DeploymentName    string
	MinReplicas       int
	MaxReplicas       int
	ScaleUpCooldown   time.Duration
	ScaleDownCooldown time.Duration
	ScaleUpRate       int
	ScaleDownRate     int
	P99Threshold      float64
	CPUThreshold      float64
	CheckInterval     time.Duration
	K8sClient         kubernetes.Interface
}

type Autoscaler struct {
	config           *AutoscalerConfig
	httpClient       *http.Client
	lastScaleTime    time.Time
	lastScaleAction  string // "up", "down", or ""
	mu               sync.RWMutex
	circuitBreaker   *CircuitBreaker
	metricsHistory   []MetricsResponse
	historySize      int
}

type CircuitBreaker struct {
	failureCount    int
	lastFailureTime time.Time
	state           string // "closed", "open", "half-open"
	mu              sync.RWMutex
	failureThreshold int
	resetTimeout     time.Duration
}

func NewCircuitBreaker(failureThreshold int, resetTimeout time.Duration) *CircuitBreaker {
	return &CircuitBreaker{
		failureThreshold: failureThreshold,
		resetTimeout:     resetTimeout,
		state:            "closed",
	}
}

func (cb *CircuitBreaker) RecordSuccess() {
	cb.mu.Lock()
	defer cb.mu.Unlock()
	cb.failureCount = 0
	cb.state = "closed"
}

func (cb *CircuitBreaker) RecordFailure() {
	cb.mu.Lock()
	defer cb.mu.Unlock()
	cb.failureCount++
	cb.lastFailureTime = time.Now()
	if cb.failureCount >= cb.failureThreshold {
		cb.state = "open"
		klog.Warningf("Circuit breaker opened after %d failures", cb.failureCount)
	}
}

func (cb *CircuitBreaker) CanProceed() bool {
	cb.mu.RLock()
	defer cb.mu.RUnlock()
	
	if cb.state == "closed" {
		return true
	}
	
	if cb.state == "open" {
		if time.Since(cb.lastFailureTime) > cb.resetTimeout {
			cb.mu.RUnlock()
			cb.mu.Lock()
			cb.state = "half-open"
			cb.mu.Unlock()
			cb.mu.RLock()
			return true
		}
		return false
	}
	
	// half-open
	return true
}

func NewAutoscaler(config *AutoscalerConfig) *Autoscaler {
	return &Autoscaler{
		config:         config,
		httpClient:     &http.Client{Timeout: 5 * time.Second},
		circuitBreaker: NewCircuitBreaker(5, 30*time.Second),
		metricsHistory: make([]MetricsResponse, 0),
		historySize:    10,
	}
}

func (a *Autoscaler) Run(ctx context.Context) error {
	ticker := time.NewTicker(a.config.CheckInterval)
	defer ticker.Stop()

	// Initial check
	if err := a.scaleLoop(ctx); err != nil {
		klog.Errorf("Initial scale check failed: %v", err)
	}

	for {
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-ticker.C:
			if err := a.scaleLoop(ctx); err != nil {
				klog.Errorf("Scale loop error: %v", err)
				a.circuitBreaker.RecordFailure()
			} else {
				a.circuitBreaker.RecordSuccess()
			}
		}
	}
}

func (a *Autoscaler) scaleLoop(ctx context.Context) error {
	if !a.circuitBreaker.CanProceed() {
		klog.Warning("Circuit breaker is open, skipping scale check")
		return nil
	}

	// Fetch metrics
	metrics, err := a.fetchMetrics()
	if err != nil {
		return fmt.Errorf("failed to fetch metrics: %w", err)
	}

	// Update history
	a.mu.Lock()
	a.metricsHistory = append(a.metricsHistory, *metrics)
	if len(a.metricsHistory) > a.historySize {
		a.metricsHistory = a.metricsHistory[1:]
	}
	a.mu.Unlock()

	klog.V(2).Infof("Metrics: P99=%.2fms, CPU=%.2f%%, Errors=%.2f%%, Throughput=%.2f rps",
		metrics.P99Latency, metrics.CPUUsage, metrics.ErrorRate, metrics.Throughput)

	// Get current replica count
	currentReplicas, err := a.getCurrentReplicas(ctx)
	if err != nil {
		return fmt.Errorf("failed to get current replicas: %w", err)
	}

	// Determine scaling decision
	decision := a.makeScalingDecision(metrics, currentReplicas)
	if decision == 0 {
		klog.V(2).Info("No scaling needed")
		return nil
	}

	// Check cooldown
	if !a.canScale(decision) {
		klog.V(2).Infof("In cooldown period, skipping scale (last action: %s)", a.lastScaleAction)
		return nil
	}

	// Apply scaling
	newReplicas := currentReplicas + decision
	if newReplicas < a.config.MinReplicas {
		newReplicas = a.config.MinReplicas
	}
	if newReplicas > a.config.MaxReplicas {
		newReplicas = a.config.MaxReplicas
	}

	if newReplicas == currentReplicas {
		klog.V(2).Info("Target replicas equals current, no change needed")
		return nil
	}

	klog.Infof("Scaling %s/%s: %d -> %d (decision: %+d, reason: P99=%.2fms, CPU=%.2f%%)",
		a.config.Namespace, a.config.DeploymentName, currentReplicas, newReplicas,
		decision, metrics.P99Latency, metrics.CPUUsage)

	if err := a.scaleDeployment(ctx, newReplicas); err != nil {
		return fmt.Errorf("failed to scale deployment: %w", err)
	}

	// Update last scale time
	a.mu.Lock()
	a.lastScaleTime = time.Now()
	if decision > 0 {
		a.lastScaleAction = "up"
	} else {
		a.lastScaleAction = "down"
	}
	a.mu.Unlock()

	return nil
}

func (a *Autoscaler) fetchMetrics() (*MetricsResponse, error) {
	resp, err := a.httpClient.Get(a.config.MetricsURL)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(resp.Body)
		return nil, fmt.Errorf("metrics endpoint returned %d: %s", resp.StatusCode, string(body))
	}

	var metrics MetricsResponse
	if err := json.NewDecoder(resp.Body).Decode(&metrics); err != nil {
		return nil, fmt.Errorf("failed to decode metrics: %w", err)
	}

	return &metrics, nil
}

func (a *Autoscaler) getCurrentReplicas(ctx context.Context) (int, error) {
	deployment, err := a.config.K8sClient.AppsV1().Deployments(a.config.Namespace).
		Get(ctx, a.config.DeploymentName, metav1.GetOptions{})
	if err != nil {
		return 0, err
	}

	if deployment.Spec.Replicas == nil {
		return 0, nil
	}

	return int(*deployment.Spec.Replicas), nil
}

func (a *Autoscaler) makeScalingDecision(metrics *MetricsResponse, currentReplicas int) int {
	// Check if we need to scale up
	needsScaleUp := metrics.P99Latency > a.config.P99Threshold || metrics.CPUUsage > a.config.CPUThreshold
	
	// Check if we can scale down (use historical data to avoid thrashing)
	canScaleDown := true
	a.mu.RLock()
	if len(a.metricsHistory) >= 3 {
		// Need sustained low metrics for scale-down
		recentLow := true
		for i := len(a.metricsHistory) - 3; i < len(a.metricsHistory); i++ {
			m := a.metricsHistory[i]
			if m.P99Latency > a.config.P99Threshold*0.7 || m.CPUUsage > a.config.CPUThreshold*0.7 {
				recentLow = false
				break
			}
		}
		canScaleDown = recentLow && metrics.P99Latency < a.config.P99Threshold*0.6 && metrics.CPUUsage < a.config.CPUThreshold*0.6
	}
	a.mu.RUnlock()

	if needsScaleUp && currentReplicas < a.config.MaxReplicas {
		// Scale up aggressively but with rate limit
		scaleAmount := a.config.ScaleUpRate
		if metrics.P99Latency > a.config.P99Threshold*2 || metrics.CPUUsage > a.config.CPUThreshold*1.5 {
			scaleAmount = a.config.ScaleUpRate * 2 // Emergency scale-up
		}
		return scaleAmount
	}

	if canScaleDown && currentReplicas > a.config.MinReplicas {
		return -a.config.ScaleDownRate
	}

	return 0
}

func (a *Autoscaler) canScale(decision int) bool {
	a.mu.RLock()
	defer a.mu.RUnlock()

	cooldown := a.config.ScaleDownCooldown
	if decision > 0 {
		cooldown = a.config.ScaleUpCooldown
	}

	return time.Since(a.lastScaleTime) > cooldown
}

func (a *Autoscaler) scaleDeployment(ctx context.Context, replicas int32) error {
	patch := []map[string]interface{}{
		{
			"op":    "replace",
			"path":  "/spec/replicas",
			"value": replicas,
		},
	}

	patchBytes, err := json.Marshal(patch)
	if err != nil {
		return err
	}

	_, err = a.config.K8sClient.AppsV1().Deployments(a.config.Namespace).
		Patch(ctx, a.config.DeploymentName, types.JSONPatchType, patchBytes, metav1.PatchOptions{})

	return err
}
