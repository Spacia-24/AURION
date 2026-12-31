"""Draw a small picture as found on web pages: a column of blocks beside one tall block, names in gaps of the wires,
and a shared clock and data line. Returns the connections that are in it."""
import random
import pymupdf as fitz

PARTS = ["Keypad", "Fan Driver", "Battery Gauge", "Camera", "Light Sensor", "Speaker Amp", "Lid Switch", "Motor Drive", "Humidity", "Backlight"]
OWN = ["LID_OPEN_N", "PWM_OUT", "ALERT_N", "FRAME_SYNC", "MUTE", "KEY_INT", "TACHO", "WAKE_UP", "BOOT_SEL", "GAUGE_IRQ", "POWER_GOOD", "LED_EN"]
INK = [(.6, 0, 0), (0, .3, .7), (.5, .3, 0), (0, .45, .45), (.4, .1, .6), (0, .4, .1), (.65, 0, .4)]


def make(path, seed=1, dpi=96, quality=85, size=5.4):
    rnd, truth = random.Random(seed), []
    parts, own, hub = rnd.sample(PARTS, 6), rnd.sample(OWN, len(OWN)), rnd.choice(["Host", "Main CPU", "Controller"])
    flip = rnd.random() < .5                               # the tall block on the left instead of on the right
    doc = fitz.open()
    W, H = 420, 6 * 62 + 30
    page = doc.new_page(width=W, height=H)
    X = lambda x: W - x if flip else x

    def box(x0, y0, x1, y1, fill, *lines):
        r = fitz.Rect(min(X(x0), X(x1)), y0, max(X(x0), X(x1)), y1)
        page.draw_rect(r, color=(0, .35, .15), fill=fill, width=1.4)
        for i, t in enumerate(lines):
            page.insert_text(((r.x0 + r.x1 - fitz.get_text_length(t, "hebo", 7)) / 2, (y0 + y1) / 2 + 2.5 + 8 * i), t, fontname="hebo", fontsize=7)

    def line(a, b, col):
        page.draw_line((X(a[0]), a[1]), (X(b[0]), b[1]), color=col, width=.9)

    def head(x, y, d, col):
        d = -d if flip else d
        page.draw_polyline([(X(x), y), (X(x) - 4.5 * d, y - 2.1), (X(x) - 4.5 * d, y + 2.1)], color=col, fill=col, width=.1, closePath=True)

    def wire(y, to_hub, to_part, col, name=None, end=300, dot=False):
        if name:
            n = fitz.get_text_length(name, "hebo", size)
            line((100, y), (170 - n / 2 - 1, y), col)
            line((170 + n / 2 + 1, y), (end, y), col)
            page.insert_text((X(170) - n / 2, y + .36 * size), name, fontname="hebo", fontsize=size)
        else:
            line((100, y), (end, y), col)
        if dot:
            page.draw_circle((X(end), y), 1.7, color=col, fill=col)
        if to_hub:
            head(300, y, 1, col)
        if to_part:
            head(100, y, -1, col)

    box(300, 12, 390, H - 12, (.62, .66, .86), hub)
    clk, dat = INK[2], INK[3]
    ys = {"BUS_SCL": [], "BUS_SDA": []}
    for i, part in enumerate(parts):
        y = 14 + 62 * i
        box(14, y, 100, y + 48, (.75, 1, .85), part)
        for k in range(2 if i else 1):
            name, up = own.pop(), rnd.random() < .5
            wire(y + (8 if i else 7) + 9 * k, up, not up, rnd.choice(INK), name)
            truth.append((name, part, hub, "forward") if up else (name, hub, part, "forward"))
        for k, bus in enumerate(ys):
            yy = y + (28 if i else 20) + 9 * k
            ys[bus].append(yy)
            wire(yy, bool(k) and not i, True, (clk, dat)[k], bus if not i else None, 300 if not i else 238 + 9 * k, bool(i))
            truth.append((bus, hub, part, "both ways" if k else "forward"))
    for k, (bus, v) in enumerate(ys.items()):
        line((238 + 9 * k, v[0]), (238 + 9 * k, v[-1]), (clk, dat)[k])
        page.draw_circle((X(238 + 9 * k), v[0]), 1.7, color=(clk, dat)[k], fill=(clk, dat)[k])
    page.get_pixmap(dpi=dpi).save(path, jpg_quality=quality)
    return truth
