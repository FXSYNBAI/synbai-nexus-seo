# Immersys OCI handoff

The OCI instance currently available for the Immersys control plane is:

- Instance: `ALPHA`
- Shape: `VM.Standard.A1.Flex` (ARM)
- Capacity: 2 OCPU, 12 GB RAM
- Public IP: `141.147.35.165`

This machine is suitable for an ARM-compatible API, queue, admin panel and
usage ledger. It is not a GPU inference host. ComfyUI inference remains on the
local RTX 5050 and should poll a signed job queue rather than expose its local
port publicly.

The always-on local Qwen 4B assistant on this OCI instance can handle prompt
normalisation, job metadata, moderation/routing and basic support. It must not
receive Stripe secrets, Solana private keys or direct wallet-settlement
authority. Keep generation requests quota-controlled and record model/worker
usage server-side.

The SYNBAI Web3 backend remains on Contabo (`77.216.129.31`).
