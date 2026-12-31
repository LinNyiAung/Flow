import 'package:flutter/widgets.dart';
import 'package:intl/intl.dart';
import 'package:frontend/utils/date_locale.dart';

/// The app's one set of user-visible date formats. Month names follow the
/// app's language (Myanmar month names in Myanmar, via [dateLocaleOf]). In
/// Myanmar a month is always written in full: its short names ("နို", "ဒီ")
/// are words of their own.
///
/// Only for dates people read. Dates sent to the server keep their own
/// fixed formats, and relative times ("10m ago") stay as they are.
///
/// Each format has a `BuildContext` form for widgets and a `locale` form
/// (pure, for models and tests).
class AppDates {
  AppDates._();

  static String _month(String? locale) => (locale ?? '').startsWith('my') ? 'MMMM' : 'MMM';

  /// "Nov".
  static String monthIn(DateTime date, {String? locale}) => DateFormat(_month(locale), locale).format(date);

  /// "Nov 2026".
  static String monthYearIn(DateTime date, {String? locale}) => DateFormat('${_month(locale)} y', locale).format(date);

  /// "10 Nov", whatever the year.
  static String dayMonthIn(DateTime date, {String? locale}) => DateFormat('d ${_month(locale)}', locale).format(date);

  /// "Tue, 10 Nov".
  static String weekdayIn(DateTime date, {String? locale}) =>
      DateFormat('EEE, d ${_month(locale)}', locale).format(date);

  /// "Tue, 10 Nov"; "Mon, 10 Nov 2025" when [date] isn't in [now]'s year.
  static String weekdayCompactIn(DateTime date, {String? locale, DateTime? now}) =>
      date.year == (now ?? DateTime.now()).year
          ? weekdayIn(date, locale: locale)
          : DateFormat('EEE, d ${_month(locale)} y', locale).format(date);

  /// "10 Nov, 7:57 AM".
  static String dayTimeIn(DateTime date, {String? locale}) =>
      '${dayMonthIn(date, locale: locale)}, ${DateFormat('h:mm a', locale).format(date)}';

  /// "10 Nov"; "10 Nov 2025" when [date] isn't in [now]'s year.
  static String compactDayIn(DateTime date, {String? locale, DateTime? now}) {
    final current = now ?? DateTime.now();
    return date.year == current.year
        ? dayMonthIn(date, locale: locale)
        : fullIn(date, locale: locale);
  }

  /// "10 Nov 2026".
  static String fullIn(DateTime date, {String? locale}) =>
      DateFormat('d ${_month(locale)} y', locale).format(date);

  /// "10 Nov 2026, 7:57 AM".
  static String dateTimeIn(DateTime date, {String? locale}) =>
      '${fullIn(date, locale: locale)}, ${DateFormat('h:mm a', locale).format(date)}';

  /// "1 Nov – 30 Nov 2026"; both years when they differ
  /// ("20 Dec 2025 – 19 Jan 2026").
  static String rangeIn(DateTime start, DateTime end, {String? locale}) {
    final from = start.year == end.year ? dayMonthIn(start, locale: locale) : fullIn(start, locale: locale);
    return '$from – ${fullIn(end, locale: locale)}';
  }

  static String compactDay(BuildContext context, DateTime date, {DateTime? now}) =>
      compactDayIn(date, locale: dateLocaleOf(context), now: now);

  static String weekdayCompact(BuildContext context, DateTime date, {DateTime? now}) =>
      weekdayCompactIn(date, locale: dateLocaleOf(context), now: now);

  static String full(BuildContext context, DateTime date) => fullIn(date, locale: dateLocaleOf(context));

  static String dateTime(BuildContext context, DateTime date) => dateTimeIn(date, locale: dateLocaleOf(context));

  static String range(BuildContext context, DateTime start, DateTime end) =>
      rangeIn(start, end, locale: dateLocaleOf(context));
}
