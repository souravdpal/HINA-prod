This is a [Next.js](https://nextjs.org) project bootstrapped with [`create-next-app`](https://nextjs.org/docs/app/api-reference/cli/create-next-app).

## Getting Started

First, run the development server:

```bash
npm run dev
# or
yarn dev
# or
pnpm dev
# or
bun dev
```

Open [http://localhost:3000](http://localhost:3000) with your browser to see the result.

`npm run dev` starts the web app and the local chat gateway together. Keep the Python model host running as a separate process; the chat header shows whether the gateway and model are ready.

To install project dependencies and run the complete local stack from the repository root, use [`./hina.sh start`](../hina.sh). It creates or updates the Python virtual environment, installs Python and frontend packages, then starts the app, gateway, and model host. Stop the stack with [`./hina.sh stop`](../hina.sh). See the [root README](../README.md) for setup and configuration.

## Access from a phone on the same Wi-Fi

The computer's current Wi-Fi IP is `192.168.1.104`. From `hinav4-frontend/`, start the app and bind the gateway to that address:

```bash
NEXT_PUBLIC_CHAT_WS_URL=ws://192.168.1.104:8787 \
HINA_GATEWAY_HOST=192.168.1.104 \
HINA_MANAGE_LOCAL_GATEWAY=true \
npm run dev
```

Set `HINA_UI_WS=ws://192.168.1.104:8787/agent` in `python/mcp_helper/.env` for the Python model host, then restart it. On the phone, open `http://192.168.1.104:3000`. Allow inbound TCP ports `3000` and `8787` in the computer's firewall, and keep both devices on the same Wi-Fi. The IP can change if assigned dynamically; update these settings and `allowedDevOrigins` in `next.config.ts` if it does.

## Remote development through ngrok

The browser chat connection uses a separate WebSocket gateway on port `8787`; forwarding only the Next.js app on port `3000` does not expose it. Keep the UI tunnel to port `3000`. Start the app once to bring up the gateway, then open a second terminal and run `ngrok http 8787`. Copy the HTTPS host from this second tunnel, stop the app, and restart it with that host as the secure WebSocket URL:

```bash
NEXT_PUBLIC_CHAT_WS_URL=wss://YOUR-GATEWAY-NGROK-HOST HINA_MANAGE_LOCAL_GATEWAY=true npm run dev
```

Run this command from `hinav4-frontend/`, replacing `YOUR-GATEWAY-NGROK-HOST` with the second tunnel's hostname (without `https://`). The launcher keeps the gateway bound to loopback locally while Next.js uses the public WebSocket URL. Keep both ngrok tunnels running. If the gateway tunnel's hostname changes, update the URL and restart the app. The gateway has no user authentication, so do not share its public URL with untrusted users.

You can start editing the page by modifying `app/page.tsx`. The page auto-updates as you edit the file.

This project uses [`next/font`](https://nextjs.org/docs/app/building-your-application/optimizing/fonts) to automatically optimize and load [Geist](https://vercel.com/font), a new font family for Vercel.

## Learn More

To learn more about Next.js, take a look at the following resources:

- [Next.js Documentation](https://nextjs.org/docs) - learn about Next.js features and API.
- [Learn Next.js](https://nextjs.org/learn) - an interactive Next.js tutorial.

You can check out [the Next.js GitHub repository](https://github.com/vercel/next.js) - your feedback and contributions are welcome!

## Deploy on Vercel

The easiest way to deploy your Next.js app is to use the [Vercel Platform](https://vercel.com/new?utm_medium=default-template&filter=next.js&utm_source=create-next-app&utm_campaign=create-next-app-readme) from the creators of Next.js.

Check out our [Next.js deployment documentation](https://nextjs.org/docs/app/building-your-application/deploying) for more details.
