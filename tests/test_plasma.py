import pytest

from fmradio import plasma


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_DATA_DIRS", str(tmp_path / "shared"))
    (tmp_path / "config").mkdir()
    return tmp_path


def test_breeze_light_without_plasma(home):
    assert plasma.scheme() == plasma.LIGHT and plasma.font() is None


def test_colours_font_and_accent_come_from_plasmas_settings(home):
    (home / "config/kdeglobals").write_text(
        "[Colors:Window]\nBackgroundNormal=32,35,38\nForegroundNormal=252,252,252\n"
        "[Colors:Header][Inactive]\nBackgroundNormal=1,2,3\n[Colors:Selection]\nBackgroundNormal=#e93d58\n"
        "[General]\nfont=Noto Sans,10,-1,5,50,0,0,0,0,0\n"
    )
    colours = plasma.scheme()
    assert colours["window"] == colours["header"] == "#202326" and colours["highlight"] == "#e93d58"
    assert colours["quiet"] == plasma.DARK["quiet"]  # whatever is missing comes from Breeze Dark
    assert plasma.font() == "Noto Sans"


def test_a_scheme_known_only_by_name_is_looked_up(home):
    (home / "config/kdedefaults").mkdir()
    (home / "config/kdedefaults/kdeglobals").write_text("[General]\nColorScheme=Dusk\n")
    (home / "data/color-schemes").mkdir(parents=True)
    (home / "data/color-schemes/Dusk.colors").write_text("[Colors:Window]\nBackgroundNormal=40,30,50\n")
    assert plasma.scheme()["window"] == "#281e32"


@pytest.mark.parametrize("junk", ["", "[", "no section\n", "[Colors:Window]\nBackgroundNormal=1,2\n", "[General]\nColorScheme=../../etc\n"])
def test_damaged_settings_fall_back(home, junk):
    (home / "config/kdeglobals").write_text(junk)
    assert plasma.scheme() == plasma.LIGHT


def test_icons_come_from_the_chosen_theme_and_take_the_schemes_colour(home):
    folder = home / "data/icons/Mine/actions/22"
    folder.mkdir(parents=True)
    (folder / "x-test.svg").write_text("<style>.ColorScheme-Text { color:#232629; }</style>")
    (home / "config/kdeglobals").write_text("[Icons]\nTheme=Mine\n")
    assert "color:#ff0000" in plasma.tint(plasma.icon("x-test", False), "#ff0000")
    assert plasma.icon("no-such-icon-anywhere", True) is None
