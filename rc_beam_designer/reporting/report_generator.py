from __future__ import annotations

import logging
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from rc_beam_designer.app.project_io import ProjectData
from rc_beam_designer.design.design_engine import NOT_COVERED
from rc_beam_designer.design.development import lap_rows
from rc_beam_designer.design.quantities import Quantities, beam_quantities, total
from rc_beam_designer.design.types import BeamGroup, group_beams, schedule, web_size
from rc_beam_designer.design.zones import bar_limits
from rc_beam_designer.models.beam import (
    STATUS_ORDER,
    BeamModel,
    BeamResult,
    ProjectMeta,
    bars_text,
    check_lines,
    side_text,
    stirrups_text,
    zone_bars_text,
)
from rc_beam_designer.reporting.calc_note import NoteSection, build_note
from rc_beam_designer.reporting.equations import to_omml
from rc_beam_designer.reporting.sketches import demand_diagram, section_sketch

logger = logging.getLogger(__name__)
STATUS_RGB = {"PASS": "1B8A4B", "REVIEW": "B86E00", "FAIL": "C62828", "OK": "1B8A4B", "NOT OK": "C62828"}
ACCENT = "1F4E9E"


def _shade(cell, color: str) -> None:
    shade = OxmlElement("w:shd")
    shade.set(qn("w:val"), "clear")
    shade.set(qn("w:fill"), color)
    cell._tc.get_or_add_tcPr().append(shade)


def _write(cell, text: str, bold: bool = False, color: str | None = None, size: float = 9) -> None:
    paragraph = cell.paragraphs[0]
    paragraph.paragraph_format.space_after = Pt(1)
    paragraph.paragraph_format.space_before = Pt(1)
    run = paragraph.add_run(text)
    run.font.size, run.font.bold = Pt(size), bold
    color = color or STATUS_RGB.get(text)
    if color:
        run.font.color.rgb = RGBColor.from_string(color)
        run.font.bold = True


def _set_widths(table, widths: list[float]) -> None:
    table.autofit = False
    for column, width in zip(table.columns, widths):
        column.width = Cm(width)  # Word and LibreOffice read either the grid or the cells
        for cell in column.cells:
            cell.width = Cm(width)


def _table(doc: Document, rows: list[list[str]], widths: list[float] | None = None, last_bold: bool = False) -> None:
    table = doc.add_table(rows=len(rows), cols=len(rows[0]))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, row in enumerate(rows):
        for j, text in enumerate(row):
            cell = table.cell(i, j)
            if i == 0:
                _shade(cell, ACCENT)
                _write(cell, text, True, "FFFFFF")
            else:
                _write(cell, text, bold=j == 0 or (last_bold and i == len(rows) - 1))
            cell.paragraphs[0].paragraph_format.keep_with_next = i == 0
    if widths:
        _set_widths(table, widths)
    repeat = OxmlElement("w:tblHeader")
    table.rows[0]._tr.get_or_add_trPr().append(repeat)
    for row in table.rows:
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def _field(paragraph, code: str) -> None:
    for kind, text in (("begin", None), (None, code), ("end", None)):
        run = paragraph.add_run()
        run.font.size = Pt(8)
        if kind:
            element = OxmlElement("w:fldChar")
            element.set(qn("w:fldCharType"), kind)
        else:
            element = OxmlElement("w:instrText")
            element.text = text
        run._r.append(element)


def quantity_rows(beams: list[BeamModel], ratio: float) -> list[list[str]]:
    """Quantities by story, with a column for each diameter, and a total."""
    stories: dict[str, list[BeamModel]] = {}
    for beam in sorted(beams, key=lambda b: -b.elevation_m):
        stories.setdefault(beam.story, []).append(beam)
    sums = {name: total(beam_quantities(b, ratio) for b in members) for name, members in stories.items()}
    everything = total(sums.values())
    dias = sorted(everything.steel_kg)

    def row(name: str, count: int, q: Quantities) -> list[str]:
        steel = [f"{q.steel_kg[d] / 1000:.3f}" for d in dias]
        return [name, str(count), f"{q.concrete_m3:.2f}", *steel, f"{q.steel_t:.3f}", f"{q.ratio_t_m3:.3f}"]

    header = ["Story", "Beams", "Concrete (m³)", *(f"Ø{d} (t)" for d in dias), "Steel (t)", "Steel (t/m³)"]
    return [header, *(row(n, len(stories[n]), q) for n, q in sums.items()), row("Total", len(beams), everything)]


def group_rows(
    groups: list[BeamGroup], results: dict[str, BeamResult], ratio: float, marks: dict[str, str]
) -> list[list[str]]:
    rows = [["Type", "CAD Mark", "Size", "Top", "Bottom", "Side", "Stirrups", "No.", "Beams", "Max ratio", "Status", "Steel (t)", "t/m³"]]
    for group in groups:
        first = group.beams[0]
        q = total(beam_quantities(b, ratio) for b in group.beams)
        by_story: dict[str, list[str]] = {}
        for beam in group.beams:
            by_story.setdefault(beam.story, []).append(beam.label)
        width, depth = web_size(first)
        rows.append([
            group.name,
            marks.get(first.id, "-"),
            f"{width} x {depth}",
            bars_text(first, "top"),
            bars_text(first, "bot"),
            side_text(first),
            stirrups_text(first),
            str(len(group.beams)),
            "; ".join(f"{story}: {', '.join(labels)}" for story, labels in by_story.items()),
            f"{max(results[b.id].max_utilization for b in group.beams):.2f}",
            max((results[b.id].status for b in group.beams), key=STATUS_ORDER.__getitem__),
            f"{q.steel_t:.3f}",
            f"{q.ratio_t_m3:.3f}",
        ])
    return rows


class ReportGenerator:
    def generate(
        self,
        data: ProjectData,
        beams: list[BeamModel],
        results: dict[str, BeamResult],
        out_dir: Path,
        pdf: bool = True,
        governing_only: bool = False,
    ) -> Path:
        """governing_only: calculations for the most stressed beam of each group."""
        self.ratio = data.settings.ratios
        self.marks = schedule(data.beams, data.types)[1]  # as in the drawing, also when only some beams are reported
        groups = group_beams(beams)
        doc = Document()
        self._page_setup(doc, data.meta)
        self._cover(doc, data)
        self._summary(doc, beams, results)
        doc.add_heading("Beam types", level=1)
        doc.add_paragraph("Beams with the same section and bars are grouped. Bars: through + (extra at left / middle / right).").paragraph_format.keep_with_next = True
        rows = group_rows(groups, results, self.ratio, self.marks)
        _table(doc, [r[:11] for r in rows], [1.4, 1.2, 1.7, 2.4, 2.0, 1.1, 2.1, 0.9, 2.7, 1.1, 1.4])
        self._quantities(doc, beams)
        self._laps(doc, beams)

        shown = beams
        if governing_only:
            chosen = {max(g.beams, key=lambda b: results[b.id].max_utilization).id for g in groups}
            shown = [b for b in beams if b.id in chosen]
        img_dir = out_dir / "report_images"
        img_dir.mkdir(exist_ok=True)
        for number, beam in enumerate(shown, start=1):
            self._beam(doc, data, beam, results[beam.id], img_dir, number)

        out_docx = out_dir / "RC_Beam_Calculation_Note.docx"
        doc.save(out_docx)
        if pdf:
            self._try_export_pdf(out_docx)
        return out_docx

    # ---- front pages ---------------------------------------------------------
    @staticmethod
    def _page_setup(doc: Document, meta: ProjectMeta) -> None:
        normal = doc.styles["Normal"]
        normal.font.name, normal.font.size = "Calibri", Pt(10.5)
        normal.paragraph_format.space_after = Pt(4)
        for name in ("Title", "Heading 1", "Heading 2", "Heading 3"):
            style = doc.styles[name]
            style.font.name = "Calibri"
            style.font.color.rgb = RGBColor.from_string(ACCENT)
            style.element.rPr.rFonts.attrib.clear()
            for key in ("w:ascii", "w:hAnsi", "w:cs"):
                style.element.rPr.rFonts.set(qn(key), "Calibri")
        section = doc.sections[0]
        section.page_width, section.page_height = Cm(21), Cm(29.7)
        section.left_margin = section.right_margin = Cm(1.8)
        section.top_margin = section.bottom_margin = Cm(1.8)
        header = section.header.paragraphs[0]
        text = " - ".join(x for x in (meta.structure_title or meta.project_title, meta.project_number) if x)
        run = header.add_run(text)
        run.font.size = Pt(8)
        footer = section.footer.paragraphs[0]
        footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
        footer.add_run("Page ").font.size = Pt(8)
        _field(footer, "PAGE")
        footer.add_run(" of ").font.size = Pt(8)
        _field(footer, "NUMPAGES")

    @staticmethod
    def _cover(doc: Document, data: ProjectData) -> None:
        meta, s = data.meta, data.settings
        doc.add_heading(meta.project_title, level=0)
        for label, value in (
            ("Project number", meta.project_number),
            ("Client", meta.client),
            ("Consultant", meta.consultant),
            ("Contractor", meta.contractor),
            ("Structure", meta.structure_title),
            ("Engineer", meta.engineer),
            ("Checker", meta.checker),
            ("Date", meta.date_iso),
            ("Company", meta.company),
        ):
            if value:
                paragraph = doc.add_paragraph()
                paragraph.add_run(f"{label}: ").bold = True
                paragraph.add_run(value)
        doc.add_heading("Design basis", level=1)
        lines = [
            f"Code: {meta.code_basis}, SI units.",
            "Factored forces are taken from ETABS"
            + (f" for these combinations: {', '.join(data.combos)}." if data.combos else "."),
            f"Clear cover: top {s.cover_top_mm:.0f}, bottom {s.cover_bot_mm:.0f}, side {s.cover_side_mm:.0f} mm. "
            f"Maximum aggregate size {s.aggregate_mm:.0f} mm.",
            f"Each beam is checked in three zones; Left is the ETABS I-end. Extra top bars cover {s.end_zone_ratio:.2f} of the "
            f"clear span at each support, extra bottom bars stop {s.bottom_zone_ratio:.3f} of it from the supports, and the "
            f"stirrups for the span ends cover {s.stirrup_zone_ratio:.2f} of it.",
            "Bars cover the moments up to the larger of h and 12 bar diameters past their zone (9.7.3.3).",
            "Strain in the concrete at failure is 0.003 and Es = 200 000 MPa. "
            + ("Compression steel is counted only where the section needs it and the stirrups meet 9.7.6.4."
               if s.use_compression_steel else "Compression steel is ignored."),
            "φ = 0.90 for tension-controlled flexure, 0.75 for shear and torsion.",
            NOT_COVERED,
        ]
        for line in lines:
            doc.add_paragraph(line, style="List Bullet").paragraph_format.space_after = Pt(1)

    def _summary(self, doc: Document, beams: list[BeamModel], results: dict[str, BeamResult]) -> None:
        doc.add_heading("Summary", level=1)
        rows = [["Story", "Beam", "Type", "Size", "Mu+", "Mu-", "Vu", "Tu", "Max ratio", "Steel (t)", "t/m³", "Status"]]
        for beam in beams:
            r, d, q = results[beam.id], beam.demands, beam_quantities(beam, self.ratio)
            width, depth = web_size(beam)
            rows.append([
                beam.story, beam.label, beam.beam_type or "-", f"{width} x {depth}", f"{d.mu_pos_kN_m:.0f}",
                f"{d.mu_neg_kN_m:.0f}", f"{d.vu_kN:.0f}", f"{d.tu_kN_m:.1f}", f"{r.max_utilization:.2f}",
                f"{q.steel_t:.3f}", f"{q.ratio_t_m3:.3f}", r.status,
            ])
        _table(doc, rows, [1.9, 1.3, 1.3, 1.8, 1.2, 1.2, 1.2, 1.2, 1.2, 1.5, 1.5, 1.7])
        doc.add_paragraph("Moments in kN.m and shear in kN, factored, largest along the beam.")

    def _quantities(self, doc: Document, beams: list[BeamModel]) -> None:
        doc.add_heading("Net quantities", level=1)
        _table(doc, quantity_rows(beams, self.ratio), last_bold=True)
        doc.add_paragraph(
            "Concrete is the web over the full beam depth between support faces. Steel includes stirrup hooks. "
            "Laps and end anchorage beyond the support centre are not included."
        )

    @staticmethod
    def _laps(doc: Document, beams: list[BeamModel]) -> None:
        doc.add_heading("Development and lap lengths", level=1)
        dias = sorted({
            d for b in beams for z in b.zones for face in ("top", "bot") for n, d in z.reinforcement.bars(face) if n
        })
        shown: dict[tuple, BeamModel] = {}
        for beam in beams:
            m = beam.materials
            shown.setdefault((m.fc_mpa, m.fy_mpa, m.lambda_c), beam)
        for (fc, fy, _), beam in shown.items():
            doc.add_paragraph(f"f'c = {fc:.0f} MPa, fy = {fy:.0f} MPa. Lengths in mm.").paragraph_format.keep_with_next = True
            _table(doc, lap_rows(dias, beam.materials))
        doc.add_paragraph(
            "Straight bars in tension, ACI 25.4.2.3, for clear spacing and cover of at least one bar diameter. Laps are "
            "class B, 1.3 ld (25.5.2.1). Top bars have more than 300 mm of concrete below them. The last columns compare "
            "with the lap of the standard detail."
        )

    # ---- one beam --------------------------------------------------------------
    def _beam(self, doc, data: ProjectData, beam: BeamModel, result: BeamResult, img_dir: Path, number: int) -> None:
        doc.add_page_break()
        heading = doc.add_heading(f"{beam.story} - Beam {beam.label}", level=1)
        run = heading.add_run(f"   {result.status}")
        run.font.color.rgb = RGBColor.from_string(STATUS_RGB[result.status])
        g, m, q = beam.geometry, beam.materials, beam_quantities(beam, self.ratio)
        width, depth = web_size(beam)
        flange = f", flange {g.b_mm:.0f} x {g.hf_mm:.0f} mm" if g.shape != "RECT" else ""
        doc.add_paragraph(
            f"{'Type ' + beam.beam_type + ', ' if beam.beam_type else ''}CAD mark {self.marks.get(beam.id, '-')}, section {width} x {depth} mm{flange} "
            f"({beam.section_name}), clear span {beam.clear_span_m:.2f} m, {beam.support.lower()}. "
            f"f'c = {m.fc_mpa:.0f}, fy = {m.fy_mpa:.0f}, fyt = {m.fyt_mpa:.0f} MPa. "
            f"Concrete {q.concrete_m3:.2f} m³, steel {q.steel_t:.3f} t ({q.ratio_t_m3:.3f} t/m³). Unique name {beam.id}."
        )
        zones = [(z, z.reinforcement, result.zones[z.name]) for z in beam.zones]
        rows = [["Needed / capacity (ratio)", *(z.name for z, _, _ in zones)]]
        for label, text in (
            ("Top bars", lambda z, r, c: zone_bars_text(beam, z, "top")),
            ("Bottom bars", lambda z, r, c: zone_bars_text(beam, z, "bot")),
            ("Side bars", lambda z, r, c: f"{r.side_bar_count}Ø{r.side_bar_dia_mm}" if r.side_bar_count else "-"),
            ("Stirrups", lambda z, r, c: f"{r.stirrup_legs}L Ø{r.stirrup_dia_mm} @ {r.stirrup_spacing_mm:.0f}"),
        ):
            rows.append([label, *(text(*zone) for zone in zones)])
        lines = [check_lines(z, c) for z, _, c in zones]
        for i, line in enumerate(lines[0]):
            rows.append([f"{line.name} ({line.unit})", *(f"{x[i].text}  ({x[i].ratio:.2f})" for x in lines)])
        rows.append(["Status", *(c.status for _, _, c in zones)])
        _table(doc, rows, [4.6, 4.2, 4.2, 4.2])

        if result.deflection:
            x = result.deflection
            doc.add_paragraph(
                f"Deflection: live {x.live_mm:.1f} mm (limit {x.live_limit_mm:.1f}), long-term {x.long_term_mm:.1f} mm "
                f"(limit L/{x.long_limit} = {x.long_limit_mm:.1f})."
            )
        elif result.min_depth_mm:
            ok = g.h_mm >= result.min_depth_mm - 0.5
            doc.add_paragraph(
                f"Deflection: h = {g.h_mm:.0f} mm, least depth without a deflection calculation "
                f"{result.min_depth_mm:.0f} mm (Table 9.3.1.1): {'OK' if ok else 'calculate the deflection'}."
            )
        for text in result.warnings + beam.notes + [beam.design_note]:
            if text:
                doc.add_paragraph(text, style="List Bullet")
        path = section_sketch(beam, data.settings.aggregate_mm, img_dir / f"{number:04d}_section.png")
        doc.add_picture(str(path), width=Cm(14))
        doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
        diagram = demand_diagram(beam, result, bar_limits(beam, self.ratio), img_dir / f"{number:04d}_forces.png")
        if diagram:
            doc.add_picture(str(diagram), width=Cm(14))
            doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER

        doc.add_heading(f"Calculations, beam {beam.label}", level=2)
        doc.add_paragraph("Each check is shown for the zone where it governs. The table above gives the other zones.").paragraph_format.keep_with_next = True
        for section in build_note(beam, result):
            self._equations(doc, section)

    @staticmethod
    def _equations(doc: Document, section: NoteSection) -> None:
        heading = doc.add_heading(section.title, level=3)
        heading.paragraph_format.keep_with_next = True
        table = doc.add_table(rows=0, cols=3)
        for number, step in enumerate(section.steps):
            row = table.add_row()
            row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
            paragraph = row.cells[0].paragraphs[0]
            paragraph.paragraph_format.space_before = paragraph.paragraph_format.space_after = Pt(3)
            paragraph.paragraph_format.keep_with_next = number < 2
            paragraph._p.append(parse_xml(to_omml(step.equation)))
            if step.ok is not None:
                _write(row.cells[1], "OK" if step.ok else "NOT OK")
                for cell in row.cells:
                    _shade(cell, "EAF5EE" if step.ok else "FBE3E3")
            _write(row.cells[2], f"ACI {step.clause}" if step.clause else "", color="777777", size=8)
        _set_widths(table, [13.3, 1.6, 2.5])
        if section.remark:
            doc.add_paragraph(section.remark).runs[0].font.size = Pt(8.5)

    @staticmethod
    def _try_export_pdf(docx_path: Path) -> None:
        try:
            from docx2pdf import convert

            convert(str(docx_path), str(docx_path.with_suffix(".pdf")))
        except Exception as exc:
            logger.warning("PDF conversion unavailable: %s", exc)
