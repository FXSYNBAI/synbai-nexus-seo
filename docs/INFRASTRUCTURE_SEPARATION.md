# SYNBAI infrastructure separation

This repository is the public SYNBAI Nexus website. It must remain associated
with `fxsynbai.eu` and must continue using `https://api.fxsynbai.eu` for the
authoritative account, billing, wallet and Web3 API.

## Service ownership

| Service | Host | Authority |
|---|---|---|
| SYNBAI Nexus website, pricing, account and downloads | `fxsynbai.eu` | Cloudflare Pages |
| Account, Stripe-backed entitlements, wallet auth, balances, claims and Solana Devnet | `api.fxsynbai.eu` | Contabo VPS `77.216.129.31` |
| Immersys web app and generation control-plane | `immersys.online` / `api.immersys.online` | OCI ALPHA `141.147.35.165` |
| SYNBAI Nexus AI Assistant | `fxsynbai.eu/ai-support/` via `api.fxsynbai.eu` | Qwen 4B on OCI, read-only assistant role |
| Ecosystem/experimental landing pages | `synbai.space` | separate site/project |
| Automation and bot services | `synaptobot.com` / `api.synaptobot.com` | separate service; never authoritative for SYNBAI balances |
| Image generation worker | local RTX 5050 + ComfyUI | private outbound worker, no public wallet access |

## Non-negotiable boundaries

1. Do not move `api.fxsynbai.eu`, wallet authentication, balances, claims or
   future `$SYNBAI` settlement to OCI.
2. Do not place Stripe secret keys, Solana private keys or ComfyUI worker
   credentials in this Pages repository or in browser code.
3. The Immersys API may issue signed generation jobs and usage records, but it
   must not mint, edit or settle SYNBAI rewards.
4. Keep the current `connect-src` allowance for `https://api.fxsynbai.eu`.
5. Any DNS cutover must be staged with low TTL, health checks and rollback
   records before changing production nameservers or A/CNAME records.

## Staged rollout

### Stage 1 — prepared (this commit)

- Preserve the existing SYNBAI API base and checkout links.
- Record the ownership map and rollback boundary.
- Prepare OCI only for Immersys control-plane work.

### Stage 2 — OCI control plane

- Deploy an ARM-compatible API/queue/admin service to OCI ALPHA.
- Keep the existing Qwen 4B service assigned to the SYNBAI Nexus AI Assistant
  on `fxsynbai.eu`; do not repurpose it for Immersys.
- Add health endpoint, job idempotency, rate limiting and usage ledger.
- Use an outbound worker token for the local RTX 5050 ComfyUI worker.
- Keep generation outputs private until the user session authorizes access.

### Stage 3 — Immersys DNS and app

- Point only `immersys.online` and `api.immersys.online` at the new service.
- Verify TLS, CORS, authentication, quota enforcement and billing boundaries.
- Do not alter `fxsynbai.eu` or `api.fxsynbai.eu`.

### Stage 4 — scale-out

- Add a second worker or paid GPU only after measured demand supports it.
- Keep OCI as the stateless control plane and Contabo as the Web3 authority.

## Required pre-cutover checks

- OCI instance is in the home region and remains within Always Free limits.
- OCI firewall allows only HTTPS and the required worker/admin paths.
- Contabo API health, Stripe pricing and wallet nonce/verify endpoints are
  unchanged and return successful responses.
- DNS records and current TTLs are exported before any change.
- A rollback record set is saved before enabling Immersys DNS.
