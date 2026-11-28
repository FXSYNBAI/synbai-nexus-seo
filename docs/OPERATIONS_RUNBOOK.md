# SYNBAI operations runbook

## Verified topology

### Contabo — Web3 authority

- Host: `vmi3791273` / `77.216.129.31`
- Public entry point: Nginx on ports 80/443
- `api.fxsynbai.eu`: Nginx → `127.0.0.1:8765` (Uvicorn)
- PostgreSQL: `127.0.0.1:5432`
- Redis: `127.0.0.1:6379`
- Host firewall: UFW enabled; inbound allow-list is SSH 22, HTTP 80 and HTTPS 443
- Fail2ban: `sshd` jail enabled on OCI and Contabo (`maxretry=5`, `findtime=10m`, `bantime=1h`)
- Keep this host authoritative for account entitlements, Stripe-backed pricing,
  wallet authentication, balances, claims and Solana Devnet settlement.

### OCI ALPHA — SYNBAI assistant and operations

- Host: `alpha` / `141.147.35.165`
- Shape: ARM A1 Flex, 2 OCPU, 12 GB RAM
- Ollama: `127.0.0.1:11434`, Qwen 4B model `synbai-nexus-web:4b`
- Private assistant link: reverse SSH tunnel to Contabo `127.0.0.1:11435`; Ollama is never public
- Discord: `synaptobot-discord.service`, enabled and always running
- Cockpit: port 9090; administrative access only
- RPC/NFS services: disabled on OCI; no NFS mounts are configured
- Health-check timer: every 5 minutes
- Health-check includes bot, Ollama, private tunnel and disk thresholds
- Host firewall: UFW enabled; inbound allow-list is SSH 22 and rate-limited Cockpit 9090
- Runtime backup timer: daily, local `/mnt/data` plus Contabo copy
- Backup archives are listed before transfer; health logs rotate daily with 14 retained copies
- Contabo assistant smoke-check runs every 5 minutes and verifies API health plus Qwen 4B visibility

## Change boundaries

- Never expose Ollama publicly; the assistant API must proxy and authenticate
  requests.
- Never copy `.env`, Stripe secrets, Solana keys or wallet credentials into a
  backup archive or the website repository.
- Never point `api.fxsynbai.eu` at OCI.
- Immersys must use a separate hostname and separate service credentials.
- Before firewall or DNS changes, save the current rules and verify SSH access.

## Recovery checks

```bash
systemctl is-active synaptobot-discord.service ollama.service
systemctl is-active synbai-healthcheck.timer synbai-runtime-backup.timer
df -h / /mnt/data
```

On Contabo:

```bash
systemctl is-active nginx postgresql@16-main redis-server
curl -fsS https://api.fxsynbai.eu/api/health
```

## Rollback order

1. Keep DNS unchanged.
2. Restore the last known-good application/config archive.
3. Restart only the affected systemd service.
4. Confirm `/health`, wallet nonce/verify and billing pricing endpoints.
5. Inspect logs before attempting a second change.
