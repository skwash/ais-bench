"""Browser smoke test of the built site. It skips when Playwright or a browser is not installed."""

from contextlib import contextmanager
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
    "input",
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
        states = [(name, "") for name in PAGES] + [("index", "#view=cards"), ("index", "#libs=pyais&cats=accuracy")]
        for name, state in states:
            page.goto((site / f"{name}.html").as_uri() + state)
            assert page.evaluate("document.documentElement.dataset.bsTheme") == scheme
            assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
            assert page.evaluate(
                "[...document.querySelectorAll('.chart[data-chart]')].every((e) => e.querySelector('svg'))"
            )
        browser.close()
    assert not errors
    assert all(url.startswith("file://") for url in requests)


@contextmanager
def open_page(playwright, scheme="light", width=1400, **options):
    try:
        browser = playwright.chromium.launch()
    except sync_api.Error as error:
        pytest.skip(f"no browser: {error}")
    context = browser.new_context(viewport={"width": width, "height": 900}, color_scheme=scheme, **options)
    page = context.new_page()
    page.errors = []
    page.on("console", lambda message: page.errors.append(message.text) if message.type == "error" else None)
    page.on("pageerror", lambda error: page.errors.append(str(error)))
    try:
        yield page
    finally:
        browser.close()


def theme(page):
    return page.evaluate("document.documentElement.dataset.bsTheme")


def choose_theme(page, choice):
    page.click("[data-theme-button]")
    page.click(f'[data-theme-choice="{choice}"]')


def test_theme_toggle_changes_theme_re_renders_charts_and_persists(site):
    with sync_api.sync_playwright() as playwright, open_page(playwright, "light") as page:
        page.goto((site / "robustness.html").as_uri())
        legend_color = "document.querySelector('[data-legend] i').style.background"
        light_color = page.evaluate(legend_color)
        assert theme(page) == "light"
        choose_theme(page, "dark")
        assert theme(page) == "dark"
        assert page.evaluate(legend_color) != light_color
        assert page.evaluate("document.querySelector('.chart svg') !== null")
        assert page.evaluate("localStorage.getItem('ais-bench-theme')") == "dark"
        page.reload()
        assert theme(page) == "dark"
        page.goto((site / "index.html").as_uri())
        assert theme(page) == "dark"
        assert "Dark" in page.inner_text("[data-theme-label]")
        choose_theme(page, "system")
        assert theme(page) == "light"
        assert page.evaluate("localStorage.getItem('ais-bench-theme')") is None
        assert not page.errors


def test_theme_toggle_follows_the_system_scheme_only_in_system_mode(site):
    with sync_api.sync_playwright() as playwright, open_page(playwright, "light") as page:
        page.goto((site / "index.html").as_uri())
        page.emulate_media(color_scheme="dark")
        page.wait_for_function("document.documentElement.dataset.bsTheme === 'dark'")
        choose_theme(page, "light")
        page.emulate_media(color_scheme="light")
        page.emulate_media(color_scheme="dark")
        page.wait_for_timeout(200)
        assert theme(page) == "light"


def test_theme_toggle_works_with_the_keyboard(site):
    with sync_api.sync_playwright() as playwright, open_page(playwright, "light") as page:
        page.goto((site / "index.html").as_uri())
        assert page.get_attribute("[data-theme-button]", "aria-label") == "Color theme: System"
        page.focus("[data-theme-button]")
        page.keyboard.press("ArrowDown")
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Enter")
        assert theme(page) == "dark"
        assert page.get_attribute("[data-theme-button]", "aria-label") == "Color theme: Dark"


def test_a_stored_dark_choice_applies_before_the_first_paint(site):
    with sync_api.sync_playwright() as playwright, open_page(playwright, "light") as page:
        page.goto((site / "index.html").as_uri())
        choose_theme(page, "dark")
        page.goto((site / "capability.html").as_uri(), wait_until="commit")
        assert theme(page) == "dark"


def test_popover_shows_on_hover_and_on_focus(site):
    with sync_api.sync_playwright() as playwright, open_page(playwright) as page:
        page.goto((site / "index.html").as_uri())
        row = page.locator("table.matrix [data-lib='pyais'] .cat-row").first
        row.hover()
        popover = page.locator(".popover.show")
        popover.wait_for()
        assert "Why:" in popover.inner_text() and "Accuracy" in popover.inner_text()
        page.mouse.move(0, 0)
        page.locator(".popover.show").wait_for(state="detached")
        page.locator("table.matrix [data-lib='pyais'] .cat-row").nth(1).focus()
        page.locator(".popover.show").wait_for()
        assert "Completeness" in page.inner_text(".popover.show")
        page.keyboard.press("Escape")
        page.locator(".popover.show").wait_for(state="detached")
        assert not page.errors


def test_popover_opens_on_tap(site):
    with sync_api.sync_playwright() as playwright, open_page(playwright, width=400, has_touch=True) as page:
        page.goto((site / "capability.html").as_uri())
        page.locator("button.cat-tag").first.tap()
        page.locator(".popover.show").wait_for()
        assert page.inner_text(".popover.show").strip()


def visible_cards(page):
    return page.evaluate("[...document.querySelectorAll('.col[data-lib]')].filter((e) => !e.hidden).length")


def test_filters_hide_cards_update_the_hash_and_survive_a_reload(site):
    with sync_api.sync_playwright() as playwright, open_page(playwright) as page:
        page.goto((site / "index.html").as_uri())
        total = visible_cards(page)
        assert total >= 3
        page.click('[data-filter-group="Python"]')
        python_cards = visible_cards(page)
        assert 0 < python_cards < total
        assert page.evaluate("location.hash").startswith("#libs=")
        assert page.evaluate("document.querySelectorAll('tr[data-lib]:not([hidden])').length") > 0
        page.click('[data-filter-all="libs"]')
        page.click('[data-filter-lib="pyais"]')
        assert page.evaluate("location.hash") == "#libs=pyais"
        assert visible_cards(page) == 1
        page.click('[data-filter-cat="accuracy"]')
        page.click('[data-filter-cat="robustness"]')
        assert page.evaluate("location.hash") == "#libs=pyais&cats=accuracy,robustness"
        assert page.evaluate("document.querySelectorAll('.cat-row[data-cat]:not([hidden])').length") >= 2
        page.reload()
        assert visible_cards(page) == 1
        assert page.get_attribute('[data-filter-cat="accuracy"]', "aria-pressed") == "true"
        assert page.get_attribute('[data-filter-cat="completeness"]', "aria-pressed") == "false"
        assert page.evaluate(
            "[...document.querySelectorAll('[data-lib-section]')].filter((e) => !e.hidden).length"
        ) < page.evaluate("document.querySelectorAll('[data-lib-section]').length")
        page.click('[data-filter-all="libs"]')
        page.click('[data-filter-all="cats"]')
        assert page.evaluate("location.hash") == ""
        assert visible_cards(page) == total
        assert not page.errors


def test_matrix_view_and_shared_links(site):
    with sync_api.sync_playwright() as playwright, open_page(playwright) as page:
        page.goto((site / "index.html").as_uri() + "#libs=pyais,marlin-py")
        assert page.is_visible("table.matrix")
        assert not page.is_visible("[data-view-panel='cards']")
        assert page.evaluate("document.querySelectorAll('table.matrix tr[data-lib]:not([hidden])').length") == 2
        page.click('[data-view-choice="cards"]')
        assert page.is_visible("[data-view-panel='cards']") and not page.is_visible("table.matrix")
        assert page.evaluate("location.hash") == "#libs=pyais,marlin-py&view=cards"


def test_capability_filter_hides_columns_and_keeps_the_first_column(site):
    with sync_api.sync_playwright() as playwright, open_page(playwright, width=900) as page:
        page.goto((site / "capability.html").as_uri())
        columns = (
            "document.querySelectorAll('#message-types ~ .table-responsive thead th[data-lib]:not([hidden])').length"
        )
        total = page.evaluate(columns)
        page.click('[data-filter-group="Python"]')
        assert 0 < page.evaluate(columns) < total
        assert page.evaluate("location.hash").startswith("#libs=")
        spans = page.evaluate("[...document.querySelectorAll('th[data-group-head]')].map((e) => e.hidden || e.colSpan)")
        assert any(value is True for value in spans)
        page.click('[data-filter-all="libs"]')
        page.evaluate("document.querySelector('#message-types ~ .table-responsive').scrollLeft = 400")
        first = page.locator("#message-types ~ .table-responsive tbody tr:nth-child(3) th").first
        assert first.bounding_box()["x"] < 50
        assert not page.errors


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("width", [1400, 400])
def test_overview_states_do_not_overflow(site, scheme, width):
    with sync_api.sync_playwright() as playwright, open_page(playwright, scheme, width) as page:
        for hash_ in ("", "#libs=libais-py", "#cats=accuracy,completeness", "#view=cards"):
            page.goto((site / "index.html").as_uri() + hash_)
            page.locator("[data-popover]:visible").first.hover()
            assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"), hash_
        assert not page.errors
