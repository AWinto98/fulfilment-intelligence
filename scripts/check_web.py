"""Browser checks against the React workspace and local offline services."""
import argparse
from pathlib import Path
from playwright.sync_api import expect, sync_playwright

from check_ui import CODE


def walkthrough(page, port, history, images):
    page.set_default_timeout(8000)
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"http://127.0.0.1:{port}/")
    root = page.locator("#workspace")
    morning = page.locator("#morning")

    def click(name):
        page.get_by_role("button", name=name, exact=True).first.click()

    def check(text):
        expect(root).to_contain_text(text)

    def keys(sequence):
        for key in sequence:
            page.keyboard.press(key)

    def shot(name):
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        if images:
            images.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=images / f"{name}.png", animations="disabled")

    check("100 / 120")
    check("80 orders appear in both")
    shot("overview")
    keys(CODE[:-1] + ["x"])
    expect(page.locator(".terminal")).to_have_count(0)
    keys(CODE)
    expect(page.locator(".terminal")).to_be_visible()
    expect(page.locator("[data-part=boot]")).to_be_hidden()
    keys(["ArrowDown", "Enter"])
    expect(page.locator("[data-part=review]")).to_contain_text("Undo")
    page.locator(".terminal .row.selected").click(button="right")
    click("Close menu")
    click("Milestones")
    expect(page.locator("[data-part=milestone]")).to_have_class("active")
    click("Remove ten slots")
    check("90 selected")
    shot("terminal")
    page.locator("[data-part=exit]").click()
    check("90 / 120")
    keys(CODE + ["Escape"])
    click("Risk queue")
    page.locator("#queue-capacity").focus()
    keys(CODE)
    page.locator("#queue-capacity").fill("50")
    click("Apply")
    check("with 0 shared")
    click("Reset to 100")
    check("100 of 100 selected")
    click("Next")
    click("Open order O16")
    expect(page.get_by_role("dialog")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).to_be_hidden()
    check("16–30 of 100")
    click("Previous")
    click("Open order O1")
    check("No model explanation")
    click("Check demo policy")
    check("Source passage")
    shot("order")
    page.locator("dialog button").filter(has_text="observed deliveries").click()
    check("5.0 percentage points")
    click("Copilot")
    click("Prepare a draft")
    check("Internal draft")
    morning.select_option("2018-05-02T09:00:00")
    expect(page.locator("main")).to_have_attribute("aria-busy", "false")
    expect(page.locator("#rank")).to_have_count(0)
    expect(root).not_to_contain_text("Internal draft")
    click("Overview")
    check("No eligible orders")
    morning.select_option("2018-05-01T09:00:00")
    page.set_viewport_size({"width": 1280, "height": 660})
    brief = page.locator("[data-do=brief]")
    for label in ("Generate morning briefing", "Regenerate briefing"):
        expect(brief).to_have_text(label)
        brief.evaluate("el => el.scrollIntoView({block:'end'})")
        before = brief.bounding_box()["y"]
        with page.expect_response("**/workspace"):
            brief.click()
        check("morning.queue")
        expect(brief).to_have_attribute("aria-disabled", "false")
        assert abs(before - brief.bounding_box()["y"]) < 3, (label, before, brief.bounding_box())
    click("Performance")
    check("87 / 90")
    page.go_back()
    check("First investigations")
    page.set_viewport_size({"width": 390, "height": 844})
    page.emulate_media(reduced_motion="reduce")
    shot("mobile")
    keys(CODE)
    expect(page.locator("[data-part=boot]")).to_be_hidden()
    page.locator("[data-part=exit]").click()
    click("Open order O1")
    check("No model explanation")
    shot("mobile-order")
    click("Return to queue")
    expect(page.get_by_role("dialog")).to_be_hidden()
    click("Overview")

    # Hold the first scope change until a newer selection has completed.
    held = []
    page.route("**/workspace", lambda route: held.append(route), times=1)
    with page.expect_request("**/workspace"):
        morning.select_option("2018-05-02T09:00:00")
    morning.select_option("2018-05-01T09:00:00")
    check("100 / 120")
    held[0].continue_()
    expect(root).not_to_contain_text("morning.queue")
    page.route("**/workspace", lambda route: route.abort(), times=1)
    brief.click()
    expect(page.get_by_role("alert")).to_be_visible()
    click("Retry")
    check("100 / 120")
    if history:
        page.set_viewport_size({"width": 1440, "height": 1024})
        source = page.get_by_label("Data source")
        source.select_option("history")
        check("100 / 2,650")
        check("11 of 100 selected")
        check("3 orders appear in both")
        expect(morning.locator("option")).to_have_count(455)
        click("Open order O1")
        check("Uncalibrated score")
        click("Return to queue")
        expect(page.get_by_role("dialog")).to_be_hidden()
        click("Overview")
        click("Generate morning briefing")
        check("morning.queue")
        source.select_option("demo")
        check("100 / 120")
        expect(root).not_to_contain_text("morning.queue")
    assert not errors, errors


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=5173)
    parser.add_argument("--images", type=Path)
    parser.add_argument("--history", action="store_true", help="Also verify local Olist replay with model factors")
    args = parser.parse_args()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        walkthrough(browser.new_page(viewport={"width": 1440, "height": 1024}), args.port, args.history, args.images)
        browser.close()
    print("React walkthrough passed.")
