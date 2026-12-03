'use strict';

const { mkdir } = require('node:fs/promises');
const { isAbsolute, join } = require('node:path');
const { pathToFileURL } = require('node:url');
const { createInterface } = require('node:readline');

let child;
let launch;
let number = 0;
let loginStatus = { state: 'idle' };
const pending = new Map();
const failure = code => Object.assign(new Error(code), { code });

async function startHost() {
  const root = process.env.QQWX_QQ_STATE_DIR;
  if (!root || !isAbsolute(root)) throw failure('qq_invalid_state_dir');
  const dataRoot = join(root, 'napuketto');
  loginStatus = { state: 'preparing' };
  await mkdir(dataRoot, { recursive: true });
  process.env.NAPUKETTO_SANDBOX_ROOT = dataRoot;
  const { resolveQqFiles, ensureQqFiles, launchSelfHost } = await import(pathToFileURL(require.resolve('@napuketto/loader')).href);
  let qq;
  try {
    const local = await resolveQqFiles({ dataRoot, autoDownload: false });
    const build = Number(local.version.split('-').at(-1));
    if (local.source === 'cached' || build >= 51802) qq = local;
  } catch {
    // A clean Windows machine can obtain the runtime directly from Tencent.
  }
  qq ??= await ensureQqFiles({ dataRoot });
  loginStatus = { state: 'starting' };
  const host = await launchSelfHost({
    qq,
    kernelEntry: require.resolve('@napuketto/kernel'),
    cfgDir: join(dataRoot, 'account'),
    cwd: dataRoot,
    selfHost: true,
    selfHostEntry: join(__dirname, 'host.cjs'),
    winNodePath: process.execPath,
    diagnostics: false,
    nativeMediaPatch: false,
    extraEnv: { NAPUKETTO_DATA_ROOT: dataRoot },
    stdio: ['pipe', 'pipe', 'ignore'],
  });
  child = host.child;
  child.stdin.on('error', () => {});
  child.once('close', () => {
    child = undefined;
    if (loginStatus.state !== 'error') {
      loginStatus = { state: 'error', code: 'qq_disconnected' };
    }
    for (const { reject } of pending.values()) reject(failure('qq_disconnected'));
    pending.clear();
  });
  createInterface({ input: child.stdout }).on('line', line => {
    if (!line.startsWith('QQWX ')) return;
    let message;
    try {
      message = JSON.parse(line.slice(5));
    } catch {
      return;
    }
    if (message.status) {
      loginStatus = message.status;
      return;
    }
    const request = pending.get(message.id);
    if (!request) return;
    pending.delete(message.id);
    if (message.error) request.reject(failure(message.error));
    else request.resolve(message.result);
  });
}

function stopHost(running) {
  return new Promise(resolve => {
    const timer = setTimeout(() => running.kill(), 2000);
    running.once('close', () => {
      clearTimeout(timer);
      resolve();
    });
    running.stdin.end();
  });
}

async function login({ start, knownQr, statusOnly }) {
  if (statusOnly) {
    const { state, code, account } = loginStatus;
    return { state, code, account };
  }
  if (start && child && loginStatus.state === 'error') await stopHost(child);
  if (start && !child && !launch) {
    launch = startHost().catch(() => {
      loginStatus = { state: 'error', code: 'qq_component_unavailable' };
    }).finally(() => {
      launch = undefined;
    });
  } else if (start && child && loginStatus.state === 'awaiting_scan') {
    await requestHost('refresh', {});
  }
  if (loginStatus.qr && loginStatus.qr === knownQr) {
    return { state: loginStatus.state, qr: loginStatus.qr };
  }
  return loginStatus;
}

function requestHost(method, params) {
  const running = child;
  if (!running?.stdin.writable) throw failure('qq_disconnected');
  return new Promise((resolve, reject) => {
    const id = ++number;
    pending.set(id, { resolve, reject });
    running.stdin.write(`${JSON.stringify({ id, method, params })}\n`, error => {
      if (error && pending.delete(id)) reject(failure('qq_disconnected'));
    });
  });
}

async function handle({ method, params }) {
  if (method === 'login') return login(params);
  if (method !== 'list' && method !== 'add') throw failure('qq_unknown_method');
  if (loginStatus.state !== 'succeeded') throw failure('qq_login_required');
  return requestHost(method, params);
}

const input = createInterface({ input: process.stdin });
input.on('close', async () => {
  if (child) await stopHost(child);
  process.exit(0);
});
void awaitRequests();
async function awaitRequests() {
  for await (const line of input) {
    let request;
    try {
      request = JSON.parse(line);
      const result = await handle(request);
      process.stdout.write(`${JSON.stringify({ id: request.id, result })}\n`);
    } catch (error) {
      process.stdout.write(`${JSON.stringify({ id: request?.id, error: { code: error.code ?? 'qq_runtime_error' } })}\n`);
    }
  }
}
