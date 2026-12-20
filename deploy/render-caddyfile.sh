#!/usr/bin/env bash
# Print the Caddyfile for a Business Agents server.
#   render-caddyfile.sh <site-address> <mcp-token> <dashboard-password-hash> [acme-email]
# <site-address> is a domain (HTTPS via Let's Encrypt/ZeroSSL) or e.g. http://localhost:8080 for tests.
#
# Routes:
#   /mcp/<token>                    MCP for tools that only take a URL (Claude/ChatGPT connectors)
#   /mcp  + Authorization: Bearer   MCP for Claude Code, Codex, Cursor...
#   /mcp  otherwise                 401
#   everything else                 the dashboard, behind a password (user "admin")
set -euo pipefail
SITE=$1 TOKEN=$2 HASH=$3 EMAIL=${4:-}

[[ "$TOKEN" =~ ^[A-Za-z0-9]{32,}$ ]] || { echo "token must be 32+ letters/digits" >&2; exit 1; }

if [[ -n "$EMAIL" ]]; then
  printf '{\n\temail %s\n}\n\n' "$EMAIL"
fi
cat <<CADDY
$SITE {
	encode gzip

	# AI connectors probe for OAuth here; say "none" instead of asking for the dashboard password.
	handle /.well-known/* {
		respond 404
	}

	@mcp_url path /mcp/$TOKEN /mcp/$TOKEN/*
	handle @mcp_url {
		rewrite * /mcp
		reverse_proxy 127.0.0.1:8766 {
			header_up Host 127.0.0.1:8766
			flush_interval -1
		}
	}

	@mcp_bearer {
		path /mcp /mcp/*
		header Authorization "Bearer $TOKEN"
	}
	handle @mcp_bearer {
		reverse_proxy 127.0.0.1:8766 {
			header_up Host 127.0.0.1:8766
			flush_interval -1
		}
	}

	handle /mcp* {
		respond "Unauthorized: add Authorization: Bearer <token>, or use the private connector URL" 401
	}

	handle {
		basic_auth {
			admin $HASH
		}
		reverse_proxy 127.0.0.1:8765 {
			header_up Host localhost:8765
		}
	}

	header {
		Strict-Transport-Security "max-age=31536000"
		X-Content-Type-Options nosniff
		Referrer-Policy no-referrer
		-Server
	}
}
CADDY
