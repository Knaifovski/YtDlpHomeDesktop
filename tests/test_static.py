from __future__ import annotations

import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "app" / "static"


def test_required_static_assets_exist() -> None:
    for name in ["index.html", "styles.css", "app.js", "favicon.svg"]:
        path = STATIC / name
        assert path.is_file(), f"missing {name}"
        assert path.stat().st_size > 100
    for name in [
        "fonts/PressStart2P-Regular.ttf",
        "fonts/PressStart2P-OFL.txt",
        "fonts/Handjet-Variable.ttf",
        "fonts/Handjet-OFL.txt",
    ]:
        path = STATIC / name
        assert path.is_file(), f"missing {name}"
        assert path.stat().st_size > 100


def test_fonts_have_ofl_license() -> None:
    for name in ["PressStart2P-OFL.txt", "Handjet-OFL.txt"]:
        text = (STATIC / "fonts" / name).read_text(encoding="utf-8")
        assert "SIL Open Font License" in text


def test_no_external_urls_in_static_assets() -> None:
    allowed = {"http://www.w3.org/2000/svg"}
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    html_urls = set(re.findall(r"https?://[^\s\"'<>)]+", html))
    assert html_urls <= allowed, f"unexpected external URLs in index.html: {html_urls - allowed}"
    assert not set(re.findall(r"https?://[^\s\"'<>)]+", css))

    # app.js contains only explanatory text with "http:// или https://." for URL
    # validation; strip that phrase and make sure no real external URLs remain.
    js_without_help_text = js.replace("http:// или https://.", "")
    js_urls = set(re.findall(r"https?://[^\s\"'<>)]+", js_without_help_text))
    assert not js_urls, f"unexpected external URLs in app.js: {js_urls}"

    combined = html + "\n" + css + "\n" + js
    assert "fonts.googleapis" not in combined
    assert "fonts.gstatic" not in combined
    assert "@import" not in combined


def test_local_font_references_resolve() -> None:
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    urls = re.findall(r'url\("([^"]+)"\)', css)
    assert urls, "expected local font urls"
    for url in urls:
        assert not url.startswith(("http://", "https://", "//", "/"))
        assert (STATIC / url).is_file(), f"missing font asset {url}"


def test_theme_tokens_and_switching_are_present() -> None:
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")

    theme_ids = ["macos", "macos-dark", "mint", "sunset", "pixel"]
    for theme_id in theme_ids:
        assert f'[data-theme="{theme_id}"]' in css, theme_id
        assert f'id: "{theme_id}"' in js, theme_id
        assert f'"{theme_id}"' in html, theme_id  # early boot script allow-list

    assert 'data-theme="pixel"' in html
    assert 'DEFAULT_THEME = "pixel"' in js
    assert 'getData("text/plain")' in js
    assert "localStorage" in html and "localStorage" in js
    assert "ytdlp.theme" in html and "ytdlp.theme" in js

    # macOS-like rounding tokens and the intentional pixel exception.
    assert "--radius-card: 24px" in css
    assert "--radius-control: 14px" in css
    assert "--radius-card: 0px" in css
    assert "--radius-pill: 0px" in css
    assert '"Press Start 2P"' in css and '"Handjet"' in css
    assert "prefers-reduced-motion" in css


def test_required_ui_copy_and_controls_exist() -> None:
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    for needle in [
        'id="urlInput"',
        'id="modeToggle"',
        'id="resolutionSelect"',
        'id="locationsGrid"',
        'id="newLocationBtn"',
        'id="editToggle"',
        'id="themeTrigger"',
        'id="themeMenu"',
        'data-mode="image"',
        'id="imageField"',
        'id="imageDrop"',
        'id="filenameInput"',
        'id="filenameError"',
        'id="imageError"',
        'id="imageResult"',
        'id="queueWidget"',
        'id="queueList"',
        'id="queueCount"',
        'id="historyList"',
        'id="loadMoreBtn"',
        'id="locationModal"',
        'id="browseModal"',
        'id="confirmModal"',
        'id="conflictModal"',
        'id="conflictRenameBtn"',
        'id="conflictOverwriteBtn"',
        'id="desktopFolderBtn"',
        'id="desktopSetupModal"',
        'id="desktopFolderModal"',
        'id="desktopSetupPath"',
        'id="desktopFolderPath"',
        'id="desktopPrefsBtn" hidden',
        'id="desktopPrefsModal"',
        'id="desktopTrayToggle"',
        'id="desktopAutostartToggle"',
        'id="desktopAutostartHint"',
        'id="desktopCookiesSection"',
        'id="cookieWarning"',
        'id="cookiesSourceNone"',
        'id="cookiesSourceBrowser"',
        'id="cookiesSourceFile"',
        'id="cookieBrowserSelect"',
        'id="cookieProfileInput"',
        'id="cookieFileChooseBtn"',
        'id="cookieFileDeleteBtn"',
    ]:
        assert needle in html, needle
    for needle in [
        "Показать ещё",
        "Файл уже существовал, не перезаписан.",
        "Файл уже существует",
        "Перезаписать",
        "Выбрать эту папку",
        "Создать папку",
        "Новая локация",
        "Пиксель (ретро)",
        "Картинка",
        "Вставьте картинку из буфера",
        "PNG, JPEG, WebP, GIF до 50 МБ",
        "История загрузок",
        "Повторить",
        "Закрыть",
        "Отменить",
        "Настройки приложения",
        "Сворачивать в трей при закрытии окна",
        "Запускать при входе в систему",
        "Приложение запустится свёрнутым в трей.",
        "Доступно только в собранном приложении.",
        "Cookies для сайтов",
        "Cookies дают доступ к сессии аккаунта",
        "Файл cookies.txt",
        "Из браузера",
    ]:
        assert needle in (html + js), needle
    assert 'id="activeList"' not in html
    assert "const MAX_IMAGE_BYTES = 50 * 1024 * 1024;" in js
    assert "const QUEUE_FADE_MS = 10000;" in js
    assert '/api/images' in js
    assert "/dismiss" in js
    assert "/api/desktop" in js
    assert "/api/desktop/tray" in js
    assert "/api/desktop/autostart" in js
    assert "pywebviewready" in js
    assert "Настройка YtDlpHomeDesktop" in html
    assert "После смены папки список локаций будет очищен" in html
    assert 'id="desktopFolderBtn" hidden' in html
