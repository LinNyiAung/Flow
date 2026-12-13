import 'package:frontend/models/recurring_transaction.dart';
import 'package:frontend/services/localization_service.dart';

const _weekdayKeys = [
  'weekdayMonday',
  'weekdayTuesday',
  'weekdayWednesday',
  'weekdayThursday',
  'weekdayFriday',
  'weekdaySaturday',
  'weekdaySunday',
];

const _monthKeys = [
  'monthJanuary',
  'monthFebruary',
  'monthMarch',
  'monthApril',
  'monthMay',
  'monthJune',
  'monthJuly',
  'monthAugust',
  'monthSeptember',
  'monthOctober',
  'monthNovember',
  'monthDecember',
];

/// "1st", "2nd", "11th" in English; the plain number in Myanmar.
String _day(int n, AppLocalizations l) {
  if (l.locale.languageCode != 'en') return '$n';
  if (n >= 11 && n <= 13) return '${n}th';
  switch (n % 10) {
    case 1:
      return '${n}st';
    case 2:
      return '${n}nd';
    case 3:
      return '${n}rd';
    default:
      return '${n}th';
  }
}

/// The schedule in words, in the app's language: "Monthly on the 1st",
/// "Every Monday", "Daily", "Every year on 5 March".
String repeatScheduleText(RecurrenceConfig c, AppLocalizations l) {
  switch (c.frequency) {
    case RecurrenceFrequency.daily:
      return l.translate('repeatDaily');
    case RecurrenceFrequency.weekly:
      final i = (c.dayOfWeek ?? 0).clamp(0, 6);
      return l.translate('repeatWeeklyOn').replaceAll('{day}', l.translate(_weekdayKeys[i]));
    case RecurrenceFrequency.monthly:
      return l.translate('repeatMonthlyOn').replaceAll('{day}', _day(c.dayOfMonth ?? 1, l));
    case RecurrenceFrequency.annually:
      final m = ((c.month ?? 1) - 1).clamp(0, 11);
      return l
          .translate('repeatAnnuallyOn')
          .replaceAll('{day}', '${c.dayOfYear ?? 1}')
          .replaceAll('{month}', l.translate(_monthKeys[m]));
  }
}
