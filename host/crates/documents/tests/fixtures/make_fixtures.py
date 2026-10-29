"""Write misure.xlsx (shared strings, numbers, a formula with its cached value, a date) and
analisi.ipynb by hand, so the fixtures need no third-party module."""
import json
import sys
import zipfile
from pathlib import Path

HERE = Path(sys.argv[1])
NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
files = {
    '[Content_Types].xml': (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        '</Types>'),
    '_rels/.rels': (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>'),
    'xl/workbook.xml': (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="{NS}" xmlns:r="{REL}">'
        '<sheets><sheet name="Misure" sheetId="1" r:id="rId1"/><sheet name="Taratura" sheetId="2" r:id="rId2"/></sheets></workbook>'),
    'xl/_rels/workbook.xml.rels': (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/>'
        '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>'
        '<Relationship Id="rId4" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        '</Relationships>'),
    'xl/styles.xml': (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="{NS}">'
        '<cellXfs count="2"><xf numFmtId="0"/><xf numFmtId="14" applyNumberFormat="1"/></cellXfs></styleSheet>'),
    'xl/sharedStrings.xml': (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><sst xmlns="{NS}" count="5" uniqueCount="5">'
        '<si><t>Data</t></si><si><t>Sensore</t></si><si><t>Temperatura</t></si><si><t>Guadagno</t></si>'
        '<si><t>Offset &amp; deriva</t></si></sst>'),
    'xl/worksheets/sheet1.xml': (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="{NS}"><sheetData>'
        '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c><c r="C1" t="s"><v>2</v></c></row>'
        '<row r="2"><c r="A2" s="1"><v>46324</v></c><c r="B2"><v>1</v></c><c r="C2"><v>21.5</v></c></row>'
        '<row r="3"><c r="A3" s="1"><v>46325</v></c><c r="B3"><v>2</v></c><c r="C3"><v>-3.25</v></c></row>'
        '<row r="4"><c r="C4"><f>AVERAGE(C2:C3)</f><v>9.125</v></c></row>'
        '</sheetData></worksheet>'),
    'xl/worksheets/sheet2.xml': (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="{NS}"><sheetData>'
        '<row r="1"><c r="A1" t="s"><v>3</v></c><c r="B1"><v>1.0125</v></c></row>'
        '<row r="2"><c r="A2" t="s"><v>4</v></c><c r="B2"><v>0.37</v></c></row>'
        '</sheetData></worksheet>'),
}
with zipfile.ZipFile(HERE / 'misure.xlsx', 'w', zipfile.ZIP_DEFLATED) as z:
    for name, text in files.items():
        z.writestr(zipfile.ZipInfo(name, (2026, 10, 29, 0, 0, 0)), text)

notebook = {
    'nbformat': 4, 'nbformat_minor': 5, 'metadata': {},
    'cells': [
        {'cell_type': 'markdown', 'metadata': {}, 'source': ['# Training run\n', 'Small MLP on the sensor data.']},
        {'cell_type': 'code', 'metadata': {}, 'execution_count': 1, 'source': 'epochs = 12\nprint(epochs * 2)',
         'outputs': [{'output_type': 'stream', 'name': 'stdout', 'text': ['24\n']}]},
        {'cell_type': 'code', 'metadata': {}, 'execution_count': 2, 'source': ['accuracy'],
         'outputs': [{'output_type': 'execute_result', 'execution_count': 2, 'metadata': {},
                      'data': {'text/plain': ['0.914'], 'image/png': 'iVBORw0KGgo='}}]},
        {'cell_type': 'code', 'metadata': {}, 'execution_count': 3, 'source': '1/0',
         'outputs': [{'output_type': 'error', 'ename': 'ZeroDivisionError', 'evalue': 'division by zero',
                      'traceback': ['\x1b[0;31mZeroDivisionError\x1b[0m']}]},
    ],
}
(HERE / 'analisi.ipynb').write_text(json.dumps(notebook, indent=1) + '\n', encoding='utf-8')
