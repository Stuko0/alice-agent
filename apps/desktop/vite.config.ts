import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import path from 'path'
import fs from 'fs'

// `hgui` symlinks a worktree's node_modules to the main checkout. Vite realpaths
// those before enforcing server.fs.allow, so codicon/font assets resolve outside
// the worktree root and 404. Whitelist the real node_modules locations.
const real = (p: string): string | null => {
  try {
    return fs.realpathSync(p)
  } catch {
    return null
  }
}

const fsAllow = [
  ...new Set(
    [
      path.resolve(__dirname, '../..'),
      real(path.resolve(__dirname, 'node_modules')),
      real(path.resolve(__dirname, '../../node_modules'))
    ].filter((p): p is string => p !== null)
  )
]

export default defineConfig({
  base: './',
  plugins: [react(), tailwindcss()],
  css: {
    // Pin an explicit (empty) PostCSS config. Tailwind is handled entirely by
    // `@tailwindcss/vite`, so the renderer needs no PostCSS plugins — and
    // without this, Vite's `postcss-load-config` walks UP the filesystem
    // looking for a stray `postcss.config.*` / `tailwind.config.*`. The desktop
    // build runs from inside the user's home tree (e.g.
    // `C:\Users\<name>\AppData\Local\alice\alice-agent\apps\desktop`), so an
    // unrelated Tailwind v3 config higher up the tree gets picked up and
    // reprocesses our v4 stylesheet, failing the build with
    // "`@layer base` is used but no matching `@tailwind base` directive is
    // present." Pinning the config makes the build hermetic.
    postcss: { plugins: [] }
  },
  build: {
    // The generated index.html preloaded ~2.1 MB across 63 chunks, most of
    // them large Shiki grammars / diagram code that is only needed after a
    // code block is actually rendered. Keep small critical chunks preloaded
    // and let the browser discover big ones on demand. Requires a rebuild of
    // apps/desktop/dist (and desktop-wails' embedded copy) to take effect.
    modulePreload: {
      resolveDependencies: (filename, deps) =>
        deps.filter(dep => {
          try {
            return fs.statSync(path.resolve(path.dirname(filename), dep)).size <= 120_000
          } catch {
            return true
          }
        })
    },
    // Keep desktop packaging stable: Shiki ships many dynamic chunks by
    // default, and electron-builder can OOM scanning thousands of files.
    // Collapsing to a single chunk is intentional, so the renderer bundle is
    // large by design (~22 MB). Raise the warning ceiling above that so the
    // cosmetic "chunk larger than 500 kB" nag stays quiet, while still acting
    // as a regression alarm if the bundle balloons well past today's size.
    chunkSizeWarningLimit: 25000,
    // Vite's default for outDirs inside the project root is to empty them,
    // but this build is ALSO driven from desktop-wails/build.sh (npm run
    // build → cp -r dist) and by managed installs whose checkout predates a
    // dist cleanup. Stale hashed chunks from every previous build then ride
    // along into go:embed (all:frontend/dist) — the 940-file dist with two
    // generations of language chunks (772K + 768K emacs-lisp, 762K + 612K
    // cpp) came from exactly this. Pin the emptying so every build starts
    // from zero regardless of who invokes it.
    emptyOutDir: true,
    rolldownOptions: {
      output: {
        codeSplitting: true
      }
    }
  },
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
      '@alice/shared': path.resolve(__dirname, '../shared/src'),
      react: path.resolve(__dirname, '../../node_modules/react'),
      'react-dom': path.resolve(__dirname, '../../node_modules/react-dom'),
      'react/jsx-dev-runtime': path.resolve(__dirname, '../../node_modules/react/jsx-dev-runtime.js'),
      'react/jsx-runtime': path.resolve(__dirname, '../../node_modules/react/jsx-runtime.js')
    },
    dedupe: [
      'react',
      'react-dom',
      // Two module-resolution paths into shiki in one build emitted every
      // grammar twice (emacs-lisp x2 ~1.5MB, cpp x2 ~1.4MB, wasm x2, wolfram
      // x2 — ~2.9MB of duplicate chunks riding into the embedded frontend).
      // Forcing a single resolved copy collapses the pairs.
      'shiki',
      '@shikijs/core',
      '@shikijs/engine-javascript',
      '@shikijs/langs',
      '@shikijs/themes'
    ]
  },
  server: {
    host: '127.0.0.1',
    port: 5174,
    strictPort: true,
    fs: {
      allow: fsAllow
    }
  },
  preview: {
    host: '127.0.0.1',
    port: 4174
  }
})
