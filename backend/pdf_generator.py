# pdf_generator.py
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter, A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, PageBreak
from reportlab.platypus import Image as RLImage
from reportlab.lib.enums import TA_CENTER, TA_RIGHT, TA_LEFT
from datetime import datetime, UTC, tzinfo
from io import BytesIO
import currency_list
from pdf_fonts import markup, printable
from report_models import FinancialReport

ACCOUNT_KIND_NAMES = {"cash": "Cash", "mobile_wallet": "Mobile wallet", "bank": "Bank account",
                      "other": "Other account"}


def _cell_styles(size, leading):
    """(a row's first cell, which wraps inside its column; its other cells, right-aligned and never split)"""
    first = ParagraphStyle(f'Cell{size}', fontName='Helvetica', fontSize=size, leading=leading)
    return first, ParagraphStyle(f'Value{size}', parent=first, alignment=TA_RIGHT, splitLongWords=0)


def _row(styles, name, *values) -> list:
    return [Paragraph(markup(name), styles[0])] + [Paragraph(markup(v), styles[1]) for v in values]


def _account_labels(accounts) -> list:
    """What the table calls each account. The font has no Myanmar letters, so a name outside cp1252 is printed as the
    account's kind, numbered when that label would otherwise stand for two accounts."""
    names = []
    for account in accounts:
        name = "".join(ch for ch in " ".join(account.name.split()) if ch.isprintable())
        try:
            name.encode("cp1252")
        except UnicodeEncodeError:
            name = ""
        names.append(name)
    fallbacks = [ACCOUNT_KIND_NAMES.get(a.kind, "Other account") for a, name in zip(accounts, names) if not name]
    taken = {name.lower() for name in names if name}
    labels = []
    for account, name in zip(accounts, names):
        if not name:
            kind = ACCOUNT_KIND_NAMES.get(account.kind, "Other account")
            name, number = kind, 0
            if fallbacks.count(kind) > 1 or kind.lower() in taken:
                while name == kind or name.lower() in taken:
                    number += 1
                    name = f"{kind} {number}"
            taken.add(name.lower())
        labels.append(name)
    return labels


def generate_financial_report_pdf(report: FinancialReport, user_name: str, tz: tzinfo,
                                  currency: str = None) -> BytesIO:
    """
    Generate a PDF financial report with currency support

    Args:
        report: The financial report data
        user_name: Name of the user
        tz: the person's zone (user_zones.user_zone) the generated-at times are shown in
        currency: Currency for formatting (a currency code, e.g. "usd")

    Note: names and amounts go through pdf_fonts.markup, which escapes them and picks a font
    that has their characters. No font here has Myanmar (Burmese) letters, so such text renders
    as boxes.
    """
    user_tz = tz

    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=letter, topMargin=0.5*inch, bottomMargin=0.5*inch)
    
    # Determine currency symbol
    if currency is None:
        currency = report.currency if hasattr(report, 'currency') else "usd"
    
    sign = currency_list.symbol(currency)
    sign_prints = printable(sign)

    def money(amount, with_code=False):
        text = currency_list.format_amount(amount, currency, with_code=with_code)
        if sign_prints:
            return text
        return text.replace(sign, "" if with_code else f"{currency_list.display_code(currency)} ", 1)

    cells10, cells9, cells8 = _cell_styles(10, 12), _cell_styles(9, 12), _cell_styles(8, 10)
    
    # Convert UTC times to user's local time
    local_generated_at = report.generated_at.astimezone(user_tz)
    current_local_time = datetime.now(UTC).astimezone(user_tz)

    # Format the zone's offset at that time for display (e.g., UTC+8, UTC-5, UTC+6.5)
    offset_hours = local_generated_at.utcoffset().total_seconds() / 3600
    if offset_hours >= 0:
        tz_display = f"UTC+{int(offset_hours)}" if offset_hours == int(offset_hours) else f"UTC+{offset_hours:.1f}"
    else:
        tz_display = f"UTC{int(offset_hours)}" if offset_hours == int(offset_hours) else f"UTC{offset_hours:.1f}"
    
    # Container for the 'Flowable' objects
    elements = []
    
    # Define styles
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        'CustomTitle',
        parent=styles['Heading1'],
        fontSize=24,
        textColor=colors.HexColor('#667eea'),
        spaceAfter=30,
        alignment=TA_CENTER,
        fontName='Helvetica-Bold'
    )
    
    heading_style = ParagraphStyle(
        'CustomHeading',
        parent=styles['Heading2'],
        keepWithNext=1,  # a heading never ends a page without its table
        fontSize=16,
        textColor=colors.HexColor('#333333'),
        spaceAfter=12,
        spaceBefore=20,
        fontName='Helvetica-Bold'
    )
    
    subheading_style = ParagraphStyle(
        'CustomSubHeading',
        parent=styles['Heading3'],
        fontSize=12,
        textColor=colors.HexColor('#666666'),
        spaceAfter=10,
        fontName='Helvetica-Bold'
    )
    
    normal_style = ParagraphStyle(
        'CustomNormal',
        parent=styles['Normal'],
        fontSize=10,
        textColor=colors.HexColor('#333333'),
    )
    
    # Title
    title = Paragraph("Financial Report", title_style)
    elements.append(title)
    
    # Report Info
    period_map = {
        "week": "Weekly Report",
        "month": "Monthly Report",
        "year": "Yearly Report",
        "custom": "Custom Period Report"
    }
    
    info_text = f"""
    <b>Generated For:</b> {markup(user_name)}<br/>
    <b>Report Type:</b> {period_map.get(report.period, 'Report')}<br/>
    <b>Period:</b> {report.start_date.strftime('%B %d, %Y')} - {report.end_date.strftime('%B %d, %Y')}<br/>
    <b>Generated On:</b> {local_generated_at.strftime('%B %d, %Y %I:%M %p')} ({tz_display})
    """
    info = Paragraph(info_text, normal_style)
    elements.append(info)
    elements.append(Spacer(1, 0.3*inch))
    
    # Summary Section
    summary_heading = Paragraph("Financial Summary", heading_style)
    elements.append(summary_heading)
    
    summary_data = [
        ['Metric', 'Amount'],
        _row(cells10, 'Total Income', money(report.total_inflow, with_code=True)),
        _row(cells10, 'Total Expenses', money(report.total_outflow, with_code=True)),
        _row(cells10, 'Net Balance', money(report.net_balance, with_code=True)),
        _row(cells10, 'Allocated to Goals', money(report.total_allocated_to_goals, with_code=True)),
        _row(cells10, 'Total Transactions', str(report.total_transactions)),
    ]
    
    summary_table = Table(summary_data, colWidths=[3*inch, 2*inch])
    summary_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#667eea')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
        ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 12),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
        ('BACKGROUND', (0, 1), (-1, -1), colors.beige),
        ('GRID', (0, 0), (-1, -1), 1, colors.grey),
        ('TOPPADDING', (0, 1), (-1, -1), 8),
        ('BOTTOMPADDING', (0, 1), (-1, -1), 8),
    ]))
    elements.append(summary_table)
    elements.append(Spacer(1, 0.3*inch))
    
    # Daily Averages
    avg_heading = Paragraph("Daily Averages", subheading_style)
    elements.append(avg_heading)
    
    avg_data = [
        _row(cells10, 'Average Daily Income', money(report.average_daily_inflow)),
        _row(cells10, 'Average Daily Expenses', money(report.average_daily_outflow)),
    ]
    
    avg_table = Table(avg_data, colWidths=[3*inch, 2*inch])
    avg_table.setStyle(TableStyle([
        ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
        ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
    ]))
    elements.append(avg_table)
    elements.append(Spacer(1, 0.3*inch))
    
    # Income Breakdown
    if report.inflow_by_category:
        income_heading = Paragraph("Income Breakdown by Category", heading_style)
        elements.append(income_heading)
        
        income_data = [['Category', 'Amount', 'Percentage', 'Transactions']]
        for cat in report.inflow_by_category[:10]:  # Top 10
            income_data.append(_row(
                cells9,
                cat.category,
                money(cat.amount),
                f"{cat.percentage:.1f}%",
                str(cat.transaction_count)
            ))
        
        income_table = Table(income_data, colWidths=[2*inch, 1.5*inch, 1*inch, 1.2*inch])
        income_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#4CAF50')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
            ('ALIGN', (1, 0), (-1, -1), 'RIGHT'),
            ('VALIGN', (0, 1), (-1, -1), 'MIDDLE'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, 0), 11),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
            ('BACKGROUND', (0, 1), (-1, -1), colors.lightgreen),
            ('GRID', (0, 0), (-1, -1), 1, colors.grey),
            ('TOPPADDING', (0, 1), (-1, -1), 6),
            ('BOTTOMPADDING', (0, 1), (-1, -1), 6),
        ]))
        elements.append(income_table)
        elements.append(Spacer(1, 0.3*inch))
    
    # Expense Breakdown
    if report.outflow_by_category:
        expense_heading = Paragraph("Expense Breakdown by Category", heading_style)
        elements.append(expense_heading)
        
        expense_data = [['Category', 'Amount', 'Percentage', 'Transactions']]
        for cat in report.outflow_by_category[:10]:  # Top 10
            expense_data.append(_row(
                cells9,
                cat.category,
                money(cat.amount),
                f"{cat.percentage:.1f}%",
                str(cat.transaction_count)
            ))
        
        expense_table = Table(expense_data, colWidths=[2*inch, 1.5*inch, 1*inch, 1.2*inch])
        expense_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#FF5722')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
            ('ALIGN', (1, 0), (-1, -1), 'RIGHT'),
            ('VALIGN', (0, 1), (-1, -1), 'MIDDLE'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, 0), 11),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
            ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#FFE0DB')),
            ('GRID', (0, 0), (-1, -1), 1, colors.grey),
            ('TOPPADDING', (0, 1), (-1, -1), 6),
            ('BOTTOMPADDING', (0, 1), (-1, -1), 6),
        ]))
        elements.append(expense_table)
        elements.append(Spacer(1, 0.3*inch))
    
    # By Account
    if len(report.by_account) >= 2:
        elements.append(Paragraph("By Account", heading_style))
        account_data = [['Account', 'Money in', 'Spent', 'Moved in', 'Moved out', 'End balance']]
        for label, row in zip(_account_labels(report.by_account), report.by_account):
            account_data.append(_row(
                cells8,
                label,
                money(row.income),
                money(row.spending),
                money(row.moved_in),
                money(row.moved_out + row.paid_for_family),
                money(row.end_balance)
            ))

        account_table = Table(account_data, colWidths=[1.45*inch] + [1.1*inch] * 5, repeatRows=1)
        account_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#667eea')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (1, 0), (-1, -1), 'RIGHT'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, 0), 9),
            ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#E8EAF6')),
            ('GRID', (0, 0), (-1, -1), 1, colors.grey),
            ('TOPPADDING', (0, 0), (-1, -1), 6),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ]))
        elements.append(account_table)

        notes = []
        if any(row.paid_for_family for row in report.by_account):
            notes.append("Moved out includes what was paid for the family.")
        if any(row.moved_in or row.moved_out or row.paid_for_family for row in report.by_account):
            notes.append("Moving money between accounts is not income or spending.")
        if notes:
            elements.append(Spacer(1, 0.08*inch))
            elements.append(Paragraph(" ".join(notes), cells8[0]))
        elements.append(Spacer(1, 0.3*inch))

    # Goals Progress
    if report.goals:
        goals_heading = Paragraph("Financial Goals Progress", heading_style)
        elements.append(goals_heading)
        
        goals_data = [['Goal', 'Target', 'Current', 'Progress', 'Status']]
        for goal in report.goals:
            goals_data.append(_row(
                cells9,
                goal.name,
                money(goal.target_amount),
                money(goal.current_amount),
                f"{goal.progress_percentage:.1f}%",
                goal.status.upper()
            ))
        
        goals_table = Table(goals_data, colWidths=[1.8*inch, 1.2*inch, 1.2*inch, 0.8*inch, 1*inch])
        goals_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#667eea')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
            ('ALIGN', (1, 0), (-1, -1), 'RIGHT'),
            ('VALIGN', (0, 1), (-1, -1), 'MIDDLE'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, 0), 10),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
            ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#E8EAF6')),
            ('GRID', (0, 0), (-1, -1), 1, colors.grey),
            ('TOPPADDING', (0, 1), (-1, -1), 6),
            ('BOTTOMPADDING', (0, 1), (-1, -1), 6),
        ]))
        elements.append(goals_table)
    
    # Footer - Now uses user's local time
    elements.append(Spacer(1, 0.5*inch))
    footer_text = f"<i>Report generated by Toe Pwar on {current_local_time.strftime('%B %d, %Y at %I:%M %p')} ({tz_display})</i>"
    footer = Paragraph(footer_text, ParagraphStyle('Footer', parent=styles['Normal'], fontSize=8, textColor=colors.grey, alignment=TA_CENTER))
    elements.append(footer)
    
    # Build PDF
    doc.build(elements)
    buffer.seek(0)
    return buffer