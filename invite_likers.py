r"""
Princess of Jannah — 100% Zero-AI-Token Facebook Liker Follow-Inviter (Google Chrome Edition)
Pure Python + Playwright automation using Google Chrome (0 AI tokens).

Usage in PowerShell:
    cd "c:\Users\jafar\Desktop\Antigravity\Princess of Jannah"; python invite_likers.py
"""

import argparse
import random
import time
from pathlib import Path

from config import DATA_DIR, PAGE_ID

CHROME_PROFILE_DIR = DATA_DIR / "fb_chrome_profile"
CHROME_EXE = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
CLEAN_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _pause(a: float = 1.2, b: float = 2.2) -> None:
    time.sleep(random.uniform(a, b))


def _is_logged_in(ctx) -> bool:
    try:
        names = {c.get("name") for c in ctx.cookies("https://www.facebook.com")}
        return "c_user" in names
    except Exception:
        return False


def _has_active_page_profile_cookie(ctx) -> bool:
    try:
        names = {c.get("name") for c in ctx.cookies("https://www.facebook.com")}
        return "i_user" in names
    except Exception:
        return False


def _wait_for_facebook_login(ctx, page) -> None:
    if _is_logged_in(ctx):
        return

    print("\n" + "!" * 66)
    print(" [STEP 1] PLEASE LOG INTO FACEBOOK IN THE OPENED CHROME WINDOW")
    print(" (Chrome uses a separate automation profile on the very first run,")
    print("  so log in once with email/password or scan the Facebook QR code.")
    print("  This window will continue AUTOMATICALLY as soon as login finishes!)")
    print("!" * 66)

    page.goto("https://www.facebook.com/login/", wait_until="domcontentloaded", timeout=45000)
    while not _is_logged_in(ctx):
        time.sleep(2.0)

    print("[+] Facebook login detected! Saving session to Chrome profile...")
    _pause(2.5, 3.5)


def _ensure_switched_into_page_profile(ctx, page) -> None:
    page.goto("https://www.facebook.com/princess.of.jannah.2026/", wait_until="domcontentloaded", timeout=45000)
    _pause(3.5, 4.8)

    if _has_active_page_profile_cookie(ctx):
        print("[+] Active profile verified: Princess Of Jannah Page profile (`i_user` active).")
        return

    # Attempt automatic click on 'Switch Now' / 'Switch' banner & confirmation modal
    for _ in range(3):
        clicked = page.evaluate(
            """() => {
                const btns = Array.from(document.querySelectorAll('[role="button"], button'));
                for (const b of btns) {
                    const t = (b.innerText || '').trim().toLowerCase();
                    const a = (b.getAttribute('aria-label') || '').trim().toLowerCase();
                    if (t === 'switch now' || a === 'switch now' || t === 'switch' || t === 'switch profile') {
                        const r = b.getBoundingClientRect();
                        if (r.width > 20 && r.height > 15) {
                            b.click();
                            return true;
                        }
                    }
                }
                return false;
            }"""
        )
        if clicked:
            print("[*] Clicking 'Switch' into Princess Of Jannah Page profile...")
            _pause(3.5, 5.0)
            if _has_active_page_profile_cookie(ctx):
                print("[+] Switched into Princess Of Jannah Page profile!")
                return

    if not _has_active_page_profile_cookie(ctx):
        print("\n[STEP 2] In the opened Chrome window, click 'Switch Now' (or click your")
        print("top-right profile picture -> Switch to 'Princess Of Jannah').")
        print("Waiting automatically until 'Princess Of Jannah' profile is active...")
        for _ in range(90):
            if _has_active_page_profile_cookie(ctx):
                print("[+] Switched into Princess Of Jannah Page profile!")
                _pause(2.5, 3.5)
                break
            time.sleep(2.0)


def _click_invites_in_visible_dialog(page) -> int:
    """
    Finds the currently visible Reactions modal dialog, scrolls its list,
    and clicks every 'Invite' button inside it.
    """
    invited = 0
    for _pass in range(12):
        while True:
            clicked = page.evaluate(
                """() => {
                    const dialogs = Array.from(document.querySelectorAll('[role="dialog"]')).filter(d => {
                        const r = d.getBoundingClientRect();
                        return r.width > 240 && r.height > 180;
                    });
                    if (!dialogs.length) return -1;
                    const dlg = dialogs[dialogs.length - 1];
                    const btns = Array.from(dlg.querySelectorAll('[role="button"], button'));
                    for (const b of btns) {
                        const r = b.getBoundingClientRect();
                        if (r.width < 20 || r.height < 15) continue;
                        const txt = (b.innerText || '').trim().toLowerCase();
                        const aria = (b.getAttribute('aria-label') || '').trim().toLowerCase();
                        if (txt === 'invite' || aria === 'invite' || aria.startsWith('invite ')) {
                            b.scrollIntoView({ block: 'center' });
                            b.click();
                            return 1;
                        }
                    }
                    return 0;
                }"""
            )
            if clicked == 1:
                invited += 1
                print(f"    [+] Clicked Invite (#{invited})")
                _pause(1.3, 2.3)
            else:
                break

        if clicked == -1:
            break

        # Scroll inside the visible dialog to load more reactors
        scrolled = page.evaluate(
            """() => {
                const dialogs = Array.from(document.querySelectorAll('[role="dialog"]')).filter(d => {
                    const r = d.getBoundingClientRect();
                    return r.width > 240 && r.height > 180;
                });
                if (!dialogs.length) return false;
                const dlg = dialogs[dialogs.length - 1];
                const divs = Array.from(dlg.querySelectorAll('div')).filter(
                    el => el.scrollHeight > el.clientHeight + 25 && el.clientHeight > 100
                );
                if (!divs.length) return false;
                const target = divs[divs.length - 1];
                const before = target.scrollTop;
                target.scrollTop += 520;
                return target.scrollTop > before;
            }"""
        )
        if not scrolled:
            break
        _pause(1.0, 1.6)

    return invited


def _close_visible_dialog(page) -> None:
    try:
        closed = page.evaluate(
            """() => {
                const dialogs = Array.from(document.querySelectorAll('[role="dialog"]')).filter(d => {
                    const r = d.getBoundingClientRect();
                    return r.width > 240 && r.height > 180;
                });
                if (!dialogs.length) return false;
                const dlg = dialogs[dialogs.length - 1];
                const closeBtn = dlg.querySelector('[aria-label="Close"], [aria-label="close"]');
                if (closeBtn) { closeBtn.click(); return true; }
                return false;
            }"""
        )
        if not closed:
            page.keyboard.press("Escape")
        _pause(0.8, 1.3)
    except Exception:
        pass


def _sweep_business_suite_home(page) -> int:
    invited = 0
    try:
        bs_url = f"https://business.facebook.com/latest/home?asset_id={PAGE_ID}"
        print("[*] Checking Meta Business Suite bulk reaction inviter...")
        page.goto(bs_url, wait_until="domcontentloaded", timeout=45000)
        _pause(4.0, 5.5)
        opened = page.evaluate(
            """() => {
                const btns = Array.from(document.querySelectorAll('[role="button"], button, a, span'));
                for (const b of btns) {
                    const t = (b.innerText || '').trim().toLowerCase();
                    if (
                        t === 'send invites' ||
                        t === 'invite people' ||
                        t.includes('invite people who reacted')
                    ) {
                        const r = b.getBoundingClientRect();
                        if (r.width > 20 && r.height > 14) {
                            b.click();
                            return true;
                        }
                    }
                }
                return false;
            }"""
        )
        if opened:
            _pause(2.5, 3.5)
            invited += _click_invites_in_visible_dialog(page)
            _close_visible_dialog(page)
    except Exception:
        pass
    return invited


def run_chrome_inviter(max_scrolls: int = 30) -> None:
    from playwright.sync_api import sync_playwright

    print("=" * 66)
    print(" Princess of Jannah — Zero-Token Google Chrome Liker Inviter")
    print("=" * 66)

    CHROME_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    total_invited = 0

    with sync_playwright() as pw:
        launch_kwargs = {
            "user_data_dir": str(CHROME_PROFILE_DIR),
            "headless": False,
            "user_agent": CLEAN_UA,
            "no_viewport": True,
            "args": ["--start-maximized", "--disable-notifications"],
        }
        if CHROME_EXE.exists():
            ctx = pw.chromium.launch_persistent_context(executable_path=str(CHROME_EXE), **launch_kwargs)
        else:
            ctx = pw.chromium.launch_persistent_context(channel="chrome", **launch_kwargs)

        page = ctx.pages[0] if ctx.pages else ctx.new_page()

        # 1. Guarantee real Facebook login (`c_user` cookie) before doing anything
        _wait_for_facebook_login(ctx, page)

        # 2. Guarantee browser is switched into the 'Princess Of Jannah' Page profile (`i_user` cookie)
        _ensure_switched_into_page_profile(ctx, page)

        # 3. Try Meta Business Suite bulk reaction inviter first
        bs_inv = _sweep_business_suite_home(page)
        if bs_inv:
            print(f"[+] Invited {bs_inv} person(s) via Meta Business Suite bulk card!")
            total_invited += bs_inv

        # 4. Scroll the Princess Of Jannah Page Timeline directly
        print("\n[*] Scanning Princess Of Jannah Page Timeline posts for reaction lists...")
        page.goto("https://www.facebook.com/princess.of.jannah.2026/", wait_until="domcontentloaded", timeout=45000)
        _pause(4.0, 5.2)

        posts_opened = 0
        empty_scrolls = 0
        for _ in range(max_scrolls):
            triggered_label = page.evaluate(
                """() => {
                    // Find reaction counters inside logged-in Page Timeline feed cards
                    const articles = Array.from(document.querySelectorAll('[role="article"]'));
                    for (const art of articles) {
                        const candidates = Array.from(art.querySelectorAll('[role="button"], span[aria-label], div[aria-label]'));
                        for (const el of candidates) {
                            if (el.dataset.pojChecked === '1') continue;
                            const r = el.getBoundingClientRect();
                            if (r.width < 10 || r.height < 10 || r.top < 65 || r.bottom > window.innerHeight - 15) continue;

                            const aria = (el.getAttribute('aria-label') || '').trim();
                            const txt = (el.innerText || '').trim();
                            const lowAria = aria.toLowerCase();

                            // Skip Like/Comment/Share action bar buttons
                            if (['like', 'comment', 'share', 'send'].includes(txt.toLowerCase())) continue;
                            if (lowAria.includes('comment') || lowAria.includes('share') || lowAria === 'like') continue;

                            const isReactionBar = (
                                lowAria.startsWith('all reactions') ||
                                lowAria.includes('see who reacted') ||
                                (/^(like|love|care|haha|wow|sad):\\s*\\d+/i.test(aria)) ||
                                (/^\\d+$/.test(txt) && el.closest('[role="toolbar"], div') && !!art.querySelector('span[role="toolbar"], [aria-label*="Like"]'))
                            );

                            if (isReactionBar) {
                                el.dataset.pojChecked = '1';
                                el.scrollIntoView({ block: 'center' });
                                el.click();
                                return aria || ('Reactions: ' + txt);
                            }
                        }
                    }
                    return '';
                }"""
            )

            if triggered_label:
                empty_scrolls = 0
                _pause(2.2, 3.0)
                if "/reel/" in page.url or "/videos/" in page.url:
                    page.go_back(wait_until="domcontentloaded")
                    _pause(2.2, 3.0)
                    continue

                has_dlg = page.evaluate(
                    """() => Array.from(document.querySelectorAll('[role="dialog"]')).some(d => {
                        const r = d.getBoundingClientRect();
                        return r.width > 240 && r.height > 180;
                    })"""
                )
                if not has_dlg:
                    continue

                posts_opened += 1
                print(f"  -> Opened reaction list #{posts_opened} ({triggered_label})")
                inv = _click_invites_in_visible_dialog(page)
                total_invited += inv
                if inv > 0:
                    print(f"     [OK] Invited {inv} new person(s)!")
                else:
                    print("     [i] Everyone on this list is already Invited or Following.")
                _close_visible_dialog(page)
                continue

            page.evaluate("window.scrollBy(0, 750)")
            empty_scrolls += 1
            _pause(1.8, 2.5)
            if empty_scrolls >= 10 and posts_opened > 0:
                break

        print("\n" + "=" * 66)
        print(f"[DONE] Google Chrome Zero-Token Sweep Complete! Newly invited: {total_invited}")
        print("=" * 66)
        _pause(1.5, 2.0)
        ctx.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Zero-Token Google Chrome Facebook Liker Inviter")
    parser.add_argument("--scrolls", type=int, default=32, help="Number of Page Timeline scroll steps (default: 32)")
    args = parser.parse_args()
    run_chrome_inviter(max_scrolls=args.scrolls)
