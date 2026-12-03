import tempfile
import unittest
from pathlib import Path

from qq_wx_bridge.desktop import _desktop_html

try:
    from playwright.sync_api import Error, expect, sync_playwright
except ImportError:
    sync_playwright = None


BRIDGE = """
const stickers = ['☕', '🍓', '😎', '🪴', '🌙', '🎈', '🐧', '✨', '🎧', '🦊', '🥐', '😊'];
const mock = window.mock = {
  calls: [], imported: new Set([2, 5]),
  sessions: { wechat: { state: 'reconnecting' }, qq: { state: 'idle' } },
};
window.pywebview = { api: {
  connection: async platform => mock.sessions[platform],
  login: async () => mock.sessions.wechat,
  login_qq: async () => mock.sessions.qq,
  accounts: async () => [{ qq: '123456789', count: 58 }],
  library: async platform => ({
    output: 'D:/Demo/Stickers',
    folders: [{ path: 'daily', name: '日常收藏', count: 12 }],
    items: Array.from({ length: 58 }, (_, id) => ({
      id, name: `表情 ${String(id + 1).padStart(2, '0')}.png`,
      folders: id < 12 ? ['daily'] : [],
      imported: platform === 'wechat' && mock.imported.has(id),
    })),
  }),
  thumbnail: async id => 'data:image/svg+xml,' + encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" width="84" height="78"><text x="42" y="54" text-anchor="middle" font-size="46" font-family="Segoe UI Emoji">' + stickers[id % stickers.length] + '</text></svg>'),
  choose_folder: async output => {
    mock.calls.push(['choose_folder', output]);
    return { ok: true };
  },
  export_qq: async account => {
    mock.calls.push(['export_qq', account]);
    mock.task = { running: false, result: { copied: 12, reused: 0, skipped: 0, failed: [] } };
    return { ok: true };
  },
  register: async (ids, platform) => {
    mock.calls.push(['register', ids, platform]);
    mock.imported.add(ids[0]);
    mock.task = { running: false, total: ids.length, result: {
      ok: false, status: 'paused', done: 1,
      results: [{ ok: false, name: '表情 02.png', error: 'http_503:custom-stickers:media_queue_full' }],
    } };
    return { ok: true };
  },
  task: async () => mock.task,
} };
window.addEventListener('DOMContentLoaded', () => window.dispatchEvent(new Event('pywebviewready')));
"""


@unittest.skipUnless(sync_playwright, "install Playwright for desktop UI checks")
class DesktopUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        playwright = sync_playwright().start()
        cls.addClassCleanup(playwright.stop)
        try:
            cls.browser = playwright.chromium.launch(channel="msedge")
        except Error as error:
            if "distribution 'msedge' is not found" not in str(error):
                raise
            raise unittest.SkipTest("install Microsoft Edge for desktop UI checks") from error
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        html = Path(temp.name, "desktop.html")
        html.write_text(_desktop_html(), encoding="utf-8")
        self.page = self.browser.new_page(viewport={"width": 1100, "height": 740})
        self.addCleanup(self.page.close)
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.page.add_init_script(BRIDGE)
        self.page.goto(html.as_uri())

    def enter(self, route):
        expect(self.page.locator(route)).to_be_enabled(timeout=2000)
        self.page.locator(route).click()
        expect(self.page.locator("#workspace")).to_be_visible()

    def test_browse_and_import_with_feedback(self):
        self.enter("#wechat")
        page = self.page
        expect(page.locator(".card")).to_have_count(54)
        expect(page.locator(".preview img").first).to_be_visible()
        page.locator("#next").click()
        expect(page.locator(".card")).to_have_count(4)
        page.get_by_role("button", name="日常收藏", exact=True).click()
        expect(page.locator(".card")).to_have_count(12)
        expect(page.get_by_role("navigation", name="图片分页")).to_be_hidden()
        page.get_by_role("button", name="已导入", exact=True).click()
        expect(page.locator(".card")).to_have_count(2)
        expect(page.locator("#select-folder")).to_be_disabled()
        page.get_by_role("button", name="待导入", exact=True).click()
        page.get_by_role("button", name="表情 01.png", exact=True).click()
        expect(page.get_by_role("button", name="表情 01.png", pressed=True)).to_be_visible()
        page.get_by_role("button", name="清空选择").click()
        page.locator("#select-folder").click()
        expect(page.locator("#selection")).to_have_text("已选 10 张")
        page.locator("#register").click()
        expect(page.locator("#login-status")).to_contain_text("恢复")
        expect(page.locator(".qr-frame")).to_be_hidden()
        page.evaluate("mock.sessions.wechat = { state: 'succeeded' }")
        expect(page.locator("#message")).to_contain_text("HTTP 503 / media_queue_full")
        expect(page.locator("#selection")).to_have_text("已选 9 张")
        page.locator("#errors summary").click()
        expect(page.locator("#error-list")).to_contain_text("表情 02.png")
        self.assertEqual(page.evaluate("mock.calls[0]"), ["register", [0, 1, 3, 4, 6, 7, 8, 9, 10, 11], "wechat"])
        self.assertEqual(self.errors, [])

    def test_direction_source_controls_and_window_layout(self):
        page = self.page
        expect(page.get_by_role("banner")).to_have_count(0)
        expect(page.locator("#welcome").get_by_role("button")).to_have_count(2)
        expect(page.locator("#welcome")).not_to_have_css("background-image", "none")
        self.enter("#wechat")
        expect(page.get_by_role("banner")).to_have_count(0)
        expect(page.locator("#workspace")).to_have_css("background-image", "none")
        self.assertEqual(
            page.locator("#welcome").evaluate("el => getComputedStyle(el).backgroundColor"),
            page.locator("#workspace").evaluate("el => getComputedStyle(el).backgroundColor"),
        )
        page.locator("#output-picker").click()
        page.locator("#add").click()
        page.locator("#export").click()
        expect(page.locator("#message")).to_contain_text("12 张")
        self.assertEqual(page.evaluate("mock.calls"), [["choose_folder", True], ["choose_folder", False], ["export_qq", "123456789"]])

        for size in ({"width": 800, "height": 540}, {"width": 390, "height": 844}):
            page.set_viewport_size(size)
            self.assertTrue(page.evaluate("document.documentElement.scrollWidth === innerWidth"))
            expect(page.locator("#register")).to_be_in_viewport()
            self.assertGreater(page.locator("#grid-wrap").bounding_box()["height"], 160)

        direction = page.locator("#direction-toggle")
        expect(direction).to_have_text("QQ → WX")
        direction.get_by_text("QQ", exact=True).click()
        expect(page.locator("#welcome")).to_be_hidden()
        expect(page.locator("#qq")).to_be_hidden()
        expect(direction).to_have_text("WX → QQ")
        expect(direction).to_be_focused()
        expect(page.locator(".card")).to_have_count(54)
        expect(page.locator(".card.imported")).to_have_count(0)
        direction.get_by_text("WX", exact=True).click()
        expect(direction).to_have_text("QQ → WX")
        expect(page.locator(".card.imported")).to_have_count(2)
        expect(page.locator("#qq")).to_be_visible()

        page.locator("#home").click()
        expect(page.locator("#wechat")).to_be_focused()
        self.enter("#to-qq")
        expect(page.locator("#qq")).to_be_hidden()
        expect(page.locator("#output-picker")).to_be_hidden()
        page.evaluate("""async () => {
            mock.sessions.qq = {
                state: 'awaiting_scan', qr: 'test-qr', image: await pywebview.api.thumbnail(0)
            };
        }""")
        page.locator("#qq-connect").click()
        expect(page.get_by_role("img", name="QQ登录二维码")).to_be_visible()
        page.evaluate("mock.sessions.qq = { state: 'expired' }")
        expect(page.locator("#retry")).to_be_visible()
        expect(page.locator(".qr-frame")).to_be_hidden()
        page.locator("#back").click()
        expect(page.locator("#qq-connect")).to_be_focused()
        self.assertEqual(self.errors, [])

    def test_account_status_stays_visible_in_the_workspace(self):
        self.enter("#to-qq")
        page = self.page
        statuses = page.get_by_role("group", name="账号连接")
        qq = statuses.locator("#qq-connect")
        wechat = statuses.locator("#wechat-connect")
        expect(qq).to_be_in_viewport(timeout=1000)
        expect(wechat).to_be_in_viewport()
        status_box = statuses.bounding_box()
        sidebar_box = page.get_by_role("complementary").bounding_box()
        self.assertAlmostEqual(status_box["x"], sidebar_box["x"], delta=1)
        self.assertAlmostEqual(status_box["y"], sidebar_box["y"] + sidebar_box["height"], delta=1)

        for size in ({"width": 800, "height": 540}, {"width": 390, "height": 844}):
            with self.subTest(size=size):
                page.set_viewport_size(size)
                expect(qq).to_be_in_viewport(ratio=1)
                expect(wechat).to_be_in_viewport(ratio=1)
                qq_box, wechat_box = qq.bounding_box(), wechat.bounding_box()
                self.assertAlmostEqual(qq_box["x"], wechat_box["x"], delta=1)
                self.assertGreaterEqual(wechat_box["y"], qq_box["y"] + qq_box["height"])

        expect(qq.get_by_role("status")).to_have_text("QQ 未连接")
        expect(wechat.get_by_role("status")).to_have_text("WX 恢复中")
        qq_state = qq.locator("#qq-session")
        idle_color = qq_state.evaluate("el => getComputedStyle(el).color")

        page.evaluate("mock.sessions.qq = { state: 'succeeded', account: '123456789' }")
        expect(qq.get_by_role("status")).to_have_text("QQ 已连接")
        expect(qq_state).not_to_have_css("color", idle_color)
        expect(qq).to_have_accessible_name("QQ 已连接 · 123456789")

        page.evaluate("mock.sessions.wechat = { state: 'error', code: 'native_runtime_error' }")
        expect(wechat.get_by_role("status")).to_have_text("WX 连接异常")
        page.locator("#direction-toggle").click()
        expect(qq.get_by_role("status")).to_have_text("QQ 已连接")
        expect(wechat).to_be_visible()
        page.locator("#home").click()
        expect(qq).to_be_hidden()
        expect(wechat).to_be_hidden()
        self.assertEqual(self.errors, [])
