from io import BytesIO
from pathlib import Path
from threading import Lock
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle


FONT_DIR = Path(__file__).with_name("pdf_fonts")
REGULAR_FONT = "ConsentMedDejaVu"
BOLD_FONT = "ConsentMedDejaVuBold"
pdfmetrics.registerFont(TTFont(REGULAR_FONT, str(FONT_DIR / "DejaVuSans.ttf")))
pdfmetrics.registerFont(TTFont(BOLD_FONT, str(FONT_DIR / "DejaVuSans-Bold.ttf")))
PDF_FONT_LOCK = Lock()

NAVY = colors.HexColor("#142943")
BLUE = colors.HexColor("#205bac")
MUTED = colors.HexColor("#52667e")
PALE = colors.HexColor("#f2f5f9")
LINE = colors.HexColor("#dbe3ed")

BODY = ParagraphStyle("Body", fontName=REGULAR_FONT, fontSize=10, leading=15, textColor=NAVY)
CAPTION = ParagraphStyle("Caption", parent=BODY, fontSize=9, leading=14, textColor=MUTED)
HEADER = ParagraphStyle("Header", parent=BODY, fontName=BOLD_FONT, fontSize=11, textColor=BLUE)
TITLE = ParagraphStyle("Title", parent=HEADER, fontSize=21, leading=27, textColor=NAVY)


def paragraph(value, style=BODY):
    text = escape(str(value)).replace("\r\n", "\n").replace("\r", "\n")
    return Paragraph(text.replace("\n", "<br/>"), style)


def build_record_pdf(document, user):
    output = BytesIO()
    pdf = SimpleDocTemplate(
        output,
        pagesize=A4,
        topMargin=38,
        bottomMargin=46,
        leftMargin=40,
        rightMargin=40,
        title="ConsentMed – Document médical",
        author="ConsentMed",
    )
    name = user.get_full_name() or user.get_username()
    story = [
        paragraph("ConsentMed", HEADER),
        Spacer(1, 10),
        paragraph(document.title, TITLE),
        Spacer(1, 12),
        paragraph(f"Patient : {name}"),
        paragraph(f"Référence : {document.reference}", CAPTION),
        paragraph(f"Date du document : {document.document_date:%d/%m/%Y}", CAPTION),
        paragraph(f"Catégorie : {document.get_category_display()}", CAPTION),
        paragraph(f"Source : {document.source or 'Non renseignée'}", CAPTION),
        paragraph(f"Établissement : {document.organization or 'Non renseigné'}", CAPTION),
    ]

    results = list(document.results.all())
    if results:
        rows = [[paragraph(label, HEADER) for label in ("Analyse", "Résultat", "Unité")]]
        rows.extend([
            [paragraph(result.label), paragraph(result.value), paragraph(result.unit or "—")]
            for result in results
        ])
        table = LongTable(
            rows, colWidths=(pdf.width * 0.50, pdf.width * 0.29, pdf.width * 0.21),
            repeatRows=1, hAlign="LEFT",
        )
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), PALE),
            ("LINEBELOW", (0, 0), (-1, -1), 0.5, LINE),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 7),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ]))
        story.extend([Spacer(1, 18), table])

    if document.summary:
        story.extend([
            Spacer(1, 16),
            paragraph("Résumé du document", HEADER),
            Spacer(1, 5),
            paragraph(document.summary),
        ])
    elif not results:
        story.extend([Spacer(1, 16), paragraph("Aucun résultat ni résumé disponible.", CAPTION)])

    def draw_footer(canvas, layout):
        canvas.setStrokeColor(LINE)
        canvas.line(layout.leftMargin, 35, A4[0] - layout.rightMargin, 35)
        canvas.setFillColor(MUTED)
        canvas.setFont(REGULAR_FONT, 8)
        canvas.drawString(layout.leftMargin, 21, "ConsentMed · Dossier médical")
        canvas.drawRightString(A4[0] - layout.rightMargin, 21, str(canvas.getPageNumber()))

    # ReportLab shares registered TrueType fonts between requests.
    with PDF_FONT_LOCK:
        pdf.build(story, onFirstPage=draw_footer, onLaterPages=draw_footer)
    output.seek(0)
    return output
