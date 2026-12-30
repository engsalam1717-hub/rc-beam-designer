from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from rc_beam_designer.design.quantities import beam_quantities
from rc_beam_designer.design.types import group_beams
from rc_beam_designer.models.beam import BeamModel, BeamResult, zone_bars_text
from rc_beam_designer.reporting.report_generator import group_rows, quantity_rows


def _beam_rows(beams: list[BeamModel], results: dict[str, BeamResult], ratio: float, marks: dict[str, str]) -> list[dict[str, Any]]:
    rows = []
    for b in beams:
        r, q = results[b.id], beam_quantities(b, ratio)
        row: dict[str, Any] = {
            "Story": b.story,
            "Beam": b.label,
            "Unique Name": b.id,
            "Type": b.beam_type,
            "CAD Mark": marks.get(b.id, ""),
            "Section": b.section_name,
            "Length (m)": round(b.length_m, 3),
            "Clear Span (m)": round(b.clear_span_m, 3),
            "Support": b.support,
            "b (mm)": round(b.geometry.bw_mm),
            "h (mm)": round(b.geometry.h_mm),
            "Min h (mm)": round(r.min_depth_mm),
            "Mu+ (kN.m)": round(b.demands.mu_pos_kN_m, 2),
            "Mu- (kN.m)": round(b.demands.mu_neg_kN_m, 2),
            "Vu (kN)": round(b.demands.vu_kN, 2),
            "Tu (kN.m)": round(b.demands.tu_kN_m, 2),
        }
        for z in b.zones:
            s = z.reinforcement
            row[f"{z.name} Top"] = zone_bars_text(b, z, "top")
            row[f"{z.name} Bottom"] = zone_bars_text(b, z, "bot")
            row[f"{z.name} Side"] = f"{s.side_bar_count}Ø{s.side_bar_dia_mm}" if s.side_bar_count else ""
            row[f"{z.name} Stirrups"] = f"{s.stirrup_legs}L Ø{s.stirrup_dia_mm}@{s.stirrup_spacing_mm:.0f}"
        row["Concrete (m³)"] = round(q.concrete_m3, 3)
        row["Steel (t)"] = round(q.steel_t, 4)
        row["Steel (t/m³)"] = round(q.ratio_t_m3, 4)
        x = r.deflection
        row["Live Defl. (mm)"] = round(x.live_mm, 2) if x else ""
        row["Long-term Defl. (mm)"] = round(x.long_term_mm, 2) if x else ""
        row["Long-term Limit (mm)"] = round(x.long_limit_mm, 2) if x else ""
        row["Max Ratio"] = round(r.max_utilization, 3)
        row["Status"] = r.status
        row["Warnings"] = "; ".join(r.warnings)
        rows.append(row)
    return rows


def _number(text: str) -> Any:
    try:
        return float(text)
    except ValueError:
        return text


def export_summary(beams: list[BeamModel], results: dict[str, BeamResult], out_file: str, ratio: float, marks: dict[str, str]) -> Path:
    """Write the summary and return the file really written (CSV if Excel is unavailable)."""
    rows = _beam_rows(beams, results, ratio, marks)
    table = [list(rows[0]), *(list(r.values()) for r in rows)] if rows else [["No beams"]]
    out_path = Path(out_file)
    if out_path.suffix.lower() == ".xlsx":
        try:
            from openpyxl import Workbook
            from openpyxl.styles import Font
        except ImportError:
            out_path = out_path.with_suffix(".csv")  # openpyxl is not installed
        else:
            book = Workbook()
            book.remove(book.active)
            sheets = {"Beams": table}
            if rows:
                sheets["Types"] = group_rows(group_beams(beams), results, ratio, marks)
                sheets["Net Quantities"] = quantity_rows(beams, ratio)
            for name, content in sheets.items():
                sheet = book.create_sheet(name)
                for line in content:
                    # Text tables hold formatted numbers; Beam keeps its own types.
                    sheet.append(line if name == "Beams" else [_number(x) for x in line])
                for cell in sheet[1]:
                    cell.font = Font(bold=True)
                for column in sheet.columns:
                    width = max(len(str(c.value if c.value is not None else "")) for c in column)
                    sheet.column_dimensions[column[0].column_letter].width = min(width + 2, 45)
                sheet.freeze_panes = "D2" if name == "Beams" else "B2"
            book.save(out_path)
            return out_path
    with out_path.open("w", newline="", encoding="utf-8-sig") as f:
        csv.writer(f).writerows(table)
    return out_path
