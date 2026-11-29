import { spawn } from "node:child_process";
import { setTimeout as delay } from "node:timers/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const serverDirectory = path.dirname(fileURLToPath(import.meta.url));
const repositoryDirectory = path.resolve(serverDirectory, "..");
const frontendDirectory = path.join(repositoryDirectory, "hinav4-frontend");
const gatewayFile = path.join(serverDirectory, "gateway.mjs");
const nextFile = path.join(frontendDirectory, "node_modules", "next", "dist", "bin", "next");
const mode = process.argv[2] === "start" ? "start" : "dev";
const socketUrl = new URL(process.env.NEXT_PUBLIC_CHAT_WS_URL ?? "ws://127.0.0.1:8787");
const isLoopback = ["localhost", "127.0.0.1", "::1"].includes(socketUrl.hostname);
const manageLocalGateway = isLoopback || process.env.HINA_MANAGE_LOCAL_GATEWAY === "true";
const gatewayHost = process.env.HINA_GATEWAY_HOST ?? (isLoopback ? socketUrl.hostname : "127.0.0.1");
const gatewayPort = Number(process.env.HINA_GATEWAY_PORT ?? (isLoopback ? socketUrl.port || 8787 : 8787));
const healthHost = gatewayHost === "0.0.0.0" || gatewayHost === "::" ? "127.0.0.1" : gatewayHost;
const healthUrl = new URL(`http://${healthHost}:${gatewayPort}/health`);
const runEnvironment = manageLocalGateway
  ? { ...process.env, HINA_GATEWAY_HOST: gatewayHost, HINA_GATEWAY_PORT: String(gatewayPort) }
  : process.env;

let gatewayProcess;
let frontendProcess;
let shuttingDown = false;

async function gatewayIsRunning() {
  try {
    const response = await fetch(healthUrl, { signal: AbortSignal.timeout(500), cache: "no-store" });
    if (!response.ok) return false;
    const health = await response.json();
    return typeof health.agents === "number";
  } catch {
    return false;
  }
}

function shutdown(exitCode) {
  if (shuttingDown) return;
  shuttingDown = true;
  process.exitCode = exitCode;
  for (const child of [frontendProcess, gatewayProcess]) {
    if (child && child.exitCode === null) child.kill("SIGTERM");
  }
  const forceExit = setTimeout(() => {
    for (const child of [frontendProcess, gatewayProcess]) {
      if (child && child.exitCode === null) child.kill("SIGKILL");
    }
  }, 2500);
  forceExit.unref();
}

process.on("SIGINT", () => shutdown(130));
process.on("SIGTERM", () => shutdown(143));

if (manageLocalGateway && !(await gatewayIsRunning())) {
  console.log(`Starting Hina chat gateway at ws://${gatewayHost}:${gatewayPort}…`);
  gatewayProcess = spawn(process.execPath, [gatewayFile], {
    cwd: repositoryDirectory,
    env: runEnvironment,
    stdio: "inherit",
  });
  gatewayProcess.on("error", (error) => {
    console.error(`Could not start the Hina chat gateway: ${error.message}`);
    shutdown(1);
  });

  let ready = false;
  for (let attempt = 0; attempt < 30 && !shuttingDown; attempt += 1) {
    if (gatewayProcess.exitCode !== null) break;
    if (await gatewayIsRunning()) { ready = true; break; }
    await delay(200);
  }
  if (!ready) {
    console.error("The Hina chat gateway did not become ready. Check that the 'ws' package is installed and the gateway port is available.");
    shutdown(1);
    process.exitCode = 1;
    process.exit();
  }
} else if (!manageLocalGateway) {
  console.log(`Using the configured chat gateway at ${socketUrl.origin}.`);
} else {
  console.log(`Using the Hina chat gateway already running at ws://${gatewayHost}:${gatewayPort}.`);
}

if (!shuttingDown) {
  frontendProcess = spawn(process.execPath, [nextFile, mode], {
    cwd: frontendDirectory,
    env: runEnvironment,
    stdio: "inherit",
  });
  frontendProcess.on("error", (error) => {
    console.error(`Could not start the Hina web app: ${error.message}`);
    shutdown(1);
  });
  frontendProcess.on("exit", (code, signal) => shutdown(code ?? (signal ? 1 : 0)));
  gatewayProcess?.on("exit", (code, signal) => {
    if (!shuttingDown) {
      console.error(`The Hina chat gateway stopped${signal ? ` (${signal})` : ` with code ${code ?? 1}`}.`);
      shutdown(code ?? 1);
    }
  });
}
