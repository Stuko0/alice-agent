import './styles.css'
// Side-effects: apply the persisted display scale, window translucency and
// reduced-motion preference before the first paint.
import './store/display-scale'
import './store/reduce-motion'
import './store/translucency'

import { QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { HashRouter } from 'react-router-dom'

import App from './app'
import { ErrorBoundary } from './components/error-boundary'
import { HapticsProvider } from './components/haptics-provider'
import { I18nProvider } from './i18n'
import { installClipboardShim } from './lib/clipboard'
import { runAutomatedPerfCapture } from './lib/perf-auto-capture'
import { queryClient } from './lib/query-client'
import { initWailsBridge } from './lib/wails-bridge'
import { wireStores } from './store/wire'
import { ThemeProvider } from './themes/context'

initWailsBridge()
installClipboardShim()
// Store-level edge subscriptions (git/gh probes, profile routing). Explicit and
// idempotent: importing a store must not schedule IPC on its own.
wireStores()

// Dev-only: install __PERF_DRIVE__ + __PERF_PROBE__ on window so the
// scripts/ harnesses can drive a synthetic stream + record render cost.
// Tree-shaken out of production builds. (Uses MODE rather than DEV because
// our Vite setup currently bundles with PROD=true even in `vite dev`; see
// scripts/dev-no-hmr.mjs for the surrounding workarounds.)
if (import.meta.env.MODE !== 'production') {
  import('./app/chat/perf-probe')
}

// Opt-in automated Wails/WebKitGTK capture (ALICE_PERF_CAPTURE_FILE).
// OnDomReady may inject the flag slightly after this bundle evaluates, so poll
// briefly instead of relying on a single early read.
void (async () => {
  const w = window as unknown as { __ALICE_PERF_AUTO__?: boolean }

  for (let i = 0; i < 50 && !w.__ALICE_PERF_AUTO__; i += 1) {
    await new Promise(resolve => window.setTimeout(resolve, 100))
  }

  if (w.__ALICE_PERF_AUTO__) {
    await runAutomatedPerfCapture()
  }
})()

{
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <ErrorBoundary label="root">
        <QueryClientProvider client={queryClient}>
          <I18nProvider>
            <ThemeProvider>
              <HapticsProvider>
                <HashRouter>
                  <App />
                </HashRouter>
              </HapticsProvider>
            </ThemeProvider>
          </I18nProvider>
        </QueryClientProvider>
      </ErrorBoundary>
    </StrictMode>
  )
}
