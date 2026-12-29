"""Bounded, single-sheet import. No formulas, resolution of URLs or filesystem extraction."""
from io import BytesIO
from textwrap import wrap
from xml.sax.saxutils import escape
from xml.etree import ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED
import re

MAIN="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE="http://schemas.openxmlformats.org/package/2006/relationships"
MIME="application/vnd.openxmlformats-officedocument.spreadsheetml."
T="{"+MAIN+"}"


def excel(rows, *, sheet_name="TeamFund"):
    buf=BytesIO()
    with ZipFile(buf,"w",ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",f"""<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="xml" ContentType="application/xml"/>
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Override PartName="/xl/workbook.xml" ContentType="{MIME}sheet.main+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{MIME}worksheet+xml"/>
<Override PartName="/xl/styles.xml" ContentType="{MIME}styles+xml"/></Types>""")
        z.writestr("_rels/.rels",f'<Relationships xmlns="{PACKAGE}"><Relationship Id="r1" Type="{REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/_rels/workbook.xml.rels",f'<Relationships xmlns="{PACKAGE}"><Relationship Id="r1" Type="{REL}/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="r2" Type="{REL}/styles" Target="styles.xml"/></Relationships>')
        z.writestr("xl/workbook.xml",f'<workbook xmlns="{MAIN}" xmlns:r="{REL}"><sheets><sheet name="{escape(sheet_name)}" sheetId="1" r:id="r1"/></sheets></workbook>')
        z.writestr("xl/styles.xml",f"""<styleSheet xmlns="{MAIN}"><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><color rgb="FFFFFFFF"/></font></fonts>
<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF095449"/></patternFill></fill></fills>
<borders count="1"><border/></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFill="1" applyFont="1"/></cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>""")
        sheet=[f'<worksheet xmlns="{MAIN}"><sheetViews><sheetView workbookViewId="0"><pane xSplit="1" ySplit="1" topLeftCell="B2" state="frozen"/></sheetView></sheetViews><cols><col min="1" max="26" width="26" customWidth="1"/></cols><sheetData>']
        for n,row in enumerate(rows,1):
            sheet.append(f'<row r="{n}">')
            for i,value in enumerate(row):
                addr=f'{chr(65+i)}{n}'
                if type(value) is int and abs(value)<10**15:
                    sheet.append(f'<c r="{addr}"><v>{value}</v></c>')
                else:
                    text=escape(str(value))
                    sheet.append(f'<c r="{addr}" t="inlineStr" s="{int(n==1)}"><is><t xml:space="preserve">{text}</t></is></c>')
            sheet.append('</row>')
        sheet.append('</sheetData></worksheet>')
        z.writestr("xl/worksheets/sheet1.xml","".join(sheet))
    return buf.getvalue()


def read_book(raw, *, width=8):
    columns="ABCDEFGHIJKLMNOPQRSTUVWXYZ"[:width]
    if len(raw)>512000 or not raw.startswith(b"PK"):
        raise ValueError
    with ZipFile(BytesIO(raw)) as z:
        names=z.namelist()
        if len(names)>40 or len(set(names))!=len(names) or sum(x.file_size for x in z.infolist())>2500000:
            raise ValueError
        documents={}
        for f in z.infolist():
            name=f.filename
            if (not name.endswith((".xml",".rels")) or ".." in name or name.startswith("/")
                    or f.compress_type not in (ZIP_STORED,ZIP_DEFLATED) or f.flag_bits&1
                    or "externalLinks" in name or "embedding" in name):
                raise ValueError
            xml=z.read(f).decode("utf-8-sig")
            if "<!" in xml or "\0" in xml or "macroEnabled" in xml or "TargetMode=" in xml:
                raise ValueError
            documents[name]=ET.fromstring(xml)
        if any(node.get("TargetMode","").lower()=="external" for name,root in documents.items()
               if name.endswith(".rels") for node in root):
            raise ValueError
        if len(documents["xl/workbook.xml"].findall(".//"+T+"sheet"))!=1:
            raise ValueError
        shared=["".join(x.text or "" for x in item.iter(T+"t"))
                for item in documents.get("xl/sharedStrings.xml",[])]
        sheet=documents["xl/worksheets/sheet1.xml"]
        if any(n.tag.rsplit("}",1)[-1] in {"f","formula","oleObject","hyperlink"} for n in sheet.iter()) or sheet.find(".//"+T+"f") is not None or sheet.find(".//"+T+"hyperlinks") is not None:
            raise ValueError
        rows=[]
        for row in sheet.find(T+"sheetData"):
            if len(rows)>300 or row.get("hidden") in ("true","1"):
                raise ValueError
            values={}
            for cell in row:
                pos=cell.get("r","")
                if not re.fullmatch(f"[{columns}][0-9]+",pos) or pos[0] in values:
                    raise ValueError
                val=cell.findtext(T+"v","")
                kind=cell.get("t","n")
                if kind=="inlineStr":
                    val="".join(t.text or "" for t in cell.iter(T+"t"))
                elif kind=="s" and val.isdecimal():
                    val=shared[int(val)]
                elif kind!="n":
                    raise ValueError
                if len(val)>180 or not val.isprintable():
                    raise ValueError
                values[pos[0]]=val.strip()
            if any(values.values()):
                rows.append([values.get(k,"") for k in columns])
    return rows


def pdf(title,rows):
    """Paginated printable statements with repeated heading and explicit units."""
    lines=[]
    for row in rows[1:]:
        lines.extend(wrap("  |  ".join(map(str,row)),148,subsequent_indent="    ") or ["-"])
    if not lines:
        lines=["No records for this period."]
    objects=[b"",b"",b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>"]
    pages=[]
    for start in range(0,len(lines),35):
        number=len(objects)+1
        pages.append(f"{number} 0 R")
        content=["0.03 0.28 0.24 rg 0 532 842 63 re f","BT /F1 14 Tf 1 1 1 rg 24 556 Td"]
        for i,line in enumerate([f"TeamFund   /   {title}   /   {len(pages)}", " | ".join(rows[0])]+lines[start:start+35]):
            if i==1:
                content.append("0.05 0.22 0.21 rg /F1 8 Tf 0 -43 Td")
            elif i>1:
                content.append("0 -13 Td")
            content.append("<"+line.encode("cp1252","replace").hex()+"> Tj")
        data=("\n".join(content)+"\nET\n").encode()
        objects.extend([f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 842 595] /Resources << /Font << /F1 3 0 R >> >> /Contents {number+1} 0 R >>".encode(),
                        f"<< /Length {len(data)} >>\nstream\n".encode()+data+b"endstream"])
    objects[0]=b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1]=f"<< /Type /Pages /Count {len(pages)} /Kids [{' '.join(pages)}] >>".encode()
    data=bytearray(b"%PDF-1.4\n")
    offsets=[]
    for i,obj in enumerate(objects,1):
        offsets.append(len(data))
        data+=f"{i} 0 obj\n".encode()+obj+b"\nendobj\n"
    pointer=len(data)
    data+=f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        data+=f"{offset:010d} 00000 n \n".encode()
    data+=f"trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{pointer}\n%%EOF\n".encode()
    return bytes(data)
