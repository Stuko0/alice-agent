// JSON-LD structured data for Google indexing (free SEO)
// Injected into <head> on every page via docusaurus.config.ts scripts[]

(function() {
  if (typeof document === 'undefined') return;

  // WebSite schema with SearchAction (enables sitelinks search box in Google)
  const webSiteSchema = {
    "@context": "https://schema.org",
    "@type": "WebSite",
    "name": "Alice Agent by Stuko",
    "url": "https://alice-agent.stuko.dev/docs/",
    "description": "Alice Agent by Stuko is a self-improving local AI agent that runs across CLI, messaging platforms, desktop, and web.",
    "publisher": {
      "@type": "Organization",
      "name": "Stuko",
      "url": "https://stuko.dev"
    },
    "potentialAction": {
      "@type": "SearchAction",
      "target": {
        "@type": "EntryPoint",
        "urlTemplate": "https://alice-agent.stuko.dev/docs/?q={search_term_string}"
      },
      "query-input": "required name=search_term_string"
    }
  };

  // The docs site must follow the release GitHub marks as "latest", not a
  // hardcoded version. The fallback is replaced by the API response below.
  const latestRelease = {
    version: '0.26.5',
    url: 'https://github.com/Stuko0/alice-agent/releases/latest'
  };

  // SoftwareApplication schema (for the software itself)
  const softwareSchema = {
    "@context": "https://schema.org",
    "@type": "SoftwareApplication",
    "name": "Alice Agent",
    "description": "A self-improving AI agent with persistent memory, agent-created skills, and a messaging gateway supporting 21+ platforms.",
    "url": "https://github.com/Stuko0/alice-agent",
    "downloadUrl": latestRelease.url,
    "applicationCategory": "ProductivityApplication",
    "operatingSystem": "Linux, macOS, Windows, Android (Termux)",
    "license": "https://opensource.org/licenses/MIT",
    "softwareVersion": latestRelease.version,
    "offers": {
      "@type": "Offer",
      "price": "0",
      "priceCurrency": "USD"
    },
    "author": {
      "@type": "Organization",
      "name": "Stuko",
      "url": "https://stuko.dev"
    },
    "sameAs": [
      "https://github.com/Stuko0/alice-agent",
      "https://discord.gg/Stuko"
    ]
  };

  // og:url must reflect the actual docs page, not the site root (Google uses
  // it as a canonical hint). Keep it in sync across SPA navigations too.
  function syncOgUrl() {
    if (typeof window === 'undefined') return;
    let meta = document.querySelector('meta[property="og:url"]');
    if (!meta) {
      meta = document.createElement('meta');
      meta.setAttribute('property', 'og:url');
      document.head.appendChild(meta);
    }
    meta.setAttribute('content', window.location.href.split('#')[0]);
  }

  function injectSchema(schema, id) {
    // Remove existing if present (SPA navigation)
    const existing = document.getElementById(id);
    if (existing) existing.remove();

    const script = document.createElement('script');
    script.type = 'application/ld+json';
    script.id = id;
    script.textContent = JSON.stringify(schema);
    document.head.appendChild(script);
  }

  // Inject on initial load
  injectSchema(webSiteSchema, 'ld-websiteschema');
  injectSchema(softwareSchema, 'ld-softwareschema');
  syncOgUrl();

  // Follow the release GitHub marks as "latest" and update both the schema and
  // any visible data-alice-* download/version elements.
  async function refreshLatestRelease() {
    try {
      const response = await fetch(
        'https://api.github.com/repos/Stuko0/alice-agent/releases/latest',
        { headers: { Accept: 'application/vnd.github+json' } }
      );
      if (!response.ok) return;
      const release = await response.json();
      const tag = typeof release.tag_name === 'string' ? release.tag_name : '';
      if (tag) latestRelease.version = tag.replace(/^v/, '');
      if (typeof release.html_url === 'string' && release.html_url) {
        latestRelease.url = release.html_url;
      }
      softwareSchema.softwareVersion = latestRelease.version;
      softwareSchema.downloadUrl = latestRelease.url;
      injectSchema(softwareSchema, 'ld-softwareschema');
      document.querySelectorAll('[data-alice-version]').forEach(function(el) {
        el.textContent = 'v' + latestRelease.version;
      });
      document.querySelectorAll('[data-alice-download]').forEach(function(el) {
        el.setAttribute('href', latestRelease.url);
      });
    } catch (e) {
      // Offline or rate-limited: keep the fallback version.
    }
  }

  refreshLatestRelease();

  // Re-inject on Docusaurus SPA navigation
  if (typeof window !== 'undefined') {
    const originalPushState = history.pushState;
    history.pushState = function() {
      originalPushState.apply(this, arguments);
      setTimeout(function() {
        injectSchema(webSiteSchema, 'ld-websiteschema');
        injectSchema(softwareSchema, 'ld-softwareschema');
        syncOgUrl();
      }, 100);
    };
  }
})();
