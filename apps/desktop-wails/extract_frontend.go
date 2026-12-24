package main

import (
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
)

const frontendStampFile = ".wails-frontend-stamp"

// embeddedFrontendStamp fingerprints the embedded build's file names and
// sizes. Computing it walks the in-memory embed.FS only — no disk writes —
// and lets a packaged launch skip re-writing ~21 MB / 686 files on every
// start.
func embeddedFrontendStamp() (string, error) {
	const embedRoot = "frontend/dist"
	h := sha256.New()
	err := fs.WalkDir(assets, embedRoot, func(path string, d fs.DirEntry, walkErr error) error {
		if walkErr != nil {
			return walkErr
		}
		if d.IsDir() {
			return nil
		}
		info, err := d.Info()
		if err != nil {
			return err
		}
		_, _ = fmt.Fprintf(h, "%s:%d\n", path, info.Size())
		return nil
	})
	if err != nil {
		return "", err
	}
	return hex.EncodeToString(h.Sum(nil)), nil
}

// extractEmbeddedFrontend writes the Wails-embedded frontend (go:embed
// frontend/dist → the `assets` embed.FS in main.go, rooted at "frontend/dist")
// to dst so ALICE_WEB_DIST points at a real build. Used when the checkout has
// no apps/desktop/dist (fresh clone / managed install without a Node
// toolchain): the backend fail-fasts on a missing index.html, which used to
// surface as the opaque "Starting Alice" boot hang.
func extractEmbeddedFrontend(dst string) error {
	const embedRoot = "frontend/dist"
	if _, err := fs.Stat(assets, embedRoot+"/index.html"); err != nil {
		return err // embedded frontend missing — build packaging problem
	}

	stamp, stampErr := embeddedFrontendStamp()
	if stampErr == nil {
		marker := filepath.Join(dst, frontendStampFile)
		if raw, err := os.ReadFile(marker); err == nil && string(raw) == stamp {
			if _, err := os.Stat(filepath.Join(dst, "index.html")); err == nil {
				return nil // identical build already extracted
			}
		}
	}

	if err := fs.WalkDir(assets, embedRoot, func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		rel, relErr := filepath.Rel(embedRoot, path)
		if relErr != nil {
			return relErr
		}
		target := filepath.Join(dst, filepath.FromSlash(rel))

		if d.IsDir() {
			return os.MkdirAll(target, 0o755)
		}

		data, readErr := fs.ReadFile(assets, path)
		if readErr != nil {
			return readErr
		}
		if writeErr := os.MkdirAll(filepath.Dir(target), 0o755); writeErr != nil {
			return writeErr
		}
		return os.WriteFile(target, data, 0o644)
	}); err != nil {
		return err
	}
	if stampErr == nil {
		if err := os.MkdirAll(dst, 0o755); err != nil {
			return err
		}
		if err := os.WriteFile(filepath.Join(dst, frontendStampFile), []byte(stamp), 0o644); err != nil {
			return err
		}
	}
	return nil
}
