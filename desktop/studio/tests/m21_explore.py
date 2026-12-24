"""Interação em Chromium sem anfitrião nativo, rede externa ou simulador."""
from pathlib import Path
import argparse
from playwright.sync_api import sync_playwright, expect
from m20_investigation_shots import install_mocks, ORIGIN, UI


def journey(view):
    view.locator('#vehicle').select_option('cargo')
    view.locator('#environment').select_option('dusk')
    view.locator('#setup button.primary').click()
    view.locator('[data-direction=right]').click()
    view.locator('[data-mode=assist]').click()
    view.locator('#wind').press('End')
    view.locator('#perspective').click()
    expect(view.locator('#perspective')).to_have_text('Vista 3D')
    view.locator('#append').click()
    view.locator('#terrain').click(position={'x': 115, 'y': 110})
    expect(view.locator('#events')).to_contain_text('Ponto acrescentado')
    view.locator('#undo').click()
    view.locator('#perspective').click()
    view.locator('#camera').click()
    view.locator('[data-mode=auto]').click()
    view.locator('#fault').click()
    expect(view.locator('#status')).to_contain_text('Imobilizado')
    frozen = view.locator('#coords').inner_text()
    view.locator('#fault').click()
    expect(view.locator('#coords')).not_to_have_text(frozen)
    view.locator('#events .fault').click()
    expect(view.locator('#coords')).to_have_text(frozen)
    expect(view.locator('#detail')).to_contain_text('Perda de tração')
    expect(view.locator('#wind')).to_be_disabled()
    view.locator('#next').click()
    expect(view.locator('#detail')).to_contain_text('Tração recuperada')
    view.locator('#back').click()
    view.locator('#play').click()
    expect(view.locator('#detail')).to_contain_text('Tração recuperada')
    view.locator('#resume').click()
    expect(view.locator('#wind')).to_be_enabled()
    view.locator('#events .fault').click()


def main(out):
    out.mkdir(exist_ok=True, parents=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        for width in (1440, 412, 1360):
            context = browser.new_context(viewport={'width': width, 'height': 940}, service_workers='block')
            page = context.new_page()
            page.set_default_timeout(3500)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            if width == 1360:
                install_mocks(context, {})
                page.goto(ORIGIN + '/index.html')
                page.locator('.nav-btn[data-view=explore]').click()
                view = page.frame_locator('#view-explore iframe')
            else:
                context.set_offline(True)
                page.goto((UI / 'explore/index.html').as_uri())
                view = page
            journey(view)
            if width == 1360:
                frame = next(f for f in page.frames if '/explore/' in f.url)
                record = frame.evaluate("session.record()")
                assert page.evaluate("""async record => {
                    const {modelOf} = await import('/js/model.js');
                    const m = modelOf(record);
                    return m.primary === 'session' && m.events.some(e => e.severity === 'fault')
                        && m.byId.get('x').values.length === m.t1 + 1
                        && m.events.every((e, i) => e.index === i);
                }""", record)
            if width == 1440:
                with page.expect_download() as save:
                    page.locator('#save').click()
                dest = out / 'recorded.json'
                save.value.save_as(dest)
                page.reload()
                page.locator('#file').set_input_files(dest)
                expect(page.locator('#summary')).to_contain_text('Apenas leitura')
                expect(page.locator('#resume')).to_be_disabled()
                page.locator('#events .fault').click()
                expect(page.locator('#status')).to_contain_text('Imobilizado')
                page.locator('#file').set_input_files({'name':'invalid.json','mimeType':'application/json','buffer':b'{}'})
                expect(page.locator('#notice')).to_be_visible()
                expect(page.locator('#status')).to_contain_text('Imobilizado')
                page.locator('#speed').select_option('4')
                page.locator('#next').click()
                expect(page.locator('#detail')).to_contain_text('Tração recuperada')
            assert not errors, errors
            assert view.locator('body').evaluate('el => el.scrollWidth <= el.clientWidth')
            page.screenshot(path=out / f'explore-{width}.png', full_page=True)
            print(width, 'OK')
            context.close()
        browser.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    main(parser.parse_args().out)
