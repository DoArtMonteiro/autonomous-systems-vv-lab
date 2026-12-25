"""Exercise the Investigation view in headless Chromium with synthetic IPC responses.

Serve Studio UI assets through Playwright routing. The browser has no
native host, network server, simulator, library or evidence files.

    python desktop/studio/tests/m20_investigation_shots.py --out <new output folder>
"""

import argparse
import json
import re
from pathlib import Path
from urllib.parse import quote, urlsplit

from playwright.sync_api import expect, sync_playwright


UI = (Path(__file__).resolve().parents[1] / "ui").resolve()
ORIGIN = "https://studio-fixture.test"
FILES = ("case.json", "trace.json", "verification.json", "signals.json", "run.json")
STEPS = (
    ("Claim", "claim"), ("Counterexample", "counterexample"),
    ("Recorded behaviour", "recorded-behaviour"), ("Cause", "cause"),
    ("Mitigation", "mitigation"), ("Limits", "limits"), ("Reproduce", "reproduce"),
)


def mock_package(kind, digit):
    title = f"Synthetic fixture: {kind}"
    ref_prefix = f"synthetic-check@sha256:{digit * 64}"
    mismatch = kind == "mismatch"
    reconstructed = kind == "reconstructed"
    art_names = ("counterexample", "registered")
    files = [
        {"file": f, "expected_sha256": digit * 64, "present": False, "matches": False}
        for f in FILES
    ]
    match = [
        {"file": f, "rule": "source_substituted" if f == "run.json" else "identical", "match": True}
        for f in FILES
    ]
    rec_state = "identical" if reconstructed else "not_attempted"
    status = {
        "package": {"id": ref_prefix},
        "source": {"current": "f" * 64, "same": False},
        "integrity": {
            "state": "mismatch" if mismatch else "incomplete",
            "text": "Synthetic status: a file differs." if mismatch else "Synthetic status: 1 of 11 files present and equal.",
        },
        "recomputation": {
            "state": "artifacts_reconstructed" if reconstructed else "not_reproducible_under_current_source",
            "text": "Synthetic status: reconstruction available." if reconstructed else "Synthetic status: the source differs.",
            "reconstruction": {"state": rec_state, "text": f"Synthetic reconstruction state: {rec_state}."},
        },
        "standing": {
            "state": "withdrawn" if mismatch else "stated",
            "text": "Synthetic withdrawal: the bytes differ from the manifest." if mismatch else "",
        },
        "claims": {
            "stated_by_package": [{"id": "test", "text": "Synthetic statement about the example."}],
            "checked_on_this_machine": [{"id": "test", "text": "Synthetic response for the integrity check."}],
            "not_checked": [{"id": "test", "text": "Simulation and replication are outside this fixture."}],
        },
        "artifacts": [
            {
                "name": name, "ref": f"{ref_prefix}/{name}@{str(i) * 64}", "trace": "missing", "files": files,
                "reconstruction": {
                    "state": rec_state, "files": match if reconstructed else [],
                    "badge": "reconstructed by build ffffffff (synthetic fixture)" if reconstructed else None,
                },
            }
            for i, name in enumerate(art_names, 1)
        ],
    }
    package = {
        "domain": "fixture", "engine": "mock", "title": title,
        "statement": "Synthetic example for exercising status, navigation and chart rendering.",
        "property": "requirement:example_property", "assumptions": [
            {"name": "Example parameter", "unit": "s", "low": 0, "high": 8},
        ],
        "artifacts": {name: {"description": f"Synthetic {name}."} for name in art_names},
        "probes": 3,
        "findings": {
            "verdict": {
                "claim": "refuted", "mechanism": [], "mitigations": [],
                "evidence_grade": "exploratory", "open_risks": ["Synthetic fixture covers one parameter."],
            },
            "baseline": {"violated": 0, "n": 2},
            "challenge": {
                "strategy": "fixture", "evaluations": 3, "property_violations": 2,
                "first_property_violation": 2, "errors": 0, "property_classes": ["example"],
                "other_classes": [], "samples": [[[0.2], False], [[0.5], True], [[0.8], True]],
            },
            "counterexample": {
                "found_at": 2, "seed": 1, "class": "example", "byte_reproduced": True, "trace_sha256": "1" * 64,
                "registered": {"values": [2], "q": [1073741824]},
                "found": {"values": [6], "q": [3221225472]},
                "minimised": {"values": [4], "q": [2147483648]},
                "replication": {"violated": 2, "n": 2, "ci95": [0.34, 1]},
            },
            "attribution": [
                {"name": "Example parameter", "unit": "s", "registered": 2, "counterexample": 4,
                 "necessity": [2, 2], "sufficiency": [2, 2], "role": "necessary_and_sufficient"},
            ],
            "mechanism": [], "mitigations": [],
            "envelope": {
                "cells": [[0], [1], [2]], "seeds": 2, "fixed": [], "clean_cells": [1, 3],
                "axes": [{"name": "Example parameter", "unit": "s", "values": [2, 4, 6]}],
            },
        },
    }
    response = {"name": kind, "dir": f"synthetic/{kind}", "source": "evidence", "package": package, "status": status}
    if reconstructed:
        t = [0, 1, 2, 3, 4]
        response["signals"] = {
            name: {
                "events": [{"t": 2, "kind": "fault_start", "label": "Synthetic event"}],
                "series": [
                    {"id": "alt_rejected", "label": "Synthetic flag", "unit": "", "group": "Monitors",
                     "role": "flag", "t": t, "v": flags},
                    {"id": "vz_true", "label": "Synthetic speed", "unit": "m/s", "group": "Vertical velocity",
                     "role": "truth", "t": t, "v": speed},
                ],
            }
            for name, flags, speed in (
                ("counterexample", [0, 0, 1, 1, 1], [-4, -3, -1, 0, 1]),
                ("registered", [0, 0, 0, 0, 0], [-4, -3, -2, -1, 0]),
            )
        }
        response["derived"] = {
            name: {"channels": [
                {"id": "derived:residual-under-threshold", "threshold": 3, "unit": "m", "t": t, "v": values},
            ]}
            for name, values in (
                ("counterexample", [0, 1, 4, 2, 1]), ("registered", [0, 1, 2, 1, 0]),
            )
        }
    return response


def install_mocks(context, packages):
    def assets(route):
        url = urlsplit(route.request.url)
        path = (UI / url.path.lstrip("/")).resolve()
        if f"{url.scheme}://{url.netloc}" != ORIGIN or not path.is_relative_to(UI) or not path.is_file():
            route.abort()
        else:
            route.fulfill(path=path)

    context.route("**/*", assets)
    replies = {
        "get_prefs": {"theme": "dark"},
        "app_info": {"ready": True},
        "list_domains": {
            "domains": [{"manifest": {"id": "fixture"}, "catalog": {"demos": [], "vehicles": []}}],
            "rejected": [],
        },
        "list_environments": {"environments": [], "rejected": []},
        "list_claims": [],
        "list_investigations": [],
        "list_runs": [{"run_id": "synthetic-existing-run"}],
        "list_evidence": [
            {"name": name, "title": doc["package"]["title"], "status": doc["status"]}
            for name, doc in packages.items()
        ],
    }
    context.add_init_script(f"""
        const packages = {json.dumps(packages)};
        const replies = {json.dumps(replies)};
        window.fixtureCalls = [];
        window.fixtureFailures = [];
        window.__TAURI__ = {{
            event: {{ listen: async () => () => {{}} }},
            core: {{ invoke: async (name, args) => {{
                window.fixtureCalls.push(name);
                if (name === 'evidence_package' && Object.hasOwn(packages, args.name)) return packages[args.name];
                if (Object.hasOwn(replies, name)) return replies[name];
                window.fixtureFailures.push(name === 'log_ui_error' ? args.message : name);
                throw new Error('Unexpected fixture command: ' + name);
            }} }},
        }};
    """)


def journey(context, output, packages, width, height):
    page = context.new_page()
    page.set_viewport_size({"width": width, "height": height})
    page.set_default_timeout(8_000)
    tag = f"{width}x{height}"
    page.goto(f"{ORIGIN}/index.html")
    expect(page.locator("#startup")).to_be_hidden()
    before = page.evaluate("window.__TAURI__.core.invoke('list_runs')")
    page.keyboard.press("3")
    evidence = page.get_by_role("list", name="Recorded evidence")
    expect(evidence.get_by_role("button")).to_have_count(3)

    def shot(name):
        page.screenshot(path=output / f"synthetic-{name}-{tag}.png", animations="disabled")

    def check_layout():
        overflow = page.locator("#view-discover, .dl-main, .dl-rail").evaluate_all(
            "(elements) => elements.filter(el => el.scrollWidth > el.clientWidth + 1).map(el => el.className)"
        )
        assert overflow == [], overflow

    def open_package(kind):
        evidence.get_by_role("button", name=re.compile(f"Synthetic fixture: {kind}")).click()
        expect(page.get_by_role("heading", name=f"Synthetic fixture: {kind}", exact=True)).to_be_visible()

    shot("00-list")
    open_package("incomplete")
    axes = page.locator(".dl-axes")
    for value in ("Incomplete", "Not reproducible under current source", "Reconstruction not attempted"):
        expect(axes).to_contain_text(value)
    expect(axes).not_to_contain_text("Withdrawn")
    for label, items in zip(
        ("Stated by the package", "Checked on this machine", "Not checked"),
        packages["incomplete"]["status"]["claims"].values(),
    ):
        expect(page.get_by_role("region", name=label, exact=True)).to_contain_text(items[0]["text"])
    check_layout()
    shot("01-first-screen")
    steps = page.get_by_role("navigation", name="Investigation steps")
    for i, (label, slug) in enumerate(STEPS):
        steps.get_by_role("link", name=re.compile(label)).click()
        expect(page.locator(f"#dl-s{i} > h2")).to_be_in_viewport()
        if slug == "recorded-behaviour":
            expect(page.locator(".dl-noframe[data-series='0']")).to_contain_text("No recorded trace")
            expect(page.locator(".dl-chart canvas")).to_have_count(0)
        if slug == "counterexample":
            expect(page.locator("#dl-s1")).to_contain_text("moved from its registered 2 s to 4 s")
        if slug == "reproduce":
            expect(page.locator("#dl-s6")).to_contain_text('--derive-only')
            expect(page.locator("#dl-s6")).to_contain_text('Synthetic status: the source differs.')
        shot(f"{i + 2:02d}-{slug}")

    open_package("mismatch")
    expect(axes).to_contain_text("Mismatch")
    expect(axes).to_contain_text("Withdrawn")
    expect(page.locator(".dl-withdrawn")).to_contain_text("Synthetic withdrawal")
    check_layout()
    shot("09-withdrawn")

    open_package("reconstructed")
    expect(axes).to_contain_text("Reconstruction identical")
    expect(axes).not_to_contain_text("Withdrawn")
    shot("10-reconstructed-status")
    steps.get_by_role("link", name=re.compile("Recorded behaviour")).click()
    expect(page.locator("#dl-s2 > h2")).to_be_in_viewport()
    expect(page.locator("#dl-badge")).to_contain_text("reconstructed by build ffffffff")
    expect(page.locator(".dl-filematch li.ok")).to_have_count(5)
    expect(page.locator("#dl-ch canvas")).to_have_count(3)
    expect(page.locator("[data-channel='derived:residual-under-threshold']")).to_contain_text("derived by vv-exec")
    check_layout()
    shot("11-reconstructed-channels")
    page.locator(".dl-channels").scroll_into_view_if_needed()
    shot("12-three-channels")

    assert page.evaluate("window.fixtureFailures") == [], page.evaluate("window.fixtureFailures")
    counterexample, registered = packages["incomplete"]["status"]["artifacts"]
    wrong_ref = counterexample["ref"][:-64] + "0" * 64
    page.goto(f"{ORIGIN}/index.html#artifact={quote(wrong_ref, safe='')}")
    page.reload()
    expect(page.get_by_role("heading", name="Discovery Lab", exact=True)).to_be_visible()
    assert "evidence_package" not in page.evaluate("window.fixtureCalls")

    page.goto(f"{ORIGIN}/index.html#artifact={quote(counterexample['ref'], safe='')}")
    page.reload()
    expect(page.locator("#dl-s1 > h2")).to_be_in_viewport()
    expect(page.locator("#dl-ref")).to_have_text(counterexample["ref"])
    shot("13-deep-link")

    page.evaluate("(ref) => { location.hash = 'artifact=' + encodeURIComponent(ref); }", registered["ref"])
    expect(page.locator("#dl-s2 > h2")).to_be_in_viewport()
    primary = page.get_by_role("radiogroup", name="Run shown")
    expect(primary.get_by_role("radio", name="registered")).to_have_attribute("aria-checked", "true")
    after = page.evaluate("window.__TAURI__.core.invoke('list_runs')")
    assert before == after, (before, after)
    assert page.evaluate("window.fixtureFailures") == [], page.evaluate("window.fixtureFailures")
    page.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    packages = {kind: mock_package(kind, str(digit)) for digit, kind in enumerate(("incomplete", "mismatch", "reconstructed"), 1)}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        for width, height in ((1440, 900), (1024, 640)):
            context = browser.new_context(reduced_motion="reduce", service_workers="block")
            install_mocks(context, packages)
            journey(context, args.out, packages, width, height)
            context.close()
            print(f"{width}x{height}: synthetic Investigation journey passed")
        browser.close()


if __name__ == "__main__":
    main()
