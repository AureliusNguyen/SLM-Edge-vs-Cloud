package main

import (
	"net/http"
	"net/http/httptest"
	"strconv"
	"sync/atomic"
	"time"

	"github.com/AureliusNguyen/SLM-Edge-vs-Cloud/Load-Balancer/strategy"
)

type taskConfiguration struct {
	Models     map[string]string   `json:"models"`
	LocalTasks []string            `json:"local_tasks"`
	Thresholds map[string]*float64 `json:"thresholds"`
}

type deadlineKey struct{}

var service = map[string]time.Duration{
	"yesno": 250 * time.Millisecond, "classify": 200 * time.Millisecond,
	"extract": 350 * time.Millisecond, "math": 2 * time.Second,
}

type adaptiveRouting struct {
	spill, quota bool
	scale        float64
	pending      atomic.Int64
	cooldown     atomic.Int64
}

func (a *adaptiveRouting) scaled(d time.Duration) time.Duration {
	return time.Duration(float64(d) * a.scale)
}

func (a *adaptiveRouting) budget(r *http.Request, task string) time.Duration {
	if ms, err := strconv.ParseInt(r.Header.Get("X-Deadline-Ms"), 10, 32); err == nil && ms > 0 {
		return time.Duration(ms) * time.Millisecond
	}
	if task == "math" {
		return a.scaled(10 * time.Second)
	}
	return a.scaled(2 * time.Second)
}

func (a *adaptiveRouting) estimate(task string) time.Duration {
	if d, ok := service[task]; ok {
		return a.scaled(d)
	}
	return a.scaled(350 * time.Millisecond)
}

func (a *adaptiveRouting) fits(r *http.Request, task string) bool {
	deadline, ok := r.Context().Value(deadlineKey{}).(time.Time)
	if !ok {
		deadline = time.Now().Add(a.budget(r, task))
	}
	return time.Duration(a.pending.Load())+a.estimate(task) <= time.Until(deadline)
}

func (a *adaptiveRouting) cooling() bool {
	return time.Now().UnixNano() < a.cooldown.Load()
}

func (a *adaptiveRouting) shouldSpill(r *http.Request, task string) bool {
	return a.spill && (!a.quota || !a.cooling()) && !a.fits(r, task)
}

func (a *adaptiveRouting) track(task string) func() {
	d := int64(a.estimate(task))
	a.pending.Add(d)
	return func() { a.pending.Add(-d) }
}

func (a *adaptiveRouting) limited(value string) {
	now := time.Now()
	wait := a.scaled(3 * time.Second)
	if seconds, err := strconv.ParseInt(value, 10, 32); err == nil && seconds > 0 {
		wait = time.Duration(seconds) * time.Second
	} else if until, err := http.ParseTime(value); err == nil && until.After(now) {
		wait = until.Sub(now)
	}
	until := now.Add(wait).UnixNano()
	for {
		old := a.cooldown.Load()
		if old >= until || a.cooldown.CompareAndSwap(old, until) {
			return
		}
	}
}

func (g *gateway) modelFor(tier strategy.BackendID, task string) string {
	if model := g.taskModels[task]; tier == "local" && model != "" {
		return model
	}
	return g.models[tier]
}

func (g *gateway) finishCloud(w http.ResponseWriter, r *http.Request, body map[string]any,
	reason string, cached *httptest.ResponseRecorder, called []strategy.BackendID,
) (int, strategy.BackendID, string, []strategy.BackendID) {
	a := g.adaptive
	quota := a != nil && a.quota
	var cloud *httptest.ResponseRecorder
	if quota && a.cooling() {
		cloud = httptest.NewRecorder()
		http.Error(cloud, "cloud cooling down after HTTP 429", http.StatusTooManyRequests)
		reason += "; cloud cooldown"
	} else {
		cloud = g.call(r, "cloud", body)
		called = append(called, "cloud")
	}
	if quota && cloud.Code == http.StatusTooManyRequests {
		if len(called) > 0 && called[len(called)-1] == "cloud" {
			a.limited(cloud.Header().Get("Retry-After"))
		}
		if cached != nil && cached.Code == http.StatusOK {
			reason += "; quota fallback kept local draft"
			write(w, cached, "local", reason)
			return cached.Code, "local", reason, called
		}
		task := r.Header.Get("X-Task-Type")
		if cached == nil && service[task] != 0 && g.router.ready["local"]() && a.fits(r, task) {
			local := g.call(r, "local", body)
			called = append(called, "local")
			if local.Code == http.StatusOK {
				reason += "; quota fallback ran locally"
				write(w, local, "local", reason)
				return local.Code, "local", reason, called
			}
		}
	}
	write(w, cloud, "cloud", reason)
	return cloud.Code, "cloud", reason, called
}
