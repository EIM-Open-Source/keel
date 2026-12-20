#!/usr/bin/env bash
# Print the Caddyfile for a Keel server.
#   render-caddyfile.sh <site-address> <mcp-token> <dashboard-password-hash> [acme-email]
# <site-address> is a domain (HTTPS via Let's Encrypt/ZeroSSL) or e.g. http://localhost:8080 for tests.
#
# Routes:
#   /mcp/<token>                    MCP for tools that only take a URL (sent on with the token as a bearer)
#   /mcp, OAuth paths               Keel's MCP server, which checks every token itself: the private token,
#                                   or one an app got by signing in with the owner's approval (OAuth)
#   other /.well-known/*            404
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

	@mcp_url path /mcp/$TOKEN /mcp/$TOKEN/*
	handle @mcp_url {
		rewrite * /mcp
		reverse_proxy 127.0.0.1:8766 {
			header_up Host 127.0.0.1:8766
			header_up Authorization "Bearer $TOKEN"
			flush_interval -1
		}
	}

	# The MCP endpoint and OAuth sign-in (discovery, registration, approval page, tokens).
	@mcp path /mcp /mcp/* /authorize /token /register /revoke /oauth/* /.well-known/oauth-authorization-server* /.well-known/oauth-protected-resource*
	handle @mcp {
		reverse_proxy 127.0.0.1:8766 {
			header_up Host 127.0.0.1:8766
			flush_interval -1
		}
	}

	handle /.well-known/* {
		respond 404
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
