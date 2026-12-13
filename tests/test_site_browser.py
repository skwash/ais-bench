"""Browser smoke test of the built site. It skips when Playwright or a browser is not installed."""

from pathlib import Path

import pytest

from ais_bench.site import build_site

sync_api = pytest.importorskip("playwright.sync_api")

ROOT = Path(__file__).parent.parent
RESULTS = sorted((ROOT / "results").glob("*/"))
PAGES = (
    "index",
    "capability",
    "accuracy",
    "binary",
    "robustness",
    "performance",
    "datasets",
    "method",
    "types",
    "type-5",
)


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    if not RESULTS:
        pytest.skip("no results directory")
    out = tmp_path_factory.mktemp("site")
    build_site(RESULTS[-1], ROOT / "libraries", out)
    return out


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("width", [1400, 400])
def test_pages_render_without_errors_or_overflow(site, scheme, width):
    with sync_api.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except sync_api.Error as error:
            pytest.skip(f"no browser: {error}")
        page = browser.new_context(viewport={"width": width, "height": 900}, color_scheme=scheme).new_page()
        errors, requests = [], []
        page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda request: requests.append(request.url))
        for name in PAGES:
            page.goto((site / f"{name}.html").as_uri())
            assert page.evaluate("document.documentElement.dataset.bsTheme") == scheme
            assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
            assert page.evaluate(
                "[...document.querySelectorAll('.chart[data-chart]')].every((e) => e.querySelector('svg'))"
            )
        browser.close()
    assert not errors
    assert all(url.startswith("file://") for url in requests)
