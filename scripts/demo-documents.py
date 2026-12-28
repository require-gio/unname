"""Demo documents for videos, screenshots and trying out unname.

Creates files under ``testdata/demo/`` that look like everyday paperwork and
contain no real personal data. People, companies and streets are invented.
Numbers that need a valid check digit are published examples (such as the IBAN
``AT61 1904 3002 3457 3201``) or are built here from an invented stem; phone
numbers come from ranges that are not assigned. E-mail addresses end in
``example.com``.

Real brands must not appear here, neither in the text nor in a file name: a
screen recording shows both.

Run from the repository:
    uv run --project sidecar python scripts/demo-documents.py [--target testdata/demo]
"""

from __future__ import annotations

import argparse
import io
import random
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path

import fitz
from PIL import Image, ImageFilter

REPO = Path(__file__).resolve().parents[1]
TARGET = REPO / "testdata" / "demo"

A4 = (595.0, 842.0)
LEFT = 56.0
RIGHT = 539.0
INK = (0.13, 0.13, 0.16)
MUTED = (0.42, 0.42, 0.47)
RULE = (0.82, 0.82, 0.86)
NOTE_DE = "Musterdokument. Personen und Firmen sind erfunden, Nummern sind Testwerte."
NOTE_EN = "Sample document. People and companies are fictional, numbers are test values."
#: Fixed, so that the documents do not depend on the day they are created.
CREATED = datetime(2026, 12, 1, 9, 0)


def at_svnr(serial: int, birthday: str) -> str:
    """Austrian social insurance number for an invented serial and a DDMMYY birthday."""

    weights = (3, 7, 9, 5, 8, 4, 2, 1, 6)
    digits = [int(character) for character in f"{serial:03d}{birthday}"]
    check = sum(weight * digit for weight, digit in zip(weights, digits, strict=True)) % 11
    if check == 10:
        raise ValueError(f"no check digit exists for {serial}")
    return f"{serial:03d}{check} {birthday}"


class Sheet:
    """One page with the few drawing helpers these documents need."""

    def __init__(self, document: fitz.Document) -> None:
        self.page = document.new_page(width=A4[0], height=A4[1])

    def text(
        self,
        x: float,
        y: float,
        text: str,
        size: float = 9.5,
        *,
        bold: bool = False,
        color: tuple[float, float, float] = INK,
        right: bool = False,
    ) -> None:
        font = "hebo" if bold else "helv"
        if right:
            x -= fitz.get_text_length(text, fontname=font, fontsize=size)
        self.page.insert_text((x, y), text, fontsize=size, fontname=font, color=color)

    def lines(self, x: float, y: float, lines: list[str], *, step: float = 14) -> None:
        for index, line in enumerate(lines):
            self.text(x, y + index * step, line)

    def fields(self, x: float, y: float, rows: list[tuple[str, str]], *, gap: float) -> None:
        for index, (label, value) in enumerate(rows):
            self.text(x, y + index * 16, label, color=MUTED)
            self.text(x + gap, y + index * 16, value)

    def rule(self, y: float, *, color: tuple[float, float, float] = RULE, width: float = 0.7):
        self.page.draw_line((LEFT, y), (RIGHT, y), color=color, width=width)

    def note(self, text: str) -> None:
        self.text(LEFT, 806, text, 7, color=MUTED)


def _pdf(draw: Callable[[fitz.Document], None], title: str) -> bytes:
    document = fitz.open()
    draw(document)
    stamp = CREATED.strftime("D:%Y%m%d%H%M%S")
    document.set_metadata({"title": title, "creationDate": stamp, "modDate": stamp})
    data = document.tobytes(garbage=3, deflate=True, no_new_id=True)
    document.close()
    return data


def invoice_pdf() -> bytes:
    green = (0.16, 0.35, 0.29)

    def draw(document: fitz.Document) -> None:
        sheet = Sheet(document)
        sheet.page.draw_rect(fitz.Rect(LEFT, 44, 90, 78), color=None, fill=green)
        sheet.text(64.5, 67, "F", 20, bold=True, color=(1, 1, 1))
        sheet.text(102, 59, "Falterbach Möbelwerkstatt GmbH", 13, bold=True)
        sheet.text(102, 74, "Birkenhofgasse 12, 1190 Wien", 9, color=MUTED)
        sheet.rule(94, color=green, width=1.4)

        sheet.lines(LEFT, 130, ["Frau", "Sabine Hofer", "Lindenblütengasse 14/2/9", "1180 Wien"])
        sheet.fields(
            330,
            130,
            [
                ("Rechnungsnummer", "2026-0418"),
                ("Rechnungsdatum", "01.12.2026"),
                ("Kundennummer", "40718265"),
                ("Zahlbar bis", "15.12.2026"),
            ],
            gap=100,
        )

        sheet.text(LEFT, 236, "Rechnung", 20, bold=True)
        sheet.text(LEFT, 262, "Sehr geehrte Frau Hofer,")
        sheet.text(LEFT, 278, "vielen Dank für Ihren Auftrag. Wir verrechnen wie vereinbart:")

        sheet.text(LEFT, 312, "Leistung", 8.5, bold=True, color=green)
        sheet.text(400, 312, "Menge", 8.5, bold=True, color=green, right=True)
        sheet.text(RIGHT, 312, "Betrag in EUR", 8.5, bold=True, color=green, right=True)
        sheet.rule(319, color=green)
        items = [
            ("Esstisch aus Eiche, 200 x 95 cm", "1", "1.480,00"),
            ("Sitzbank mit Lederauflage", "2", "760,00"),
            ("Lieferung und Montage am 27.11.2026", "1", "140,00"),
        ]
        for index, (name, amount, price) in enumerate(items):
            y = 338 + index * 24
            sheet.text(LEFT, y, name)
            sheet.text(400, y, amount, right=True)
            sheet.text(RIGHT, y, price, right=True)
            sheet.rule(y + 8)
        for index, (label, price) in enumerate([("Netto", "2.380,00"), ("20 % USt.", "476,00")]):
            sheet.text(400, 418 + index * 16, label, color=MUTED, right=True)
            sheet.text(RIGHT, 418 + index * 16, price, right=True)
        sheet.text(400, 456, "Gesamtbetrag", 11, bold=True, right=True)
        sheet.text(RIGHT, 456, "2.856,00", 11, bold=True, right=True)

        sheet.text(LEFT, 500, "Bankverbindung", bold=True)
        sheet.fields(
            LEFT,
            518,
            [
                ("Kontoinhaber", "Falterbach Möbelwerkstatt GmbH"),
                ("IBAN", "AT61 1904 3002 3457 3201"),
                ("BIC", "KAHLATWWXXX"),
                ("UID", "ATU13585627"),
            ],
            gap=76,
        )
        sheet.text(330, 500, "Ihre Ansprechperson", bold=True)
        sheet.lines(
            330,
            518,
            ["Lukas Brandstetter", "Telefon +43 664 0172839", "lukas.brandstetter@example.com"],
            step=16,
        )
        sheet.text(LEFT, 618, "Die Lieferung hat Ihr Nachbar Emil Wagenleitner übernommen.")
        sheet.note(NOTE_DE)

    return _pdf(draw, "Rechnung")


def _statement(
    *,
    bank: str,
    title: str,
    accent: tuple[float, float, float],
    holder: list[str],
    fields: list[tuple[str, str]],
    summary: list[tuple[str, str]],
    heads: tuple[str, str, str, str],
    rows: list[tuple[str, str, str, str, str]],
    closing: str,
    note: str,
) -> bytes:
    def draw(document: fitz.Document) -> None:
        sheet = Sheet(document)
        sheet.text(LEFT, 64, bank, 17, bold=True, color=accent)
        sheet.text(RIGHT, 64, title, 10, bold=True, right=True)
        sheet.rule(78, color=accent, width=1.8)
        sheet.lines(LEFT, 110, holder)
        sheet.fields(310, 110, fields, gap=92)

        sheet.page.draw_rect(fitz.Rect(LEFT, 208, RIGHT, 252), color=None, fill=(0.95, 0.96, 0.98))
        for index, (label, value) in enumerate(summary):
            x = LEFT + 12 + index * 122
            sheet.text(x, 225, label, 8, color=MUTED)
            sheet.text(x, 242, value, 11, bold=True, color=accent)

        sheet.text(LEFT, 282, heads[0], 8, bold=True, color=accent)
        sheet.text(118, 282, heads[1], 8, bold=True, color=accent)
        sheet.text(455, 282, heads[2], 8, bold=True, color=accent, right=True)
        sheet.text(RIGHT, 282, heads[3], 8, bold=True, color=accent, right=True)
        sheet.rule(288, color=accent)
        for index, (day, name, detail, amount, balance) in enumerate(rows):
            y = 304 + index * 34
            sheet.text(LEFT, y, day, 9)
            sheet.text(118, y, name, 9)
            sheet.text(118, y + 12, detail, 8, color=MUTED)
            sheet.text(455, y, amount, 9, right=True)
            sheet.text(RIGHT, y, balance, 9, right=True)
            sheet.rule(y + 19)
        sheet.text(LEFT, 304 + len(rows) * 34 + 12, closing, 9)
        sheet.note(note)

    return _pdf(draw, title)


def _running(
    start: float, rows: list[tuple[str, str, str, float]], number: Callable[[float], str]
) -> tuple[list[tuple[str, str, str, str, str]], float, float, float]:
    """Add the balance column, so that the statement adds up."""

    result = []
    balance = start
    for day, name, detail, amount in rows:
        balance = round(balance + amount, 2)
        result.append((day, name, detail, number(amount), number(balance)))
    incoming = sum(row[3] for row in rows if row[3] > 0)
    outgoing = sum(row[3] for row in rows if row[3] < 0)
    return result, incoming, outgoing, balance


def bank_statement_de_pdf() -> bytes:
    def number(value: float) -> str:
        return f"{value:,.2f}".replace(",", " ").replace(".", ",").replace(" ", ".")

    start = 3214.37
    rows, incoming, outgoing, end = _running(
        start,
        [
            ("02.11.2026", "Gehaltseingang", "Mooswinkel Hausverwaltung GmbH", 2862.50),
            ("03.11.2026", "Miete Lindenblütengasse", "An: Dr. Harald Kofler", -980.00),
            ("05.11.2026", "Arztpraxis am Park", "Patientin: Sabine Hofer", -145.00),
            ("09.11.2026", "Kindergarten Sonnenfleck", "Kind: Jakob Hofer", -248.50),
            ("12.11.2026", "Überweisung von Miriam Hofstätter", "Konzertkarten", 60.00),
            ("16.11.2026", "Kanzlei Ahrenmoos", "Aktenzeichen: KO-2026/0388", -420.00),
            ("20.11.2026", "Apotheke zur Linde", "Rezept: Jakob Hofer", -23.40),
            (
                "24.11.2026",
                "Dauerauftrag an Thomas Brandl",
                "IBAN: CH93 0076 2011 6238 5295 7",
                -75.00,
            ),
            (
                "27.11.2026",
                "Falterbach Möbelwerkstatt GmbH",
                "Anzahlung, Kundennummer 40718265",
                -500.00,
            ),
        ],
        number,
    )
    return _statement(
        bank="Kahlenberg Bank",
        title="Kontoauszug",
        accent=(0.13, 0.24, 0.43),
        holder=["Sabine Hofer", "Lindenblütengasse 14/2/9", "1180 Wien"],
        fields=[
            ("IBAN", "AT61 1904 3002 3457 3201"),
            ("BIC", "KAHLATWWXXX"),
            ("Kundennummer", "88301427"),
            ("E-Mail", "sabine.hofer@example.com"),
            ("Zeitraum", "01.11.2026 bis 30.11.2026"),
        ],
        summary=[
            ("Alter Saldo (EUR)", number(start)),
            ("Eingänge", number(incoming)),
            ("Ausgänge", number(outgoing)),
            ("Neuer Saldo", number(end)),
        ],
        heads=("Datum", "Buchung", "Betrag (EUR)", "Saldo (EUR)"),
        rows=rows,
        closing="Fragen beantwortet Ihre Betreuerin Sophie Reindl, Telefon +43 664 0450928.",
        note=NOTE_DE,
    )


def bank_statement_en_pdf() -> bytes:
    def number(value: float) -> str:
        return f"{value:,.2f}"

    start = 6214.37
    rows, incoming, outgoing, end = _running(
        start,
        [
            ("11/02/26", "Direct deposit", "Payroll Mosswick Biotech Inc", 4862.50),
            ("11/03/26", "Transfer to Marcus Bell", "Rent for November", -2150.00),
            ("11/05/26", "Transfer to Dr. Priya Raman", "Physical therapy, four sessions", -180.00),
            ("11/09/26", "Card purchase", "Fernlight Pharmacy, Boston", -42.18),
            ("11/12/26", "Transfer from Daniel Okafor", "Concert tickets", 96.00),
            ("11/16/26", "Check 1043 to Fernlight School", "Tuition for Lucas Carter", -640.00),
            ("11/20/26", "Wire from Hannah Carter", "IBAN: GB29 NWBK 6016 1331 9268 19", 1200.00),
            ("11/24/26", "Payment to Whitcombe Family Law", "Case number: FL-2026-0893", -1500.00),
            ("11/27/26", "Transfer to Grace Nakamura", "Babysitting for Lucas", -135.00),
        ],
        number,
    )
    return _statement(
        bank="Quillhaven Bank",
        title="Account statement",
        accent=(0.10, 0.32, 0.36),
        holder=["Emily Carter", "48 Fernlight Lane", "Boston, MA 02116"],
        fields=[
            ("Account type", "Checking"),
            ("Account number", "000048217396"),
            ("Phone", "(617) 555-0142"),
            ("Email", "emily.carter@example.com"),
            ("Period", "11/01/26 to 11/30/26"),
        ],
        summary=[
            ("Beginning balance", f"${number(start)}"),
            ("Deposits", f"${number(incoming)}"),
            ("Withdrawals", f"-${number(-outgoing)}"),
            ("Ending balance", f"${number(end)}"),
        ],
        heads=("Date", "Description", "Amount (USD)", "Balance (USD)"),
        rows=rows,
        closing="If you do not recognize a transaction, please contact us within 60 days.",
        note=NOTE_EN,
    )


def numbers_pdf() -> bytes:
    """German and Austrian identification numbers on one page."""

    accent = (0.32, 0.22, 0.58)

    def draw(document: fitz.Document) -> None:
        sheet = Sheet(document)
        sheet.text(LEFT, 64, "Personalstammblatt", 19, bold=True)
        sheet.text(LEFT, 82, "Mooswinkel Hausverwaltung GmbH", color=MUTED)
        sheet.rule(96, color=accent, width=1.4)
        blocks: list[tuple[str, list[tuple[str, str]]]] = [
            (
                "Mitarbeiterin in Wien",
                [
                    ("Name", "Miriam Hofstätter"),
                    ("Geburtsdatum", "14.03.1988"),
                    ("Sozialversicherungsnummer", at_svnr(451, "140388")),
                    ("Anschrift", "Rebhaldenweg 21, 1190 Wien"),
                    ("Telefon", "+43 664 0385510"),
                    ("IBAN", "AT61 1904 3002 3457 3201"),
                ],
            ),
            (
                "Mitarbeiter in Berlin",
                [
                    ("Name", "Jonas Ahrenberg"),
                    ("Geburtsdatum", "02.07.1991"),
                    ("Steuer-ID", "86 095 742 719"),
                    ("Personalausweis", "L01X00T44"),
                    ("Anschrift", "Falterweg 48, 10115 Berlin"),
                    ("Telefon", "+49 30 23125042"),
                    ("IBAN", "DE89 3704 0044 0532 0130 00"),
                ],
            ),
            (
                "Firmendaten",
                [
                    ("UID (Österreich)", "ATU13585627"),
                    ("Firmenbuchnummer", "FN 999142 b"),
                    ("USt-IdNr. (Deutschland)", "DE136695976"),
                    ("Handelsregister", "HRB 999142 B, Amtsgericht Charlottenburg"),
                    ("Steuernummer", "93/815/08152"),
                ],
            ),
        ]
        y = 128.0
        for heading, rows in blocks:
            sheet.text(LEFT, y, heading, 11, bold=True, color=accent)
            sheet.fields(LEFT, y + 22, rows, gap=160)
            y += 22 + len(rows) * 16 + 28
        sheet.note(NOTE_DE)

    return _pdf(draw, "Personalstammblatt")


def _delivery_receipt(document: fitz.Document) -> None:
    sheet = Sheet(document)
    sheet.text(LEFT, 66, "Falterbach Möbelwerkstatt GmbH", 14, bold=True)
    sheet.text(LEFT, 82, "Birkenhofgasse 12, 1190 Wien")
    sheet.rule(96, color=INK)
    sheet.text(LEFT, 134, "Lieferschein", 18, bold=True)
    sheet.fields(
        LEFT,
        166,
        [
            ("Kundin", "Sabine Hofer"),
            ("Anschrift", "Lindenblütengasse 14/2/9, 1180 Wien"),
            ("Telefon", "+43 664 0172839"),
            ("Lieferung vom", "27.11.2026"),
        ],
        gap=96,
    )
    sheet.lines(
        LEFT,
        258,
        [
            "Ein Esstisch aus Eiche und zwei Sitzbänke wurden vollständig geliefert.",
            "Die Ware hat Emil Wagenleitner für Frau Hofer übernommen.",
        ],
        step=16,
    )
    # An invented signature: a few swings of the pen, no real one is imitated.
    pen = sheet.page.new_shape()
    pen.draw_bezier((70, 372), (84, 318), (98, 330), (90, 374))
    pen.draw_bezier((90, 374), (104, 338), (116, 340), (112, 372))
    pen.draw_bezier((112, 372), (132, 346), (136, 352), (138, 368))
    pen.draw_bezier((138, 368), (150, 330), (166, 318), (156, 372))
    pen.draw_bezier((156, 372), (176, 352), (184, 380), (228, 352))
    pen.finish(color=(0.10, 0.16, 0.45), width=1.7, closePath=False)
    pen.commit()
    sheet.page.draw_line((LEFT, 388), (250, 388), color=INK, width=0.6)
    sheet.text(LEFT, 402, "Unterschrift Emil Wagenleitner", 8.5)
    sheet.note(NOTE_DE)


def scan_pdf() -> bytes:
    """The receipt as a slightly crooked page image without a text layer."""

    source = fitz.open()
    _delivery_receipt(source)
    pixmap = source[0].get_pixmap(dpi=200, colorspace=fitz.csRGB, alpha=False)
    image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
    source.close()
    # Seeded grain instead of Image.effect_noise, which differs on every run.
    grain = Image.frombytes(
        "L",
        (image.width // 2, image.height // 2),
        random.Random(27).randbytes((image.width // 2) * (image.height // 2)),
    ).resize(image.size)
    image = Image.blend(image, grain.convert("RGB"), 0.05).filter(ImageFilter.GaussianBlur(0.5))
    image = image.rotate(0.7, resample=Image.Resampling.BICUBIC, fillcolor="white")
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=78)

    def draw(document: fitz.Document) -> None:
        page = document.new_page(width=A4[0], height=A4[1])
        page.insert_image(page.rect, stream=buffer.getvalue())

    return _pdf(draw, "Scan")


def contract_docx() -> bytes:
    from docx import Document
    from docx.shared import Pt

    document = Document()
    document.core_properties.author = "unname"
    document.core_properties.created = CREATED
    document.core_properties.modified = CREATED
    document.styles["Normal"].font.name = "Arial"
    document.styles["Normal"].font.size = Pt(10.5)
    document.sections[0].footer.paragraphs[0].text = NOTE_DE

    document.add_heading("Dienstleistungsvertrag", level=0)
    document.add_paragraph("abgeschlossen zwischen")
    document.add_paragraph(
        "Mooswinkel Hausverwaltung GmbH, Rebhaldenweg 21, 1190 Wien, FN 999142 b, "
        "vertreten durch die Geschäftsführerin Miriam Hofstätter (im Folgenden „Auftraggeberin“)"
    )
    document.add_paragraph("und")
    document.add_paragraph(
        "Lukas Brandstetter, Birkenhofgasse 12, 1190 Wien, geboren am 09.05.1984, "
        "lukas.brandstetter@example.com (im Folgenden „Auftragnehmer“)."
    )
    sections = [
        (
            "1. Leistung",
            "Der Auftragnehmer betreut ab 1. Jänner 2027 die Wohnanlage Lindenblütengasse 14 in "
            "1180 Wien. Ansprechpartnerin vor Ort ist Sabine Hofer, Telefon +43 664 0172839.",
        ),
        (
            "2. Honorar",
            "Das Honorar beträgt 1.850,00 EUR pro Monat und wird auf das Konto "
            "AT61 1904 3002 3457 3201 bei der Kahlenberg Bank überwiesen.",
        ),
        (
            "3. Vertretung",
            "Wenn Herr Brandstetter verhindert ist, übernimmt Emil Wagenleitner die Betreuung. "
            "Frau Hofstätter ist darüber mindestens drei Tage vorher zu informieren.",
        ),
        (
            "4. Kündigung",
            "Der Vertrag kann mit einer Frist von drei Monaten zum Monatsende schriftlich "
            "gekündigt werden.",
        ),
    ]
    for heading, text in sections:
        document.add_heading(heading, level=2)
        document.add_paragraph(text)
    document.add_paragraph("Wien, am 1. Dezember 2026")
    table = document.add_table(rows=2, cols=2)
    for column, (name, role) in enumerate(
        [("Miriam Hofstätter", "Auftraggeberin"), ("Lukas Brandstetter", "Auftragnehmer")]
    ):
        table.cell(0, column).text = name
        table.cell(1, column).text = role
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def customers_xlsx() -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    workbook = Workbook()
    workbook.properties.creator = "unname"
    workbook.properties.created = CREATED
    sheet = workbook.active
    sheet.title = "Kunden"
    sheet.append(["Kundennummer", "Name", "E-Mail", "Telefon", "Ort", "Umsatz", "Kaufdatum"])
    customers = [
        ("40718265", "Sabine Hofer", "+43 664 0172839", "Wien", 2856.0, date(2026, 12, 1)),
        ("40718301", "Emil Wagenleitner", "+43 664 0450928", "Wien", 415.5, date(2026, 10, 14)),
        ("40718344", "Miriam Hofstätter", "+43 664 0385510", "Graz", 1290.0, date(2026, 9, 3)),
        ("40718352", "Jonas Ahrenberg", "+49 30 23125042", "Berlin", 7640.0, date(2026, 11, 19)),
        ("40718390", "Elif Yildirim", "+49 30 23125117", "Berlin", 318.9, date(2026, 8, 27)),
        ("40718417", "Harald Kofler", "+43 664 0619274", "Linz", 5125.0, date(2026, 11, 6)),
    ]
    plain = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue"})
    for number, name, phone, place, revenue, bought in customers:
        mail = f"{name.lower().translate(plain).replace(' ', '.')}@example.com"
        sheet.append([number, name, mail, phone, place, revenue, bought])
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="295A4A")
    for column, width in zip("ABCDEFG", (15, 22, 34, 19, 11, 13, 14), strict=True):
        sheet.column_dimensions[column].width = width
    for row in range(2, sheet.max_row + 1):
        sheet.cell(row, 6).number_format = "#,##0.00"
        sheet.cell(row, 7).number_format = "DD.MM.YYYY"
    sheet.freeze_panes = "A2"
    note = workbook.create_sheet("Hinweis")
    note["A1"] = NOTE_DE
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


REMINDER = """\
Schreibe eine freundliche Zahlungserinnerung an Sabine Hofer.

Sie hat die Rechnung 2026-0418 über 2.856,00 EUR noch nicht bezahlt. Die Rechnung
war am 15.12.2026 fällig. Ihre E-Mail-Adresse ist sabine.hofer@example.com.
Bitte erwähne, dass sie sich bei Fragen an Lukas Brandstetter wenden kann,
Telefon +43 664 0172839.
"""

NAMELESS = """\
Notiz zum Fall: 52 Jahre alt, arbeitet als Hufschmiedin in einer Gemeinde mit
640 Einwohnern im Waldviertel. Hat im Vorjahr als erste Frau das örtliche
Reitturnier gewonnen und ist seit dem Unfall beim Feuerwehrfest in Behandlung.
"""


DOCUMENTS: dict[str, Callable[[], bytes]] = {
    "Rechnung.pdf": invoice_pdf,
    "Kontoauszug.pdf": bank_statement_de_pdf,
    "Account statement.pdf": bank_statement_en_pdf,
    "Personalstammblatt.pdf": numbers_pdf,
    "Lieferschein Scan.pdf": scan_pdf,
    "Dienstleistungsvertrag.docx": contract_docx,
    "Kundenliste.xlsx": customers_xlsx,
    "Zahlungserinnerung.txt": lambda: REMINDER.encode(),
    "Ohne Namen erkennbar.txt": lambda: NAMELESS.encode(),
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--target", type=Path, default=TARGET)
    target = parser.parse_args().target
    target.mkdir(parents=True, exist_ok=True)
    for name, create in DOCUMENTS.items():
        (target / name).write_bytes(create())
        print(target / name)


if __name__ == "__main__":
    main()
