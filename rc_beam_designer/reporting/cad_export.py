"""DXF drawings: beam schedule, standard details, sections of the types and beam plans.

The schedule follows the office sheet: same columns, layers, text styles and
colours. Its Arabic text is written in the keyboard code of the office fonts
sosa.shx and xarb.shx, exactly as on the office drawings. Everything is plain
lines and text, without blocks. Drawing unit: metre, as on the office sheets.
"""

from __future__ import annotations

import json
import logging
import math
import re
from pathlib import Path

import ezdxf
from ezdxf.enums import TextEntityAlignment as Align

from rc_beam_designer.design.bar_library import bars_per_layer, layered, spread_bars
from rc_beam_designer.design.types import is_hidden, schedule, type_layouts
from rc_beam_designer.models.beam import BeamModel, BeamType, DesignSettings

logging.getLogger("ezdxf").setLevel(logging.WARNING)

DETAILS = Path(__file__).resolve().parents[1] / "assets" / "beam_details.json"

TABLE_STYLE, MARK_STYLE, NOTE_STYLE, LATIN_STYLE = "Beam Table Text AR", "Beam Mark Text AR", "XARB", "RC Latin"
BORDER, TEXT, LABEL, SECTION, BARS, TIES = (
    "Beam Table Borders", "Beam Table Text", "Beam Label", "Beam Section", "Beam Section Bars", "Beam Section Stirrups",
)
RED, GREEN, BLUE, BYLAYER = 1, 116, 5, 256
ROW = 0.603
# Column borders of the office sheet, from the right: mark, width, depth, bottom main and extra, top main, extra
# at continuous and at edge supports, stirrups at the ends and at midspan.
RIGHT_TO_LEFT = [0.0, 1.21, 2.56, 3.92, 5.30, 6.51, 7.80, 9.45, 10.96, 13.83, 16.54]
SIDE_WIDTH = 1.6

ARABIC = {
    "title": "{],G klh`[ Hg:lvHJ", "mark": "kl,`[", "size": "Hf%%150h] Hg%%158'hU", "width": "uvQ", "depth": "ulR",
    "bottom": "Hgjsgd%%177 Hgs%%156g%%229", "top": "Hgjsgd%%177 Hg%%150g,D", "main": "vzds%%229", "extra": "Hqht%%229",
    "supports": "Hqht%%229 uk] Hgv:hz>", "interior": "HglsjlvM", "edge": "Hg'vtdm", "ties": "Hg:hkhJ",
    "ends": "uk] k%%140hdj%%229 Hgfpv", "middle": "uk] lkjw%%159 Hgfpv", "side": "Hgjsgd%%177 Hg{hkfD",
    "layers": "'frjdK",
    "note1": "djL j:edT Hg:hkhJ:G  5  sL jpJ HBul]M Hgl>v,um ,hgl],vM glshtm 1  ljv f:hkhJ r'v  10   lgL",
    "note2": "HgjsgdP hgug,D ,HgstgD gg:lvHJ hgphlgM g HBul]M Hgl>vum ,hgl]V,M lsjlv lK f]Hdm hg:lvM HgD hgkihdM ,dlkU"
             " ,rtM H, ,wgM",
}
ENGLISH = {
    "title": "BEAM SCHEDULE", "mark": "MARK", "size": "SIZE", "width": "B", "depth": "H", "bottom": "BOTTOM BARS",
    "top": "TOP BARS", "main": "MAIN", "extra": "EXTRA", "supports": "EXTRA AT SUPPORTS", "interior": "CONTINUOUS",
    "edge": "EDGE", "ties": "STIRRUPS", "ends": "AT SPAN ENDS", "middle": "AT MIDSPAN", "side": "SIDE BARS",
    "layers": "2 LAYERS",
    "note1": "UNDER PLANTED AND ROTATED COLUMNS: STIRRUPS EVERY 50 mm FOR 1 m, BAR 10 mm",
    "note2": "TOP AND BOTTOM BARS OF BEAMS THAT CARRY PLANTED OR ROTATED COLUMNS RUN THE WHOLE LENGTH, NO CUTS OR LAPS",
}
OFFICE_MARKS = {"B": ";", "HB": "%%167", "CB": ":h"}


class CadExport:
    def __init__(self, settings: DesignSettings, office_fonts: bool = True) -> None:
        self.settings, self.office = settings, office_fonts
        self.words = ARABIC if office_fonts else ENGLISH
        self.doc = ezdxf.new("R2010", setup=["linetypes"])
        self.doc.header["$INSUNITS"] = 4  # the same setting as the office drawings, so that nothing is scaled
        self.space = self.doc.modelspace()
        for name, font in ((TABLE_STYLE, "sosa.shx"), (MARK_STYLE, "sosa.shx"), (NOTE_STYLE, "xarb.shx")):
            self.doc.styles.add(name, font=font if office_fonts else "arial.ttf")
        self.doc.styles.add(LATIN_STYLE, font="arial.ttf")
        for name, color in ((BORDER, 18), (TEXT, 230), (LABEL, 230), (SECTION, 7), (BARS, 1), (TIES, 5)):
            self._layer(name, color)

    # ---- drawing helpers -------------------------------------------------
    def _layer(self, name: str, color: int, linetype: str = "Continuous") -> str:
        if name not in self.doc.layers:
            self.doc.layers.add(name, color=color, linetype=linetype)
        return name

    def _line(self, x1, y1, x2, y2, layer, color=BYLAYER) -> None:
        self.space.add_line((x1, y1), (x2, y2), dxfattribs={"layer": layer, "color": color})

    def _text(self, text, x, y, height, layer=TEXT, color=BYLAYER, style=TABLE_STYLE, align=Align.MIDDLE_CENTER,
              rotation=0.0) -> None:
        if text:
            self.space.add_text(
                text, height=height, rotation=rotation, dxfattribs={"layer": layer, "color": color, "style": style}
            ).set_placement((x, y), align=align)

    def bars(self, count: int, dia: int) -> str:
        if count <= 0:
            return ""
        return f'"{count}   %%232    {dia}"' if self.office else f"{count}%%c{dia}"

    def ties(self, legs: int, dia: int, spacing: int) -> str:
        if self.office:
            return f'"{legs}   %%232   {dia}   :G   {spacing}    lL"'
        return f"{legs}L %%c{dia} @ {spacing} mm"

    def mark(self, name: str, quoted: bool = True) -> str:
        """B3 becomes the office mark for a dropped beam, HB3 hidden, CB3 cantilever."""
        match = re.fullmatch(r"(HB|CB|B)(\d+)", name)
        if not self.office or not match:
            return name
        text = f"{OFFICE_MARKS[match[1]]} {match[2]}"
        return f'"{text}"' if quoted else text

    # ---- schedule ----------------------------------------------------------
    def schedule(self, rows: list[BeamType], right: float, top: float) -> float:
        """Draw the table with its top right corner here. Returns its bottom."""
        w = self.words
        side = any(t.side_count for t in rows)
        x = [right - v for v in RIGHT_TO_LEFT]
        left = x[-1] - (SIDE_WIDTH if side else 0)
        head = [top, *(top - ROW * i for i in range(1, 5))]  # title, then three heading lines
        bottom = head[4] - ROW * len(rows)
        for y in (head[0], head[1], head[4]):
            self._line(left, y, right, y, BORDER)
        self._line(x[10], head[2], x[1], head[2], BORDER)
        self._line(x[8], head[3], x[6], head[3], BORDER)
        for i in range(1, len(rows) + 1):
            self._line(left, head[4] - ROW * i, right, head[4] - ROW * i, BORDER)
        starts = {0: head[0], 1: head[1], 3: head[1], 5: head[1], 8: head[1], 10: head[1] if side else head[0]}
        for i, border in enumerate(x):
            color = GREEN if i in (6, 7) else BLUE if i == 9 else BYLAYER
            begin = starts.get(i, head[3] if i == 7 else head[2])
            self._line(border, bottom, border, begin, TEXT if color != BYLAYER else BORDER, color)
        if side:
            self._line(left, bottom, left, head[0], BORDER)

        mid = [(a + b) / 2 for a, b in zip(x, x[1:])]
        line = [h - ROW / 2 for h in head[:4]]
        low = (head[2] + head[4]) / 2
        self._text(w["title"], (left + right) / 2, line[0], 0.22, color=6)
        for text, px, py, size, color in (
            (w["mark"], mid[0], (head[1] + head[4]) / 2, 0.17, BYLAYER),
            (w["size"], (x[1] + x[3]) / 2, line[1], 0.20, 7),
            (w["width"], mid[1], low, 0.20, 7),
            (w["depth"], mid[2], low, 0.20, 7),
            (w["bottom"], (x[3] + x[5]) / 2, line[1], 0.19, RED),
            (w["main"], mid[3], low, 0.20, RED),
            (w["extra"], mid[4], low, 0.20, RED),
            (w["top"], (x[5] + x[8]) / 2, line[1], 0.19, GREEN),
            (w["main"], mid[5], low, 0.20, GREEN),
            (w["supports"], (x[6] + x[8]) / 2, line[2], 0.17, GREEN),
            (w["interior"], mid[6], line[3], 0.17, GREEN),
            (w["edge"], mid[7], line[3], 0.17, GREEN),
            (w["ties"], (x[8] + x[10]) / 2, line[1], 0.17, BLUE),
            (w["ends"], mid[8], low, 0.16, BLUE),
            (w["middle"], mid[9], low, 0.16, BLUE),
        ):
            self._text(text, px, py, size, color=color)
        if side:
            self._text(w["side"], (left + x[-1]) / 2, (head[1] + head[4]) / 2, 0.13, color=RED)

        for i, t in enumerate(rows):
            y = head[4] - ROW * (i + 0.5)
            everywhere = bool(t.cantilever)
            for text, px, size, color in (
                (self.mark(t.name), mid[0], 0.17, BYLAYER),
                (str(t.b_mm), mid[1], 0.20, 7),
                (str(t.h_mm), mid[2], 0.20, 7),
                (self.bars(t.bot_count, t.bot_dia), mid[3], 0.19, RED),
                (self.bars(t.bot_extra, t.bot_extra_dia), mid[4], 0.19, RED),
                (self.bars(t.top_count, t.top_dia), mid[5], 0.19, GREEN),
                (self.bars(t.top_extra, t.top_extra_dia), mid[6], 0.19, GREEN),
                ("" if everywhere else self.bars(t.top_edge, t.top_edge_dia), mid[7], 0.19, GREEN),
                (self.ties(t.legs, t.stirrup_dia, t.spacing_end), mid[8], 0.16, BLUE),
                (self.ties(t.legs, t.stirrup_dia_mid, t.spacing_mid), mid[9], 0.16, BLUE),
            ):
                self._text(text, px, y, size, color=color)
            if side:
                self._text(self.bars(t.side_count, t.side_dia), (left + x[-1]) / 2, y, 0.19, color=RED)
            for px, layout, face in ((mid[3], 1, "bot"), (mid[6] if t.top_extra else mid[5], 0, "top")):
                if self._layers(t, layout, face)[1]:
                    self._text(self.words["layers"], px, y - 0.21, 0.09, color=7)
        for i, key in enumerate(("note1", "note2")):
            self._text(
                w[key], right, bottom - 0.45 - 0.35 * i, 0.12, style=NOTE_STYLE, layer=self._layer("COL", 182),
                align=Align.MIDDLE_RIGHT,
            )
        return bottom - 1.2

    # ---- sections ------------------------------------------------------------
    def _layers(self, t: BeamType, zone: int, face: str) -> tuple[list[int], list[int]]:
        r = type_layouts(t, self.settings)[zone]
        inner = t.b_mm - 2 * (r.cover_side_mm + r.stirrup_dia_mm)
        groups = r.bars(face)
        fit = r.bars_per_layer or bars_per_layer(inner, max(d for _, d in groups), self.settings.aggregate_mm)
        return layered(groups, fit)

    def sections(self, rows: list[BeamType], left: float, top: float, width: float = 34.0) -> float:
        """Sections of every type at the support and at midspan, 1 mm drawn as 2 mm. Returns the bottom."""
        scale, x, y, deepest = 0.002, left, top, 0.0
        self._text("BEAM SECTIONS", left, top + 0.5, 0.25, SECTION, style=LATIN_STYLE, align=Align.MIDDLE_LEFT)
        for t in rows:
            b, h = t.b_mm * scale, t.h_mm * scale
            block = 2 * max(b, 1.8) + 1.6
            if x > left and x + block > left + width:
                x, y, deepest = left, y - deepest - 2.4, 0.0
            deepest = max(deepest, h)
            for zone, name in ((0, "SUPPORT"), (1, "MIDSPAN")):
                centre = x + max(b, 1.8) / 2 + zone * (max(b, 1.8) + 0.6)
                self._section(t, zone, centre - b / 2, y - h, scale)
                r = type_layouts(t, self.settings)[zone]
                for i, (text, color) in enumerate((
                    (name, 7),
                    ("T: " + "+".join(f"{n}%%c{d}" for n, d in r.bars("top")), GREEN),
                    ("B: " + "+".join(f"{n}%%c{d}" for n, d in r.bars("bot")), RED),
                    (f"{r.stirrup_legs}L%%c{r.stirrup_dia_mm}@{r.stirrup_spacing_mm:.0f}", BLUE),
                )):
                    self._text(text, centre, y - h - 0.25 - 0.2 * i, 0.12, SECTION, color, LATIN_STYLE)
            middle = x + max(b, 1.8) + 0.3
            self._text(self.mark(t.name), middle, y - h - 1.2, 0.2, LABEL, style=MARK_STYLE)
            self._text(f"{t.b_mm} x {t.h_mm}", middle, y - h - 1.5, 0.14, SECTION, style=LATIN_STYLE)
            x += block
        return y - deepest - 2.4

    def _section(self, t: BeamType, zone: int, x: float, y: float, k: float) -> None:
        r = type_layouts(t, self.settings)[zone]
        b, h = t.b_mm, t.h_mm
        self.space.add_lwpolyline(
            [(x, y), (x + b * k, y), (x + b * k, y + h * k), (x, y + h * k)], close=True, dxfattribs={"layer": SECTION}
        )
        half = r.stirrup_dia_mm / 2
        x1, x2 = r.cover_side_mm + half, b - r.cover_side_mm - half
        y1, y2 = r.cover_bot_mm + half, h - r.cover_top_mm - half
        style = {"layer": TIES}
        self.space.add_lwpolyline(
            [(x + a * k, y + c * k) for a, c in ((x1, y1), (x2, y1), (x2, y2), (x1, y2))], close=True, dxfattribs=style
        )
        hook = 60
        for dx, dy in ((0, -25), (25, 0)):
            self._line(x + (x1 + dx) * k, y + (y2 + dy) * k, x + (x1 + dx + hook * 0.7) * k,
                       y + (y2 + dy - hook * 0.7) * k, TIES)
        gap = (x2 - x1) / (r.stirrup_legs - 1)
        for leg in range(1, r.stirrup_legs - 1):
            self._line(x + (x1 + leg * gap) * k, y + y1 * k, x + (x1 + leg * gap) * k, y + y2 * k, TIES)
        for face, sign, edge, color in (("bot", 1, y1 + half, RED), ("top", -1, y2 - half, GREEN)):
            first, second = self._layers(t, zone, face)
            for bars, base in ((first, 0.0), (second, max(first) + 25)):
                self._bar_row(bars, x, y + (edge + sign * base) * k, x1 + half, x2 - half, sign, k, color)
        for i in range(t.side_count // 2):
            level = y1 + (y2 - y1) * (i + 1) / (t.side_count // 2 + 1)
            for px in (x1 + half + t.side_dia / 2, x2 - half - t.side_dia / 2):
                self._bar(x + px * k, y + level * k, t.side_dia * k, RED)

    def _bar_row(self, dias, x, y, start, end, sign, k, color) -> None:
        for centre, d in spread_bars(dias, start, end):
            self._bar(x + centre * k, y + sign * d / 2 * k, d * k, color)

    def _bar(self, x: float, y: float, dia: float, color: int) -> None:
        self.space.add_circle((x, y), dia / 2, dxfattribs={"layer": BARS, "color": color})
        fill = self.space.add_hatch(color=color, dxfattribs={"layer": BARS})
        fill.paths.add_edge_path().add_arc((x, y), dia / 2, 0, 360)

    # ---- standard details ------------------------------------------------------
    def details(self, left: float, bottom: float) -> None:
        """The office reinforcement diagrams, as exploded lines and text."""
        data = json.loads(DETAILS.read_text(encoding="utf-8"))
        for name, color in data["layers"].items():
            self._layer(name, color)
        for e in data["rows"]:
            look = {"layer": e["l"], "color": e["c"]}
            points = [(p[0] + left, p[1] + bottom, *p[2:]) for p in e["p"]]
            if e["t"] == "LINE":
                self.space.add_line(points[0], points[1], dxfattribs=look)
            elif e["t"] == "LWPOLYLINE":
                line = self.space.add_lwpolyline(
                    [(p[0], p[1], p[2] if len(p) > 2 else 0) for p in points], format="xyb", close=bool(e.get("z")),
                    dxfattribs=look,
                )
                if e.get("w"):
                    line.dxf.const_width = e["w"]
            elif e["t"] == "CIRCLE":
                self.space.add_circle(points[0], e["r"], dxfattribs=look)
            elif e["t"] == "ARC":
                self.space.add_arc(points[0], e["r"], *e["a"], dxfattribs=look)
            else:
                self.space.add_mtext(
                    e["s"], dxfattribs={**look, "style": LATIN_STYLE, "char_height": e["h"], "insert": points[0],
                                        "attachment_point": e["at"], "rotation": e["rot"]},
                )

    # ---- plans -------------------------------------------------------------------
    def plan(self, beams: list[BeamModel], marks: dict[str, str], dx: float, dy: float) -> None:
        for beam in beams:
            (xa, ya, _), (xb, yb, _) = beam.start_m, beam.end_m
            length = math.hypot(xb - xa, yb - ya)
            if length < 1e-6:
                continue
            ux, uy = (xb - xa) / length, (yb - ya) / length
            g = beam.geometry
            b, h = round(g.bw_mm if g.bw_mm > 0 else g.b_mm), round(g.h_mm)
            hidden = is_hidden(b, h)
            layer = self._layer("HB", 7, "DASHED") if hidden else self._layer(f"0-Beam {b / 10:g}-{h / 10:g}", 152)
            nx, ny = -uy * b / 2000, ux * b / 2000
            for s in (1, -1):
                line = self.space.add_line(
                    (xa + dx + s * nx, ya + dy + s * ny), (xb + dx + s * nx, yb + dy + s * ny),
                    dxfattribs={"layer": layer},
                )
                if hidden:
                    line.dxf.ltscale = 0.02
            angle = math.degrees(math.atan2(uy, ux))
            if angle > 90.01 or angle <= -89.99:  # read from the bottom or from the right
                angle += 180 if angle < 0 else -180
            up = math.radians(angle + 90)
            away = b / 2000 + 0.15
            name = marks[beam.id]
            if self.office and self.mark(name) != name:
                text = f'"{self.mark(name, False)}  )  {b}    *    {h}   ("'
            else:
                text = f"{name} ({b}x{h})"
            self._text(
                text, (xa + xb) / 2 + dx + math.cos(up) * away, (ya + yb) / 2 + dy + math.sin(up) * away, 0.15, LABEL,
                style=MARK_STYLE if text.startswith('"') else LATIN_STYLE, rotation=angle,
            )


def export_dxf(beams: list[BeamModel], types: list[BeamType], settings: DesignSettings, out_file: Path,
               office_fonts: bool = True) -> Path:
    """The schedule with its details at the origin, and the plan of each story above it."""
    rows, marks = schedule(beams, types)
    cad = CadExport(settings, office_fonts)
    right = RIGHT_TO_LEFT[-1] + SIDE_WIDTH
    low = cad.schedule(rows, right, 0.0)
    cad.details(right + 3, -11.0)
    cad.sections(rows, 0.0, min(low, -11.5) - 1.5)

    stories: dict[str, list[BeamModel]] = {}
    for beam in sorted(beams, key=lambda b: b.elevation_m):
        stories.setdefault(beam.story, []).append(beam)
    points = [p for b in beams for p in (b.start_m, b.end_m)]
    x0, x1 = min(p[0] for p in points), max(p[0] for p in points)
    y0, y1 = min(p[1] for p in points), max(p[1] for p in points)
    step = max(x1 - x0, 5) + 8
    for i, (story, members) in enumerate(stories.items()):
        dx, dy = i * step - x0, 6 - y0
        cad.plan(members, marks, dx, dy)
        cad._text(f"BEAM PLAN - {story}", dx + (x0 + x1) / 2, dy + y0 - 1.5, 0.35, LABEL, style=LATIN_STYLE)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    cad.doc.saveas(out_file)
    return out_file
