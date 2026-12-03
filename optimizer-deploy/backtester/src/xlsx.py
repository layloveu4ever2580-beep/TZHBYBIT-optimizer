"""A small .xlsx writer using only the standard library (an xlsx file is a zip of XML parts).

A sheet is a dict: name, rows, widths (optional), freeze_row (optional), filter_row (optional).
A cell is None (blank), a number, a string, or a dict with these keys:
  d: a date, as "wall clock" epoch ms (the calendar digits to show, encoded as if they were UTC)
  f: a formula such as "SUM(B2:N2)"
  v: a value
  s: a style, one of STYLE
"""
import io
import math
import re
import zipfile
from xml.sax.saxutils import escape

STYLE = {"PLAIN": 0, "HEAD": 1, "DATE": 2, "NUM2": 3, "PRICE": 4, "BOLD": 5, "TITLE": 6, "MONTH": 7}
DAY_MS = 86_400_000
_BAD_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def col_name(index):
    """0 gives A, 25 gives Z, 26 gives AA."""
    n, out = index + 1, ""
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out = chr(65 + rem) + out
    return out


def serial_date(wall_ms):
    """Excel counts days from 1899-12-30."""
    return wall_ms / DAY_MS + 25569


def _esc(text):
    return escape(_BAD_XML.sub("", str(text)), {'"': "&quot;", "'": "&apos;"})


def _num(v):
    return repr(float(v)) if isinstance(v, float) else str(v)


def _cell(ref, cell):
    if cell is None or cell == "":
        return ""
    style = None
    value = cell
    if isinstance(cell, dict):
        style = cell.get("s")
        if cell.get("d") is not None:
            s = STYLE["DATE"] if style is None else style
            return f'<c r="{ref}" s="{s}"><v>{serial_date(cell["d"])!r}</v></c>'
        if cell.get("f"):
            attr = "" if style is None else f' s="{style}"'
            return f'<c r="{ref}"{attr}><f>{_esc(cell["f"])}</f></c>'
        value = cell.get("v")
        if value is None or value == "":
            return ""
    attr = f' r="{ref}"' + ("" if style is None else f' s="{style}"')
    if isinstance(value, bool):
        value = "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return f"<c{attr}><v>{_num(value)}</v></c>"
    if isinstance(value, float):
        return ""
    return f'<c{attr} t="inlineStr"><is><t xml:space="preserve">{_esc(value)}</t></is></c>'


def _sheet_xml(sheet):
    rows = sheet.get("rows", [])
    body = []
    for r, row in enumerate(rows):
        cells = "".join(_cell(f"{col_name(c)}{r + 1}", cell) for c, cell in enumerate(row or []))
        body.append(f'<row r="{r + 1}">{cells}</row>')
    cols = ""
    if sheet.get("widths"):
        cols = "<cols>" + "".join(
            f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>'
            for i, w in enumerate(sheet["widths"])) + "</cols>"
    fr = sheet.get("freeze_row")
    view = (f'<sheetView workbookViewId="0"><pane ySplit="{fr}" topLeftCell="A{fr + 1}" '
            f'activePane="bottomLeft" state="frozen"/></sheetView>') if fr else '<sheetView workbookViewId="0"/>'
    widest = max((len(r or []) for r in rows), default=0)
    ff = sheet.get("filter_row")
    flt = (f'<autoFilter ref="A{ff}:{col_name(widest - 1)}{len(rows)}"/>'
           if ff and len(rows) > ff and widest else "")
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f"<sheetViews>{view}</sheetViews>{cols}<sheetData>{''.join(body)}</sheetData>{flt}</worksheet>")


STYLES_XML = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    '<numFmts count="3">'
    '<numFmt numFmtId="164" formatCode="dd/mm/yyyy\\ hh:mm"/>'
    '<numFmt numFmtId="165" formatCode="0.00########"/>'
    '<numFmt numFmtId="166" formatCode="mmm-yy"/>'
    '</numFmts>'
    '<fonts count="3">'
    '<font><sz val="11"/><name val="Calibri"/></font>'
    '<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>'
    '<font><b/><sz val="12"/><name val="Calibri"/></font>'
    '</fonts>'
    '<fills count="3">'
    '<fill><patternFill patternType="none"/></fill>'
    '<fill><patternFill patternType="gray125"/></fill>'
    '<fill><patternFill patternType="solid"><fgColor rgb="FFEF8FB4"/><bgColor indexed="64"/></patternFill></fill>'
    '</fills>'
    '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    '<cellXfs count="8">'
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
    '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1">'
    '<alignment horizontal="center" wrapText="1"/></xf>'
    '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
    '<xf numFmtId="2" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
    '<xf numFmtId="165" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
    '<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
    '<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
    '<xf numFmtId="166" fontId="1" fillId="2" borderId="0" xfId="0" applyNumberFormat="1" applyFont="1" '
    'applyFill="1" applyAlignment="1"><alignment horizontal="center"/></xf>'
    '</cellXfs>'
    '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
    '</styleSheet>'
)

_XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'


def build(sheets):
    """The bytes of an .xlsx file holding these sheets."""
    names = [re.sub(r"[\\/?*\[\]:]", "-", (s.get("name") or f"Sheet{i + 1}")[:31]) for i, s in enumerate(sheets)]
    workbook = (_XML + '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                + "".join(f'<sheet name="{_esc(n)}" sheetId="{i + 1}" r:id="rId{i + 1}"/>'
                          for i, n in enumerate(names)) + "</sheets></workbook>")
    rels = (_XML + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/'
                      f'2006/relationships/worksheet" Target="worksheets/sheet{i + 1}.xml"/>'
                      for i in range(len(sheets)))
            + f'<Relationship Id="rId{len(sheets) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/'
              f'2006/relationships/styles" Target="styles.xml"/></Relationships>')
    types = (_XML + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
             '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
             '<Default Extension="xml" ContentType="application/xml"/>'
             '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.'
             'spreadsheetml.sheet.main+xml"/>'
             + "".join(f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" ContentType="application/'
                       f'vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                       for i in range(len(sheets)))
             + '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.'
               'spreadsheetml.styles+xml"/></Types>')
    root_rels = (_XML + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                 '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                 'relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", types)
        z.writestr("_rels/.rels", root_rels)
        z.writestr("xl/workbook.xml", workbook)
        z.writestr("xl/_rels/workbook.xml.rels", rels)
        z.writestr("xl/styles.xml", STYLES_XML)
        for i, s in enumerate(sheets):
            z.writestr(f"xl/worksheets/sheet{i + 1}.xml", _sheet_xml(s))
    return buf.getvalue()
