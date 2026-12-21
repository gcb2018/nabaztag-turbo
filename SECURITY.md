# Security

## Reporting a concern

Use [GitHub private vulnerability reporting](https://github.com/gcb2018/nabaztag-turbo/security/advisories/new).
Include the commit or version, installation method, impact and steps to reproduce in a test setup.
Remove credentials, addresses, recordings and conversation content. Keep sensitive details out of public issues.
Security fixes target the current main branch.

## Running at home

- Keep TCP port 8765 on a trusted network. The Docker and installer defaults allow LAN connections.
  Limit access with your firewall. Avoid router port forwarding and public tunnels.
- The page uses HTTP Basic authentication and the rabbit sends its token over a plain WebSocket.
  Traffic on these connections is unencrypted. Use a private VPN for remote access.
- Anyone using the brain computer locally can open the control page without a password.
  Other computers use the shared page password. Treat anyone with page access as an administrator.
  They can change settings, read history and send speech to the rabbit.
- Keep the config folder private, including backups. It holds credentials, history and recordings.
  Logs can contain transcripts. Older versions printed the initial page password in startup logs.
- The configured providers receive data needed to answer, including audio or message text.
  Anyone near the rabbit can speak to it. Only connect trusted MCP servers and select vault folders
  whose contents can safely be read aloud. Give integrations the minimum access they need.

## If a credential was shared

Revoke exposed provider keys at the provider, replace them in the config folder and restart the brain.
For a leaked page password or body token, stop the brain, move the affected file into private storage
outside the config folder and restart. The brain creates a fresh page password on LAN startup.
For a new body token, rerun the rabbit installer with the same config directory.
Check usage and remove any shared logs or backups containing the old secrets.
