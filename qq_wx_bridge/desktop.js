'use strict';

const el = id => document.getElementById(id);
const api = () => window.pywebview.api;
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
const pageSize = 54;
const previewWorkers = 4;
const selection = new Set();
const previewCache = new Map();
const folderButtons = new Map();
const cardButtons = new Map();
const sessions = { wechat: { state: 'checking' }, qq: { state: 'checking' } };

const directions = {
  wechat: { source: 'QQ 收藏表情', target: '微信', route: 'QQ → 微信', read: '读取 QQ 收藏' },
  qq: { source: '微信「我的表情」', target: 'QQ', route: '微信 → QQ', read: '读取微信收藏' },
};
const emptyLibrary = () => ({ output: '', folders: [], items: [] });
let library = emptyLibrary();
let items = [];
let folder = '';
let page = 0;
let target = 'wechat';
let filter = 'all';
let accountReady = false;
let busy = false;
let loading = false;
let loadFailed = false;
let navigation = 0;
let libraryRequest = 0;
let previewGeneration = 0;
let loginGeneration = 0;
let loginIntent = null;

const loginMessages = {
  idle: '等待登录', preparing: '正在准备 QQ 运行文件，首次使用可能需要下载…',
  starting: '正在生成二维码…', queued: '正在生成二维码…', resuming: '正在恢复登录…',
  reconnecting: '正在恢复已有微信授权…',
  awaiting_scan: '等待扫码', awaiting_approval: '请在手机上确认登录',
  authenticating: '正在完成登录…', succeeded: '正在确认登录状态…',
  expired: '二维码已过期', failed: '登录失败', rejected: '手机端拒绝了此次登录',
  cancelled: '登录已取消', needs_login: '需要扫码登录',
};
const errorMessages = {
  native_backend_unavailable: '微信组件未安装，请按项目说明安装后重试',
  native_store_error: '无法打开微信资料，请检查资料目录或关闭正在使用它的应用',
  native_account_error: '无法初始化微信账号',
  native_runtime_error: '无法启动微信组件',
  work_dir_error: '无法读写应用工作目录',
  qq_runtime_missing: '找不到 QQ 后台组件，请使用包含运行组件的版本',
  qq_runtime_error: 'QQ 后台组件启动失败', qq_disconnected: 'QQ 已断开，请重新登录',
  qq_component_unavailable: '无法准备 QQ 登录组件，请检查网络后重试',
  qq_favorites_unavailable: '当前 QQ 组件无法读写收藏表情',
  qq_login_required: '请先登录目标 QQ', qq_login_failed: 'QQ 登录失败，请重新连接',
  qq_add_rejected: 'QQ 拒绝收藏这张图片', qq_add_unconfirmed: '收藏列表尚未确认写入，任务已暂停',
  qq_list_failed: '读取 QQ 收藏列表失败', qq_timeout: '等待 QQ 响应超时',
  qq_image_unsupported: 'QQ 导入暂不支持该文件格式',
  http_409: '已有操作正在运行，稍后重试',
  login_lan_challenge_failed: '请将手机和电脑连接到同一个网络后重试',
  login_required: '微信已断开，重新扫码后即可继续',
  image_format_unsupported: '微信不支持该文件格式', image_source_too_large: '原图超过媒体大小限制',
  batch_file_changed: '文件已变化，请刷新列表后重试',
  import_history_error: '无法保存导入记录，请检查工作目录后重试',
  sticker_input_unsupported: '微信暂不支持该动画格式',
  sticker_output_size_limit: '生成的表情超过微信 1 MiB 限制',
  sticker_adjustment_required: '表情的尺寸、帧数或时长超过微信限制',
  job_wait_timeout: '等待确认超时，重试将查询原任务', registration_unconfirmed: '任务尚未得到微信确认',
};
const wechatStages = {
  account: '检查微信登录', 'login-attempts': '微信扫码登录', uploads: '处理原图上传',
  'sticker-preparations': '准备微信表情', 'custom-stickers': '访问微信收藏',
  'sticker-downloads': '读取微信原图', jobs: '查询微信任务', media: '读取表情文件',
};
const unavailableReasons = {
  media_queue_full: '微信组件的媒体任务队列已满，稍后重试',
  profile_io_failed: '微信资料读写失败，请检查资料目录的权限和可用空间',
  profile_cipher_unavailable: '微信组件无法使用资料加密模块',
  media_encoder_unavailable: '微信组件缺少所需的媒体编码器',
  pagination_capacity_exceeded: '微信组件的查询容量已满，稍后重试',
};
const terminalLoginStates = new Set(['expired', 'failed', 'rejected', 'cancelled', 'needs_login', 'error']);
const connectionLabels = {
  idle: '未连接', checking: '检查中', succeeded: '已连接', reconnecting: '正在恢复',
  preparing: '准备组件中', starting: '正在连接', queued: '正在连接', resuming: '正在恢复',
  awaiting_scan: '等待扫码', awaiting_approval: '等待确认', authenticating: '正在验证',
};

function knownError(code) {
  const key = typeof code === 'string' ? code.split(':').at(-1) : null;
  return Object.hasOwn(errorMessages, key) ? errorMessages[key] : null;
}

function describe(code) {
  if (typeof code === 'string' && (code === 'http_503' || code.startsWith('http_503:'))) {
    const [, stage, reason] = code.split(':');
    const action = wechatStages[stage] || '微信组件请求';
    const detail = unavailableReasons[reason] || '服务暂时无法处理请求，可稍后重试';
    return `${action}失败 · HTTP 503${reason ? ` / ${reason}` : ''} · ${detail}`;
  }
  return knownError(code) || code || '操作失败';
}

function setText(id, text) {
  const node = el(id);
  if (node.textContent !== text) node.textContent = text;
}

function message(text, error = false) {
  setText('message', text);
  el('message').classList.toggle('error', error);
}

function renderConnection(platform) {
  const session = sessions[platform];
  const connected = session.state === 'succeeded';
  const label = connectionLabels[session.state] || (session.state === 'error' ? '连接异常' : '未连接');
  const app = directions[platform].target;
  const badge = el(`${platform}-session`);
  setText(badge.id, `${app} · ${label}`);
  badge.dataset.state = session.state;
  badge.title = session.code ? describe(session.code) : '';
  if (platform === target) {
    const account = connected && platform === 'qq' && /^\d+$/.test(session.account) ? ` · ${session.account}` : '';
    const button = el('login-target');
    setText(button.id, connected ? `${app}已连接${account}` : session.state === 'reconnecting' ? '查看连接进度' : `连接${app}`);
    button.dataset.connected = String(connected);
  }
}

function updateConnection(platform, status) {
  const previous = sessions[platform];
  sessions[platform] = { state: status.state, code: status.code, account: status.account };
  renderConnection(platform);
  return platform === 'qq' && target === 'qq' && previous.account !== status.account;
}

async function watchConnection(platform) {
  while (true) {
    if (loginIntent?.platform !== platform || loginIntent.finished) {
      const current = loginGeneration;
      let status;
      try {
        status = await api().connection(platform);
      } catch (error) {
        status = { state: 'error', code: error.message };
      }
      if (loginGeneration === current && updateConnection(platform, status)
          && !el('workspace').hidden && !busy) {
        void loadLibrary();
      }
    }
    await wait(2000);
  }
}

function showScreen(screen, focus) {
  for (const id of ['welcome', 'workspace', 'sign-in']) el(id).hidden = id !== screen;
  el('home').hidden = screen !== 'workspace';
  el('connection').hidden = screen === 'welcome';
  if (focus) focus.focus({ preventScroll: true });
}

function openDirection(platform) {
  ++navigation;
  target = platform;
  setFilter('all');
  library = emptyLibrary();
  folder = '';
  page = 0;
  selection.clear();
  previewCache.clear();
  accountReady = false;
  loadFailed = false;
  loading = true;

  const direction = directions[platform];
  setText('connection', direction.route);
  setText('source-title', direction.source);
  setText('target-title', `导入到${direction.target}`);
  setText('export', direction.read);
  setText('output', '—');
  el('output').removeAttribute('title');
  el('qq-source').hidden = platform === 'qq';
  el('output-picker').hidden = platform === 'qq';
  el('qq').replaceChildren(new Option('正在查找本机账号…', ''));
  renderConnection(platform);
  showErrors([]);
  message('');
  renderFolders();
  renderGrid();
  showScreen('workspace', el('folder-title'));
  void loadLibrary();
  if (platform === 'wechat') void loadAccounts();
}

function showQr(visible) {
  el('qr').hidden = !visible;
  el('qr-placeholder').hidden = visible;
}

function returnFromLogin(focus) {
  ++loginGeneration;
  loginIntent = null;
  el('qr').removeAttribute('src');
  showWorkspaceFocus(focus);
}

function showWorkspaceFocus(focus) {
  showScreen('workspace', focus && !focus.disabled ? focus : el('folder-title'));
}

async function signIn(platform, onSuccess, trigger) {
  const current = ++loginGeneration;
  loginIntent = { platform, onSuccess, trigger };
  const app = directions[platform].target;

  const loginTimeout = 5 * 60 * 1000;
  let deadline = Date.now() + loginTimeout;
  const preparationDeadline = Date.now() + 30 * 60 * 1000;
  let knownQr = null;
  let start = true;
  let showedLogin = false;
  while (current === loginGeneration) {
    let status;
    try {
      status = await (platform === 'qq' ? api().login_qq(start, knownQr) : api().login(start, knownQr));
    } catch (error) {
      status = { state: 'error', code: error.message };
    }
    if (current !== loginGeneration) return;
    const now = Date.now();
    if (status.state === 'preparing' && now < preparationDeadline) deadline = now + loginTimeout;
    if (status.state !== 'succeeded' && now > deadline) status = { state: 'expired' };
    const qqChanged = updateConnection(platform, status);
    if (status.state === 'succeeded') {
      if (!el('sign-in').hidden) returnFromLogin(onSuccess ? null : trigger);
      else {
        ++loginGeneration;
        loginIntent = null;
      }
      if (qqChanged) {
        const currentDirection = navigation;
        await loadLibrary();
        if (currentDirection !== navigation || current + 1 !== loginGeneration) return;
      }
      if (onSuccess) await onSuccess();
      return;
    }
    if (!showedLogin) {
      showedLogin = true;
      setText('login-title', `连接${app}`);
      el('retry').hidden = true;
      el('qr').removeAttribute('src');
      showScreen('sign-in', el('login-title'));
    }
    const restoring = status.state === 'reconnecting';
    setText('login-hint', restoring ? '授权恢复后会自动继续。' : `用手机${app}扫一扫，并确认登录。`);
    el('qr').parentElement.hidden = restoring;
    if (status.image && status.qr !== knownQr) {
      el('qr').src = status.image;
      knownQr = status.qr;
    }
    const awaitingScan = status.state === 'awaiting_scan' || status.state === 'awaiting_approval';
    showQr(awaitingScan && Boolean(knownQr) && status.qr === knownQr);
    const terminal = terminalLoginStates.has(status.state);
    const text = knownError(status.code) || loginMessages[status.state] || describe(status.code);
    setText('login-status', text);
    el('login-status').classList.toggle('error', terminal);
    if (terminal) {
      loginIntent.finished = true;
      el('retry').hidden = false;
      return;
    }
    start = restoring;
    await wait(1300);
  }
}

async function loadAccounts() {
  const current = navigation;
  const select = el('qq');
  try {
    const accounts = await api().accounts();
    if (current !== navigation) return;
    const options = accounts.map(account => new Option(`${account.qq} · ${account.count} 个文件`, account.qq));
    select.replaceChildren(...(options.length ? options : [new Option('未找到 QQNT 收藏表情', '')]));
    accountReady = options.length > 0;
  } catch {
    if (current !== navigation) return;
    select.replaceChildren(new Option('无法读取 QQNT 账号', ''));
  }
  updateControls();
}

async function loadLibrary() {
  const current = navigation;
  const request = ++libraryRequest;
  loading = true;
  loadFailed = false;
  updateControls();
  updateEmptyState();
  try {
    const next = await api().library(target);
    if (current !== navigation || request !== libraryRequest) return;
    library = next;
    previewCache.clear();
    const available = new Set(library.items.filter(item => !item.imported).map(item => item.id));
    for (const id of selection) {
      if (!available.has(id)) selection.delete(id);
    }
    if (!library.folders.some(item => item.path === folder)) folder = '';
    setText('output', library.output);
    el('output').title = library.output;
    renderFolders();
    renderGrid();
  } catch (error) {
    if (current !== navigation || request !== libraryRequest) return;
    loadFailed = true;
    message(`无法读取表情库 · ${describe(error.message)}`, true);
  } finally {
    if (current === navigation && request === libraryRequest) {
      loading = false;
      updateControls();
      updateEmptyState();
    }
  }
}

function updateControls() {
  const locked = busy || loading;
  setText('selection', `已选 ${selection.size} 张`);
  el('register').disabled = locked || !selection.size;
  el('register-all').disabled = locked || !library.items.some(item => !item.imported);
  el('select-folder').disabled = locked || !items.some(item => !item.imported);
  el('clear').disabled = !selection.size;
  el('export').disabled = locked || (target === 'wechat' && !accountReady);
  el('qq').disabled = busy || !accountReady;
  for (const id of ['add', 'output-picker', 'reload']) el(id).disabled = locked;
  for (const id of ['home', 'login-target']) el(id).disabled = busy;
}

function updateEmptyState() {
  el('empty').hidden = items.length > 0;
  if (items.length) return;
  if (loading) {
    setText('empty-title', '正在读取表情库…');
    setText('empty-hint', '');
  } else if (loadFailed) {
    setText('empty-title', '无法读取表情库');
    setText('empty-hint', '点击文件夹区域的「刷新」重试。');
  } else if (filter !== 'all') {
    setText('empty-title', filter === 'imported' ? '暂无已导入表情' : '暂无待导入表情');
    setText('empty-hint', filter === 'imported' && target === 'qq' && sessions.qq.state !== 'succeeded'
      ? '连接目标 QQ 后可查看该账号的导入记录。' : '切换到「全部」可查看当前目录。');
  } else {
    setText('empty-title', '这里还没有表情');
    setText('empty-hint', `${directions[target].read}，或添加本地图片文件夹。`);
  }
}

function renderFolders() {
  const folders = [{ path: '', name: '全部表情', count: library.items.length }, ...library.folders];
  folderButtons.clear();
  const buttons = folders.map(item => {
    const button = document.createElement('button');
    const name = document.createElement('span');
    const count = document.createElement('span');
    button.className = 'folder';
    button.type = 'button';
    button.title = item.path || item.name;
    button.setAttribute('aria-current', String(item.path === folder));
    name.className = 'ellipsis';
    name.textContent = item.name;
    count.className = 'folder-count';
    count.textContent = item.count;
    button.append(name, count);
    folderButtons.set(item.path, button);
    button.addEventListener('click', () => {
      if (folder === item.path) return;
      folderButtons.get(folder)?.setAttribute('aria-current', 'false');
      folder = item.path;
      page = 0;
      button.setAttribute('aria-current', 'true');
      renderGrid();
    });
    return button;
  });
  el('folders').replaceChildren(...buttons);
}

function updateSelection() {
  for (const [id, button] of cardButtons) {
    button.setAttribute('aria-pressed', String(selection.has(id)));
  }
  updateControls();
}

function createCard(item) {
  const button = document.createElement(item.imported ? 'div' : 'button');
  const preview = document.createElement('span');
  const check = document.createElement('span');
  const name = document.createElement('span');
  button.className = 'card';
  button.title = item.name;
  preview.className = 'preview';
  preview.setAttribute('aria-hidden', 'true');
  check.className = 'card-check';
  check.textContent = '✓';
  name.className = 'name ellipsis';
  name.textContent = item.name;
  preview.append(check);
  button.append(preview, name);
  if (item.imported) {
    button.classList.add('imported');
    const badge = document.createElement('span');
    badge.className = 'imported-badge';
    badge.textContent = '✓ 已导入';
    button.append(badge);
    return { id: item.id, button, preview };
  }
  button.type = 'button';
  button.setAttribute('aria-pressed', String(selection.has(item.id)));
  button.addEventListener('click', () => {
    if (selection.has(item.id)) selection.delete(item.id);
    else selection.add(item.id);
    button.setAttribute('aria-pressed', String(selection.has(item.id)));
    updateControls();
  });
  cardButtons.set(item.id, button);
  return { id: item.id, button, preview };
}

function renderGrid() {
  const activeFolder = library.folders.find(item => item.path === folder);
  const folderItems = activeFolder ? library.items.filter(item => item.folders.includes(folder)) : library.items;
  const imported = folderItems.filter(item => item.imported).length;
  items = folderItems.filter(item => filter === 'all' || Boolean(item.imported) === (filter === 'imported'));
  const folderTitle = activeFolder?.name || '全部表情';
  setText('folder-title', folderTitle);
  el('folder-title').title = folderTitle;
  setText('item-count', `${folderItems.length} 张 · ${imported} 张已导入`);
  const pages = Math.max(1, Math.ceil(items.length / pageSize));
  page = Math.min(page, pages - 1);
  setText('page', `${page + 1} / ${pages}`);
  el('prev').disabled = page === 0;
  el('next').disabled = page + 1 >= pages;
  updateEmptyState();

  cardButtons.clear();
  const current = ++previewGeneration;
  const cards = items.slice(page * pageSize, (page + 1) * pageSize).map(createCard);
  el('grid').replaceChildren(...cards.map(card => card.button));
  el('grid-wrap').scrollTop = 0;
  for (let index = 0; index < Math.min(previewWorkers, cards.length); index++) {
    void fillPreviews(cards, index, current, target);
  }
  updateControls();
}

function setFilter(value) {
  filter = value;
  for (const button of el('import-filter').querySelectorAll('button')) {
    button.setAttribute('aria-pressed', String(button.dataset.filter === filter));
  }
}

async function fillPreviews(cards, index, current, platform) {
  for (; index < cards.length && current === previewGeneration; index += previewWorkers) {
    const { id, preview } = cards[index];
    let src = previewCache.get(id);
    if (src === undefined) {
      try {
        src = await api().thumbnail(id, platform);
      } catch {
        src = null;
      }
      if (current !== previewGeneration) return;
      if (previewCache.size >= pageSize * 4) previewCache.delete(previewCache.keys().next().value);
      previewCache.set(id, src);
    }
    if (src) {
      const image = document.createElement('img');
      image.alt = '';
      image.decoding = 'async';
      image.src = src;
      preview.append(image);
    } else {
      preview.append('预览不可用');
    }
  }
}

async function pick(asOutput) {
  const current = navigation;
  try {
    const result = await api().choose_folder(asOutput);
    if (result.ok && current === navigation) await refreshLibrary();
  } catch (error) {
    if (current === navigation) message(describe(error.message), true);
  }
}

function refreshLibrary() {
  message('');
  return loadLibrary();
}

async function run(kind, ids) {
  if (busy) return;
  busy = true;
  updateControls();
  showErrors([]);
  el('stop').hidden = false;
  el('stop').disabled = false;
  const progress = el('progress');
  progress.hidden = false;
  progress.removeAttribute('value');
  message(kind === 'register' ? '正在准备导入…' : '正在读取收藏原图…');
  try {
    let start;
    if (kind === 'export') start = await api().export_qq(el('qq').value);
    else if (kind === 'export_wechat') start = await api().export_wechat();
    else start = await api().register(ids, target);
    if (!start.ok) throw new Error(describe(start.error));
    while (true) {
      const task = await api().task();
      if (!task.running) {
        await finishTask(kind, task);
        break;
      }
      if (task.total) {
        progress.max = task.total;
        progress.value = task.processed;
        message(`已确认 ${task.done} / ${task.total} 张`);
      }
      await wait(450);
    }
  } catch (error) {
    message(error.message, true);
  } finally {
    busy = false;
    progress.hidden = true;
    el('stop').hidden = true;
    updateControls();
  }
}

async function finishTask(kind, task) {
  const result = task.result;
  if (kind === 'register') {
    await loadLibrary();
    const total = result.total ?? task.total;
    const done = result.done ?? 0;
    const skipped = (result.results || []).filter(item => item.status === 'already_exists').length;
    const failures = (result.results || []).filter(item => !item.ok);
    const ended = { done: '完成', partial: '处理完成', paused: '已暂停', cancelled: '已停止' };
    const error = result.error || failures.find(item => item.error?.startsWith('http_503'))?.error;
    const prefix = error ? describe(error) : ended[result.status] || describe(result.status);
    const skippedHint = skipped ? ` · 跳过 ${skipped} 张已有表情` : '';
    const refreshHint = loadFailed ? ' · 表情库刷新失败，请重试' : '';
    message(`${prefix} · 已确认 ${done} / ${total} 张${skippedHint}${refreshHint}`, !result.ok || loadFailed);
    showErrors(failures);
    return;
  }
  await loadLibrary();
  const stopped = result.cancelled ? '已停止 · ' : '';
  const refreshHint = loadFailed ? ' · 表情库刷新失败，请重试' : '';
  if (kind === 'export') {
    if (typeof result.copied !== 'number') throw new Error(describe(result.error || result.status));
    const summary = `导出 ${result.copied} 张，复用 ${result.reused} 张，跳过 ${result.skipped} 张，失败 ${result.failed.length} 张`;
    message(stopped + summary + refreshHint, loadFailed || result.failed.length > 0);
    showErrors(result.failed.map(item => ({ name: item.source, error: item.error })));
  } else {
    if (typeof result.exported !== 'number') throw new Error(describe(result.error || result.status));
    const summary = `已读取 ${result.exported} / ${result.total} 张，跳过 ${result.skipped.length} 张`;
    message(stopped + summary + refreshHint, loadFailed || result.skipped.length > 0);
    showErrors(result.skipped.map(item => ({ ...item, error: item.reason })));
  }
}

function showErrors(items) {
  const list = el('error-list');
  list.replaceChildren();
  for (const item of items) {
    const li = document.createElement('li');
    li.textContent = `${item.name || `第 ${item.index} 张`} · ${describe(item.error)}`;
    list.append(li);
  }
  el('errors').open = false;
  el('errors').hidden = !list.childElementCount;
}

el('wechat').addEventListener('click', () => openDirection('wechat'));
el('to-qq').addEventListener('click', () => openDirection('qq'));
el('login-target').addEventListener('click', event => signIn(target, null, event.currentTarget));
el('retry').addEventListener('click', () => {
  if (loginIntent) signIn(loginIntent.platform, loginIntent.onSuccess, loginIntent.trigger);
});
el('back').addEventListener('click', () => returnFromLogin(loginIntent?.trigger));
el('home').addEventListener('click', () => {
  ++navigation;
  ++previewGeneration;
  ++loginGeneration;
  loginIntent = null;
  showScreen('welcome', el(target === 'wechat' ? 'wechat' : 'to-qq'));
});
el('add').addEventListener('click', () => pick(false));
el('output-picker').addEventListener('click', () => pick(true));
el('reload').addEventListener('click', refreshLibrary);
el('export').addEventListener('click', event => {
  if (target === 'wechat') run('export');
  else signIn('wechat', () => run('export_wechat'), event.currentTarget);
});
el('register').addEventListener('click', event => {
  signIn(target, () => {
    if (selection.size) return run('register', [...selection]);
    message('所选表情已导入。');
  }, event.currentTarget);
});
el('register-all').addEventListener('click', event => {
  const pending = () => library.items.filter(item => !item.imported).map(item => item.id);
  if (window.confirm(`将库中待导入的 ${pending().length} 张表情导入${directions[target].target}？`)) {
    signIn(target, () => {
      const ids = pending();
      if (ids.length) return run('register', ids);
      message('库中表情已全部导入。');
    }, event.currentTarget);
  }
});
el('stop').addEventListener('click', async event => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    await api().stop();
  } catch (error) {
    if (!button.hidden) button.disabled = false;
    message(describe(error.message), true);
  }
});
el('prev').addEventListener('click', () => { page--; renderGrid(); });
el('next').addEventListener('click', () => { page++; renderGrid(); });
el('select-folder').addEventListener('click', () => {
  for (const item of items) {
    if (!item.imported) selection.add(item.id);
  }
  updateSelection();
});
el('import-filter').addEventListener('click', event => {
  const button = event.target.closest('button');
  if (!button || button.dataset.filter === filter) return;
  setFilter(button.dataset.filter);
  page = 0;
  renderGrid();
});
el('clear').addEventListener('click', () => {
  selection.clear();
  updateSelection();
  if (el('clear') === document.activeElement) el('select-folder').focus();
});
window.addEventListener('pywebviewready', () => {
  el('wechat').disabled = false;
  el('to-qq').disabled = false;
  setText('bridge-status', '');
  for (const platform of Object.keys(sessions)) void watchConnection(platform);
}, { once: true });
