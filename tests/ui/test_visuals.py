import math

import pytest
from PyQt6.QtCore import Qt, QPoint, QPointF, QRectF
from PyQt6.QtGui import QColor, QImage, QPainter, QPainterPath, QPixmap, QWheelEvent

from ui.constants import PAGE_INDICATOR_WIDTH, FOOTER_HEIGHT
from ui.utils.glass_effect import draw_frosted_pill
from ui.visuals import dashboard_effects as fx
from ui.visuals.background_generator import BackgroundGenerator as BG
from ui.widgets.effect_combobox import EffectComboBox
from ui.widgets.footer_button import FooterButton
from ui.widgets.page_indicator_button import PageIndicatorButton
from ui.widgets.toggle_switch import ToggleSwitch


def new_image(w=160, h=100):
    img = QImage(w, h, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    return img


def alpha_count(img):
    return sum(
        1 for y in range(img.height()) for x in range(img.width()) if QColor.fromRgba(img.pixel(x, y)).alpha() > 0
    )


def solid(w, h, color):
    pm = QPixmap(w, h)
    pm.fill(QColor(color))
    return pm


def test_generate_layers_is_deterministic_for_seed(qapp):
    a = BG.generate_layers(100, 80, seed=7)
    b = BG.generate_layers(100, 80, seed=7)
    assert a["seed"] == b["seed"] == 7
    assert [x["color"].name() for x in a["anchors"]] == [x["color"].name() for x in b["anchors"]]
    assert a["base_color"] == b["base_color"]


def test_generate_layers_different_seeds_differ(qapp):
    a = BG.generate_layers(100, 80, seed=1)
    b = BG.generate_layers(100, 80, seed=2)
    assert [x["phase_x"] for x in a["anchors"]] != [x["phase_x"] for x in b["anchors"]]


def test_generate_layers_random_seed_is_returned(qapp):
    layers = BG.generate_layers(10, 10)
    assert 0 <= layers["seed"] <= 1_000_000


def test_generate_layers_anchor_count_and_alpha_ranges(qapp):
    for seed in range(10):
        dark = BG.generate_layers(50, 50, seed=seed)
        light = BG.generate_layers(50, 50, seed=seed, light_mode=True)
        assert 4 <= len(dark["anchors"]) <= 5
        assert all(90 <= a["color"].alpha() <= 130 for a in dark["anchors"])
        assert all(70 <= a["color"].alpha() <= 110 for a in light["anchors"])


def test_light_mode_base_color_is_bright_and_dark_mode_is_dark(qapp):
    assert BG.generate_layers(50, 50, seed=3, light_mode=True)["base_color"].value() > 200
    assert BG.generate_layers(50, 50, seed=3)["base_color"].value() < 60


def test_custom_palette_accepts_strings_and_qcolors(qapp):
    layers = BG.generate_layers(50, 50, seed=1, palette=["#ff0000", QColor("#0000ff")])
    assert layers["anchors"][0]["color"].red() == 255
    assert layers["anchors"][1]["color"].blue() == 255


@pytest.mark.parametrize("w,h", [(0, 0), (-5, 10), (1, 1), (90, 80), (300, 250)])
def test_generate_returns_requested_size_even_for_degenerate_input(qapp, w, h):
    pm = BG.generate(w, h, seed=5)
    assert (pm.width(), pm.height()) == (max(1, w), max(1, h))


@pytest.mark.parametrize("light", [False, True])
def test_render_frame_changes_over_time_and_reuses_tiny_pixmap(qapp, light):
    layers = BG.generate_layers(90, 80, seed=11, light_mode=light)
    tiny = QPixmap(20, 16)
    f0 = BG.render_frame(90, 80, layers, 0, tiny_pixmap=tiny).toImage()
    f1 = BG.render_frame(90, 80, layers, 400).toImage()
    assert f0 != f1


def test_all_builtin_palettes_are_valid_hex():
    for pal in BG.PRISM_PALETTES:
        assert pal and all(QColor(c).isValid() for c in pal)


@pytest.mark.parametrize(
    "name", ["draw_aurora_border", "draw_rainbow_border", "draw_prism_shard_border", "draw_liquid_mercury_border"]
)
@pytest.mark.parametrize("progress", [0.0, 0.5, 0.8, 0.95, 1.0])
def test_border_effects_paint(qapp, name, progress):
    img = new_image()
    p = QPainter(img)
    getattr(fx, name)(p, QRectF(10, 10, 140, 80), progress)
    p.end()
    assert alpha_count(img) > 0 or progress == 1.0


def test_border_effect_fades_out_near_end(qapp):
    def count(progress):
        img = new_image()
        p = QPainter(img)
        fx.draw_rainbow_border(p, QRectF(10, 10, 140, 80), progress)
        p.end()
        return sum(QColor.fromRgba(img.pixel(x, y)).alpha() for y in range(100) for x in range(160))

    assert count(0.5) > count(0.95)


def test_border_effect_reactivates_inactive_painter(qapp):
    img = new_image()
    p = QPainter(img)
    p.end()
    fx.draw_aurora_border(p, QRectF(10, 10, 140, 80), 0.3)
    assert alpha_count(img) > 0
    p.end()


def border_picture(effect, progress, **kwargs):
    img = new_image()
    p = QPainter(img)
    fx.draw_border(p, effect, QRectF(10, 10, 140, 80), progress, **kwargs)
    p.end()
    return img


@pytest.mark.parametrize("window", [False, True])
@pytest.mark.parametrize("effect", fx.BORDER_EFFECTS)
def test_a_border_effect_answers_at_once_and_leaves_nothing(qapp, effect, window):
    """A tile keeps drawing its last moment, so what is left at the end would stay there."""
    assert alpha_count(border_picture(effect, 0.02, window=window)) > 0
    assert alpha_count(border_picture(effect, 1.0, window=window)) == 0


def test_an_unknown_border_effect_draws_nothing(qapp):
    assert alpha_count(border_picture("None", 0.5)) == alpha_count(border_picture("Nope", 0.5)) == 0


@pytest.mark.parametrize("effect", ["Shooting Star", "Silver Thread", "Lunar Halo"])
def test_the_light_starts_where_the_tile_was_pressed(qapp, effect):
    def sides(x):
        img = border_picture(effect, 0.02, origin=QPointF(x, 50))
        half = [[QColor.fromRgba(img.pixel(i, j)).alpha() for j in range(100)] for i in range(160)]
        return sum(map(sum, half[:80])), sum(map(sum, half[80:]))

    left, right = sides(20)
    assert left > right
    left, right = sides(140)
    assert right > left


@pytest.mark.parametrize("width,height", [(88, 78), (374, 78), (78, 166)])
def test_the_light_keeps_its_speed_on_every_shape(width, height):
    """The angles of the gradient are those of points at equal steps along the edge."""
    path = QPainterPath()
    path.addRoundedRect(QRectF(-width / 2, -height / 2, width, height), 10, 10)
    angles = fx._edge_angles(width, height, 10)
    assert angles == sorted(angles) and (angles[0], angles[-1]) == (0.0, 1.0)
    steps = []
    for angle in angles[:-1]:  # where a line at this angle leaves the shape
        far = QPointF(1000 * math.cos(angle * math.tau), 1000 * math.sin(angle * math.tau))
        inside, outside = 0.0, 1.0
        for _ in range(40):
            middle = (inside + outside) / 2
            inside, outside = (middle, outside) if path.contains(far * middle) else (inside, middle)
        steps.append(far * inside)
    lengths = [math.hypot((a - b).x(), (a - b).y()) for a, b in zip(steps, steps[1:], strict=False)]
    assert max(lengths) == pytest.approx(min(lengths), rel=0.05)  # measured straight across the bends


class FakeScreen:
    def __init__(self, pixmap):
        self.pixmap = pixmap
        self.args = None

    def geometry(self):
        from PyQt6.QtCore import QRect

        return QRect(0, 0, 1920, 1080)

    def grabWindow(self, wid, x, y, w, h):
        self.args = (wid, x, y, w, h)
        return self.pixmap


class FakeTarget:
    class container:
        @staticmethod
        def x():
            return 10

        @staticmethod
        def width():
            return 300

    def x(self):
        return 100

    def width(self):
        return 320


def test_capture_glass_background_no_screen(monkeypatch):
    monkeypatch.setattr(fx.QApplication, 'primaryScreen', staticmethod(lambda: None))
    assert fx.capture_glass_background(FakeTarget()) == (None, None)


def test_capture_glass_background_null_grab(monkeypatch):
    monkeypatch.setattr(fx.QApplication, 'primaryScreen', staticmethod(lambda: FakeScreen(QPixmap())))
    assert fx.capture_glass_background(FakeTarget()) == (None, None)


def test_capture_glass_background_returns_blurred_pixmap_and_origin(qapp, monkeypatch):
    screen = FakeScreen(solid(300, 1080, "#3050a0"))
    monkeypatch.setattr(fx.QApplication, 'primaryScreen', staticmethod(lambda: screen))
    pm, origin = fx.capture_glass_background(FakeTarget())
    assert screen.args == (0, 110, 0, 300, 1080)
    assert (pm.width(), pm.height()) == (300, 1080)
    assert origin == QPoint(110, 0)


def test_frosted_pill_without_background_returns_light_text(qapp):
    img = new_image()
    p = QPainter(img)
    color = draw_frosted_pill(p, QRectF(10, 10, 100, 28))
    p.end()
    assert color.red() == 255 and alpha_count(img) > 0


def test_frosted_pill_dark_background_uses_light_text(qapp):
    img = new_image(200, 100)
    p = QPainter(img)
    color = draw_frosted_pill(p, QRectF(10, 10, 100, 28), solid(200, 100, "#101010"))
    p.end()
    assert color.red() == 255


def test_frosted_pill_light_background_uses_dark_text(qapp):
    img = new_image(200, 100)
    p = QPainter(img)
    color = draw_frosted_pill(p, QRectF(10, 10, 100, 28), solid(200, 100, "#f0f0f0"))
    p.end()
    assert color.red() == 0


def test_frosted_pill_force_dark_overrides_light_background(qapp):
    img = new_image(200, 100)
    p = QPainter(img)
    color = draw_frosted_pill(p, QRectF(10, 10, 100, 28), solid(200, 100, "#f0f0f0"), force_dark=True)
    p.end()
    assert color.red() == 255


def test_frosted_pill_offsets_shift_sampled_region(qapp):
    bg = solid(200, 100, "#000000")
    p0 = QPainter(bg)
    p0.fillRect(100, 0, 100, 100, QColor("#ffffff"))
    p0.end()
    img = new_image(200, 100)
    p = QPainter(img)
    dark = draw_frosted_pill(p, QRectF(0, 10, 50, 28), bg, bg_x_offset=0)
    light = draw_frosted_pill(p, QRectF(0, 10, 50, 28), bg, bg_x_offset=120)
    p.end()
    assert dark.red() == 255 and light.red() == 0


def test_toggle_switch_toggles_and_animates(qtbot):
    sw = ToggleSwitch("Label")
    qtbot.addWidget(sw)
    with qtbot.waitSignal(sw.toggled) as sig:
        sw.setChecked(True)
    assert sig.args == [True]
    qtbot.waitUntil(lambda: sw._pos == 1.0, timeout=3000)
    sw.setChecked(False)
    qtbot.waitUntil(lambda: sw._pos == 0.0, timeout=3000)


def test_toggle_switch_size_hint_includes_label(qtbot):
    plain, labelled = ToggleSwitch(), ToggleSwitch("Some label")
    qtbot.addWidget(plain)
    qtbot.addWidget(labelled)
    assert plain.sizeHint().width() == ToggleSwitch.W
    assert labelled.sizeHint().width() > ToggleSwitch.W


@pytest.mark.parametrize("enabled", [True, False])
def test_toggle_switch_renders(qtbot, enabled):
    sw = ToggleSwitch("Label", accent_color="#ff8800")
    qtbot.addWidget(sw)
    sw.setEnabled(enabled)
    sw.setChecked(True)
    sw.resize(sw.sizeHint())
    assert not sw.grab().isNull()


def test_toggle_switch_click_toggles(qtbot):
    sw = ToggleSwitch()
    qtbot.addWidget(sw)
    sw.show()
    qtbot.mouseClick(sw, Qt.MouseButton.LeftButton)
    assert sw.isChecked()


def test_footer_button_renders_for_both_styles(qtbot):
    btn = FooterButton("x")
    qtbot.addWidget(btn)
    btn.resize(40, 26)
    assert not btn.grab().isNull()
    btn.button_style = 'Flat'
    assert not btn.grab().isNull()


@pytest.fixture
def pager(qtbot):
    w = PageIndicatorButton(page_count=4, current_page=1)
    qtbot.addWidget(w)
    return w


def test_page_indicator_fixed_size(pager):
    assert (pager.width(), pager.height()) == (PAGE_INDICATOR_WIDTH, FOOTER_HEIGHT)


def test_page_indicator_dot_hit_testing(pager):
    start = (pager.width() - 3 * pager.DOT_SPACING) / 2
    for i in range(4):
        assert pager._dot_index_at(start + i * pager.DOT_SPACING) == i
    assert pager._dot_index_at(-50) == -1
    pager.set_page_count(0)
    assert pager._dot_index_at(10) == -1


def test_page_indicator_click_jumps_to_other_dot_only(qtbot, pager):
    start = (pager.width() - 3 * pager.DOT_SPACING) / 2
    got = []
    pager.page_jumped.connect(got.append)
    qtbot.mouseClick(pager, Qt.MouseButton.LeftButton, pos=QPoint(int(start + 2 * pager.DOT_SPACING), 10))
    qtbot.mouseClick(pager, Qt.MouseButton.LeftButton, pos=QPoint(int(start + 1 * pager.DOT_SPACING), 10))
    assert got == [2]


def test_page_indicator_wheel_direction(pager):
    got = []
    pager.page_scrolled.connect(got.append)
    for dy in (120, -120, 0):
        ev = QWheelEvent(
            QPointF(5, 5),
            QPointF(5, 5),
            QPoint(0, 0),
            QPoint(0, dy),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        pager.wheelEvent(ev)
    assert got == [-1, 1]


def test_page_indicator_set_page_settles_and_renders(pager):
    pager.set_page(2)
    assert pager._current_page == 2
    assert not pager.grab().isNull()
    pager.set_page_count(0)
    assert not pager.grab().isNull()


@pytest.mark.parametrize("effect", ["None", *fx.BORDER_EFFECTS])
def test_effect_combobox_modes(qtbot, effect):
    cb = EffectComboBox()
    qtbot.addWidget(cb)
    cb.addItems(["a", "b"])
    cb.set_effect(effect)
    animated = effect != "None"
    assert (cb.anim.state() == cb.anim.State.Running) is animated
    assert not cb.grab().isNull()


def test_effect_combobox_silent_update_hides_border(qtbot):
    cb = EffectComboBox()
    qtbot.addWidget(cb)
    cb.set_effect("Rainbow", animate=False)
    assert cb.anim.state() != cb.anim.State.Running


def test_effect_combobox_plays_once(qtbot):
    cb = EffectComboBox()
    qtbot.addWidget(cb)
    cb.set_effect("Aurora Borealis")
    qtbot.waitUntil(lambda: cb.anim.state() != cb.anim.State.Running, timeout=5000)
    assert cb.get_border_progress() == 1.0


def test_effect_combobox_switching_to_none_stops_everything(qtbot):
    cb = EffectComboBox()
    qtbot.addWidget(cb)
    cb.set_effect("Rainbow")
    cb.set_effect("None")
    assert cb.anim.state() != cb.anim.State.Running


def test_stable_rng_stays_in_range_and_is_reproducible():
    from ui.visuals.background_generator import _StableRng

    a, b = _StableRng(42), _StableRng(42)
    values = [a.random() for _ in range(5000)]
    assert values == [b.random() for _ in range(5000)]
    assert all(0.0 <= v < 1.0 for v in values)
    rng = _StableRng(-7)
    assert {rng.randint(4, 5) for _ in range(200)} == {4, 5}
    assert {rng.choice("ab") for _ in range(200)} == {"a", "b"}


@pytest.mark.parametrize(
    "fill, force_dark, expected_alpha_text",
    [
        ("white", False, (0, 0, 0)),  # light art -> dark text
        ("black", False, (255, 255, 255)),  # dark art -> light text
        ("white", True, (255, 255, 255)),  # forced dark
    ],
)
def test_frosted_pill_text_contrasts_with_the_art(qapp, fill, force_dark, expected_alpha_text):
    from PyQt6.QtCore import QRect, Qt
    from PyQt6.QtGui import QImage, QPainter, QPixmap
    from ui.utils.glass_effect import draw_frosted_pill

    art = QPixmap(200, 100)
    art.fill(getattr(Qt.GlobalColor, fill))
    image = QImage(200, 100, QImage.Format.Format_ARGB32)
    painter = QPainter(image)
    try:
        color = draw_frosted_pill(painter, QRect(20, 20, 120, 28), art, 0, 0, force_dark=force_dark)
    finally:
        painter.end()
    assert (color.red(), color.green(), color.blue()) == expected_alpha_text


def test_frosted_pill_without_art_uses_the_dark_fallback(qapp):
    from PyQt6.QtCore import QRect
    from PyQt6.QtGui import QImage, QPainter
    from ui.utils.glass_effect import draw_frosted_pill

    image = QImage(100, 50, QImage.Format.Format_ARGB32)
    painter = QPainter(image)
    try:
        color = draw_frosted_pill(painter, QRect(5, 5, 80, 28))
    finally:
        painter.end()
    assert color.alpha() == 220


def test_classic_never_sees_an_effect_it_does_not_know():
    """It would show Rainbow for it, and save that."""
    appearance = {'border_effect': 'Prism Shard'}
    fx.store_border(appearance, 'Shooting Star')
    assert fx.chosen_border(appearance) == 'Shooting Star' and appearance['border_effect'] == 'Prism Shard'
    appearance['border_effect'] = 'Rainbow'  # chosen in Classic, for Classic
    assert fx.chosen_border(appearance) == 'Shooting Star'
    fx.store_border(appearance, 'Aurora Borealis')
    assert appearance == {'border_effect': 'Aurora Borealis'} and fx.chosen_border(appearance) == 'Aurora Borealis'
    fresh = {}
    fx.store_border(fresh, 'Fire Opal')
    assert fresh['border_effect'] == 'Liquid Mercury'


def test_an_effect_that_is_gone_falls_back():
    assert fx.chosen_border({'border_effect': 'Rainbow', 'new_border_effect': 'Gone'}) == 'Rainbow'
