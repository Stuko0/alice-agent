import { useEffect, useState } from 'react'

const REPO = 'Stuko0/alice-agent'
const LATEST_RELEASE_URL = `https://github.com/${REPO}/releases/latest`
const FALLBACK_VERSION = '0.26.3'

/**
 * The docs site's download affordance. The link always resolves through
 * GitHub's `/releases/latest` redirect; the version label follows the release
 * GitHub marks as latest, with a small fallback for offline/rate-limited loads.
 */
export function ReleaseBadge() {
  const [version, setVersion] = useState(FALLBACK_VERSION)

  useEffect(() => {
    let alive = true

    fetch(`https://api.github.com/repos/${REPO}/releases/latest`, {
      headers: { Accept: 'application/vnd.github+json' }
    })
      .then(response => (response.ok ? response.json() : null))
      .then(release => {
        if (alive && typeof release?.tag_name === 'string') {
          setVersion(release.tag_name.replace(/^v/, ''))
        }
      })
      .catch(() => {
        // Offline or rate-limited: keep the fallback label.
      })

    return () => {
      alive = false
    }
  }, [])

  return (
    <a
      data-alice-download=""
      href={LATEST_RELEASE_URL}
      style={{
        alignItems: 'center',
        backgroundColor: '#FFD700',
        borderRadius: '8px',
        color: '#07070d',
        display: 'inline-flex',
        fontWeight: 600,
        gap: '0.45rem',
        padding: '0.6rem 1.2rem',
        textDecoration: 'none'
      }}
    >
      Download Alice
      <span data-alice-version="" style={{ fontVariantNumeric: 'tabular-nums', opacity: 0.78 }}>
        v{version}
      </span>
    </a>
  )
}
