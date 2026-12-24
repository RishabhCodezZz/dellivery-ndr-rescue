"""Every colour lives in base.css, once for light and once for dark, and every text can be read in both."""
import re

import pytest

from app.main import PAGES

CSS = (PAGES / "static" / "base.css").read_text(encoding="utf-8")
LIGHT, DARK = (dict(re.findall(r"--([\w-]+):(#[0-9a-f]+)", re.search(rf"^{re.escape(name)}\{{(.*?)^\}}", CSS, re.S | re.M)[1]))
               for name in (":root", ":root[data-theme=dark]"))
TEXT = [("ink", "low"), ("ink", "card"), ("ink", "raised"), ("ink", "hover"), ("ink", "sky"), ("ink", "go-soft"), ("ink", "sky-top"), ("ink", "sky-low"),
        ("soft", "low"), ("soft", "card"), ("soft", "raised"), ("soft", "hover"), ("lead", "sky-top"), ("lead", "sky-low"), ("about", "sky"),
        ("go", "low"), ("go", "card"), ("on", "go"), ("on-soft", "go"), ("on-press", "press"), ("on-press", "press-hover"), ("bad", "card"), ("bad", "sky-low")]
SHAPES = [("edge", "card"), ("press", "card"), ("press", "low"), ("press", "sky-low"), ("press-icon", "press"), ("go", "sky"), ("go", "sky-top")]  # borders, buttons, icons, focus rings


def light_of(colour):
    colour = colour[1:] if len(colour) == 7 else "".join(c * 2 for c in colour[1:])
    parts = [int(colour[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return sum(w * (p / 12.92 if p <= .04045 else ((p + .055) / 1.055) ** 2.4) for w, p in zip((.2126, .7152, .0722), parts))


@pytest.mark.parametrize("theme", [LIGHT, DARK], ids=["light", "dark"])
@pytest.mark.parametrize("front, back, least", [(*p, 4.5) for p in TEXT] + [(*p, 3) for p in SHAPES])
def test_everything_can_be_read(theme, front, back, least):
    high, low = sorted((light_of(theme[front]), light_of(theme[back])), reverse=True)
    assert (high + .05) / (low + .05) >= least


def test_dark_changes_every_colour():
    assert LIGHT.keys() == DARK.keys()


@pytest.mark.parametrize("page", ["home", "chat", "login", "ops"])
def test_pages_use_only_the_shared_colours_and_set_the_theme_first(page):
    html = (PAGES / f"{page}.html").read_text(encoding="utf-8")
    assert not re.findall(r"[:,( ]#[0-9a-f]{3,8}\b", re.search(r"<style>(.*?)</style>", html, re.S)[1])
    assert html.index('name="theme-color"') < html.index('src="/static/theme.js"') < html.index("<style>")  # no white flash
    bar = dict(re.findall(r'data-(light|dark)="(#\w+)"', html))
    assert bar["light"] in LIGHT.values() and bar["dark"] in DARK.values()
