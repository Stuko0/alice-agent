# Contact form relay (Cloudflare Worker + Resend)

The docs site is static, so the contact form (`website/src/components/ContactForm.tsx`)
posts to a tiny Cloudflare Worker that sends the message through Resend.

The Worker is deployed as `alice-contact` and served at
`https://contact-api.stuko.dev`. The `RESEND_API_KEY` secret is already set.

## One-time setup

1. **Inbox aliases** — Cloudflare Email Routing forwards `support@`, `privacy@`
   and `hello@stuko.dev` to `avplaying@gmail.com`. This is automated by
   `scripts/setup_support_email.py --email-routing` (uses `CLOUDFLARE_API_TOKEN`
   and `CLOUDFLARE_ZONE_ID`).
2. **Resend** — `stuko.dev` is already verified in Resend (the
   `resend._domainkey` and `send` SPF records exist). Create an API key at
   <https://resend.com/api-keys>.
3. **Deploy the Worker** (from this directory):

   ```bash
   npx wrangler deploy
   npx wrangler secret put RESEND_API_KEY   # paste the key
   ```

   Attach the custom domain `contact-api.stuko.dev` to the Worker in the
   Cloudflare dashboard (Workers → alice-contact → Settings → Domains & Routes).

4. The form calls `https://contact-api.stuko.dev` by default. Override it with
   the `ALICE_CONTACT_ENDPOINT` build-time env var if you host elsewhere.

## Notes

- `privacy@` / `support@` / `hello@` / `security@` all forward to the same
  inbox. `reply_to` is set to the visitor's address so replying from Gmail
  answers them directly.
- If Resend is not configured the Worker returns `503` and the form tells the
  visitor to email us directly.
