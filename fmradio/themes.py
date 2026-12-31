"""Colours and the stylesheet, made from a Plasma colour scheme with controls shaped like Breeze's."""

from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from . import plasma


@dataclass(frozen=True)
class Theme:
    window: str  # behind the controls
    view: str  # behind lists and graphs
    button: str
    line: str  # frames and separators
    text: str
    quiet: str  # less important text
    faded: str  # disabled, or off
    trace: str  # grid lines
    accent: str
    on_accent: str
    warning: str  # and recording
    dark: bool
    style: str


def mix(one, other, share):
    """`one` with `share` of `other` stirred in."""
    pairs = ((int(one[i : i + 2], 16), int(other[i : i + 2], 16)) for i in (1, 3, 5))
    return "#%02x%02x%02x" % tuple(round(a + (b - a) * share) for a, b in pairs)


def _art(name):
    return Path(__file__).with_name(name).as_posix()


def _theme(colours):
    """A theme from a Plasma colour scheme, with controls shaped like Breeze's."""
    c = SimpleNamespace(**colours)
    line = mix(c.window, c.text, 0.2)  # what Breeze draws frames and separators with
    edge = mix(c.button, c.text, 0.28)
    hover = mix(c.button, c.highlight, 0.18)
    faded = mix(c.window, c.text, 0.42)
    style = f"""
QWidget {{ color: {c.text}; font-size: 13px; }}
QToolTip {{ background: {c.window}; color: {c.text}; border: 1px solid {line}; padding: 3px; }}
#tools {{ background: {c.header}; border: none; border-bottom: 1px solid {line}; }}
#stations {{ background: {c.view}; border: none; border-right: 1px solid {line}; }}
#stations QScrollArea, #stations #list {{ background: transparent; border: none; }}
#foot {{ background: {c.window}; border: none; border-top: 1px solid {line}; }}
#card {{ background: {c.view}; border: none; }}
#heading, #hint {{ color: {c.quiet}; }}
#heading {{ padding: 6px 8px 2px 8px; }}
#hint {{ padding: 2px 8px; }}
QPushButton {{
  background: {c.button}; border: 1px solid {edge}; border-radius: 3px;
  min-height: 22px; max-height: 22px; padding: 3px 12px;
}}
QPushButton:hover {{ border-color: {c.highlight}; }}
QPushButton:focus {{ border-color: {c.highlight}; }}
QPushButton:pressed {{ background: {hover}; border-color: {c.highlight}; }}
QPushButton:disabled {{ color: {faded}; border-color: {line}; background: {c.window}; }}
QToolButton {{
  background: transparent; border: 1px solid transparent; border-radius: 3px;
  min-width: 30px; max-width: 30px; min-height: 30px; max-height: 30px; padding: 0;
}}
QToolButton:hover, QToolButton:focus {{ border-color: {c.highlight}; }}
QToolButton:pressed {{ background: {hover}; border-color: {c.highlight}; }}
QToolButton:checked {{ background: {mix(c.header, c.negative, 0.25)}; border-color: {c.negative}; }}
#list QPushButton {{
  background: transparent; border: none; border-radius: 0px; text-align: left;
  min-height: 26px; max-height: 26px; padding: 0 8px;
}}
#list QPushButton:hover {{ background: {mix(c.view, c.highlight, 0.22)}; }}
#list QPushButton:focus {{ background: {mix(c.view, c.highlight, 0.22)}; }}
#list QPushButton:checked {{ background: {c.highlight}; color: {c.highlighted}; }}
QLineEdit, QComboBox {{
  background: {c.view}; border: 1px solid {edge}; border-radius: 3px;
  min-height: 22px; padding: 3px 6px; selection-background-color: {c.highlight}; selection-color: {c.highlighted};
}}
QComboBox {{ background: {c.button}; }}
QLineEdit:hover, QLineEdit:focus, QComboBox:hover, QComboBox:focus, QComboBox:on {{ border-color: {c.highlight}; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox::down-arrow {{ image: url("{_art("down.svg")}"); width: 16px; height: 16px; }}
QComboBox QAbstractItemView {{
  background: {c.view}; border: 1px solid {line}; outline: none;
  selection-background-color: {c.highlight}; selection-color: {c.highlighted};
}}
QCheckBox {{ spacing: 6px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {mix(c.window, c.text, 0.5)}; border-radius: 3px; background: {c.view}; }}
QCheckBox::indicator:hover, QCheckBox::indicator:focus {{ border-color: {c.highlight}; }}
QCheckBox::indicator:checked {{ background: {c.highlight}; border-color: {c.highlight}; image: url("{_art("tick.svg")}"); }}
QCheckBox::indicator:disabled {{ border-color: {line}; }}
QCheckBox:disabled {{ color: {faded}; }}
QSlider {{ min-height: 22px; }}
QSlider::groove:horizontal {{ height: 4px; border: 1px solid {line}; background: {mix(c.window, c.text, 0.12)}; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {c.highlight}; border: 1px solid {c.highlight}; border-radius: 3px; }}
QSlider::sub-page:horizontal:disabled {{ background: {line}; border-color: {line}; }}
QSlider::handle:horizontal {{
  width: 16px; height: 16px; margin: -7px 0; border: 1px solid {edge}; border-radius: 9px; background: {c.button};
}}
QSlider::handle:horizontal:hover, QSlider::handle:horizontal:focus {{ border-color: {c.highlight}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: {mix(c.view, c.text, 0.35)}; border-radius: 3px; min-height: 30px; margin: 1px 2px; }}
QScrollBar::handle:vertical:hover {{ background: {c.highlight}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0px; }}
"""
    return Theme(
        window=c.window, view=c.view, button=c.button, line=line, text=c.text, quiet=c.quiet, faded=faded,
        trace=mix(c.view, c.text, 0.1), accent=c.highlight, on_accent=c.highlighted, warning=c.negative,
        dark=plasma.is_dark(c.view), style=style,
    )


COLOURS = {"desktop": "Same as desktop", "light": "Breeze Light", "dark": "Breeze Dark"}


def theme_for(config):
    fixed = {"light": plasma.LIGHT, "dark": plasma.DARK}
    return _theme(fixed.get(config.colour) or plasma.scheme())
