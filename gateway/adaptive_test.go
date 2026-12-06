package main

import (
	"net/http"
	"strings"
	"testing"
	"time"
)

func TestAdaptiveAblations(t *testing.T) {
	t.Run("queue spill sends normal local traffic to cloud", func(t *testing.T) {
		g, local, cloud, _ := testGateway(t, policyRuleCascade, -0.01)
		g.adaptive = &adaptiveRouting{spill: true, scale: 1}
		g.adaptive.pending.Store(int64(3 * time.Second))
		rec := send(g, "yesno")
		if local.calls != 0 || cloud.calls != 1 || !strings.Contains(rec.Header().Get("X-Route-Reason"), "queue spillover") {
			t.Fatalf("unexpected spillover: local=%d cloud=%d reason=%q", local.calls, cloud.calls, rec.Header().Get("X-Route-Reason"))
		}
	})
	t.Run("429 reuses a successful cascade draft", func(t *testing.T) {
		g, local, _, _ := testGateway(t, policyRuleCascade, -0.2)
		g.taskModels = map[string]string{"yesno": "phi3.5:latest"}
		g.adaptive = &adaptiveRouting{quota: true, scale: 1}
		calls := 0
		g.tiers["cloud"] = http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
			calls++
			w.Header().Set("Retry-After", "5")
			w.WriteHeader(429)
		})
		rec := send(g, "yesno")
		if rec.Code != 200 || local.calls != 1 || calls != 1 || local.last["model"] != "phi3.5:latest" ||
			!strings.Contains(rec.Header().Get("X-Route-Reason"), "kept local draft") {
			t.Fatalf("unexpected fallback: local=%d cloud=%d status=%d reason=%q", local.calls, calls, rec.Code, rec.Header().Get("X-Route-Reason"))
		}
		rec = send(g, "classify")
		if rec.Code != 200 || calls != 1 || local.calls != 2 || !strings.Contains(rec.Header().Get("X-Route-Reason"), "cloud cooldown") {
			t.Fatalf("unexpected cooldown fallback: local=%d cloud=%d status=%d reason=%q", local.calls, calls, rec.Code, rec.Header().Get("X-Route-Reason"))
		}
	})
}
