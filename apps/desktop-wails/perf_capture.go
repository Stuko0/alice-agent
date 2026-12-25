package main

import (
	"os"
	"path/filepath"
	"strings"
)

// PerfCapture is a dev-only Go binding that writes an interaction-sampling
// JSON capture produced inside the real WebKitGTK renderer. It is bound even
// in packaged builds so the Settings → About capture path works without a dev
// server, but does nothing unless ALICE_PERF_CAPTURE_FILE is set.
type PerfCapture struct{}

func NewPerfCapture() *PerfCapture { return &PerfCapture{} }

func (p *PerfCapture) Write(rawJSON string) error {
	target := strings.TrimSpace(os.Getenv("ALICE_PERF_CAPTURE_FILE"))
	if target == "" {
		return nil
	}
	if err := os.MkdirAll(filepath.Dir(target), 0o755); err != nil {
		return err
	}
	return os.WriteFile(target, []byte(rawJSON), 0o644)
}
