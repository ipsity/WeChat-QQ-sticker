'use strict';

const { spawn } = require('node:child_process');
const { createHash } = require('node:crypto');
const { copyFile, mkdir, readFile } = require('node:fs/promises');
const { createRequire } = require('node:module');
const { isAbsolute, join } = require('node:path');
const { pathToFileURL } = require('node:url');
const { createInterface } = require('node:readline');

let child;
let launch;
let number = 0;
let loginStatus = { state: 'idle' };
const pending = new Map();
const failure = code => Object.assign(new Error(code), { code });

async function getRuntime(dataRoot) {
  try {
    require.resolve('@napuketto/loader');
    require.resolve('@napuketto/kernel');
    return { load: require, host: join(__dirname, 'host.cjs') };
  } catch (error) {
    if (error.code !== 'MODULE_NOT_FOUND') throw error;
  }
  const lock = await readFile(join(__dirname, 'package-lock.json'));
  const version = createHash('sha256').update(lock).digest('hex').slice(0, 16);
  const directory = join(dataRoot, 'runtime', version);
  const load = createRequire(join(directory, 'package.json'));
  const host = join(directory, 'host.cjs');
  await mkdir(directory, { recursive: true });
  try {
    load.resolve('@napuketto/loader');
    load.resolve('@napuketto/kernel');
    await readFile(host);
    return { load, host };
  } catch (error) {
    if (!['MODULE_NOT_FOUND', 'ENOENT'].includes(error.code)) throw error;
  }
  for (const file of ['package.json', 'package-lock.json']) {
    await copyFile(join(__dirname, file), join(directory, file));
  }
  const npm = join(__dirname, 'node_modules', 'npm', 'bin', 'npm-cli.js');
  await new Promise((resolve, reject) => {
    const processHandle = spawn(process.execPath, [npm, 'ci', '--prefix', directory,
      '--registry=https://registry.npmjs.org', '--omit=dev', '--ignore-scripts',
      '--no-audit', '--no-fund', '--fetch-retries=1', '--fetch-timeout=60000'],
      { windowsHide: true, stdio: 'ignore' });
    processHandle.once('error', reject);
    processHandle.once('exit', code => code === 0 ? resolve() : reject(failure('qq_component_unavailable')));
  });
  await copyFile(join(__dirname, 'host.cjs'), host);
  return { load, host };
}

async function startHost() {
  const root = process.env.QQWX_QQ_STATE_DIR;
  if (!root || !isAbsolute(root)) throw failure('qq_invalid_state_dir');
  const dataRoot = join(root, 'napuketto');
  loginStatus = { state: 'preparing' };
  await mkdir(dataRoot, { recursive: true });
  process.env.NAPUKETTO_SANDBOX_ROOT = dataRoot;
  const runtime = await getRuntime(dataRoot);
  const { resolveQqFiles, ensureQqFiles, launchSelfHost } = await import(pathToFileURL(runtime.load.resolve('@napuketto/loader')).href);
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
    kernelEntry: runtime.load.resolve('@napuketto/kernel'),
    cfgDir: join(dataRoot, 'account'),
    cwd: dataRoot,
    selfHost: true,
    selfHostEntry: runtime.host,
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

async function login({ start, knownQr }) {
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
