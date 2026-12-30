import 'package:flutter/material.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/utils/date_picker_bounds.dart';
import 'package:frontend/widgets/entry_sheet.dart';

/// Asks for the day of an entry that is dated [date]: Today, Yesterday, or one
/// picked from the calendar. Null when it was closed without an answer. The
/// answer for the day of [date] is [date] itself, with its time.
Future<DateTime?> showDateSheet(BuildContext context, {required DateTime date}) {
  final l = AppLocalizations.of(context);
  final now = DateTime.now();
  final today = DateTime(now.year, now.month, now.day);
  final yesterday = DateTime(now.year, now.month, now.day - 1);
  final isToday = DateUtils.isSameDay(date, today);
  final isYesterday = DateUtils.isSameDay(date, yesterday);
  final isOther = !isToday && !isYesterday;
  return showEntrySheet<DateTime>(
    context,
    title: l.dateLabel,
    builder: (sheetContext) {
      void answer(DateTime day) => Navigator.pop(sheetContext, pickedDay(day, date));
      return SheetOptions(
        children: [
          SheetOption(icon: Icons.today_rounded, label: l.todayLabel, selected: isToday, onTap: () => answer(today)),
          SheetOption(
            icon: Icons.event_rounded,
            label: l.yesterdayLabel,
            selected: isYesterday,
            onTap: () => answer(yesterday),
          ),
          SheetOption(
            icon: Icons.edit_calendar_rounded,
            label: l.pickDateLabel,
            value: isOther ? AppDates.full(sheetContext, date) : null,
            selected: isOther,
            onTap: () async {
              final bounds = DatePickerBounds.clamped(
                initialDate: date,
                // A day that is outside the usual bounds stays pickable, not
                // moved into them.
                firstDate: date.isBefore(DateTime(2000)) ? date : DateTime(2000),
                lastDate: laterDate(DateTime.now().add(const Duration(days: 365)), date),
              );
              final picked = await showDatePicker(
                context: sheetContext,
                initialDate: bounds.initialDate,
                firstDate: bounds.firstDate,
                lastDate: bounds.lastDate,
              );
              if (picked != null && sheetContext.mounted) answer(picked);
            },
          ),
        ],
      );
    },
  );
}
