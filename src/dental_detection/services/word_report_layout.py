"""Page-safe presentation for versioned Word reports; result data stays unchanged."""
import io


def configure_document(document):
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    for name, size in (("Normal", 11), ("Title", 24), ("Heading 1", 15), ("Heading 2", 12)):
        style = document.styles[name]
        style.font.name = "Arial"
        style.font.size = Pt(size)
        style.font.color.rgb = RGBColor(0, 0, 0)
        style.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "宋体")
        border = style.element.get_or_add_pPr().find(qn("w:pBdr"))
        if border is not None:
            border.getparent().remove(border)
    normal = document.styles["Normal"].paragraph_format
    normal.space_after = Pt(6)
    normal.line_spacing = 1.15
    document.styles["Title"].paragraph_format.space_after = Pt(12)


def add_image(document, title, image):
    """Keep the complete, proportional image and its label within a printable page."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Inches, Pt

    section = document.sections[-1]
    available_width = section.page_width - section.left_margin - section.right_margin
    available_height = section.page_height - section.top_margin - section.bottom_margin
    scale = min(min(Inches(5.8), available_width) / image.width,
                min(Inches(7.5), available_height - Inches(0.75)) / image.height)
    caption = document.add_paragraph(title)
    caption.paragraph_format.keep_with_next = True
    caption.paragraph_format.space_after = Pt(4)
    paragraph = document.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.line_spacing = 1
    with io.BytesIO() as content:
        image.save(content, format="PNG")
        content.seek(0)
        paragraph.add_run().add_picture(content, width=int(image.width * scale), height=int(image.height * scale))


def format_table(document, table, weights):
    """Explicit proportional widths, readable cells, repeating header, no split rows."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt, Twips

    section = document.sections[-1]
    total = (section.page_width - section.left_margin - section.right_margin) // 635
    widths = [round(total * weight / sum(weights)) for weight in weights]
    widths[-1] += total - sum(widths)
    table.autofit = False
    table.style = "Table Grid"
    table_width = table._tbl.tblPr.find(qn("w:tblW"))
    table_width.set(qn("w:type"), "dxa")
    table_width.set(qn("w:w"), str(total))
    for column, width in zip(table.columns, widths):
        column.width = Twips(width)
    for index, row in enumerate(table.rows):
        properties = row._tr.get_or_add_trPr()
        properties.append(OxmlElement("w:cantSplit"))
        if index == 0:
            properties.append(OxmlElement("w:tblHeader"))
        for cell, width in zip(row.cells, widths):
            cell.width = Twips(width)
            margins = OxmlElement("w:tcMar")
            for side in ("start", "end"):
                margin = OxmlElement("w:" + side)
                margin.set(qn("w:w"), "40")
                margin.set(qn("w:type"), "dxa")
                margins.append(margin)
            cell._tc.get_or_add_tcPr().append(margins)
            for paragraph in cell.paragraphs:
                paragraph.paragraph_format.keep_with_next = index == 0
                paragraph.paragraph_format.space_after = Pt(3)
                paragraph.paragraph_format.space_before = Pt(3)
                paragraph.paragraph_format.line_spacing = 1.1
                for run in paragraph.runs:
                    run.font.size = Pt(10)
                    run.bold = index == 0


def format_detection_table(document):
    # Preserve all ten existing fields, including unrounded coordinates and empty manual scores.
    document.paragraphs[-1].paragraph_format.keep_with_next = True
    format_table(document, document.tables[-1], (.35, 1.15, .7, .55, .7, .85, .55, .55, .55, .55))
