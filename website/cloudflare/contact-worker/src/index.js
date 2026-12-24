/**
 * Cloudflare Worker: contact form relay for alice-agent.stuko.dev.
 *
 * Accepts POST { name, email, subject, message } with a JSON content type,
 * validates it and sends the message through Resend (https://resend.com) to
 * the matching Stuko inbox. The sender's address is set as reply_to so the
 * reply goes straight back to the visitor.
 *
 * Required Worker secret: RESEND_API_KEY (create at https://resend.com/api-keys).
 * Domain stuko.dev is already verified in Resend (DKIM + SPF records present).
 */

const ALLOWED_ORIGINS = new Set([
  'https://alice-agent.stuko.dev',
  'https://stuko.dev',
  'https://www.stuko.dev',
  'http://localhost:3000',
  'http://localhost:3001',
]);

const INBOX_BY_TOPIC = {
  support: 'support@stuko.dev',
  hello: 'hello@stuko.dev',
  privacy: 'privacy@stuko.dev',
  security: 'security@stuko.dev',
};

const FROM = 'Alice Website <hello@stuko.dev>';

function corsHeaders(origin) {
  const allowed = ALLOWED_ORIGINS.has(origin) ? origin : 'https://alice-agent.stuko.dev';
  return {
    'Access-Control-Allow-Origin': allowed,
    'Access-Control-Allow-Methods': 'POST, OPTIONS',
    'Access-Control-Allow-Headers': 'Content-Type',
    Vary: 'Origin',
  };
}

function json(body, status, origin) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...corsHeaders(origin) },
  });
}

function escapeHtml(value) {
  return String(value)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

export default {
  async fetch(request, env) {
    const origin = request.headers.get('Origin') || '';

    if (request.method === 'OPTIONS') {
      return new Response(null, { status: 204, headers: corsHeaders(origin) });
    }
    if (request.method !== 'POST') {
      return json({ error: 'Method not allowed' }, 405, origin);
    }

    let payload;
    try {
      payload = await request.json();
    } catch {
      return json({ error: 'Invalid JSON body' }, 400, origin);
    }

    const name = String(payload.name || '').trim().slice(0, 200);
    const email = String(payload.email || '').trim().slice(0, 320);
    const subject = String(payload.subject || 'support').trim().toLowerCase();
    const message = String(payload.message || '').trim().slice(0, 10000);

    if (!name || !email || !message) {
      return json({ error: 'Name, email and message are required.' }, 400, origin);
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      return json({ error: 'Please provide a valid email address.' }, 400, origin);
    }

    const to = INBOX_BY_TOPIC[subject] || INBOX_BY_TOPIC.support;
    const apiKey = (env && env.RESEND_API_KEY) || '';
    if (!apiKey) {
      return json({ error: 'Contact endpoint is not configured yet.' }, 503, origin);
    }

    const resendBody = {
      from: FROM,
      to: [to],
      reply_to: email,
      subject: `[${subject}] Contact form: ${name}`,
      text: `Name: ${name}\nEmail: ${email}\nTopic: ${subject}\n\n${message}`,
      html: `<p><strong>Name:</strong> ${escapeHtml(name)}</p>
<p><strong>Email:</strong> ${escapeHtml(email)}</p>
<p><strong>Topic:</strong> ${escapeHtml(subject)}</p>
<hr />
<p>${escapeHtml(message).replace(/\n/g, '<br />')}</p>`,
    };

    const resendRes = await fetch('https://api.resend.com/emails', {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${apiKey}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(resendBody),
    });

    if (!resendRes.ok) {
      const detail = await resendRes.text().catch(() => '');
      return json({ error: 'Could not send the message. Please email support@stuko.dev directly.' }, 502, origin);
    }

    return json({ ok: true }, 200, origin);
  },
};
