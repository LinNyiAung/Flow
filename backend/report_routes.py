import asyncio
from datetime import date, datetime, timedelta, tzinfo, UTC
from typing import Optional

from fastapi import APIRouter, HTTPException, status, Depends, Query
from fastapi.responses import StreamingResponse

from accounts.figures import accounts_by_currency
from excel_export import MAX_ROWS, entries_workbook
from families.book import Book, book_currency, get_book
from models import CurrencyCode
from notification_service import translate
from plans import quota
from plans.access import user_language
from pdf_generator import generate_financial_report_pdf
from report_models import (
    CurrencyReport, FinancialReport, GoalProgress,
    MultiCurrencyFinancialReport, ReportPeriod, ReportRequest, category_breakdown
)
from tz_utils import CalendarDate, as_calendar_date, day_bounds, local_today
from user_zones import user_zone

from sql import accounts as accounts_db
from sql import families as families_db
from sql import transactions as transactions_db
from sql import goals as goals_db

router = APIRouter(prefix="/api/reports", tags=["transactions"])


def calculate_report_dates(
    period: ReportPeriod,
    start_date: Optional[date],
    end_date: Optional[date],
    tz: tzinfo,
    now: Optional[datetime] = None,
):
    """
    Calculate start and end dates based on period, as naive wall-clock bounds of whole days (transaction dates are
    local date-times with no timezone, so they compare directly).

    Week/month/year are the ones containing today in `tz`, the person's zone (user_zones.user_zone), at the instant
    `now` (default: now). Custom dates are calendar dates, first and last day included.
    """
    today = local_today(tz, now)

    if period == ReportPeriod.WEEK:
        monday = today - timedelta(days=today.weekday())
        start, end = day_bounds(monday, monday + timedelta(days=6))
    elif period == ReportPeriod.MONTH:
        next_month = date(today.year + (today.month == 12), today.month % 12 + 1, 1)
        start, end = day_bounds(today.replace(day=1), next_month - timedelta(days=1))
    elif period == ReportPeriod.YEAR:
        start, end = day_bounds(date(today.year, 1, 1), date(today.year, 12, 31))
    else:  # CUSTOM
        if not start_date or not end_date:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Start date and end date are required for custom period"
            )
        start, end = day_bounds(as_calendar_date(start_date), as_calendar_date(end_date))
        if end < start:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="End date must be on or after start date"
            )

    return start, end


def days_counted(start: datetime, end: datetime, today: date, last_entry=None) -> int:
    """The days the daily averages are divided by: the whole period, or for one that is still running the days so far
    (up to `today`, or to `last_entry`, the newest entry in it, when that is dated later: its amount is in the total)."""
    first, last = start.date(), end.date()
    if first <= today < last:
        last = min(last, max(today, as_calendar_date(last_entry) or today))
    return (last - first).days + 1


def generate_currency_report(transactions, currency, start_date, end_date, today, by_account=()):
    """Generate report for a specific currency. today: the person's (days_counted)"""
    inflows = [t for t in transactions if t["type"] == "inflow"]
    outflows = [t for t in transactions if t["type"] == "outflow"]

    total_inflow = sum(t["amount"] for t in inflows)
    total_outflow = sum(t["amount"] for t in outflows)

    # By-category items are keyed by category id (labels are built from the current names, so two categories with
    # the same name stay two items)
    inflow_categories = {}
    for t in inflows:
        item = inflow_categories.setdefault(t["category_id"], {"amount": 0, "count": 0, "t": t})
        item["amount"] += t["amount"]
        item["count"] += 1

    inflow_by_category = [
        category_breakdown(data["t"], data["amount"], data["count"], total_inflow)
        for data in inflow_categories.values()
    ]
    inflow_by_category.sort(key=lambda x: x.amount, reverse=True)

    # By-category items are keyed by category id (labels are built from the current names, so two categories with
    # the same name stay two items)
    outflow_categories = {}
    for t in outflows:
        item = outflow_categories.setdefault(t["category_id"], {"amount": 0, "count": 0, "t": t})
        item["amount"] += t["amount"]
        item["count"] += 1

    outflow_by_category = [
        category_breakdown(data["t"], data["amount"], data["count"], total_outflow)
        for data in outflow_categories.values()
    ]
    outflow_by_category.sort(key=lambda x: x.amount, reverse=True)

    # Calculate daily averages
    days = days_counted(start_date, end_date, today, max((t["date"] for t in transactions), default=None))

    return CurrencyReport(
        currency=currency,
        total_inflow=total_inflow,
        total_outflow=total_outflow,
        net_balance=total_inflow - total_outflow,
        inflow_by_category=inflow_by_category,
        outflow_by_category=outflow_by_category,
        total_transactions=len(transactions),
        inflow_count=len(inflows),
        outflow_count=len(outflows),
        average_daily_inflow=total_inflow / days,
        average_daily_outflow=total_outflow / days,
        days_counted=days,
        by_account=list(by_account)
    )


@router.post("/generate", response_model=FinancialReport)
async def generate_report(
    report_request: ReportRequest,
    book: Book = Depends(get_book)
):
    """Generate a financial report for a specific currency"""
    try:
        today = local_today(user_zone(book.person))
        start_date, end_date = calculate_report_dates(
            report_request.period,
            report_request.start_date,
            report_request.end_date,
            user_zone(book.person),
        )

        # Determine currency - use requested or the book's (a family book's is its owner's)
        currency = report_request.currency
        if currency is None:
            currency = await book_currency(book)

        # Totals and per-category sums are computed in the database (transfers left out: a currency with only
        # transfers in the window has no income or spending, so it reports as empty).
        window = dict(currency=currency, date_from=start_date, date_to=end_date)
        totals = [s for s in await transactions_db.currency_totals(book.id, **window) if s["count"]]
        categories = await transactions_db.category_totals(book.id, **window)
        result = [{
            "totals": [
                {"total_inflow": s["total_inflow"], "total_outflow": s["total_outflow"],
                 "inflow_count": s["inflow_count"], "outflow_count": s["outflow_count"], "total_count": s["count"],
                 "last_entry": s["max_date"]}
                for s in totals
            ],
            **{
                f"{kind}_categories": [
                    c for c in categories if c["type"] == kind
                ]
                for kind in ("inflow", "outflow")
            },
        }]

        by_account = (await accounts_by_currency(book.id, start_date, end_date)).get(currency, [])

        # Handle empty result
        if not result or not result[0]["totals"]:
            # [FIX] Async find
            goals = await goals_db.list_goals(book.id, currency=currency)

            goals_progress = [
                GoalProgress(
                    goal_id=g["_id"],
                    name=g["name"],
                    target_amount=g["target_amount"],
                    current_amount=g["current_amount"],
                    progress_percentage=(g["current_amount"] / g["target_amount"] * 100) if g["target_amount"] > 0 else 0,
                    status=g["status"],
                    currency=currency
                )
                for g in goals
            ]

            total_allocated = sum(g["current_amount"] for g in goals)

            return FinancialReport(
                period=report_request.period,
                start_date=start_date,
                end_date=end_date,
                total_inflow=0,
                total_outflow=0,
                net_balance=0,
                inflow_by_category=[],
                outflow_by_category=[],
                goals=goals_progress,
                total_allocated_to_goals=total_allocated,
                total_transactions=0,
                inflow_count=0,
                outflow_count=0,
                top_income_category=None,
                top_expense_category=None,
                average_daily_inflow=0,
                average_daily_outflow=0,
                days_counted=days_counted(start_date, end_date, today),
                currency=currency,
                generated_at=datetime.now(UTC),
                by_account=by_account
            )

        # Extract aggregated data
        data = result[0]
        totals = data["totals"][0]

        total_inflow = totals["total_inflow"]
        total_outflow = totals["total_outflow"]
        inflow_count = totals["inflow_count"]
        outflow_count = totals["outflow_count"]
        total_transactions = totals["total_count"]

        # Process inflow categories
        inflow_by_category = [
            category_breakdown(cat, cat["total"], cat["count"], total_inflow) for cat in data["inflow_categories"]
        ]

        # Process outflow categories
        outflow_by_category = [
            category_breakdown(cat, cat["total"], cat["count"], total_outflow) for cat in data["outflow_categories"]
        ]

        # Calculate daily averages
        days = days_counted(start_date, end_date, today, totals["last_entry"])

        # [FIX] Async find for goals (second occurrence)
        goals = await goals_db.list_goals(book.id, currency=currency)

        goals_progress = [
            GoalProgress(
                goal_id=g["_id"],
                name=g["name"],
                target_amount=g["target_amount"],
                current_amount=g["current_amount"],
                progress_percentage=(g["current_amount"] / g["target_amount"] * 100) if g["target_amount"] > 0 else 0,
                status=g["status"],
                currency=currency
            )
            for g in goals
        ]

        total_allocated = sum(g["current_amount"] for g in goals)

        # Top categories
        top_income = inflow_by_category[0].category if inflow_by_category else None
        top_expense = outflow_by_category[0].category if outflow_by_category else None

        report = FinancialReport(
            period=report_request.period,
            start_date=start_date,
            end_date=end_date,
            total_inflow=total_inflow,
            total_outflow=total_outflow,
            net_balance=total_inflow - total_outflow,
            inflow_by_category=inflow_by_category,
            outflow_by_category=outflow_by_category,
            goals=goals_progress,
            total_allocated_to_goals=total_allocated,
            total_transactions=total_transactions,
            inflow_count=inflow_count,
            outflow_count=outflow_count,
            top_income_category=top_income,
            top_expense_category=top_expense,
            average_daily_inflow=total_inflow / days,
            average_daily_outflow=total_outflow / days,
            days_counted=days,
            currency=currency,
            generated_at=datetime.now(UTC),
            by_account=by_account
        )

        return report

    except HTTPException:
        raise
    except Exception as e:
        print(f"Error generating report: {str(e)}")
        import traceback
        traceback.print_exc()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to generate report: {str(e)}"
        )


@router.post("/generate-multi-currency", response_model=MultiCurrencyFinancialReport)
async def generate_multi_currency_report(
    report_request: ReportRequest,
    book: Book = Depends(get_book)
):
    """Generate a financial report with all currencies"""
    try:
        start_date, end_date = calculate_report_dates(
            report_request.period,
            report_request.start_date,
            report_request.end_date,
            user_zone(book.person),
        )

        all_transactions = await transactions_db.find_transactions(
            book.id, date_from=start_date, date_to=end_date, include_transfers=False
        )

        # Group by currency
        transactions_by_currency = {}
        for t in all_transactions:
            currency = t.get("currency", "usd")
            if currency not in transactions_by_currency:
                transactions_by_currency[currency] = []
            transactions_by_currency[currency].append(t)

        # Generate report for each currency
        accounts = await accounts_by_currency(book.id, start_date, end_date)
        currency_reports = []
        for currency_str, transactions in transactions_by_currency.items():
            report = generate_currency_report(transactions, currency_str, start_date, end_date,
                                              local_today(user_zone(book.person)), accounts.get(currency_str, []))
            currency_reports.append(report)

        # [FIX] Async fetch all goals
        all_goals = await goals_db.list_goals(book.id)

        goals_progress = [
            GoalProgress(
                goal_id=g["_id"],
                name=g["name"],
                target_amount=g["target_amount"],
                current_amount=g["current_amount"],
                progress_percentage=(g["current_amount"] / g["target_amount"] * 100) if g["target_amount"] > 0 else 0,
                status=g["status"],
                currency=g.get("currency", "usd")
            )
            for g in all_goals
        ]

        report = MultiCurrencyFinancialReport(
            period=report_request.period,
            start_date=start_date,
            end_date=end_date,
            currency_reports=currency_reports,
            goals=goals_progress,
            total_transactions=len(all_transactions),
            generated_at=datetime.now(UTC)
        )

        return report

    except HTTPException:
        raise
    except Exception as e:
        print(f"Error generating multi-currency report: {str(e)}")
        import traceback
        traceback.print_exc()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to generate report: {str(e)}"
        )


@router.post("/download")
async def download_report_pdf(
    report_request: ReportRequest,
    book: Book = Depends(get_book)
):
    """Generate and download a financial report as PDF (single currency only for now).

    Needs "reports" unlocked on the user's plan (Free: 403 plan_feature_locked). That is the only gate: the PDF is not
    an AI action, so nothing is counted and the hidden AI cost cap does not apply.
    """
    quota.require_unlocked(book.person, "reports")
    return await _download_report_pdf(report_request, book)


async def _download_report_pdf(report_request: ReportRequest, book: Book):
    try:
        # Determine currency: requested, or the book's
        currency = report_request.currency
        if currency is None:
            currency = await book_currency(book)

        # Generate the report (reuse the generate_report logic)
        start_date, end_date = calculate_report_dates(
            report_request.period,
            report_request.start_date,
            report_request.end_date,
            user_zone(book.person),
        )

        transactions = await transactions_db.find_transactions(
            book.id, currency=currency, date_from=start_date, date_to=end_date, include_transfers=False
        )

        accounts = await accounts_by_currency(book.id, start_date, end_date)
        currency_report = generate_currency_report(transactions, currency, start_date, end_date,
                                                   local_today(user_zone(book.person)), accounts.get(currency, []))

        # [FIX] Async fetch goals
        goals = await goals_db.list_goals(book.id, currency=currency)

        goals_progress = [
            GoalProgress(
                goal_id=g["_id"],
                name=g["name"],
                target_amount=g["target_amount"],
                current_amount=g["current_amount"],
                progress_percentage=(g["current_amount"] / g["target_amount"] * 100) if g["target_amount"] > 0 else 0,
                status=g["status"],
                currency=currency
            )
            for g in goals
        ]

        total_allocated = sum(g["current_amount"] for g in goals)

        top_income = currency_report.inflow_by_category[0].category if currency_report.inflow_by_category else None
        top_expense = currency_report.outflow_by_category[0].category if currency_report.outflow_by_category else None

        report = FinancialReport(
            period=report_request.period,
            start_date=start_date,
            end_date=end_date,
            total_inflow=currency_report.total_inflow,
            total_outflow=currency_report.total_outflow,
            net_balance=currency_report.net_balance,
            inflow_by_category=currency_report.inflow_by_category,
            outflow_by_category=currency_report.outflow_by_category,
            goals=goals_progress,
            total_allocated_to_goals=total_allocated,
            total_transactions=currency_report.total_transactions,
            inflow_count=currency_report.inflow_count,
            outflow_count=currency_report.outflow_count,
            top_income_category=top_income,
            top_expense_category=top_expense,
            average_daily_inflow=currency_report.average_daily_inflow,
            average_daily_outflow=currency_report.average_daily_outflow,
            days_counted=currency_report.days_counted,
            currency=currency,
            generated_at=datetime.now(UTC),
            by_account=currency_report.by_account
        )

        # Generate PDF with its times in the person's zone
        # "Generated For": the family's name for the family book, else the person's.
        generated_for = (book.family or {}).get("name", "") if book.is_family else book.person.get("name", "")
        pdf_buffer = await asyncio.to_thread(
            generate_financial_report_pdf,
            report,
            generated_for,
            user_zone(book.person),
            currency
        )

        # Create filename with currency
        period_name = report_request.period.value
        filename = f"financial_report_{currency}_{period_name}_{start_date.strftime('%Y%m%d')}_{end_date.strftime('%Y%m%d')}.pdf"

        return StreamingResponse(
            pdf_buffer,
            media_type="application/pdf",
            headers={"Content-Disposition": f"attachment; filename={filename}"}
        )

    except HTTPException:
        raise
    except Exception as e:
        print(f"Error generating PDF: {str(e)}")
        import traceback
        traceback.print_exc()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to generate PDF: {str(e)}"
        )


@router.get("/export.xlsx")
async def export_entries(
    start_date: CalendarDate = Query(..., description="First day (inclusive)"),
    end_date: CalendarDate = Query(..., description="Last day (inclusive)"),
    currency: Optional[CurrencyCode] = Query(None, description="The book's own when left out, as for the PDF"),
    book: Book = Depends(get_book)
):
    """The book's entries in the period as an Excel file, oldest first (excel_export), as the entries list shows them:
    moves too, without the payment legs of a family's bills. Same plan rule as the PDF ("reports"). More than MAX_ROWS
    entries are refused (422 export_too_long), never cut."""
    quota.require_unlocked(book.person, "reports")
    language = user_language(book.person)
    start, end = calculate_report_dates(ReportPeriod.CUSTOM, start_date, end_date, user_zone(book.person))
    currency = currency or await book_currency(book)

    entries = await transactions_db.find_transactions(book.id, currency=currency, date_from=start, date_to=end,
                                                      hide_payment_legs=book.is_family, limit=MAX_ROWS + 1)
    if len(entries) > MAX_ROWS:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail={
            "code": "export_too_long", "message": translate("export_too_long_msg", language, limit=f"{MAX_ROWS:,}")})
    entries.reverse()

    if book.is_family:  # who added and who it was for; which account a member paid from is never read here
        who = {"names": {m["id"]: m["display_name"] for m in await families_db.list_members(book.family["id"])},
               "for_whom": await families_db.beneficiaries_for([e["_id"] for e in entries])}
    else:
        who = {"accounts": {a["_id"]: a["name"] for a in await accounts_db.list_accounts(book.id)}}
    file = await asyncio.to_thread(entries_workbook, entries, language, **who)

    filename = f"entries_{currency}_{start_date:%Y%m%d}_{end_date:%Y%m%d}.xlsx"
    return StreamingResponse(
        file,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )
