"""Bounded, local tabular report generation."""
import base64
import csv
import io

def _safe_cell(value):
    if isinstance(value,str) and value.lstrip().startswith(("=","+","-","@","\t","\r")):
        return "'"+value
    return value

def create_report(result,fmt):
    cols=result.get("columns",[]);rows=result.get("rows",[])
    if result.get("status")!="ok" or not cols or len(cols)>50 or len(rows)>5000:return {"status":"unavailable"}
    if fmt=="table":return {"status":"ok","format":"table"}
    if fmt=="csv":
        buf=io.StringIO(newline="");writer=csv.writer(buf)
        writer.writerow([_safe_cell(c) for c in cols])
        writer.writerows([_safe_cell(r.get(c)) for c in cols] for r in rows)
        data=buf.getvalue().encode("utf-8-sig");mime="text/csv"
    elif fmt=="xlsx":
        from openpyxl import Workbook
        wb=Workbook();ws=wb.active;ws.title="Result"
        ws.append([_safe_cell(c) for c in cols])
        for row in rows:ws.append([_safe_cell(row.get(c)) for c in cols])
        ws.freeze_panes="A2";ws.auto_filter.ref=ws.dimensions
        buf=io.BytesIO();wb.save(buf)
        data=buf.getvalue();mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    elif fmt=="pdf":
        try:
            from fpdf import FPDF
            lines=[" | ".join(cols)]+[" | ".join(str(r.get(c,"")) for c in cols) for r in rows]
            for line in lines:line.encode("latin-1")
            pdf=FPDF();pdf.set_auto_page_break(True,margin=15);pdf.add_page();pdf.set_font("Helvetica",size=10)
            for line in lines:pdf.multi_cell(0,5,line,new_x="LMARGIN",new_y="NEXT")
            data=bytes(pdf.output());mime="application/pdf"
        except (ImportError,UnicodeError,ValueError):return {"status":"unsupported_format","format":"pdf"}
    else:return {"status":"unsupported_format"}
    if len(data)>8_000_000:return {"status":"too_large"}
    return {"status":"ok","format":fmt,"filename":"security-report."+fmt,"mime_type":mime,"encoding":"base64","content":base64.b64encode(data).decode("ascii")}
