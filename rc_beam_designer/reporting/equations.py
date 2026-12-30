"""Small LaTeX subset turned into Word equations (OMML) and into HTML.

Understands \\frac{a}{b}, \\sqrt{a}, \\text{words}, x_{sub} and x^{sup}.
"""

from __future__ import annotations

from dataclasses import dataclass
from html import escape

NS = (
    'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math" '
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
)


@dataclass
class Text:
    value: str
    upright: bool = False


@dataclass
class Frac:
    top: list
    bottom: list


@dataclass
class Sqrt:
    inside: list


@dataclass
class Script:
    base: Text
    sub: list | None = None
    sup: list | None = None


def parse(source: str) -> list:
    nodes, end = _parse(source, 0)
    if end != len(source):
        raise ValueError(f"Unbalanced braces in equation: {source}")
    return nodes


def _group(s: str, i: int) -> tuple[list, int]:
    if s[i] != "{":
        return [Text(s[i])], i + 1
    nodes, i = _parse(s, i + 1)
    if i >= len(s) or s[i] != "}":
        raise ValueError(f"Missing closing brace in equation: {s}")
    return nodes, i + 1


def _parse(s: str, i: int) -> tuple[list, int]:
    nodes: list = []

    def literal(char: str) -> None:
        if nodes and isinstance(nodes[-1], Text) and not nodes[-1].upright:
            nodes[-1].value += char
        else:
            nodes.append(Text(char))

    while i < len(s) and s[i] != "}":
        if s.startswith("\\frac", i):
            top, i = _group(s, i + 5)
            bottom, i = _group(s, i)
            nodes.append(Frac(top, bottom))
        elif s.startswith("\\sqrt", i):
            inside, i = _group(s, i + 5)
            nodes.append(Sqrt(inside))
        elif s.startswith("\\text{", i):
            end = s.index("}", i)
            nodes.append(Text(s[i + 6:end], upright=True))
            i = end + 1
        elif s[i] in "_^":
            kind = "sub" if s[i] == "_" else "sup"
            value, i = _group(s, i + 1)
            last = nodes[-1]
            if not isinstance(last, Script):
                # The script belongs to the last symbol only, with its prime if it has one.
                size = 2 if last.value.endswith("'") else 1
                base = Text(last.value[-size:])
                last.value = last.value[:-size]
                if not last.value:
                    nodes.pop()
                last = Script(base)
                nodes.append(last)
            setattr(last, kind, value)
        else:
            literal(s[i])
            i += 1
    return nodes, i


def _minus(node: Text) -> str:
    return node.value if node.upright else node.value.replace("-", "−")


def _spaced(node: Text) -> str:
    """Word spaces its own operators; HTML needs help."""
    if node.upright:
        return node.value
    text = _minus(node)
    for sign in "=≤≥<>":
        text = text.replace(sign, f"  {sign}  ")
    for sign in "×+−":
        text = text.replace(sign, f" {sign} ")
    return text


# ---- Word ------------------------------------------------------------------
def _run(node: Text, size: int) -> str:
    if node.upright:
        style = "<m:rPr><m:nor/></m:rPr>"  # words and units, not variables
    elif not any(c.isalpha() for c in node.value):
        style = '<m:rPr><m:sty m:val="p"/></m:rPr>'
    else:
        style = ""
    fonts = f'<w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math"/><w:sz w:val="{size}"/></w:rPr>'
    return f'<m:r>{style}{fonts}<m:t xml:space="preserve">{escape(_minus(node))}</m:t></m:r>'


def _omml(nodes: list, size: int) -> str:
    out = []
    for n in nodes:
        if isinstance(n, Text):
            out.append(_run(n, size))
        elif isinstance(n, Frac):
            out.append(f"<m:f><m:num>{_omml(n.top, size)}</m:num><m:den>{_omml(n.bottom, size)}</m:den></m:f>")
        elif isinstance(n, Sqrt):
            out.append(
                f'<m:rad><m:radPr><m:degHide m:val="1"/></m:radPr><m:deg/><m:e>{_omml(n.inside, size)}</m:e></m:rad>'
            )
        else:
            base = f"<m:e>{_run(n.base, size)}</m:e>"
            sub = f"<m:sub>{_omml(n.sub, size)}</m:sub>" if n.sub else ""
            sup = f"<m:sup>{_omml(n.sup, size)}</m:sup>" if n.sup else ""
            tag = "sSubSup" if sub and sup else "sSub" if sub else "sSup"
            out.append(f"<m:{tag}>{base}{sub}{sup}</m:{tag}>")
    return "".join(out)


def to_omml(source: str, size_pt: float = 9.5) -> str:
    return f"<m:oMath {NS}>{_omml(parse(source), round(size_pt * 2))}</m:oMath>"


# ---- HTML --------------------------------------------------------------------
def _simple(nodes: list) -> bool:
    return len(nodes) == 1 and not (isinstance(nodes[0], Text) and any(c in nodes[0].value for c in "+-−×·/ "))


def _html(nodes: list) -> str:
    out = []
    for n in nodes:
        if isinstance(n, Text):
            out.append(escape(_spaced(n), quote=False))
        elif isinstance(n, Frac):
            top, bottom = (_html(p) if _simple(p) else f"({_html(p)})" for p in (n.top, n.bottom))
            out.append(f"{top} / {bottom}")
        elif isinstance(n, Sqrt):
            out.append(f"√{_html(n.inside)}" if _simple(n.inside) else f"√({_html(n.inside)})")
        else:
            out.append(escape(n.base.value, quote=False))
            if n.sub:
                out.append(f"<sub>{_html(n.sub)}</sub>")
            if n.sup:
                out.append(f"<sup>{_html(n.sup)}</sup>")
    return "".join(out)


def to_html(source: str) -> str:
    return _html(parse(source))
