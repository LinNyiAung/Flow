// The Date panel: Today, Yesterday, or a day from the calendar.
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/widgets/date_sheet.dart';
import 'package:frontend/widgets/entry_sheet.dart';

import 'support/panel_support.dart';

final _en = AppLocalizations(const Locale('en'));

Future<List<DateTime?>> _open(WidgetTester tester, DateTime date, {String lang = 'en'}) =>
    openPanel<DateTime>(tester, (context) => showDateSheet(context, date: date), lang: lang);

/// The labels of the ticked rows.
List<String> _ticked(WidgetTester tester) => [
      for (final row in tester.widgetList<SheetOption>(find.byType(SheetOption)))
        if (row.selected) row.label,
    ];

void main() {
  final now = DateTime.now();
  final today = DateTime(now.year, now.month, now.day);
  final yesterday = DateTime(now.year, now.month, now.day - 1);
  final earlier = DateTime(2026, 3, 9, 14, 30);

  testWidgets('today is ticked, and keeps its time', (tester) async {
    final held = DateTime(now.year, now.month, now.day, 8, 15);
    final answers = await _open(tester, held);
    expect(find.text(_en.dateLabel), findsOneWidget);
    expect(_ticked(tester), [_en.todayLabel]);
    await tester.tap(find.text(_en.todayLabel));
    await tester.pumpAndSettle();
    expect(answers.single, held);
  });

  testWidgets('yesterday answers the day before', (tester) async {
    final answers = await _open(tester, today);
    await tester.tap(find.text(_en.yesterdayLabel));
    await tester.pumpAndSettle();
    expect(answers.single, yesterday);
  });

  testWidgets('yesterday is ticked when it is that day', (tester) async {
    await _open(tester, yesterday);
    expect(_ticked(tester), [_en.yesterdayLabel]);
  });

  testWidgets('another day is ticked on Pick a date, which shows it and opens the calendar there', (tester) async {
    final answers = await _open(tester, earlier);
    expect(_ticked(tester), [_en.pickDateLabel]);
    expect(find.text('9 Mar 2026'), findsOneWidget);
    await tester.tap(find.text(_en.pickDateLabel));
    await tester.pumpAndSettle();
    final calendar = tester.widget<DatePickerDialog>(find.byType(DatePickerDialog));
    expect(calendar.initialDate, DateTime(2026, 3, 9));
    expect(calendar.firstDate, DateTime(2000));
    await tester.tap(find.text('OK'));
    await tester.pumpAndSettle();
    // The day that was there keeps its time.
    expect(answers.single, earlier);
  });

  testWidgets('a day picked from the calendar is the answer', (tester) async {
    final answers = await _open(tester, earlier);
    await tester.tap(find.text(_en.pickDateLabel));
    await tester.pumpAndSettle();
    await tester.tap(find.text('17'));
    await tester.tap(find.text('OK'));
    await tester.pumpAndSettle();
    expect(answers.single, DateTime(2026, 3, 17));
  });

  for (final (name, held) in [
    ('more than a year ahead', DateTime(now.year + 2, 5, 14, 9, 30)),
    ('before 2000', DateTime(1998, 5, 14, 9, 30)),
  ]) {
    testWidgets('a day $name is not moved by the calendar', (tester) async {
      final answers = await _open(tester, held);
      await tester.tap(find.text(_en.pickDateLabel));
      await tester.pumpAndSettle();
      await tester.tap(find.text('OK'));
      await tester.pumpAndSettle();
      expect(answers.single, held);
    });
  }

  testWidgets('leaving the calendar or the panel answers nothing', (tester) async {
    final answers = await _open(tester, earlier);
    await tester.tap(find.text(_en.pickDateLabel));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Cancel'));
    await tester.pumpAndSettle();
    expect(answers, isEmpty);
    await tester.tap(find.byTooltip(_en.close));
    await tester.pumpAndSettle();
    expect(answers.single, isNull);
  });

  for (final lang in ['en', 'my']) {
    testWidgets('$lang: fits 320 x 568 with large text', (tester) async {
      smallPhone(tester);
      await _open(tester, earlier, lang: lang);
      expect(tester.takeException(), isNull);
    });
  }
}
