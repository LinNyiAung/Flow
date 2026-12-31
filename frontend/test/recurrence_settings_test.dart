// The Repeat panel.
import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/recurring_transaction.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/widgets/entry_sheet.dart';
import 'package:frontend/widgets/recurrence_settings.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'support/panel_support.dart';

final _date = DateTime(2026, 11, 5); // a Thursday
final _en = AppLocalizations(const Locale('en'));

/// The bodies of the preview requests, and what the server answers them with.
final _asked = <Map<String, dynamic>>[];
Future<List<String>> Function(Map<String, dynamic> body)? _answer;

Future<List<TransactionRecurrence?>> _pump(
  WidgetTester tester, {
  TransactionRecurrence? initial,
  bool canBeOff = false,
}) async {
  final changes = <TransactionRecurrence?>[];
  await tester.pumpWidget(
    MaterialApp(
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      supportedLocales: const [Locale('en'), Locale('my')],
      home: Scaffold(
        body: SingleChildScrollView(
          child: RecurrenceSettings(
            initialRecurrence: initial,
            transactionDate: _date,
            canBeOff: canBeOff,
            onRecurrenceChanged: changes.add,
          ),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
  return changes;
}

Future<List<TransactionRecurrence?>> _openSheet(
  WidgetTester tester, {
  TransactionRecurrence? initial,
  bool canBeOff = true,
  String lang = 'en',
  bool settle = true,
}) async {
  final changes = <TransactionRecurrence?>[];
  await openPanel<void>(
    tester,
    (context) => showRepeatSheet(context, initial: initial, date: _date, canBeOff: canBeOff, onChanged: changes.add),
    lang: lang,
    settle: settle,
  );
  return changes;
}

Future<void> _tap(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.pumpAndSettle();
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

Finder _chip(String label) => find.widgetWithText(SheetChip, label);

List<String> _chosen(WidgetTester tester) => [
      for (final chip in tester.widgetList<SheetChip>(find.byType(SheetChip)))
        if (chip.selected) chip.label,
    ];

TransactionRecurrence _weekly({DateTime? endDate}) => TransactionRecurrence(
      enabled: true,
      config: RecurrenceConfig(frequency: RecurrenceFrequency.weekly, dayOfWeek: 2, endDate: endDate),
    );

void main() {
  setUp(() {
    SharedPreferences.setMockInitialValues({'access_token': 'tok'});
    _asked.clear();
    _answer = null;
    ApiService.httpClientOverride = MockClient((request) async {
      final body = jsonDecode(request.body) as Map<String, dynamic>;
      _asked.add(body);
      final dates = await (_answer?.call(body) ?? Future.value(['2026-12-05T00:00:00', '2027-01-05T00:00:00']));
      return http.Response(jsonEncode({'occurrences': dates}), 200);
    });
  });
  tearDown(() => ApiService.httpClientOverride = null);

  testWidgets('has no on/off switch of its own; the schedule shows straight away', (tester) async {
    await _pump(tester);
    expect(find.byType(Switch), findsNothing);
    expect(find.text('Recurring Transaction'), findsNothing);
    expect(find.text('Monthly'), findsOneWidget);
    expect(find.text('Weekly'), findsOneWidget);
    expect(find.text(_en.offLabel), findsNothing);
  });

  testWidgets('opening without a recurrence turns repeat on with a monthly default', (tester) async {
    final changes = await _pump(tester);
    expect(changes, hasLength(1));
    final r = changes.single!;
    expect(r.enabled, isTrue);
    expect(r.config!.frequency, RecurrenceFrequency.monthly);
    expect(r.config!.dayOfMonth, 5);
  });

  testWidgets('opening an existing schedule keeps it and reports nothing', (tester) async {
    final changes = await _pump(tester, initial: _weekly());
    expect(changes, isEmpty);
    expect(find.text('Repeat On'), findsOneWidget);
    expect(_chosen(tester), ['Weekly', 'Wed']);
  });

  testWidgets('choosing a frequency reports the new schedule', (tester) async {
    final changes = await _pump(tester);
    await _tap(tester, _chip('Weekly'));
    final r = changes.last!;
    expect(r.enabled, isTrue);
    expect(r.config!.frequency, RecurrenceFrequency.weekly);
    expect(r.config!.dayOfWeek, 3); // Thursday, 0 = Monday
    expect(r.lastCreatedDate, _date);
  });

  testWidgets('with Off: it is the choice, and nothing is reported or asked until another is made', (tester) async {
    final changes = await _openSheet(tester);
    expect(find.text(_en.repeatLabel), findsOneWidget);
    expect(_chosen(tester), [_en.offLabel]);
    expect([for (final c in tester.widgetList<SheetChip>(find.byType(SheetChip))) c.label],
        ['Off', 'Daily', 'Weekly', 'Monthly', 'Yearly']);
    expect(find.text(_en.endDate), findsNothing);
    expect(find.text(_en.next5Occurrences), findsNothing);
    expect(changes, isEmpty);
    expect(_asked, isEmpty);

    await _tap(tester, _chip('Daily'));
    expect(changes.last!.config!.frequency, RecurrenceFrequency.daily);
    expect(changes.last!.config!.dayOfMonth, isNull);
    expect(find.text(_en.next5Occurrences), findsOneWidget);
    await _tap(tester, _chip('Off'));
    expect(changes.last, isNull);
    expect(find.text(_en.next5Occurrences), findsNothing);
  });

  testWidgets('monthly: the day of the month', (tester) async {
    final changes = await _openSheet(tester);
    await _tap(tester, _chip('Monthly'));
    expect(find.text(_en.dayOfMonth), findsOneWidget);
    expect(_chosen(tester), ['Monthly', '5']);
    await _tap(tester, _chip('31'));
    final config = changes.last!.config!;
    expect((config.frequency, config.dayOfMonth, config.dayOfWeek, config.month, config.dayOfYear),
        (RecurrenceFrequency.monthly, 31, null, null, null));
  });

  testWidgets('yearly: the month and the day', (tester) async {
    final changes = await _openSheet(tester);
    await _tap(tester, _chip('Yearly'));
    expect(_chosen(tester), ['Yearly', 'Nov', '5']);
    await _tap(tester, _chip('Mar'));
    await _tap(tester, _chip('17'));
    final config = changes.last!.config!;
    expect((config.frequency, config.month, config.dayOfYear, config.dayOfMonth),
        (RecurrenceFrequency.annually, 3, 17, null));
  });

  testWidgets('weekly: the day of the week, read out in full', (tester) async {
    final semantics = tester.ensureSemantics();
    final changes = await _openSheet(tester);
    await _tap(tester, _chip('Weekly'));
    expect(tester.getSemantics(_chip('Thu')), containsSemantics(isSelected: true, isButton: true, label: 'Thursday'));
    await _tap(tester, _chip('Sun'));
    expect(changes.last!.config!.dayOfWeek, 6);
    semantics.dispose();
  });

  testWidgets('an end date is set from the calendar and can be taken away', (tester) async {
    final changes = await _openSheet(tester, initial: _weekly());
    expect(find.text(_en.neverEnds), findsOneWidget);
    expect(find.byTooltip(_en.removeEndDate), findsNothing);
    await _tap(tester, find.text(_en.endDate));
    await tester.tap(find.text('OK'));
    await tester.pumpAndSettle();
    expect(changes.last!.config!.endDate, isNotNull);
    expect(find.text(_en.neverEnds), findsNothing);
    await _tap(tester, find.byTooltip(_en.removeEndDate));
    expect(changes.last!.config!.endDate, isNull);
    expect(find.text(_en.neverEnds), findsOneWidget);
  });

  testWidgets('the next dates come from the server, for the choice that shows', (tester) async {
    await _openSheet(tester, initial: _weekly());
    expect(_asked.single['frequency'], 'weekly');
    // A date breaks nowhere inside itself.
    final expected = [DateTime(2026, 12, 5), DateTime(2027, 1, 5)]
        .map((d) => AppDates.compactDayIn(d, locale: 'en').replaceAll(' ', '\u00a0'))
        .join(', ');
    expect(tester.widget<Text>(find.byKey(const ValueKey('repeat-next-dates'))).data, expected);
  });

  testWidgets('nothing moves while the dates are read', (tester) async {
    await _openSheet(tester, initial: _weekly());
    final before = tester.getTopLeft(_chip('Fri'));
    final slow = Completer<List<String>>();
    _answer = (_) => slow.future;
    await tester.tap(_chip('Fri'));
    await tester.pump();
    expect(find.byType(CircularProgressIndicator), findsOneWidget);
    expect(tester.getTopLeft(_chip('Fri')), before);
    slow.complete(['2026-12-04T00:00:00', '2027-01-01T00:00:00']);
    await tester.pumpAndSettle();
    expect(tester.getTopLeft(_chip('Fri')), before);
  });

  testWidgets('dates that could not be read leave none of the choice before', (tester) async {
    await _openSheet(tester, initial: _weekly());
    expect(find.byKey(const ValueKey('repeat-next-dates')), findsOneWidget);
    _answer = (_) async => throw Exception('no');
    await _tap(tester, _chip('Daily'));
    expect(find.byKey(const ValueKey('repeat-next-dates')), findsNothing);
    expect(find.text(_en.noUpcomingOccurrences), findsOneWidget);
  });

  testWidgets('another frequency for a saved schedule has its day chosen and sent', (tester) async {
    final changes = await _openSheet(tester, initial: _weekly(), canBeOff: false);
    await _tap(tester, _chip('Monthly'));
    expect(_chosen(tester), ['Monthly', '5']);
    expect(changes.last!.config!.dayOfMonth, 5);
    expect(_asked.last['day_of_month'], 5);
    await _tap(tester, _chip('Yearly'));
    expect(_chosen(tester), ['Yearly', 'Nov', '5']);
    expect((changes.last!.config!.month, changes.last!.config!.dayOfYear), (11, 5));
    expect((_asked.last['month'], _asked.last['day_of_year']), (11, 5));
  });

  testWidgets('a monthly schedule turned weekly takes the weekday of the date', (tester) async {
    final changes = await _openSheet(
      tester,
      initial: TransactionRecurrence(
        enabled: true,
        config: RecurrenceConfig(frequency: RecurrenceFrequency.monthly, dayOfMonth: 20),
      ),
      canBeOff: false,
    );
    await _tap(tester, _chip('Weekly'));
    expect(_chosen(tester), ['Weekly', 'Thu']);
    expect(changes.last!.config!.dayOfWeek, 3);
  });

  for (final width in [320.0, 360.0, 390.0]) {
    testWidgets('day and weekday chips are at least 44 wide on a phone of $width', (tester) async {
      tester.view.physicalSize = Size(width, 740);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      await _openSheet(tester);
      for (final (frequency, chip) in [('Monthly', '31'), ('Weekly', 'Sun')]) {
        await _tap(tester, _chip(frequency));
        expect(tester.getSize(_chip(chip)).width, greaterThanOrEqualTo(44), reason: frequency);
      }
    });
  }

  testWidgets('a late answer for an earlier choice is not shown', (tester) async {
    final slow = Completer<List<String>>();
    _answer = (body) => body['frequency'] == 'weekly' ? slow.future : Future.value(<String>[]);
    await _openSheet(tester, initial: _weekly(), settle: false);
    await tester.tap(_chip('Daily'));
    await tester.pumpAndSettle();
    slow.complete(['2026-12-05T00:00:00']);
    await tester.pumpAndSettle();
    expect(find.text(_en.noUpcomingOccurrences), findsOneWidget);
  });

  testWidgets('closing while the dates are read is safe', (tester) async {
    final slow = Completer<List<String>>();
    _answer = (_) => slow.future;
    await _openSheet(tester, initial: _weekly(), settle: false);
    expect(find.byType(CircularProgressIndicator), findsOneWidget);
    await tester.tap(find.text(_en.doneLabel));
    await tester.pumpAndSettle();
    slow.complete(['2026-12-05T00:00:00']);
    await tester.pumpAndSettle();
    expect(find.byType(RecurrenceSettings), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('for a repeat that is there: no Off', (tester) async {
    await _openSheet(tester, initial: _weekly(), canBeOff: false);
    expect(_chip(_en.offLabel), findsNothing);
  });

  for (final lang in ['en', 'my']) {
    testWidgets('$lang: every choice fits 320 x 568 with large text, Done in sight', (tester) async {
      smallPhone(tester);
      final l = AppLocalizations(Locale(lang));
      await _openSheet(tester, lang: lang);
      for (final label in [l.weekly, l.monthly, l.yearly, l.daily]) {
        await _tap(tester, _chip(label).first);
        expect(tester.takeException(), isNull, reason: label);
        expect(find.text(l.doneLabel).hitTestable(), findsOneWidget);
      }
    });
  }
}
