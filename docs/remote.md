# Remote Access

The server doesn't open any ports on your machine. A client on another device can reach it in two ways.

## SSH

If your client can start a program and you can log in to the server with an SSH key, this is all you need. Nobody else is involved:

```json
{
  "mcpServers": {
    "ghostwriter": {
      "command": "ssh",
      "args": ["my-server", "docker", "exec", "-i", "ghostwriter", "ghostwriter", "stdio"]
    }
  }
}
```

## Web Address Behind Cloudflare Access

This is for clients that only accept a web address, like the ones on a phone. You need a domain at Cloudflare; the free plan is enough. Cloudflare signs you in, a tunnel carries your requests to the server, and the server checks every one of them again. You don't have to open a port on your router.

<picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="images/remote-access-phone-dark.svg">
  <source media="(max-width: 600px)" srcset="images/remote-access-phone.svg">
  <source media="(prefers-color-scheme: dark)" srcset="images/remote-access-dark.svg">
  <img alt="Your client talks to Cloudflare Access over HTTPS, and only your own address can sign in there. The request goes on with a signed token through the tunnel to port 8771 of the server on your machine. The server checks signature, app, expiry, and owner, with Cloudflare's public keys, which a small helper gets every hour." src="images/remote-access.svg">
</picture>

Stick to this order, so the login is in place before anything can be reached. The menu names are from December 2026.

1. **Set up the login.** In the [Cloudflare dashboard](https://dash.cloudflare.com), go to Zero Trust > Access controls > Applications and add a [self-hosted application](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/self-hosted-public-app/) for the hostname you want, say `tg.example.com`. Use the whole hostname, without a path. Add one policy: Allow, Emails, your own address and nothing else.
2. In its advanced settings, turn on [Managed OAuth](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/managed-oauth/) so a client can sign in. Only allow the redirect address your client documents, and leave localhost off unless your client runs there.
3. Copy the application's audience tag (AUD). Your team name is the first part of `your-team.cloudflareaccess.com`.
4. **Set up the tunnel.** Go to Networking > Tunnels and [create one](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/get-started/create-remote-tunnel/). From the command it shows you, you only need the long token. Don't add a route yet.
5. Create a file called `.env` next to `compose.yaml` (git ignores it), then run `docker compose up -d`:

   ```
   COMPOSE_FILE=compose.yaml:compose.remote.yaml
   GHOSTWRITER_HOST=tg.example.com
   GHOSTWRITER_TEAM=your-team
   GHOSTWRITER_APP=the audience tag
   GHOSTWRITER_OWNER=you@example.com
   TUNNEL_TOKEN=the token
   ```

   On Windows, put a semicolon between the two files in the first line. `GHOSTWRITER_OWNER` can also be the SHA-256 of your address in lower case.
6. **Open it up.** Add a route to the tunnel of the type "Published application": your hostname, path `mcp`, service `http://ghostwriter:8771`. In its settings, turn on "Protect with Access" so the tunnel checks the signature too.
7. Test it without signing in: `curl -i https://tg.example.com/mcp` has to answer 401. If it answers anything else, remove the route again.
8. In your client, add the address `https://tg.example.com/mcp` and sign in with your own address.

**To turn it off:** `docker compose stop tunnel`. The server keeps running, but nothing outside can reach it. **To sign out every client:** open the application at Cloudflare and choose "Revoke existing tokens".

The encryption ends at Cloudflare on this route, so Cloudflare could read what passes through. With SSH nobody can.

`GHOSTWRITER_KEYS=tunnel` in `.env` leaves the signature check to the tunnel alone ("Protect with Access" has to be on for that). Only use it if nothing but the tunnel can reach port 8771. Anybody else who can reach it could forge a token.
