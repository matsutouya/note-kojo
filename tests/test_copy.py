"""Run with python tests/test_copy.py. No access to the system clipboard."""
from playwright.sync_api import sync_playwright
from test_sending import fixture

MOCK = """
localStorage.nf_slug = "test0";
window.pending = [];
window.results = [];
Object.defineProperty(navigator, "clipboard", {value: {
    writeText: () => new Promise((resolve, reject) => pending.push({resolve, reject}))
}});
document.execCommand = () => {
    const result = results.shift();
    if (result === "error") throw new Error("Copy denied");
    return result;
};
"""


def check(page):
    button = page.locator("#copyBodyBtn")
    label = button.inner_text()
    run = page.evaluate
    run("window.originalAreas = document.querySelectorAll('textarea').length")
    for result in [False, "error", True]:
        button.click()
        run("v => { results.push(v); pending.shift().reject() }", result)
        if result is True:
            assert button.inner_text() == "コピーした"
        else:
            assert "手動" in button.inner_text()
            assert "copied" not in button.get_attribute("class").split()
        assert run("document.querySelectorAll('textarea').length === originalAreas")

    # An older failure must not run the fallback or overwrite a newer copy.
    button.click()
    button.click()
    run("() => { pending.pop().resolve() }")
    run("() => { results.push(false); pending.shift().reject() }")
    assert run("results.length === 1")
    assert button.inner_text() == "コピーした"
    page.wait_for_function("v => document.getElementById('copyBodyBtn').textContent === v", arg=label)
    assert "copied" not in button.get_attribute("class").split()


if __name__ == "__main__":
    html = fixture()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(service_workers="block")
        page.set_default_timeout(4500)
        page.route("**/*", lambda r: r.fulfill(body=html, content_type="text/html; charset=utf-8")
                   if r.request.url == "https://desk.invalid/" else r.abort())
        page.add_init_script(MOCK)
        page.goto("https://desk.invalid/")
        check(page)
        browser.close()
    print("Copy checks passed")
