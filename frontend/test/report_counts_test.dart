import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/report.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/screens/report/reports_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'support/entry_rows_support.dart';

/// The report over all currencies counts one as one.
Map<String, dynamic> _currency(String code, int entries) => {
      'currency': code,
      'total_inflow': 0,
      'total_outflow': 100,
      'net_balance': -100,
      'inflow_by_category': [],
      'outflow_by_category': [],
      'total_transactions': entries,
      'inflow_count': 0,
      'outflow_count': entries,
      'average_daily_inflow': 0,
      'average_daily_outflow': 3,
    };

/// The month in kyat, that the page opens with.
FinancialReport _month() => FinancialReport(
      period: ReportPeriod.month,
      startDate: DateTime(2026, 11, 1),
      endDate: DateTime(2026, 11, 30, 23, 59, 59),
      totalInflow: 0,
      totalOutflow: 100,
      netBalance: -100,
      inflowByCategory: const [],
      outflowByCategory: const [],
      goals: const [],
      totalAllocatedToGoals: 0,
      totalTransactions: 12,
      inflowCount: 0,
      outflowCount: 12,
      averageDailyInflow: 0,
      averageDailyOutflow: 3,
      generatedAt: DateTime(2026, 11, 30),
      currency: Currency.mmk,
    );

Future<void> _open(WidgetTester tester, Locale locale, List<Map<String, dynamic>> currencies) async {
  startServer();
  final serve = ApiService.httpClientOverride!;
  ApiService.httpClientOverride = MockClient((request) async {
    if (request.url.path == '/api/reports/generate-multi-currency') {
      return jsonAnswer({
        'period': 'month',
        'start_date': '2026-11-01T00:00:00',
        'end_date': '2026-11-30T23:59:59',
        'currency_reports': currencies,
        'goals': [],
        'total_transactions': currencies.fold<int>(0, (sum, c) => sum + (c['total_transactions'] as int)),
        'generated_at': '2026-11-30T10:00:00+00:00',
      });
    }
    return http.Response.fromStream(await serve.send(http.Request(request.method, request.url)
      ..headers.addAll(request.headers)
      ..bodyBytes = utf8.encode(request.body)));
  });
  final screen = ReportsScreen(
    reportLoader: ({required period, startDate, endDate, currency}) async => _month(),
  );
  // Wide: the letters of the test font are all as wide as they are high.
  await openScreen(tester, screen, locale: locale, size: const Size(800, 2400));
  final l = locale.languageCode == 'my' ? my : en;
  await tester.tap(find.byIcon(Icons.expand_more_rounded).first);
  await tester.pumpAndSettle();
  await tester.tap(find.widgetWithText(ListTile, l.allCurrencies));
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('one entry in one currency', (tester) async {
    await _open(tester, const Locale('en'), [_currency('mmk', 1)]);
    expect(find.textContaining('· 1 entry · 1 currency'), findsOneWidget);
    expect(find.text('1 entry'), findsOneWidget);
  });

  testWidgets('several', (tester) async {
    await _open(tester, const Locale('en'), [_currency('mmk', 2), _currency('usd', 1)]);
    expect(find.textContaining('· 3 entries · 2 currencies'), findsOneWidget);
    expect(find.text('2 entries'), findsOneWidget);
  });

  testWidgets('Myanmar', (tester) async {
    await _open(tester, const Locale('my'), [_currency('mmk', 1)]);
    expect(find.textContaining('· စာရင်း 1 ခု · ငွေကြေး 1 မျိုး'), findsOneWidget);
  });
}
