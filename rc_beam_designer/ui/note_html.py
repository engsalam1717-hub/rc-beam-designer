from __future__ import annotations

from html import escape

from rc_beam_designer.reporting.calc_note import NoteSection
from rc_beam_designer.reporting.equations import to_html
from rc_beam_designer.ui.style import STATUS_COLORS


def note_html(sections: list[NoteSection], notes: list[str]) -> str:
    """The calculation note for the screen, one equation on each line."""
    out = []
    for section in sections:
        out.append(f'<p style="margin:10px 0 2px 0; color:#1F4E9E"><b>{escape(section.title)}</b></p>')
        for step in section.steps:
            mark = ""
            if step.ok is not None:
                word, color = ("OK", STATUS_COLORS["PASS"]) if step.ok else ("NOT OK", STATUS_COLORS["FAIL"])
                mark = f'&nbsp;&nbsp;<b style="color:{color}">{word}</b>'
            clause = f'&nbsp;&nbsp;<span style="color:#7C8794">[ACI {escape(step.clause)}]</span>' if step.clause else ""
            out.append(f'<p style="margin:3px 0 3px 8px">{to_html(step.equation)}{mark}{clause}</p>')
        if section.remark:
            out.append(f'<p style="margin:2px 0 2px 8px; color:#7C8794">{escape(section.remark)}</p>')
    out += [f'<p style="margin-top:8px; color:#7C8794">{escape(n)}</p>' for n in notes]
    return "".join(out)
