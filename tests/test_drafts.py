"""Run with Python Playwright and Chromium installed: python tests/test_drafts.py"""
import json
import re
from pathlib import Path

from playwright.sync_api import sync_playwright


def fixture():
    html = (Path(__file__).resolve().parents[1] / "index.html").read_text(encoding="utf-8")
    accounts = [dict(slug=f"test{i}", name=f"Test {i}", kikaku=[], themes=["Topic"]) for i in range(2)]
    for name, data in {
        "ACCOUNTS": accounts,
        "DRAFTS": {a["slug"]: {"title": "Title", "md": "Sample"} for a in accounts},
        "PERSONAS": {},
    }.items():
        html, count = re.subn(r"^  const " + name + " = .*;$", f"  const {name} = {json.dumps(data)};",
                              html, flags=re.MULTILINE)
        assert count == 1
    return html


def check(page):
    run = page.evaluate
    # Start in the read-only sample. Live preview changes must not create drafts.
    page.fill("#bodyIn", "Preview")
    page.click("#addBtn")
    assert run("JSON.parse(localStorage.nf_drafts_v1).test0.length === 1")

    # Each switch happens in the same task as input, before the 280 ms save.
    for target in [".chip:nth-child(2)", ".theme", "#addBtn", ".ditem:last-child"]:
        page.click("#addBtn")
        assert run("""selector => {
            const first = () => JSON.parse(localStorage.nf_drafts_v1).test0[0];
            const id = first().id;
            for (const key of ['titleIn', 'bodyIn']) {
                const input = document.getElementById(key);
                input.value = key;
                input.dispatchEvent(new Event('input'));
            }
            document.querySelector(selector).click();
            const map = JSON.parse(localStorage.nf_drafts_v1);
            const saved = map.test0.find(x => x.id === id);
            return saved.title === 'titleIn' && saved.md === 'bodyIn' && !map.test1;
        }""", target)
        page.locator(".chip").first.click()

    # Browser composition in progress, followed by consecutive account changes.
    page.click("#addBtn")
    page.focus("#bodyIn")
    cdp = page.context.new_cdp_session(page)
    cdp.send("Input.imeSetComposition", {"text": "入力中", "selectionStart": 3, "selectionEnd": 3})
    page.locator(".chip").nth(1).click()
    page.locator(".chip").first.click()
    assert page.input_value("#bodyIn") == "入力中"
    page.fill("#bodyIn", "Saved")
    page.wait_for_function("JSON.parse(localStorage.nf_drafts_v1).test0[0].md === 'Saved'")

    # The previous target disappears while a different draft is still present.
    run("""() => {
        window.confirm = () => false;
        const map = JSON.parse(localStorage.nf_drafts_v1);
        map.test0.shift();
        localStorage.nf_drafts_v1 = JSON.stringify(map);
    }""")
    page.fill("#bodyIn", "Unsaved")
    page.locator(".chip").nth(1).click()
    assert page.input_value("#bodyIn") == "Unsaved"
    assert "コピー" in page.inner_text("#saveDot")
    assert run("JSON.parse(localStorage.nf_drafts_v1).test0.every(d => d.md !== 'Unsaved')")
    run("() => { window.confirm = () => true }")
    page.locator(".chip").nth(1).click()
    assert page.input_value("#bodyIn") == "Sample"

    # A temporary storage failure keeps the editor available for recovery.
    page.click("#addBtn")
    run("""() => {
        window.confirm = () => false;
        window.restoreStorage = Storage.prototype.setItem;
        Storage.prototype.setItem = () => { throw new DOMException('', 'QuotaExceededError') };
    }""")
    page.fill("#bodyIn", "Recover")
    page.click("#addBtn")
    assert "コピー" in page.inner_text("#saveDot")
    assert page.input_value("#bodyIn") == "Recover"
    run("() => { Storage.prototype.setItem = window.restoreStorage }")
    page.locator(".chip").first.click()
    assert run("JSON.parse(localStorage.nf_drafts_v1).test1[0].md === 'Recover'")


if __name__ == "__main__":
    app = fixture()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(service_workers="block")
        page.set_default_timeout(4000)
        page.route("**/*", lambda r: r.fulfill(body=app, content_type="text/html; charset=utf-8")
                   if r.request.url == "https://desk.invalid/" else r.abort())
        page.add_init_script("localStorage.nf_slug = 'test0'")
        page.goto("https://desk.invalid/")
        check(page)
        browser.close()
    print("Draft checks passed")
