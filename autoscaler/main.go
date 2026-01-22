package main

import (
	"context"
	"flag"
	"fmt"
	"os"
	"os/signal"
	"sync"
	"syscall"
	"time"

	"k8s.io/client-go/kubernetes"
	"k8s.io/client-go/tools/clientcmd"
	"k8s.io/klog/v2"
)

var (
	metricsURL      = flag.String("metrics-url", "http://localhost:8080/metrics", "URL of metrics collector")
	namespace       = flag.String("namespace", "default", "Kubernetes namespace")
	deploymentName  = flag.String("deployment", "mock-service", "Deployment name to scale")
	minReplicas     = flag.Int("min-replicas", 2, "Minimum number of replicas")
	maxReplicas     = flag.Int("max-replicas", 20, "Maximum number of replicas")
	scaleUpCooldown = flag.Duration("scale-up-cooldown", 30*time.Second, "Cooldown after scale-up")
	scaleDownCooldown = flag.Duration("scale-down-cooldown", 60*time.Second, "Cooldown after scale-down")
	scaleUpRate     = flag.Int("scale-up-rate", 2, "Max replicas to add per scale-up")
	scaleDownRate   = flag.Int("scale-down-rate", 1, "Max replicas to remove per scale-down")
	p99Threshold    = flag.Float64("p99-threshold", 500.0, "P99 latency threshold (ms)")
	cpuThreshold    = flag.Float64("cpu-threshold", 80.0, "CPU utilization threshold (%)")
	checkInterval   = flag.Duration("check-interval", 5*time.Second, "Metrics check interval")
)

func main() {
	klog.InitFlags(nil)
	flag.Parse()

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()

	// Setup signal handling
	sigChan := make(chan os.Signal, 1)
	signal.Notify(sigChan, syscall.SIGINT, syscall.SIGTERM)

	// Initialize Kubernetes client
	config, err := clientcmd.BuildConfigFromFlags("", os.Getenv("KUBECONFIG"))
	if err != nil {
		// Try in-cluster config
		config, err = clientcmd.BuildConfigFromFlags("", "")
		if err != nil {
			klog.Fatalf("Failed to build kubeconfig: %v", err)
		}
	}

	clientset, err := kubernetes.NewForConfig(config)
	if err != nil {
		klog.Fatalf("Failed to create Kubernetes client: %v", err)
	}

	// Create autoscaler
	autoscaler := NewAutoscaler(&AutoscalerConfig{
		MetricsURL:        *metricsURL,
		Namespace:         *namespace,
		DeploymentName:    *deploymentName,
		MinReplicas:       *minReplicas,
		MaxReplicas:       *maxReplicas,
		ScaleUpCooldown:   *scaleUpCooldown,
		ScaleDownCooldown: *scaleDownCooldown,
		ScaleUpRate:       *scaleUpRate,
		ScaleDownRate:     *scaleDownRate,
		P99Threshold:      *p99Threshold,
		CPUThreshold:      *cpuThreshold,
		CheckInterval:     *checkInterval,
		K8sClient:         clientset,
	})

	klog.Info("Starting AutoScaleX controller...")
	klog.Infof("Target: %s/%s", *namespace, *deploymentName)
	klog.Infof("Replica range: %d-%d", *minReplicas, *maxReplicas)
	klog.Infof("P99 threshold: %.2f ms", *p99Threshold)
	klog.Infof("CPU threshold: %.2f%%", *cpuThreshold)

	// Start autoscaler
	var wg sync.WaitGroup
	wg.Add(1)
	go func() {
		defer wg.Done()
		if err := autoscaler.Run(ctx); err != nil {
			klog.Errorf("Autoscaler error: %v", err)
		}
	}()

	// Wait for shutdown signal
	<-sigChan
	klog.Info("Shutting down...")
	cancel()
	wg.Wait()
	klog.Info("Shutdown complete")
}
