'use strict';

const { createHash } = require('node:crypto');
const { readFile } = require('node:fs/promises');
const { basename, isAbsolute } = require('node:path');
const { createInterface } = require('node:readline');

const protocolWrite = process.stdout.write.bind(process.stdout);
process.stdout.write = process.stderr.write.bind(process.stderr);
const send = message => protocolWrite(`\nQQWX ${JSON.stringify(message)}\n`);
const status = (state, details = {}) => send({ status: { state, ...details } });
const failure = code => Object.assign(new Error(code), { code });
let core;
let messageServices;
let service;
let activeQr;
let closed = false;

async function connect() {
  const { prepareSelfHost } = await import('@napuketto/kernel');
  const env = process.env;
  const host = prepareSelfHost({
    wrapperPath: env.NAPUKETTO_WRAPPER_PATH,
    qqVersion: env.NAPUKETTO_QQ_VERSION,
    dataDir: env.NAPUKETTO_CFG_DIR,
    dataRoot: env.NAPUKETTO_DATA_ROOT,
  });
  const appid = host.resolveAppid();
  const prepared = host.createCore({
    paths: { dataRoot: env.NAPUKETTO_DATA_ROOT, account: 'account' },
    consoleLog: false,
    logLevel: 'warn',
  });
  core = prepared.core;
  const session = prepared.attach();
  const login = await core.login({
    appid,
    qrOnly: true,
    onLoginProgress(progress) {
      if (progress.state === 'waiting_scan' && progress.qr.pngBase64) {
        const png = progress.qr.pngBase64;
        activeQr = { image: `data:image/png;base64,${png}`, qr: createHash('sha256').update(png).digest('hex') };
        status('awaiting_scan', activeQr);
      } else if (progress.state === 'scanned') {
        status('awaiting_approval', activeQr);
      } else if (progress.state === 'logged_in') {
        status('authenticating');
      }
    },
  });
  if (closed) return;
  status('authenticating');
  await session.activate(login, appid);
  await session.waitReady();
  if (closed) return;
  try {
    messageServices = session.createRuntime(login);
  } catch {
    messageServices = session.createMessageServices();
  }
  // MsgApi 0.20.0 wraps the version-matched NT message service.
  service = messageServices.msgApi.service;
  if (typeof service?.fetchFavEmojiList !== 'function' || typeof service?.addFavEmoji !== 'function') {
    throw failure('qq_favorites_unavailable');
  }
  const disconnected = () => {
    service = undefined;
    status('error', { code: 'qq_disconnected' });
  };
  if (messageServices.loginBridge) {
    messageServices.loginChannel.on('Login/onLoginDisConnected', disconnected);
    messageServices.loginChannel.on('Login/onLogoutSucceed', disconnected);
    messageServices.loginBridge.register();
  }
  if (service) status('succeeded', { account: String(login.uin) });
}

async function listFavorites() {
  const response = await service.fetchFavEmojiList('', 2048, true, true);
  if (response?.result !== 0 || !Array.isArray(response.emojiInfoList)) {
    throw failure('qq_list_failed');
  }
  return {
    items: response.emojiInfoList.map(item => ({
      md5: typeof item.md5 === 'string' ? item.md5.toLowerCase() : '',
      emojiId: String(item.eId || item.resId || ''),
    })),
  };
}

async function addFavorite(path) {
  if (typeof path !== 'string' || !isAbsolute(path)) throw failure('qq_invalid_file');
  const bytes = await readFile(path);
  if (!bytes.length || bytes.length > 16 * 1024 * 1024) throw failure('qq_invalid_file');
  const response = await service.addFavEmoji({
    emojiId: '',
    packageId: 0,
    emojiPath: path,
    fileSize: String(bytes.length),
    fileName: basename(path),
    md5: createHash('md5').update(bytes).digest('hex'),
    isMarkFace: false,
    isOrigin: true,
  });
  if (typeof response?.result === 'number' && response.result !== 0) {
    throw failure('qq_add_rejected');
  }
  // The Python queue will only count this after it finds the original in favorites.
  return { ok: true };
}

async function handle(method, params) {
  if (method === 'refresh') {
    core?.refreshQr();
    return {};
  }
  if (!service) throw failure('qq_login_required');
  if (method === 'list') return listFavorites();
  if (method === 'add') return addFavorite(params.path);
  throw failure('qq_unknown_method');
}

const input = createInterface({ input: process.stdin });
input.on('close', () => {
  closed = true;
  try { messageServices?.dispose(); } finally { process.exit(0); }
});
connect().catch(error => status('error', { code: error.code === 'qq_favorites_unavailable' ? error.code : 'qq_login_failed' }));
void serve();

async function serve() {
  for await (const line of input) {
    let request;
    try {
      request = JSON.parse(line);
      const result = await handle(request.method, request.params);
      send({ id: request.id, result });
    } catch (error) {
      send({ id: request?.id, error: typeof error.code === 'string' && error.code.startsWith('qq_') ? error.code : 'qq_runtime_error' });
    }
  }
}
