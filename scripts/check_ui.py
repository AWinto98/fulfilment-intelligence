"""Browser smoke test for a running local synthetic UI. No account or provider needed."""
import argparse
from pathlib import Path
from playwright.sync_api import expect, sync_playwright

CODE = ['ArrowUp', 'ArrowUp', 'ArrowDown', 'ArrowDown', 'ArrowLeft', 'ArrowRight',
        'ArrowLeft', 'ArrowRight', 'b', 'a']


def walkthrough(page, port, images):
    page.set_default_timeout(5000)
    errors = []
    page.on('pageerror', lambda exc: errors.append(str(exc)))
    page.goto(f'http://127.0.0.1:{port}')

    def press(keys):
        for key in keys:
            page.keyboard.press(key)

    def click(label):
        page.get_by_role('button', name=label, exact=True).first.click()

    def shot(name):
        if images:
            images.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=images / f'{name}.png', full_page=True)

    def heading(text):
        expect(page.locator('h1')).to_have_text(text)

    root = page.locator('#workspace')
    terminal = page.locator('.terminal')
    # A fresh environment can spend several seconds importing the UI dependencies.
    expect(page.locator('h1')).to_have_text('Morning overview', timeout=30000)
    expect(root).to_contain_text('Synthetic demo')
    expect(root).to_contain_text('100 / 120')
    expect(root).to_contain_text('80 orders appear in both')
    shot('overview')
    press(CODE[:-1] + ['x'])
    heading('Morning overview')
    press(CODE)
    expect(terminal).to_be_visible()
    expect(page.locator('[data-part=boot]')).to_be_hidden()
    shot('dispatch')
    press(['ArrowDown', 'Enter'])
    expect(page.locator('[data-part=review]')).to_contain_text('Undo')
    expect(page.locator('[data-part=pos]')).to_contain_text('002')
    page.locator('.terminal .row.selected').click(button='right')
    expect(page.locator('[data-part=menu]')).to_be_visible()
    click('Close menu')
    click('Milestones')
    expect(page.locator('[data-part=milestone]')).to_have_class('active')
    click('Remove ten slots')
    expect(page.locator('[data-part=note]')).to_contain_text('90 selected')
    page.locator('[data-part=exit]').click()
    heading('Morning overview')
    expect(root).to_contain_text('90 / 120')
    expect(page.locator('#strategy')).to_have_value('milestone')
    press(CODE)
    page.keyboard.press('Escape')
    heading('Morning overview')
    click('Risk queue')
    page.locator('#capacity').focus()
    press(CODE)
    heading('Risk queue')
    click('Reset to 100')
    expect(root).to_contain_text('100 of 100 selected')
    shot('queue')
    click('O1')
    heading('Order O1')
    expect(root).to_contain_text('No model explanation')
    click('Check demo policy')
    expect(root).to_contain_text('Source passage')
    shot('order')
    click('Sellers')
    heading('Seller intelligence')
    expect(root).to_contain_text('5.0 percentage points')
    click('Copilot')
    click('Prepare a draft')
    expect(root).to_contain_text('Internal draft')
    shot('copilot')
    page.locator('#morning').select_option('2018-05-02T09:00:00')
    expect(page.locator('#rank')).to_have_count(0)
    expect(root).not_to_contain_text('Internal draft')
    click('Overview')
    expect(root).to_contain_text('No eligible orders')
    page.locator('#morning').select_option('2018-05-01T09:00:00')
    page.set_viewport_size({'width': 1280, 'height': 660})
    brief = page.locator('[data-do="brief"]')
    for label in ('Generate morning briefing', 'Regenerate briefing'):
        expect(brief).to_have_text(label)
        brief.evaluate("el => el.scrollIntoView({block: 'end'})")
        before = brief.bounding_box()['y']
        assert root.bounding_box()['y'] < -100
        previous = brief.element_handle()
        brief.click()
        page.wait_for_function('el => !el.isConnected', arg=previous, timeout=5000)
        expect(root).to_contain_text('morning.queue')
        after = brief.bounding_box()['y']
        assert abs(before - after) < 3, (label, before, after)
    page.set_viewport_size({'width': 1440, 'height': 1024})
    click('Performance')
    expect(root).to_contain_text('87 / 90')
    shot('performance')
    click('Overview')
    page.set_viewport_size({'width': 390, 'height': 844})
    page.emulate_media(reduced_motion='reduce')
    shot('mobile')
    press(CODE)
    expect(page.locator('[data-part=boot]')).to_be_hidden()
    expect(page.locator('[data-part=exit]')).to_be_visible()
    shot('mobile-dispatch')
    page.locator('[data-part=exit]').click()
    heading('Morning overview')
    assert not errors, errors


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8501)
    parser.add_argument('--images', type=Path)
    parser.add_argument('--channel', default='chrome')
    args = parser.parse_args()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=args.channel)
        walkthrough(browser.new_page(viewport={'width': 1440, 'height': 1024}), args.port, args.images)
        browser.close()
    print('Synthetic walkthrough passed.')
