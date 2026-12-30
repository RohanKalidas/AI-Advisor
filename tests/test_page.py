"""The page in a real browser: what a student sees and clicks. Skipped where Playwright or Chrome isn't installed.

To run it: pip install playwright pytest, then python -m pytest tests/test_page.py
Set PAGE_SHOTS=some/folder to also save a picture of each screen."""
import os
import shutil
import threading
import time
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
import uvicorn

from tests.chat_fakes import make_advisor
from tests.test_conversations import a_code, audit

SIZES = {"desktop": (1360, 900), "phone": (390, 844)}


@pytest.fixture(scope="module")
def url():
    before = os.environ.get("ADVISOR_FAKE")
    os.environ["ADVISOR_FAKE"] = "1"
    from app.main import app
    server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(600):
        if server.started:
            break
        time.sleep(0.1)
    assert server.started, "the app didn't start"
    app.state.advisor = make_advisor()
    yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}/"
    server.should_exit = True
    thread.join(10)
    os.environ.pop("ADVISOR_FAKE") if before is None else os.environ.update(ADVISOR_FAKE=before)


@pytest.fixture(scope="module")
def browser():
    chrome = next((p for n in ("google-chrome", "chromium", "chromium-browser") if (p := shutil.which(n))), None)
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(executable_path=chrome, args=["--no-sandbox"])
        except sync_api.Error as e:
            pytest.skip(f"no browser to test with: {str(e).splitlines()[0]}")
        yield b
        b.close()


@pytest.fixture(params=SIZES)
def page(request, browser, url):
    w, h = SIZES[request.param]
    pg = browser.new_page(viewport={"width": w, "height": h})
    pg.route("**/*", lambda r: r.continue_() if r.request.url.startswith(url) else r.abort())      # no outside fonts
    pg.size, pg.problems = request.param, []
    pg.on("pageerror", lambda e: pg.problems.append(str(e)))
    pg.goto(url)
    yield pg
    assert pg.problems == []
    # Nothing may stick out sideways, at either size.
    assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth")
    pg.close()


def say(page, text):
    n = page.locator(".turn.bot .bot-body").count()
    page.fill("#q", text)
    page.press("#q", "Enter")
    page.wait_for_function("n => document.querySelectorAll('.turn.bot .bot-body').length > n && !state.busy", arg=n)
    return page.locator(".turn.bot").last


def shot(page, name):
    if folder := os.environ.get("PAGE_SHOTS"):
        page.wait_for_timeout(400)
        page.screenshot(path=str(Path(folder) / f"{name}-{page.size}.png"))


def test_an_answer_reads_as_headings_and_lists(page):
    turn = say(page, "what are the requirements for the psychology major?")
    assert turn.locator("h4").all_inner_texts() == ["Required courses", "Next steps"]
    assert turn.locator("ul li").count() == 2 and turn.locator("ol li").count() == 2
    assert "CMSC131" in turn.locator(".cid").all_inner_texts()
    text = turn.locator(".bot-body").inner_text()
    assert "**" not in text and "#" not in text
    assert turn.locator(".bot-body b").count() == 0 and "<b>your advisor</b>" in text      # shown as text, never run as HTML
    assert turn.locator(".flag").count() == 0
    shot(page, "answer")


def test_sources_have_real_names_and_the_rest_are_one_click_away(page):
    turn = say(page, "what are the requirements for the finance major?")
    page.wait_for_function("document.querySelector('.sources .lead').textContent === 'Sources from Finance'")
    assert not any("Finance:" in t for t in turn.locator(".source b").all_inner_texts())
    shown = turn.locator(".source:not(button):visible").count()
    more = turn.locator("button.source")
    if more.count():
        assert shown == 4
        more.click()
        assert turn.locator(".source:not(button):visible").count() > shown


def test_which_one_do_you_mean_is_a_row_of_buttons(page):
    say(page, "requirements for the biology major")
    turn = page.locator(".turn.bot").first
    assert turn.locator(".choice").count() == 6 and turn.locator(".flag").count() == 0
    shot(page, "choices")
    turn.locator(".choice", has_text="Microbiology").click()
    page.wait_for_function("document.querySelectorAll('.turn.bot').length === 2 && !state.busy")
    assert page.locator(".turn.user").last.inner_text() == "Biological Sciences - Microbiology"
    assert page.locator(".turn.bot").last.locator("h4").count() == 2                # a real answer, not another question
    assert turn.locator(".choice:enabled").count() == 0 and turn.locator(".choice.picked").count() == 1
    shot(page, "picked")


def test_typing_the_choice_works_too(page):
    say(page, "requirements for the biology major")
    turn = say(page, "microbiology")
    assert turn.locator("h4").count() == 2


def test_which_department_is_not_marked_as_missing_evidence(page):
    turn = say(page, "can i take 250?")
    assert "Which department" in turn.inner_text() and turn.locator(".flag").count() == 0


def test_a_question_with_no_answer_is_marked(page):
    turn = say(page, "requirements for a chemistry minor")
    assert "Not enough evidence" in turn.locator(".flag").inner_text()


def test_audit_progress_and_plan(page):
    if page.size == "phone":
        page.click("#openSidebar")
    page.set_input_files("#file", {"name": "audit.txt", "mimeType": "text/plain", "buffer": audit(
        a_code("Psychology - B.A."), "Psychology - Bachelor of Arts",
        [("Fa25", "PSYC100", 3, "A"), ("Fa25", "ENGL101", 3, "A"), ("Sp26", "PSYC200", 3, "B"), ("Sp26", "MATH120", 3, "B")]).encode()})
    page.click("#parseBtn")
    page.wait_for_selector("#planBtn:visible")
    assert "Psychology" in page.inner_text("#profileMajor")
    page.click("#planBtn")
    page.wait_for_selector(".plan-card")
    page.wait_for_function("!state.busy")
    assert page.locator(".plan-notes .e").count() == 0
    if page.size == "phone" and not page.evaluate("document.querySelector('.app').classList.contains('collapsed')"):
        page.keyboard.press("Escape")
    shot(page, "plan")
    turn = say(page, "what do I still need for my major?")
    assert "Still open" in turn.locator("h4").all_inner_texts() and turn.locator("li").count() > 2
    box, top = turn.bounding_box(), page.locator("#logScroll").bounding_box()
    assert box["y"] >= top["y"]                                     # it opens at its first line, not its last
    shot(page, "progress")


def test_new_chat_starts_over(page):
    say(page, "requirements for the biology major")
    page.evaluate("newChat()")
    assert page.locator(".turn").count() == 0 and page.locator(".suggest button").count() == 5
    shot(page, "start")
