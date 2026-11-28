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

The always-on Qwen 4B service on OCI belongs to the SYNBAI Nexus AI Assistant
at `fxsynbai.eu/ai-support/`. It must remain assigned to that product and is
not part of the Immersys control plane. A future Immersys assistant must be a
separate service or explicitly isolated deployment.

The SYNBAI Web3 backend remains on Contabo (`77.216.129.31`).
