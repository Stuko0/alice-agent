/**
 * Wails v2 Desktop Bridge Adapter
 * 
 * Uses auto-generated bindings from `wails generate bindings`.
 * API: window['go']['main']['Service']['Method'](...args)
 */

// @ts-nocheck — bridges the loosely-typed Wails JS bindings onto the
// strictly-typed AliceDesktop window contract; full type parity is tracked
// in global.d.ts, not enforced here.
import * as App from './wailsjs/go/main/App';
import * as ConnectionService from './wailsjs/go/main/ConnectionService';
import * as FSService from './wailsjs/go/main/FSService';
import * as GitService from './wailsjs/go/main/GitService';
import * as PTYService from './wailsjs/go/main/PTYService';
import * as PythonManager from './wailsjs/go/main/PythonManager';
import * as UpdateService from './wailsjs/go/main/UpdateService';

export function isWailsEnvironment(): boolean {
  return typeof window !== 'undefined' && typeof (window as any).wails?.Call?.ByName === 'function'
}

// Wails v2 platform capabilities. True = the Go shell genuinely supports it.
// Everything false is stubbed in this bridge and MUST be hidden in the UI.
export const wailsCapabilities = {
  multiWindow: false,      // v2 has no multi-window: session pop-out windows
  vscodeThemes: false,     // no marketplace install (VSIX download+extract)
  selfUpdate: true,        // implemented in Go (git + alice update + relaunch)
  remoteGateway: true,     // implemented via persisted connection.json
  previewConsole: false,   // <iframe> has no console-message event stream
  previewDevTools: false,  // no webview, so no openDevTools on the preview
  previewLocalServer: true, // Go loopback preview origin (preview_server.go)
  webview: false,          // no <webview> element: web previews are <iframe>
  iframeSandbox: false,    // WebKit blanks cross-origin sandboxed iframes
  nativeBrowser: true      // embedded WebKitGTK surface (browser_service.go)
} as const

/**
 * Turn a failed backend response into readable text.
 *
 * FastAPI answers handled errors with `{"detail": "..."}` and unhandled ones
 * with the bare string "Internal Server Error". The bridge used to interpolate
 * the raw body, so every real cause ended up in bug reports as "500 Internal
 * Server Error" with nothing to act on.
 */
function describeApiFailure(body: unknown): string {
  if (typeof body !== 'string') {
    return String(body ?? '');
  }

  const trimmed = body.trim();

  if (!trimmed) {
    return 'no response body';
  }

  try {
    const parsed = JSON.parse(trimmed);
    const detail = parsed?.detail ?? parsed?.message ?? parsed?.error;

    if (typeof detail === 'string' && detail.trim()) {
      return detail.trim();
    }
  } catch {
    // Not JSON — show it as-is.
  }

  return trimmed;
}

export function initWailsBridge(): void {
  if (typeof window === 'undefined' || window.aliceDesktop) {
    return
  }

  // Wails v2 runtime: wait for window.go to be available
  const wailLog = (msg: string) => {
    try {
      // Write to localStorage for later retrieval
      const logs = JSON.parse(localStorage.getItem('wail-logs') || '[]');
      logs.push(`${new Date().toISOString()} ${msg}`);
      localStorage.setItem('wail-logs', JSON.stringify(logs.slice(-50)));
    } catch { /* best-effort logging; never break the caller */ }

    console.log(msg);
  };

  // Capture global errors and write to file
  if (typeof window !== 'undefined') {
    window.addEventListener('error', (event) => {
      const errorMsg = `JS ERROR: ${event.message} at ${event.filename}:${event.lineno}:${event.colno}`;
      console.error(errorMsg);

      try { window['go']?.main?.App?.WriteErrorLog?.(errorMsg) } catch { /* best-effort logging; never break the caller */ }
    });
    window.addEventListener('unhandledrejection', (event) => {
      const errorMsg = `JS UNHANDLED REJECTION: ${event.reason?.message || String(event.reason)}`;
      console.error(errorMsg);

      try { window['go']?.main?.App?.WriteErrorLog?.(errorMsg) } catch { /* best-effort logging; never break the caller */ }
    });
  }
  
  const waitForWailsRuntime = (timeoutMs: number): Promise<void> => {
    return new Promise((resolve, reject) => {
      const start = Date.now();

      const check = () => {
        if (typeof window['go'] !== 'undefined' && window['go']?.main?.PythonManager) {
          wailLog('[Wails] Runtime ready');
          resolve();

          return;
        }

        if (Date.now() - start >= timeoutMs) {
          wailLog(`[Wails] Runtime TIMEOUT! go=${typeof window['go']}, main=${typeof window['go']?.main}, PM=${typeof window['go']?.main?.PythonManager}`);
          reject(new Error('Wails runtime did not initialize within timeout'));

          return;
        }

        setTimeout(check, 50);
      };

      check();
    });
  };

  const fetchConnectionInfo = async () => {
    try {
      if (typeof window['go'] === 'undefined' || !window['go']?.main?.PythonManager) {
        wailLog('[Wails] Runtime not ready, waiting...');
        await waitForWailsRuntime(30000);
      }
      
      wailLog('[Wails] Calling GetConnectionInfo...');
      // Remote (lite client) mode has no local backend to wait on; App's
      // remote-aware accessor returns the configured remote immediately.
      const remote = await ConnectionService.IsRemote();

      if (remote) {
        const info = await App.GetConnectionInfo();
        wailLog(`[Wails] remote GetConnectionInfo: ${JSON.stringify(info)}`);

        if (info) {
          return {
            baseUrl: info.baseUrl || '',
            isFullscreen: !!info.isFullscreen,
            mode: info.mode || 'remote',
            authMode: info.authMode || 'token',
            nativeOverlayWidth: info.nativeOverlayWidth || 0,
            token: info.token || '',
            wsUrl: info.wsUrl || (info.token ? `${info.baseUrl}/api/ws?token=${info.token}` : `${info.baseUrl}/api/ws`),
            logs: [],
            windowButtonPosition: null,
          };
        }
      } else {
        // 30s, not 120: the announce lands in ~4-15s on a cold start. A
        // 120s window outlives the renderer's 90s boot watchdog, producing
        // the error-then-resurrect sequence (watchdog fires at 90s, Step 1
        // still resolves at ~120s, the loader comes back and hangs at 95%).
        const healthy = await PythonManager.WaitForHealthy(30)
        wailLog(`[Wails] WaitForHealthy=${healthy}`)

        if (!healthy) {
          console.error('[Wails] Backend did not become healthy within timeout');
        }

        const info = await App.GetConnectionInfo();
        wailLog(`[Wails] GetConnectionInfo: ${JSON.stringify(info)}`);

        if (info) {
          return {
            baseUrl: info.baseUrl || 'http://127.0.0.1:18789',
            isFullscreen: !!info.isFullscreen,
            mode: info.mode || 'local',
            authMode: info.authMode || 'token',
            nativeOverlayWidth: info.nativeOverlayWidth || 0,
            token: info.token || '',
            wsUrl: info.wsUrl || (info.token ? `ws://127.0.0.1:18789/api/ws?token=${info.token}` : 'http://127.0.0.1:18789/api/ws'),
            logs: [],
            windowButtonPosition: null,
          };
        }
      }
    } catch (err) {
      console.error('[Wails] Failed to get connection info:', err);
    }

    return {
      baseUrl: 'http://127.0.0.1:18789',
      isFullscreen: false,
      mode: 'local',
      authMode: 'token',
      nativeOverlayWidth: 0,
      token: '',
      wsUrl: 'http://127.0.0.1:18789/api/ws',
      logs: [],
      windowButtonPosition: null,
    };
  };

  window.aliceDesktop = {
    getConnection: fetchConnectionInfo,
    revalidateConnection: async () => ({ ok: true, rebuilt: false }),
    touchBackend: async () => ({ ok: true }),
    getGatewayWsUrl: async () => {
      const conn = await fetchConnectionInfo();

      return conn.wsUrl;
    },
    openSessionWindow: async () => ({ ok: true }),
    openNewSessionWindow: async () => ({ ok: true }),
    getBootProgress: async () => {
      try {
        const snapshot = await PythonManager.GetBootProgress();

        return {
          error: snapshot?.error || null,
          fakeMode: !!snapshot?.fakeMode,
          message: snapshot?.message || 'Starting Alice',
          phase: snapshot?.phase || 'backend.boot',
          progress: typeof snapshot?.progress === 'number' ? snapshot.progress : 0,
          running: snapshot?.running !== false,
          timestamp: snapshot?.timestamp || Date.now(),
        };
      } catch {
        return {
          error: null,
          fakeMode: false,
          message: 'Starting Alice',
          phase: 'backend.boot',
          progress: 0,
          running: true,
          timestamp: Date.now(),
        };
      }
    },
    getConnectionConfig: async () => ({
      envOverride: false,
      mode: 'local',
      profile: null,
      remoteAuthMode: 'token',
      remoteOauthConnected: false,
      remoteTokenPreview: null,
      remoteTokenSet: false,
      remoteUrl: 'http://127.0.0.1:18789',
    }),
    saveConnectionConfig: async (payload) => payload,
    applyConnectionConfig: async (payload) => {
      if (payload?.mode === 'local') {
        await App.RestartGateway();
        window.location.reload();

        return payload;
      }

      return payload;
    },
    testConnectionConfig: async () => ({ baseUrl: 'http://127.0.0.1:18789', ok: true, version: '0.17.0' }),
    probeConnectionConfig: async () => ({
      baseUrl: 'http://127.0.0.1:18789',
      reachable: true,
      authMode: 'token',
      providers: [],
      version: '0.17.0',
      error: null,
    }),
    oauthLoginConnectionConfig: async () => ({ ok: true, baseUrl: 'http://127.0.0.1:18789', connected: true }),
    oauthLogoutConnectionConfig: async () => ({ ok: true, connected: false }),
    profile: {
      get: async () => ({ profile: null }),
      set: async (name) => ({ profile: name }),
    },
    api: async (req) => {
      // Retry logic for when backend is not ready yet
      let lastErr: any

      for (let attempt = 0; attempt < 3; attempt++) {
        try {
          // Use the Go proxy to avoid WebKit CORS/origin issues
          // Raw variant embeds the backend JSON in the Wails envelope, so
          // the renderer no longer decodes a string-escaped body a second time.
          const result = await App.ProxyApiRaw({
            path: req.path,
            method: req.method || 'GET',
            body: req.body ? JSON.stringify(req.body) : '',
          });

          if (result.status >= 400) {
            throw new Error(`API ${req.path} failed: ${result.status} ${describeApiFailure(result.body)}`);
          }

          return typeof result.body === 'string' ? JSON.parse(result.body) : result.body;
        } catch (err) {
          lastErr = err

          // If backend not ready, wait and retry
          if (err?.message?.includes('backend not ready') && attempt < 2) {
            await new Promise(r => setTimeout(r, 1000))

            continue
          }

          // Log error to file for debugging
          try { window['go']?.main?.App?.WriteErrorLog?.(`API ${req.path} error: ${err?.message || String(err)}`) } catch { /* best-effort logging; never break the caller */ }
          throw err
        }
      }

      throw lastErr
    },
    notify: async () => true,
    requestMicrophoneAccess: async () => true,
    media: {
      requestAccess: async (mediaType: 'camera' | 'microphone') => {
        try {
          const devices = navigator.mediaDevices

          if (!devices?.getUserMedia) {
            return { granted: false, status: 'unsupported', error: 'Media devices unavailable in this WebKit runtime' };
          }

          const constraints = mediaType === 'microphone' ? { audio: true } : { video: true }
          const stream = await devices.getUserMedia(constraints)
          // Release immediately — this call only acquires the OS permission.
          stream.getTracks().forEach(track => track.stop())

          return { granted: true, status: 'granted' };
        } catch (err: any) {
          return { granted: false, status: err?.name || 'denied', error: String(err?.message || err) };
        }
      },
    },
    browserHistory: {
      import: async () => ({
        entries: [],
        sources: [],
        error: 'Browser history import is not available in the Wails shell',
      }),
    },
    readFileText: async (path) => {
      try {
        // `App.ReadFileText` returns a ReadTextResult object (path/text/
        // byteSize/truncated/binary/mimeType/language), not a bare string.
        // Returning the object as `text` rendered it as a React child and
        // crashed the pane with React error #31.
        const result = await App.ReadFileText(path);

        if (typeof result === 'string') {
          return { path, text: result };
        }

        return { ...(result ?? {}), path: result?.path || path, text: result?.text ?? '' };
      } catch {
        return { path, text: '' };
      }
    },
    // Token-scoped loopback preview origin (preview_server.go). The browser
    // drawer loads HTML artifacts / large images through it, so relative
    // assets, modules and fetch work inside the native engine.
    previewStartForFile: async (filePath: string) => {
      try {
        const started = await (window as any).go?.main?.App?.PreviewStartForFile?.(filePath)

        return started?.id && started?.url ? started : null
      } catch {
        return null
      }
    },
    previewStartForImage: async (filePath: string) => {
      try {
        const started = await (window as any).go?.main?.App?.PreviewStartForImage?.(filePath)

        return started?.id && started?.url ? started : null
      } catch {
        return null
      }
    },
    previewStop: async (id: string) => {
      try {
        return Boolean(await (window as any).go?.main?.App?.PreviewStop?.(id))
      } catch {
        return false
      }
    },
    readFileDataUrl: async (path) => {
      try {
        return await App.ReadFileDataUrl(path);
      } catch {
        return '';
      }
    },
    writeTextFile: async (path, content) => {
      try {
        await App.WriteTextFile(path, content);

        return { path };
      } catch {
        return { path };
      }
    },
    trashPath: async (path) => {
      try {
        await App.TrashPath(path);

        return true;
      } catch {
        return false;
      }
    },
    renamePath: async (path, newName) => {
      try {
        const newPath = await App.RenamePath(path, newName);

        return { path: newPath || '' };
      } catch {
        return { path: '' };
      }
    },
    revealPath: async (path) => {
      try {
        await App.RevealPath(path);

        return true;
      } catch {
        return false;
      }
    },
    selectPaths: async (options) => {
      try {
        const paths = await FSService.SelectPaths({
          title: options?.title || '',
          defaultPath: options?.defaultPath || '',
          directories: !!options?.directories,
          multiple: !!options?.multiple,
        });

        return (paths || []).filter((p: string) => p && p.trim());
      } catch {
        return [];
      }
    },
    writeClipboard: async (text) => {
      await navigator.clipboard.writeText(text);

      return true;
    },
    saveImageFromUrl: async () => true,
    saveImageBuffer: async (data, ext) => {
      try {
        return await FSService.SaveImageBuffer(Array.from(data), ext || 'png');
      } catch {
        return '';
      }
    },
    saveClipboardImage: async () => {
      try {
        return await FSService.SaveClipboardImage();
      } catch {
        return '';
      }
    },
    getPathForFile: (file) => (file as any).path || file.name,
    normalizePreviewTarget: async () => null,
    watchPreviewFile: async (url) => ({ id: '1', path: url }),
    stopPreviewFileWatch: async () => true,
    openExternal: async (url) => {
      try {
        await App.OpenExternal(url);
      } catch {
        window.open(url, '_blank');
      }
    },
    fetchLinkTitle: async () => '',
    sanitizeWorkspaceCwd: async (cwd) => {
      // The backend spawns the agent in its recorded cwd; a deleted worktree
      // or a remote-only path doesn't exist on this machine. Fall back to the
      // home dir (packaged installs default there) so the project tree has a
      // readable root instead of erroring forever.
      try {
        const sanitized = (cwd || '').trim();

        if (!sanitized) {
          return { cwd: cwd || '', sanitized: false };
        }

        // Ask the Go shell whether the path is a readable local directory.
        const readable = await FSService.ReadDir(sanitized)
          .then(() => true)
          .catch(() => false);

        if (readable) {
          return { cwd: sanitized, sanitized: false };
        }

        const homeDir = await App.GetAliceHome().catch(() => '');

        if (homeDir) {
          return { cwd: homeDir, sanitized: true };
        }

        return { cwd: sanitized, sanitized: false };
      } catch {
        return { cwd: cwd || '', sanitized: false };
      }
    },
    settings: {
      getDefaultProjectDir: async () => ({ defaultLabel: 'Default', dir: null, resolvedCwd: '' }),
      pickDefaultProjectDir: async () => ({ canceled: false, dir: null }),
      setDefaultProjectDir: async (dir) => ({ dir }),
    },
    revealLogs: async () => {
      try {
        await App.RevealLogs();

        return { ok: true, path: '' };
      } catch (err: any) {
        return { ok: false, path: '', error: err?.message || String(err) };
      }
    },
    getRecentLogs: async () => {
      try {
        const lines = await App.GetRecentLogs(200);

        return { path: '', lines: lines || [] };
      } catch {
        return { path: '', lines: [] };
      }
    },
    readDir: async (path) => {
      try {
        const entries = await FSService.ReadDir(path);

        return {
          entries: (entries || []).map((e: any) => ({
            name: e.name,
            path: e.path,
            isDirectory: e.isDir,
          })),
        };
      } catch (err: any) {
        return { entries: [], error: err?.message || String(err) };
      }
    },
    searchFiles: async (rootPath, query, limit = 50) => {
      const needle = String(query || '').toLowerCase();
      const files: string[] = [];
      const queue: Array<{ path: string; depth: number }> = [{ path: rootPath, depth: 0 }];
      const seen = new Set<string>();

      while (queue.length && files.length < limit) {
        const current = queue.shift();

        if (!current || current.depth > 4 || seen.has(current.path)) {continue;}
        seen.add(current.path);

        try {
          const entries = (await FSService.ReadDir(current.path)) || [];

          for (const entry of entries) {
            if (files.length >= limit) {break;}
            const p = String(entry.path || '');

            if (!p) {continue;}
            const name = String(entry.name || p.split(/[\\/]/).pop() || '');

            if (needle && name.toLowerCase().includes(needle)) {files.push(p);}

            if (entry.isDir && current.depth < 4) {queue.push({ path: p, depth: current.depth + 1 });}
          }
        } catch {
          // Skip unreadable directories.
        }
      }

      return { root: rootPath, files };
    },
    openPath: async (path) => {
      try {
        await FSService.OpenExternal(path);

        return true;
      } catch {
        return false;
      }
    },
    startDrag: async () => false,
    gitRoot: async (path) => {
      try {
        return await GitService.GetGitRoot(path);
      } catch {
        return null;
      }
    },
    git: {
      worktreeList: async (repoPath) => {
        try {
          const list = await GitService.ListWorktrees(repoPath);

          return (list || []).map((p: string, idx: number) => ({
            path: p,
            branch: null,
            isMain: idx === 0,
            detached: false,
            locked: false,
          }));
        } catch {
          return [];
        }
      },
      worktreeAdd: async (repoPath, opts) => {
        try {
          const branchSlug = (opts?.branch || 'main').replace(/[^a-zA-Z0-9_-]/g, '_');
          const worktreePath = repoPath + '/../alice-worktree-' + branchSlug;
          await GitService.AddWorktree(repoPath, worktreePath, opts?.branch || 'main');

          return { path: worktreePath, branch: opts?.branch || 'main', repoRoot: repoPath };
        } catch {
          return { path: repoPath, branch: opts?.branch || 'main', repoRoot: repoPath };
        }
      },
      worktreeRemove: async (repoPath, worktreePath) => {
        try {
          await GitService.RemoveWorktree(repoPath, worktreePath, false);

          return { removed: worktreePath };
        } catch {
          return { removed: worktreePath };
        }
      },
      branchSwitch: async (repoPath, branch) => {
        try {
          await GitService.SwitchBranch(repoPath, branch);

          return { branch };
        } catch {
          return { branch };
        }
      },
      branchList: async (repoPath) => {
        try {
          const branches = await GitService.ListBranches(repoPath);

          return branches || [];
        } catch {
          return [];
        }
      },
      remoteInfo: async (repoPath) => {
        try {
          const remote = await GitService.GetRemoteURL(repoPath);

          return { branch: 'main', prUrl: null, provider: 'none', remote: remote || null };
        } catch {
          return { branch: 'main', prUrl: null, provider: 'none', remote: null };
        }
      },
      repoStatus: async (repoPath) => {
        try {
          const status = await GitService.GetStatus(repoPath);

          return status ? { raw: status } : null;
        } catch {
          return null;
        }
      },
      fileDiff: async (repoPath, filePath) => {
        try {
          const diff = await GitService.GetFileDiff(repoPath, filePath);

          return diff || '';
        } catch {
          return '';
        }
      },
      scanRepos: async () => [],
      askpassRespond: async () => ({ status: 'ok' }),
      review: {
        list: async (repoPath, scope, baseRef) => {
          try {
            const query = new URLSearchParams();

            if (scope) {query.set('scope', scope);}

            if (baseRef) {query.set('base', baseRef);}
            query.set('path', repoPath);

            const result = await App.ProxyApi({
              path: `/api/git/review/list?${query.toString()}`,
              method: 'GET',
              body: '',
            });

            if (result.status >= 400) {return { files: [], base: null };}

            return JSON.parse(result.body);
          } catch {
            return { files: [], base: null };
          }
        },
        diff: async (repoPath, filePath) => {
          try {
            const diff = await GitService.GetFileDiff(repoPath, filePath);

            return diff || '';
          } catch {
            return '';
          }
        },
        stage: async (repoPath, filePath) => {
          try {
            await GitService.StageFile(repoPath, filePath || '');

            return { ok: true };
          } catch {
            return { ok: true };
          }
        },
        unstage: async (repoPath, filePath) => {
          try {
            await GitService.UnstageFile(repoPath, filePath || '');

            return { ok: true };
          } catch {
            return { ok: true };
          }
        },
        revert: async (repoPath, filePath) => {
          try {
            await GitService.RevertFile(repoPath, filePath || '');

            return { ok: true };
          } catch {
            return { ok: true };
          }
        },
        revParse: async (repoPath, ref) => {
          try {
            return await GitService.RevParse(repoPath, ref || '');
          } catch {
            return null;
          }
        },
        commit: async (repoPath, message, push) => {
          try {
            if (push) {
              await GitService.Commit(repoPath, message);
              await GitService.Push(repoPath);
            } else {
              await GitService.Commit(repoPath, message);
            }

            return { ok: true };
          } catch {
            return { ok: true };
          }
        },
        commitContext: async (repoPath) => {
          try {
            const [diff, recent] = await Promise.all([
              GitService.GetFileDiff(repoPath, ''),
              GitService.GetRecentCommits(repoPath, 5),
            ]);

            return { diff: diff || '', recent: (recent || []).join('\n') };
          } catch {
            return { diff: '', recent: '' };
          }
        },
        push: async (repoPath) => {
          try {
            await GitService.Push(repoPath);

            return { ok: true };
          } catch {
            return { ok: true };
          }
        },
        shipInfo: async (repoPath) => {
          try {
            const result = await App.ProxyApi({
              path: `/api/git/review/ship-info?path=${encodeURIComponent(repoPath)}`,
              method: 'GET',
              body: '',
            });

            if (result.status >= 400) {return { ghReady: false, pr: null };}

            return JSON.parse(result.body);
          } catch {
            return { ghReady: false, pr: null };
          }
        },
        createPr: async (repoPath) => {
          try {
            const result = await App.ProxyApi({
              path: `/api/git/review/create-pr`,
              method: 'POST',
              body: JSON.stringify({ path: repoPath }),
            });

            if (result.status >= 400) {return { url: '' };}

            return JSON.parse(result.body);
          } catch {
            return { url: '' };
          }
        },
      },
    },
    browser: {
      mount: async (rect) => {
        const service = (window as any).go?.main?.BrowserService

        if (!service) {return { available: false, loading: false, ready: false, title: '', url: '' }}

        try {
          return await service.Mount(rect.x, rect.y, rect.width, rect.height)
        } catch {
          return { available: false, loading: false, ready: false, title: '', url: '' }
        }
      },
      setBounds: (rect) => {
        void (window as any).go?.main?.BrowserService?.SetBounds(rect.x, rect.y, rect.width, rect.height)
      },
      setVisible: (visible: boolean) => {
        void (window as any).go?.main?.BrowserService?.SetVisible(visible)
      },
      navigate: async (url: string) => {
        try {
          await (window as any).go?.main?.BrowserService?.Navigate(url)

          return true
        } catch {
          return false
        }
      },
      back: () => void (window as any).go?.main?.BrowserService?.Back(),
      forward: () => void (window as any).go?.main?.BrowserService?.Forward(),
      reload: () => void (window as any).go?.main?.BrowserService?.Reload(),
      close: () => void (window as any).go?.main?.BrowserService?.Close(),
      stop: () => void (window as any).go?.main?.BrowserService?.Stop(),
      focus: () => void (window as any).go?.main?.BrowserService?.Focus(),
      blur: () => void (window as any).go?.main?.BrowserService?.Blur(),
      inspect: () => void (window as any).go?.main?.BrowserService?.Inspect(),
      status: async () => {
        const service = (window as any).go?.main?.BrowserService

        if (!service) {return null}

        try {
          return await service.Status()
        } catch {
          return null
        }
      },
      onShortcut: (callback: (shortcut: string) => void) => {
        const runtimeObj = typeof window !== 'undefined' ? (window as any).runtime : undefined

        if (!runtimeObj?.EventsOn) {return () => {}}

        runtimeObj.EventsOn('browser:shortcut', (payload: any) => callback(String(payload ?? '')))

        return () => runtimeObj.EventsOff?.('browser:shortcut')
      },
      onConsoleError: (callback: (error: any) => void) => {
        const runtimeObj = typeof window !== 'undefined' ? (window as any).runtime : undefined

        if (!runtimeObj?.EventsOn) {return () => {}}

        runtimeObj.EventsOn('browser:console-error', (payload: any) => callback(payload))

        return () => runtimeObj.EventsOff?.('browser:console-error')
      },
      onState: (callback: (state: any) => void) => {
        const runtimeObj = typeof window !== 'undefined' ? (window as any).runtime : undefined

        if (!runtimeObj?.EventsOn) {return () => {}}

        runtimeObj.EventsOn('browser:state', (payload: any) => callback(payload))

        return () => runtimeObj.EventsOff?.('browser:state')
      }
    },
    terminal: {
      start: async (options) => {
        try {
          const session = await PTYService.StartTerminal(
            options?.cwd || '',
            options?.cols || 80,
            options?.rows || 24
          );

          return {
            id: session.ID || 'term-1',
            cwd: session.Cwd || '',
            shell: session.Shell || '/bin/bash',
          };
        } catch (err: any) {
          throw new Error(err?.message || 'Failed to start terminal');
        }
      },
      read: async (id: string) => {
        try {
          return await PTYService.ReadTerminal(id);
        } catch {
          return '';
        }
      },
      write: async (id, data) => {
        try {
          await PTYService.WriteTerminal(id, data);

          return true;
        } catch {
          return false;
        }
      },
      resize: async (id, size) => {
        try {
          await PTYService.ResizeTerminal(id, size.cols, size.rows);

          return true;
        } catch {
          return false;
        }
      },
      dispose: async (id) => {
        try {
          await PTYService.DisposeTerminal(id);

          return true;
        } catch {
          return false;
        }
      },
      onData: (id, callback) => {
        // The Go PTY buffer is the single source of truth: ReadTerminal drains
        // it and returns whatever accumulated. Instead of polling that buffer at
        // 60 Hz over the Wails bridge, the Go side emits `alice:pty:activity`
        // whenever bytes land, and we drain once per animation frame. Idle
        // terminals cost zero IPC; a 1 s safety poll covers a missed event.
        let stopped = false;
        let raf = 0;

        const drain = async () => {
          raf = 0;

          if (stopped) {return;}

          try {
            const data = await PTYService.ReadTerminal(id);

            if (data) {callback(data);}
          } catch {
            // Session disposed — stop silently; onExit will fire.
            stopped = true;
          }
        };

        const schedule = () => {
          if (!stopped && !raf) {raf = window.requestAnimationFrame(() => {void drain();});}
        };

        const runtimeObj = typeof window !== 'undefined' ? (window as any).runtime : undefined;

        if (runtimeObj?.EventsOn) {
          const off = runtimeObj.EventsOn('alice:pty:activity', (payload: any) => {
            if (String(payload ?? '') === id) {schedule();}
          });

          // Drain anything already buffered before the subscription existed.
          schedule();

          const fallback = window.setInterval(schedule, 1000);

          return () => {
            stopped = true;
            window.clearInterval(fallback);

            if (typeof off === 'function') {off();} else {runtimeObj.EventsOff?.('alice:pty:activity');}

            if (raf) {window.cancelAnimationFrame(raf);}
          };
        }

        // Older embed without the event API: keep the original polling loop.
        let idle = false;

        const poll = async () => {
          if (stopped) {return;}

          try {
            const data = await PTYService.ReadTerminal(id);

            if (data) {callback(data);} else {idle = true;}
          } catch {
            stopped = true;

            return;
          }

          if (!stopped) {setTimeout(poll, idle ? 32 : 16);}
        };

        void poll();

        return () => { stopped = true; };
      },
      onExit: (id, callback) => {
        // Poll liveness, NOT the output buffer: the old poller called
        // ReadTerminal and discarded the data, stealing output from onData.
        // Go disposes the session when the shell exits, so HasTerminal is a
        // cheap non-destructive signal (and stops the timer after disposal).
        let stopped = false;

        const poll = async () => {
          if (stopped) {return;}

          try {
            const alive = await PTYService.HasTerminal(id);

            if (!alive) {
              stopped = true;
              callback();

              return;
            }

            const hidden = typeof document !== 'undefined' && document.hidden

            setTimeout(poll, hidden ? 1000 : 200);
          } catch {
            if (!stopped) {
              stopped = true;
              callback();
            }
          }
        };

        setTimeout(poll, 200);

        return () => { stopped = true; };
      },
    },
    onPreviewFileChanged: () => () => {},
    // ── Backend lifecycle — Go-emitted Wails runtime events ────────────
    // The Go shell emits `alice:backend:exit` when the spawned Python
    // backend dies before/after announcing its port, and `alice:boot-progress`
    // for spawn/announce milestones. Both flow through the Wails v2 events
    // API; without these, a dead backend left the loader at "Starting Alice"
    // forever with no error and no retry.
    onBackendExit: (listener) => {
      const runtimeObj = typeof window !== 'undefined' ? (window as any).runtime : undefined;

      if (runtimeObj?.EventsOn) {
        runtimeObj.EventsOn('alice:backend:exit', (payload: unknown) => {
          try {
            const reason = typeof payload === 'string' ? payload : ((payload as any)?.reason ?? '');
            listener(reason);
          } catch { /* best-effort logging; never break the caller */ }
        });

        return () => {
          try { runtimeObj.EventsOff('alice:backend:exit'); } catch { /* best-effort logging; never break the caller */ }
        };
      }

      return () => {};
    },
    onBootProgress: (listener) => {
      const runtimeObj = typeof window !== 'undefined' ? (window as any).runtime : undefined;

      if (runtimeObj?.EventsOn) {
        runtimeObj.EventsOn('alice:boot-progress', (payload: unknown) => {
          try {
            if (payload && typeof payload === 'object') {
              listener(payload as any);
            }
          } catch { /* best-effort logging; never break the caller */ }
        });

        return () => {
          try { runtimeObj.EventsOff('alice:boot-progress'); } catch { /* best-effort logging; never break the caller */ }
        };
      }

      return () => {};
    },
    // ── Window / shell event subscriptions ──────────────────────────────
    // Wails v2 has no multi-window shell; these are no-op stubs so the
    // renderer's optional-chained subscriptions stay inert instead of
    // throwing on `undefined`.
    onClosePreviewRequested: () => () => {},
    onOpenUpdatesRequested: () => () => {},
    onWindowStateChanged: () => () => {},
    onFocusSession: () => () => {},
    onNotificationAction: () => () => {},
    onPowerResume: () => () => {},
    onDeepLink: (listener) => {
      // Relay alice:// deep links delivered by the Go shell (single-instance
      // socket) to the renderer. Subscribe via the Wails runtime events API.
      const runtimeObj = typeof window !== 'undefined' ? (window as any).runtime : undefined;

      if (runtimeObj?.EventsOn) {
        runtimeObj.EventsOn('alice:deep-link', (payload: unknown) => {
          try { listener(payload as string) } catch { /* best-effort logging; never break the caller */ }
        });

        return () => { try { runtimeObj.EventsOff('alice:deep-link') } catch { /* best-effort logging; never break the caller */ } };
      }

      return () => {};
    },
    signalDeepLinkReady: async () => ({ ok: true }),
    getBootstrapState: async () => ({
      active: false,
      manifest: null,
      stages: {},
      error: null,
      log: [],
      startedAt: null,
      completedAt: null,
      unsupportedPlatform: null,
    }),
    resetBootstrap: async () => ({ ok: true }),
    // Real repair: download THIS release's installer, verify it and hand off to
    // the silent installer watcher. Used by the boot-failure overlay when the
    // bundled runtime (resources/python) is missing or was quarantined — there
    // is no newer release to update to in that case.
    repairBootstrap: async () => UpdateService.Reinstall(),
    cancelBootstrap: async () => ({ ok: true, cancelled: false }),
    onBootstrapEvent: () => () => {},
    getVersion: async () => UpdateService.GetVersion(),
    updates: {
      check: async () => UpdateService.Check(),
      apply: async (opts) => UpdateService.Apply(opts || {}),
      getBranch: async () => UpdateService.GetBranch(),
      setBranch: async (name) => UpdateService.SetBranch(name),
      getSettings: async () => UpdateService.GetSettings(),
      setSettings: async (settings) => UpdateService.SetSettings(settings),
      onProgress: (listener) => {
        // Wails v2 runtime events: subscribe to the Go-emitted progress stream.
        // Falls back to a no-op when the runtime isn't ready yet (renderer
        // boot), matching the preload's subscribe-and-return-unsubscribe shape.
        const runtimeObj = typeof window !== 'undefined' ? (window as any).runtime : undefined;

        if (runtimeObj?.EventsOn) {
          runtimeObj.EventsOn('alice:updates:progress', (payload: unknown) => {
            try {
              listener(payload as any);
            } catch { /* best-effort logging; never break the caller */ }
          });

          return () => {
            try {
              runtimeObj.EventsOff('alice:updates:progress');
            } catch { /* best-effort logging; never break the caller */ }
          };
        }

        return () => {};
      },
    },
    uninstall: {
      summary: async () => ({
        alice_home: '~/.alice',
        agent_installed: true,
        gui_installed: true,
        source_built_artifacts: [],
        packaged_app_paths: [],
        userdata_dir: '',
        userdata_exists: true,
        platform: 'linux',
      }),
      run: async () => ({ ok: true }),
    },
    themes: {
      fetchMarketplace: async (id) => ({ extensionId: id, displayName: id, themes: [] }),
      searchMarketplace: async () => [],
    },
    // ── Theme / window chrome — Wails v2 has native CSS theming; these are
    // informational no-ops so the renderer never crashes on `undefined`.
    setTitleBarTheme: () => {},
    setNativeTheme: () => {},
    setTranslucency: () => {},
    setPreviewShortcutActive: () => {},
    openPreviewInBrowser: async (url) => {
      try {
        await App.OpenExternal(url);
      } catch {
        window.open(url, '_blank');
      }
    },
    getRemoteDisplayReason: async () => null,
  };
}
