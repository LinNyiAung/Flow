"""The app's own clock, for the dates a test writes on entries and budgets.

An entry's date is what the clock on the person's wall says, and "today", "this month" and a running budget go by it. The
people a suite registers have no saved time zone, so theirs is the app's default (tz_utils.default_zone, Yangon). Taken
from UTC or from this computer's clock instead, the dates are a day off for part of every day, and on the 1st they are in
another month: the suites used to fail on the 1st before 06:30 in Yangon.

Not for real moments (when a plan ends, when a row was made): those stay datetime.now(UTC).
"""
import os
import sys
from datetime import UTC, date, datetime

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend"))
from tz_utils import default_zone, local_now  # noqa: E402


def app_now() -> datetime:
    """The app's wall clock now. Marked UTC only because the suites send dates with an offset, which the app drops."""
    return local_now(default_zone()).replace(microsecond=0, tzinfo=UTC)


def app_today() -> date:
    return app_now().date()
