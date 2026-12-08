"""One-farm PDF report (ReportLab). English only: ReportLab cannot shape Kannada script, so the Kannada advisory stays in the app
rather than risk an unreadable PDF. Every value carries its evidence label; data gaps are listed, never filled."""
from __future__ import annotations

import io
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def render(adv: dict, history: list[dict]) -> bytes:
    ss = getSampleStyleSheet()
    P = lambda t, st="BodyText": Paragraph(escape(str(t)), ss[st])
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                            title="AGROINTEL-X farm report")
    f = adv["farm"]
    s = [P("AGROINTEL-X Farm Report", "Title"),
         P(f"{f['name']} - {f['crop_type']} - {f['area_ha']:.2f} ha - day {f['days_after_planting']} ({f['stage']})"),
         P(f"Generated {adv['generated_at'][:16].replace('T', ' ')} UTC"), Spacer(1, 6),
         P(adv["headline"]["en"], "Heading2")]
    for key, label in (("why", "What we found"), ("what_to_do", "What to do")):
        s.append(P(label, "Heading3"))
        for item in adv["summary"][key]:
            s.append(P("- " + item["en"]))
    s.append(P("What next", "Heading3")); s.append(P(adv["summary"]["what_next"]["en"]))
    s.append(P("Evidence by topic", "Heading3"))
    rows = [["Topic", "Status", "Evidence", "Confidence"]] + [[c["title"]["en"], c["status"], adv["labels"][c["evidence"]["type"]], c["evidence"]["confidence"]] for c in adv["cards"]]
    t = Table(rows, colWidths=[45 * mm, 30 * mm, 55 * mm, 35 * mm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0B1F33")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                           ("GRID", (0, 0), (-1, -1), .4, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 9)]))
    s.append(t)
    ir = adv["irrigation"]
    if ir["status"] == "ok":
        s += [P("Irrigation estimate (next 7 days)", "Heading3"),
              P(f"Crop water use {ir['etc_mm']} mm (Kc {ir['kc']} x ET0 {ir['et0_mm']} mm); useful rain {ir['effective_rain_mm']} mm; net need {ir['net_need_mm']} mm."
                + (f" About {ir['litres']:,} litres for the field at {int(ir['efficiency'] * 100)}% efficiency." if ir.get("litres") else ""))]
    if history:
        s.append(P("Recent satellite readings", "Heading3"))
        hr = [["Date", "NDVI", "Source", "State"]] + [[h["acquired_at"].strftime("%Y-%m-%d"), f"{h['ndvi_mean']:.2f}" if h["ndvi_mean"] is not None else "-",
                                                      "SYNTHETIC DEMO" if h["source"] == "synthetic" else "Sentinel-2", h["anomaly_state"] or "-"] for h in history]
        t2 = Table(hr, colWidths=[35 * mm, 25 * mm, 50 * mm, 40 * mm]); t2.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .4, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 9)]))
        s.append(t2)
    if adv["data_gaps"]:
        s += [P("Missing evidence", "Heading3"), P(", ".join(adv["data_gaps"]))]
    s += [Spacer(1, 8), P("Rule-based advice from your own data. Not a diagnosis; thresholds, Kc values and efficiencies are generic assumptions, "
                          "not validated for your district. Confirm with your agriculture officer before costly decisions.", "Italic")]
    doc.build(s)
    return buf.getvalue()
