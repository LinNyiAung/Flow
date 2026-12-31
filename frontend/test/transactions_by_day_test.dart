import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/transactions/transactions_list_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/utils/date_parsing.dart';
import 'package:frontend/widgets/app_list_row.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// The entries list, day by day.

class _Notifications extends NotificationProvider {
  @override
  Future<void> fetchUnreadCount() async {}
}

final _now = DateTime.now();
DateTime _daysAgo(int n) => DateTime(_now.year, _now.month, _now.day - n);

List<Map<String, dynamic>> _entries = [];

Map<String, dynamic> _entry(DateTime day, num amount,
        {String type = 'outflow', String sub = 'Lunch', String currency = 'mmk', String? move}) =>
    {
      'id': 'e${_entries.length}-$amount-$sub-${day.day}',
      'book_id': 'u1',
      'type': type,
      'main_category': 'Food',
      'sub_category': sub,
      'date': '${toCalendarDateString(day)}T09:30:00',
      'amount': amount,
      'currency': currency,
      if (move != null) ...{'move_id': move, 'move_kind': 'own_accounts'},
      'created_at': '2026-11-10T12:00:00Z',
      'updated_at': '2026-11-10T12:00:00Z',
    };

Future<void> _open(WidgetTester tester, {String lang = 'en', Size size = const Size(390, 1600), double text = 1}) async {
  tester.view.physicalSize = size * 3;
  tester.view.devicePixelRatio = 3;
  tester.platformDispatcher.textScaleFactorTestValue = text;
  addTearDown(tester.view.reset);
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => AuthProvider()),
      ChangeNotifierProvider<TransactionProvider>(create: (_) => TransactionProvider()),
      ChangeNotifierProvider<AccountProvider>(create: (_) => AccountProvider()),
      ChangeNotifierProvider<NotificationProvider>(create: (_) => _Notifications()),
      ChangeNotifierProvider<PlanProvider>(create: (_) => PlanProvider()),
    ],
    child: MaterialApp(
      locale: Locale(lang),
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      supportedLocales: const [Locale('en'), Locale('my')],
      home: const TransactionsListScreen(),
    ),
  ));
  await _some(tester);
}

/// Not pumpAndSettle: the "loading more" circle never stops.
Future<void> _some(WidgetTester tester) async {
  for (var i = 0; i < 10; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

Finder _heading(DateTime day) => find.byKey(ValueKey('day-heading-${toCalendarDateString(day)}'));

List<String> _texts(WidgetTester tester, DateTime day) => tester
    .widgetList<Text>(find.descendant(of: _heading(day), matching: find.byType(Text)))
    .map((t) => t.data!)
    .toList();

void main() {
  setUp(() {
    SharedPreferences.setMockInitialValues({'access_token': 'tok'});
    _entries = [];
    ApiService.httpClientOverride = MockClient((request) async {
      final body = request.url.path == '/api/transactions'
          ? _entries.take(int.parse(request.url.queryParameters['limit']!)).toList()
          : request.url.path == '/api/accounts'
              ? {'accounts': [], 'last_used': {}, 'family_wallet': null}
              : {};
      return http.Response(jsonEncode(body), 200, headers: {'content-type': 'application/json; charset=utf-8'});
    });
  });
  tearDown(() => ApiService.httpClientOverride = null);

  for (final lang in ['en', 'my']) {
    testWidgets('$lang: Today, Yesterday and the date, each over its own entries and total', (tester) async {
      final l = AppLocalizations(Locale(lang));
      _entries = [
        _entry(_daysAgo(0), 8000, sub: 'Groceries'),
        _entry(_daysAgo(0), 4500, sub: 'Taxi'),
        _entry(_daysAgo(1), 500000, type: 'inflow', sub: 'Salary'),
        _entry(_daysAgo(1), 10000),
        _entry(_daysAgo(3), 35000, sub: 'Clothing'),
      ];
      await _open(tester, lang: lang);
      expect(_texts(tester, _daysAgo(0)), [l.todayLabel, '-Ks12,500']);
      expect(_texts(tester, _daysAgo(1)), [l.yesterdayLabel, '+Ks490,000']);
      expect(_texts(tester, _daysAgo(3)), [AppDates.weekdayCompactIn(_daysAgo(3), locale: lang), '-Ks35,000']);

      double top(Finder f) => tester.getTopLeft(f).dy;
      final order = [
        top(_heading(_daysAgo(0))), top(find.text('Groceries')), top(find.text('Taxi')),
        top(_heading(_daysAgo(1))), top(find.text('Salary')), top(find.text('Lunch')),
        top(_heading(_daysAgo(3))), top(find.text('Clothing')),
      ];
      expect(order, orderedEquals([...order]..sort()));
      // Every row keeps its own date.
      for (final (sub, days) in [('Taxi', 0), ('Lunch', 1), ('Clothing', 3)]) {
        final row = find.ancestor(of: find.text(sub), matching: find.byType(AppListRow));
        expect(find.descendant(of: row, matching: find.text(AppDates.compactDayIn(_daysAgo(days), locale: lang))),
            findsOneWidget, reason: sub);
      }
    });
  }

  testWidgets('a day of two currencies, or of moves only, has no total; a move never counts', (tester) async {
    _entries = [
      _entry(_daysAgo(0), 5, currency: 'usd'),
      _entry(_daysAgo(0), 1000),
      _entry(_daysAgo(1), 9000, move: 'm1'),
      _entry(_daysAgo(1), 9000, type: 'inflow', move: 'm1'),
      _entry(_daysAgo(2), 7000, move: 'm2'),
      _entry(_daysAgo(2), 300),
    ];
    await _open(tester);
    expect(_texts(tester, _daysAgo(0)), hasLength(1));
    expect(_texts(tester, _daysAgo(1)), hasLength(1));
    expect(_texts(tester, _daysAgo(2)).last, '-Ks300');
  });

  testWidgets('the last day has no total until all of its entries are here', (tester) async {
    _entries = [
      _entry(_daysAgo(0), 100),
      for (var i = 0; i < 70; i++) _entry(_daysAgo(1), 10),
    ];
    // High enough for the first 50, so nothing more is asked for yet.
    await _open(tester, size: const Size(390, 3000));
    expect(_texts(tester, _daysAgo(0)).last, '-Ks100');
    expect(_texts(tester, _daysAgo(1)), ['Yesterday'], reason: '49 of its 70 entries are here');
    await tester.drag(find.byType(ListView), const Offset(0, -6000));
    await _some(tester);
    await tester.drag(find.byType(ListView), const Offset(0, 9000));
    await _some(tester);
    expect(_texts(tester, _daysAgo(1)), ['Yesterday', '-Ks700']);
  });

  testWidgets('another year is named', (tester) async {
    final day = DateTime(_now.year - 2, 3, 5);
    _entries = [_entry(day, 100)];
    await _open(tester);
    expect(_texts(tester, day).first, endsWith('5 Mar ${day.year}'));
  });

  testWidgets('a screen reader hears each day as a heading', (tester) async {
    final semantics = tester.ensureSemantics();
    _entries = [_entry(_daysAgo(0), 100)];
    await _open(tester);
    // With what the day comes to.
    expect(tester.getSemantics(find.text('Today')), containsSemantics(isHeader: true, label: 'Today\n-Ks100'));
    semantics.dispose();
  });

  for (final lang in ['en', 'my']) {
    testWidgets('$lang: fits a small phone with very large text', (tester) async {
      _entries = [_entry(_daysAgo(0), 123456789012), _entry(DateTime(_now.year - 1, 9, 28), 987654321012)];
      await _open(tester, lang: lang, size: const Size(320, 1600), text: 2);
      expect(tester.takeException(), isNull);
      for (final day in [_daysAgo(0), DateTime(_now.year - 1, 9, 28)]) {
        for (final e in find.descendant(of: _heading(day), matching: find.byType(Text)).evaluate()) {
          final rect = tester.getRect(find.byWidget(e.widget));
          expect(rect.left, greaterThanOrEqualTo(0));
          expect(rect.right, lessThanOrEqualTo(320));
        }
      }
    });
  }
}
