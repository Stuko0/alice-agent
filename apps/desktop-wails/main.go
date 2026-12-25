package main

import (
	"context"
	"embed"
	"encoding/json"
	"fmt"
	"io"
	"log"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"

	"github.com/wailsapp/wails/v2"
	"github.com/wailsapp/wails/v2/pkg/options"
	"github.com/wailsapp/wails/v2/pkg/options/assetserver"
	wailsruntime "github.com/wailsapp/wails/v2/pkg/runtime"
)

// ProxyApiRequest represents an API request to proxy to the Python backend
type ProxyApiRequest struct {
	Path   string `json:"path"`
	Method string `json:"method"`
	Body   string `json:"body"`
}

// ProxyApiResponse represents the response from the Python backend
type ProxyApiResponse struct {
	Status int    `json:"status"`
	Body   string `json:"body"`
}

// ProxyApiRawResponse avoids the double JSON encode/decode of ProxyApi: the
// upstream body is embedded as raw JSON in Wails' envelope instead of being
// escaped into a Go string and parsed again in the renderer.
type ProxyApiRawResponse struct {
	Status int             `json:"status"`
	Body   json.RawMessage `json:"body"`
}

// ProxyApiRaw is the fast path used by the renderer's API client.
func (a *App) ProxyApiRaw(req ProxyApiRequest) (*ProxyApiRawResponse, error) {
	resp, err := a.ProxyApi(req)
	if err != nil {
		return nil, err
	}
	body := json.RawMessage(resp.Body)
	if !json.Valid(body) {
		body, _ = json.Marshal(resp.Body)
	}
	return &ProxyApiRawResponse{Status: resp.Status, Body: body}, nil
}

//go:embed all:frontend/dist
var assets embed.FS

func main() {
	app := NewApp()
	pm := NewPythonManager()
	// Use the SAME PythonManager instance for both the app and the gateway
	app.PythonManager = pm
	gitService := NewGitService()
	fsService := NewFSService()
	fsWatchService := NewFileWatchService()
	app.FileWatchService = fsWatchService
	previewServerService := NewPreviewServerService()
	app.PreviewServerService = previewServerService
	logService := NewLogService()
	ptyService := NewPTYService()
	updateService := NewUpdateService(pm)
	connectionService := NewConnectionService(pm.aliceHome)
	app.ConnectionService = connectionService
	browserService := NewBrowserService(pm.aliceHome)
	perfCapture := NewPerfCapture()

	err := wails.Run(&options.App{
		Title:  "Alice Agent Desktop",
		Width:  1200,
		Height: 800,
		AssetServer: &assetserver.Options{
			Assets: assets,
		},
		BackgroundColour: &options.RGBA{R: 27, G: 27, B: 27, A: 1},
		OnStartup: func(ctx context.Context) {
			app.startup(ctx)
			// The Workbench Browser uses the agent-browser CDP surface (see
			// apps/desktop/src/app/browser). Starting the native WebKit view
			// here would create a hidden second browser that nothing mounts;
			// the service stays bound for a future native-only mode.
			// browserService.startup(ctx)
			// Wire the runtime context BEFORE StartGateway so boot-progress
			// and backend-exit events emitted during spawn reach the renderer.
			pm.SetContext(ctx)
			ptyService.SetContext(ctx)
			// Single-instance: if another desktop holds the socket, forward any
			// alice:// deep link to it and exit.
			ln, primary := acquireSingleInstance(pm.aliceHome)
			if !primary {
				if url := deepLinkArg(os.Args[1:]); url != "" {
					forwardDeepLink(pm.aliceHome, url)
				}
				os.Exit(0)
			}
			serveDeepLink(ln, ctx)
			if url := deepLinkArg(os.Args[1:]); url != "" {
				wailsruntime.EventsEmit(ctx, "alice:deep-link", url)
			}
			updateService.SetContext(ctx, pm.ResolveProjectRoot())
			fsService.SetContext(ctx)
			fsWatchService.SetContext(ctx)
			connectionService.SetContext(ctx)
			restoreWindowState(ctx, pm.aliceHome)
			if !connectionService.IsRemote() {
				pm.StartGateway()
			}
		},
		OnDomReady: func(ctx context.Context) {
			// Automated Wails/WebKitGTK perf recapture: opt-in via env var only.
			// The renderer samples real composer keystrokes and writes the JSON
			// capture through PerfCapture.Write.
			if os.Getenv("ALICE_PERF_CAPTURE_FILE") != "" {
				wailsruntime.WindowExecJS(ctx, "window.__ALICE_PERF_AUTO__ = true")
			}
		},
		OnShutdown: func(ctx context.Context) {
			saveWindowState(ctx, pm.aliceHome)
			fsWatchService.Shutdown()
			previewServerService.Shutdown()
			app.shutdown(ctx)
		},
		Bind: []interface{}{
			app,
			pm,
			gitService,
			fsService,
			fsWatchService,
			logService,
			ptyService,
			updateService,
			connectionService,
			browserService,
			perfCapture,
		},
	})

	if err != nil {
		log.Fatal(err)
	}
}

// App struct
type App struct {
	PythonManager        *PythonManager
	GitService           *GitService
	FSService            *FSService
	LogService           *LogService
	PTYService           *PTYService
	ConnectionService    *ConnectionService
	FileWatchService     *FileWatchService
	PreviewServerService *PreviewServerService
}

// NewApp creates a new App application struct
func NewApp() *App {
	return &App{
		PythonManager: NewPythonManager(),
		GitService:    NewGitService(),
		FSService:     NewFSService(),
		LogService:    NewLogService(),
		PTYService:    NewPTYService(),
	}
}

// NewUpdateService builds the self-update service, wired to the shared
// PythonManager for the project root + backend PID sparing. Pass the SAME
// manager the app uses — a second instance would track stale backend PIDs
// and double-resolve the project root independently.
func NewUpdateService(pm *PythonManager) *UpdateService {
	return &UpdateService{
		aliceHome: pm.aliceHome,
		backendPID: func() []int {
			return pm.GetBackendPIDs()
		},
	}
}

// startup is called when the app starts. The context is saved
// so we can call the runtime methods
func (a *App) startup(_ context.Context) {
	// Note: StartGateway is called in main.go OnStartup, not here
}

// shutdown is called when the app is shutting down
func (a *App) shutdown(_ context.Context) {
	_ = a.PythonManager.StopGateway()
}

// GetAliceHome returns the Alice home directory
func (a *App) GetAliceHome() string {
	homeDir, _ := os.UserHomeDir()
	aliceHome := os.Getenv("ALICE_HOME")
	if aliceHome == "" {
		aliceHome = filepath.Join(homeDir, ".alice")
	}
	return aliceHome
}

// IsGatewayHealthy returns whether the backend is healthy
func (a *App) IsGatewayHealthy() bool {
	return a.PythonManager.IsHealthy()
}

// RestartGateway restarts the backend gateway
func (a *App) RestartGateway() error {
	if err := a.PythonManager.StopGateway(); err != nil {
		return err
	}
	return a.PythonManager.StartGateway()
}

// GetConnectionInfo returns the connection info the renderer uses to reach the
// backend. In remote (lite client) mode this points at the configured remote
// `alice serve` instead of the local gateway.
func (a *App) GetConnectionInfo() ConnectionInfo {
	if a.ConnectionService != nil && a.ConnectionService.IsRemote() {
		cfg := a.ConnectionService.Get()
		base := strings.TrimRight(cfg.RemoteURL, "/")
		authMode := cfg.RemoteAuthMode
		if authMode == "" {
			authMode = "token"
		}
		return ConnectionInfo{
			BaseURL:      base,
			WSURL:        base + "/api/ws?token=" + cfg.RemoteToken,
			Token:        cfg.RemoteToken,
			AuthMode:     authMode,
			Mode:         "remote",
			IsFullscreen: false,
		}
	}
	return a.PythonManager.GetConnectionInfo()
}

// RevealLogs opens the logs directory in the OS file manager
func (a *App) RevealLogs() error {
	return a.LogService.RevealLogs()
}

// GetRecentLogs returns the last N lines of the agent log
func (a *App) GetRecentLogs(maxLines int) ([]string, error) {
	return a.LogService.GetRecentLogs(maxLines)
}

// ReadFileText reads a bounded prefix of a text file (512KB by default) and
// reports whether the content was truncated. Large files must never be read
// whole just to be refused by the preview UI.
func (a *App) ReadFileText(filePath string) (ReadTextResult, error) {
	return a.FSService.ReadFileText(filePath)
}

// ReadFileTextLimited reads at most maxBytes (0 → default limit).
func (a *App) ReadFileTextLimited(filePath string, maxBytes int) (ReadTextResult, error) {
	return a.FSService.ReadFileTextLimited(filePath, int64(maxBytes))
}

// StatFile returns metadata (size/mtime/binary) without reading the body.
func (a *App) StatFile(filePath string) (FileStat, error) {
	return a.FSService.StatFile(filePath)
}

// NormalizePreviewTarget classifies a preview reference like the Electron main
// process does, so both shells agree on kind/previewKind/language.
func (a *App) NormalizePreviewTarget(target string, baseDir string) (*PreviewTarget, error) {
	return a.FSService.NormalizePreviewTarget(target, baseDir)
}

// PreviewStartForFile serves a local HTML file (and its directory) from a
// token-scoped loopback origin. The Wails iframe loads that URL instead of
// file:// so relative assets, ES modules and fetch work.
func (a *App) PreviewStartForFile(filePath string) (map[string]string, error) {
	return a.PreviewServerService.StartForFile(filePath)
}

// PreviewStartForImage serves a local image from the same loopback origin,
// downscaling oversized rasters instead of base64-ing them through the bridge.
func (a *App) PreviewStartForImage(filePath string) (map[string]string, error) {
	return a.PreviewServerService.StartForImage(filePath)
}

// PreviewStop tears down a preview origin started by PreviewStartFor*.
func (a *App) PreviewStop(id string) (bool, error) {
	return a.PreviewServerService.Stop(id)
}

// ReadFileDataUrl reads a file and returns it as a data URL
func (a *App) ReadFileDataUrl(filePath string) (string, error) {
	return a.FSService.ReadFileDataUrl(filePath)
}

// WriteTextFile writes a text file
func (a *App) WriteTextFile(filePath string, content string) error {
	return a.FSService.WriteTextFile(filePath, content)
}

// StartFileWatch watches a previewed file and emits alice:preview:file-changed
// when it changes. Restores the Electron shell's live preview reload.
func (a *App) StartFileWatch(target string) (map[string]string, error) {
	return a.FileWatchService.StartFileWatch(target)
}

// StopFileWatch releases a preview watch started by StartFileWatch
func (a *App) StopFileWatch(id string) (bool, error) {
	return a.FileWatchService.StopFileWatch(id)
}

// TrashPath moves a file/directory to the trash
func (a *App) TrashPath(targetPath string) error {
	return a.FSService.TrashPath(targetPath)
}

// RenamePath renames a file/directory
func (a *App) RenamePath(targetPath string, newName string) (string, error) {
	return a.FSService.RenamePath(targetPath, newName)
}

// RevealPath shows a file in the OS file manager
func (a *App) RevealPath(targetPath string) error {
	return a.FSService.RevealPath(targetPath)
}

// PathExists checks if a path exists
func (a *App) PathExists(targetPath string) bool {
	return a.FSService.PathExists(targetPath)
}

// OpenExternal opens a URL in the default browser
func (a *App) OpenExternal(url string) error {
	return a.FSService.OpenExternal(url)
}

// ProxyApi forwards an API request to the Python backend and returns the result.
// This avoids WebKit CORS/origin issues when calling Python directly from the
// browser. In remote mode it forwards to the configured remote `alice serve`
// with its session token instead of the local backend.
func (a *App) ProxyApi(req ProxyApiRequest) (*ProxyApiResponse, error) {
	if a.ConnectionService != nil && a.ConnectionService.IsRemote() {
		return a.proxyToRemote(req)
	}

	pm := a.PythonManager
	pm.mu.Lock()
	port := pm.port
	token := pm.sessionToken
	pm.mu.Unlock()

	if port == 0 {
		return nil, fmt.Errorf("backend not ready")
	}

	url := fmt.Sprintf("http://127.0.0.1:%d%s", port, req.Path)
	log.Printf("[Proxy] %s %s", req.Method, url)

	return a.doProxy(req.Method, url, token, req.Body)
}

// proxyToRemote forwards a request to the configured remote backend.
func (a *App) proxyToRemote(req ProxyApiRequest) (*ProxyApiResponse, error) {
	cfg := a.ConnectionService.Get()
	url := strings.TrimRight(cfg.RemoteURL, "/") + req.Path
	log.Printf("[Proxy][remote] %s %s", req.Method, url)
	return a.doProxy(req.Method, url, cfg.RemoteToken, req.Body)
}

// proxyClient is shared by every proxied request so connections are pooled
// across sessions instead of re-established per call.
var proxyClient = &http.Client{Timeout: 30 * time.Second}

// proxyInFlight coalesces identical in-flight GETs. Several session composers
// poll the same endpoints (e.g. model.options); concurrent duplicates wait on
// one upstream call instead of each hitting the backend.
var proxyInFlight = newInflightGroup()

type inflightCall struct {
	done chan struct{}
	resp *ProxyApiResponse
	err  error
}

type inflightGroup struct {
	mu    sync.Mutex
	calls map[string]*inflightCall
}

func newInflightGroup() *inflightGroup {
	return &inflightGroup{calls: make(map[string]*inflightCall)}
}

// do runs fn once per key among concurrent callers and shares its result.
func (g *inflightGroup) do(key string, fn func() (*ProxyApiResponse, error)) (*ProxyApiResponse, error) {
	g.mu.Lock()
	if c, ok := g.calls[key]; ok {
		g.mu.Unlock()
		<-c.done
		return c.resp, c.err
	}
	c := &inflightCall{done: make(chan struct{})}
	g.calls[key] = c
	g.mu.Unlock()

	c.resp, c.err = fn()

	g.mu.Lock()
	delete(g.calls, key)
	g.mu.Unlock()
	close(c.done)
	return c.resp, c.err
}

func (a *App) doProxy(method, url, token, body string) (*ProxyApiResponse, error) {
	if method == "" {
		method = "GET"
	}
	if method == http.MethodGet {
		// Token is part of the key: a response must never cross session tokens.
		return proxyInFlight.do(method+" "+url+" "+token, func() (*ProxyApiResponse, error) {
			return a.doProxyOnce(method, url, token, body)
		})
	}
	return a.doProxyOnce(method, url, token, body)
}

func (a *App) doProxyOnce(method, url, token, body string) (*ProxyApiResponse, error) {
	var bodyReader io.Reader
	if len(body) > 0 {
		bodyReader = strings.NewReader(body)
	}
	httpReq, err := http.NewRequest(method, url, bodyReader)
	if err != nil {
		return nil, fmt.Errorf("failed to create request: %w", err)
	}

	httpReq.Header.Set("Content-Type", "application/json")
	if token != "" {
		httpReq.Header.Set("X-Alice-Session-Token", token)
	}

	client := proxyClient
	resp, err := client.Do(httpReq)
	if err != nil {
		log.Printf("[Proxy] ERROR: %v", err)
		return nil, fmt.Errorf("request failed: %w", err)
	}
	defer resp.Body.Close()

	respBody, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil, fmt.Errorf("failed to read response: %w", err)
	}

	log.Printf("[Proxy] Response: status=%d body_len=%d", resp.StatusCode, len(respBody))

	return &ProxyApiResponse{
		Status: resp.StatusCode,
		Body:   string(respBody),
	}, nil
}

// WriteFrontendLog writes a message from the frontend to the debug log file
func (a *App) WriteFrontendLog(msg string) {
	f, err := os.OpenFile(filepath.Join(os.TempDir(), "wails-debug.log"), os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0644)
	if err != nil {
		return
	}
	defer f.Close()
	fmt.Fprintf(f, "[Frontend] %s\n", msg)
}

// WriteErrorLog writes an error message to the error log file
func (a *App) WriteErrorLog(msg string) {
	f, err := os.OpenFile(filepath.Join(os.TempDir(), "wails-errors.log"), os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0644)
	if err != nil {
		return
	}
	defer f.Close()
	fmt.Fprintf(f, "[ERROR] %s\n", msg)
}
