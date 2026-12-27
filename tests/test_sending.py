"""Run with Python Playwright and Chromium installed: python tests/test_sending.py

All requests are intercepted. The app sees synthetic accounts and a mock fetch.
"""
import json
import re
from pathlib import Path

from playwright.sync_api import sync_playwright


def fixture():
    html = (Path(__file__).resolve().parents[1] / "index.html").read_text(encoding="utf-8")
    accounts = [dict(slug=f"test{i}", name=f"Test {i}", kikaku=[], themes=["Topic"]) for i in range(2)]
    for name, data in {
        "ACCOUNTS": accounts,
        "DRAFTS": {a["slug"]: {"title": "Title", "md": ""} for a in accounts},
        "PERSONAS": {a["slug"]: "Sample" for a in accounts},
    }.items():
        html, count = re.subn(r"^  const " + name + " = .*;$", f"  const {name} = {json.dumps(data)};",
                              html, flags=re.MULTILINE)
        assert count == 1
    return html


MOCK = """
localStorage.nf_slug = "test0";
window.confirm = () => true;
window.mock = { count: 0, persona: 0, simple: 0, keyless: 0, timers: [], finish: [], aborts: 0 };
const nativeTimeout = window.setTimeout;
window.setTimeout = (cb, ms, ...args) => {
  if (ms === 30000) mock.timers.push(cb);
  return nativeTimeout(cb, ms, ...args);
};
window.fetch = (url, opts) => {
  const body = JSON.parse(opts.body);
  mock.count++;
  if (body.mode === "persona") mock.persona++;
  if (opts.mode === "no-cors") mock.simple++;
  if (!opts.headers.Authorization) mock.keyless++;
  mock.latest = body.theme === document.getElementById("titleIn").value;
  mock.current = url === document.getElementById("webhook").value &&
    opts.headers.Authorization === document.getElementById("senderKey").value;
  if (mock.behavior === "offline") return Promise.reject(new TypeError());
  if (mock.behavior === "503") return Promise.resolve(new Response("", { status: 503 }));
  if (mock.behavior === "ok") return Promise.resolve(opts.mode === "no-cors" ? {status: 0, ok: false} : new Response(""));
  return new Promise((resolve, reject) => {
    mock.finish.push((status = 200) => resolve(new Response("", {status})));
    opts.signal?.addEventListener("abort", () => { mock.aborts++; reject(new DOMException("", "AbortError")); });
  });
};
"""


def check(page):
    run = page.evaluate

    def start(behavior="hold"):
        page.reload()
        page.click("#connPill")
        page.fill("#webhook", run("location.origin + '/test'"))
        page.fill("#senderKey", "test")
        run("v => { mock.behavior = v }", behavior)

    # Lost reply: never repeat a POST or strip a key automatically.
    start("offline")
    page.click("#sendBtn")
    page.wait_for_selector("#fallback.show")
    assert run("mock.count === 1 && !mock.keyless")
    assert not page.is_visible("#simpleBtn")
    page.locator(".theme").first.click()
    assert not page.is_visible("#retryBtn") and not page.input_value("#curlBox")

    # A retry must preserve the type of the failed request.
    start("503")
    page.click("#personaSendBtn")
    run("mock.behavior = 'ok'")
    page.click("#retryBtn")
    page.wait_for_selector("#personaStatus.ok")
    assert run("mock.count === 2 && mock.persona === 2")

    for response in ["hold", "ok"]:
        start(response)
        page.dblclick("#personaSendBtn", delay=30)
        assert run("mock.count === 1")

    # The user may edit while waiting, without enabling another send.
    start()
    page.click("#sendBtn")
    page.fill("#webhook", run("location.origin + '/changed'"))
    page.fill("#senderKey", "changed")
    assert page.is_disabled("#sendBtn")
    run("mock.finish[0](503)")
    page.wait_for_function("document.getElementById('status').textContent.includes('変更前')")
    assert not page.input_value("#curlBox")
    run("mock.behavior = 'ok'")
    page.click("#sendBtn")
    assert run("mock.current && mock.count === 2")

    start()
    page.click("#sendBtn")
    page.locator(".chip").nth(1).click()
    assert page.is_disabled("#sendBtn") and page.is_disabled("#personaSendBtn")
    run("mock.finish[0]()")
    page.wait_for_selector("#status.ok")
    assert "変更前" in page.inner_text("#status") and page.is_enabled("#sendBtn")

    # Fire the timeout deterministically. A late callback cannot unlock a new send.
    start()
    page.click("#sendBtn")
    run("mock.timers[0]()")
    page.wait_for_selector("#fallback.show")
    page.click("#retryBtn")
    run("mock.finish[0](); mock.timers[0]()")
    assert page.is_disabled("#sendBtn") and run("mock.aborts === 1")
    page.reload()
    assert "確認" in page.inner_text("#status")
    assert run("mock.count === 0 && Object.values(sessionStorage).every(v => v === '1')")

    # Manual opaque fallback is optional and explicitly confirmed.
    start("offline")
    page.fill("#senderKey", "")
    page.click("#sendBtn")
    run("() => { mock.behavior = 'ok'; window.confirm = () => false }")
    page.click("#simpleBtn")
    assert run("mock.count === 1 && mock.simple === 0")
    run("() => { window.confirm = () => true }")
    page.click("#simpleBtn")
    assert run("mock.count === 2 && mock.simple === 1")
    assert page.is_visible("#status.warn")

    # Do not read the debounced title from storage.
    start("ok")
    page.click("#addBtn")
    run("""() => {
        const field = document.getElementById('titleIn');
        field.value = 'Edited';
        field.dispatchEvent(new Event('input'));
        document.getElementById('sendBtn').click();
    }""")
    assert run("mock.latest && mock.count === 1")


if __name__ == "__main__":
    app = fixture()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(service_workers="block")
        page.set_default_timeout(4000)
        page.route("**/*", lambda r: r.fulfill(body=app, content_type="text/html; charset=utf-8")
                   if r.request.url == "https://desk.invalid/" else r.abort())
        page.add_init_script(MOCK)
        page.goto("https://desk.invalid/")
        check(page)
        browser.close()
    print("Sending checks passed")
