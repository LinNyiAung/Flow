import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/plan_status.dart';
import 'package:frontend/models/report.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/screens/report/reports_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// The "By account" section of the report, for one currency and for all.

class _Auth extends AuthProvider {
  @override
  Currency get defaultCurrency => Currency.mmk;
}

class _Books extends BookModeProvider {
  @override
  bool get isFamily => true;
}

Map<String, dynamic> _account(
  String name, {
  num endBalance = 0,
  num income = 0,
  num spending = 0,
  num movedIn = 0,
  num movedOut = 0,
  num paidForFamily = 0,
}) =>
    {
      'account_id': name,
      'name': name,
      'kind': 'cash',
      'archived': false,
      'income': income,
      'spending': spending,
      'moved_in': movedIn,
      'moved_out': movedOut,
      'paid_for_family': paidForFamily,
      'end_balance': endBalance,
      'income_count': 1,
      'spending_count': 1,
    };

final _two = [
  _account('Wallet', endBalance: 7000, income: 9000, spending: 2000),
  _account('KBZPay', endBalance: -500, movedIn: 100, movedOut: 250, paidForFamily: 350),
];

/// One currency's figures as the server sends them; no `by_account` when
/// [accounts] is null (an older server).
Map<String, dynamic> _currency(List<Map<String, dynamic>>? accounts) => {
      'currency': 'mmk',
      'total_inflow': 9000,
      'total_outflow': 2000,
      'net_balance': 7000,
      'inflow_by_category': [],
      'outflow_by_category': [
        {
          'category': 'Food > Lunch',
          'main_category': 'Food',
          'amount': 2000,
          'percentage': 100,
          'transaction_count': 1,
        }
      ],
      'total_transactions': 2,
      'inflow_count': 1,
      'outflow_count': 1,
      'average_daily_inflow': 300,
      'average_daily_outflow': 66,
      if (accounts != null) 'by_account': accounts,
    };

Map<String, dynamic> _report(List<Map<String, dynamic>>? accounts) => {
      ..._currency(accounts),
      'period': 'month',
      'start_date': '2026-11-01T00:00:00',
      'end_date': '2026-11-30T23:59:59',
      'goals': [],
      'total_allocated_to_goals': 0,
      'generated_at': '2026-11-30T00:00:00Z',
    };

Map<String, dynamic> _allCurrencies(List<Map<String, dynamic>>? accounts) => {
      'period': 'month',
      'start_date': '2026-11-01T00:00:00',
      'end_date': '2026-11-30T23:59:59',
      'currency_reports': [_currency(accounts)],
      'goals': [],
      'total_transactions': 2,
      'generated_at': '2026-11-30T00:00:00Z',
    };

late ThemeData _light;
late ThemeData _dark;

Future<void> _pump(
  WidgetTester tester, {
  required List<Map<String, dynamic>>? accounts,
  bool allCurrencies = false,
  bool family = false,
  bool dark = false,
  double width = 400,
  double scale = 1,
  String lang = 'en',
}) async {
  tester.view.physicalSize = Size(width * 3, 2400 * 3);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  tester.platformDispatcher.textScaleFactorTestValue = scale;
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  ApiService.httpClientOverride = MockClient((request) async => http.Response(
      jsonEncode(_allCurrencies(accounts)), 200,
      headers: {'content-type': 'application/json; charset=utf-8'}));
  await tester.pumpWidget(const SizedBox());
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => _Auth()),
      ChangeNotifierProvider(create: (_) => PlanProvider(loader: () async => PlanStatus(plan: Plan.free))),
      if (family) ChangeNotifierProvider<BookModeProvider>(create: (_) => _Books()),
    ],
    child: MaterialApp(
      locale: Locale(lang),
      theme: dark ? _dark : _light,
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      supportedLocales: const [Locale('en'), Locale('my')],
      home: ReportsScreen(
        reportLoader: ({required period, startDate, endDate, currency}) async =>
            FinancialReport.fromJson(_report(accounts)),
        breakdownLoader: ({required start, required end, required currency}) async =>
            FamilyBreakdown.fromJson(const {'rows': [], 'total_spent': 0}),
      ),
    ),
  ));
  await tester.pumpAndSettle();
  if (allCurrencies) {
    final l = AppLocalizations(Locale(lang));
    await tester.tap(find.text('MMK'));
    await tester.pumpAndSettle();
    await tester.tap(find.descendant(of: find.byType(BottomSheet), matching: find.text(l.allCurrencies)));
    await tester.pumpAndSettle();
  }
}

final _section = find.byKey(const ValueKey('report-by-account'));
Finder _row(String name) => find.byKey(ValueKey('report-account-$name'));
Finder _in(Finder parent, String text) => find.descendant(of: parent, matching: find.text(text));

Color? _colour(WidgetTester tester, Finder text) => tester
    .renderObject<RenderParagraph>(find.descendant(of: text, matching: find.byType(RichText), matchRoot: true))
    .text
    .style!
    .color;

void main() {
  setUpAll(() async {
    GoogleFonts.config.allowRuntimeFetching = false;
    runZonedGuarded(() {
      _light = AppTheme.light;
      _dark = AppTheme.dark;
      for (final weight in FontWeight.values) {
        AppTheme.money(28, weight: weight);
      }
    }, (error, _) {
      if (!'$error'.contains('Manrope')) throw error;
    });
    await Future<void>.delayed(const Duration(milliseconds: 300));
    final myanmar = FontLoader('NotoSansMyanmar')
      ..addFont(rootBundle.load('assets/fonts/NotoSansMyanmar-Regular.ttf'))
      ..addFont(rootBundle.load('assets/fonts/NotoSansMyanmar-Bold.ttf'));
    await myanmar.load();
  });

  setUp(() => SharedPreferences.setMockInitialValues({'access_token': 'tok'}));
  tearDown(() => ApiService.httpClientOverride = null);

  for (final all in [false, true]) {
    final kind = all ? 'All currencies' : 'One currency';

    testWidgets('$kind: the figures of each account, after the expenses', (tester) async {
      await _pump(tester, accounts: _two, allCurrencies: all);
      expect(_in(_section, 'By account'), findsOneWidget);
      for (final (label, amount) in [
        ('End balance', 'Ks7,000'),
        ('Money in', 'Ks9,000'),
        ('Spent', 'Ks2,000'),
      ]) {
        expect(_in(_row('Wallet'), label), findsOneWidget, reason: label);
        expect(_in(_row('Wallet'), amount), findsOneWidget, reason: label);
      }
      // Zero moves and family bills are left out; money in and spent are not.
      for (final label in ['Moved in', 'Moved out', 'Paid for family']) {
        expect(_in(_row('Wallet'), label), findsNothing, reason: label);
      }
      for (final (label, amount) in [
        ('End balance', '-Ks500'),
        ('Moved in', 'Ks100'),
        ('Moved out', 'Ks250'),
        ('Paid for family', 'Ks350'),
      ]) {
        expect(_in(_row('KBZPay'), label), findsOneWidget, reason: label);
        expect(_in(_row('KBZPay'), amount), findsOneWidget, reason: label);
      }
      expect(_in(_row('KBZPay'), 'Ks0'), findsNWidgets(2));
      expect(tester.getTopLeft(_row('Wallet')).dy, lessThan(tester.getTopLeft(_row('KBZPay')).dy));
      final l = AppLocalizations(const Locale('en'));
      final before = find.text(all ? l.viewCategories : l.expensesByCategory);
      expect(tester.getTopLeft(_section).dy, greaterThan(tester.getBottomLeft(before).dy));
    });

    testWidgets('$kind: a balance below zero is in the error colour, money in in the accent', (tester) async {
      await _pump(tester, accounts: _two, allCurrencies: all, dark: true);
      final scheme = _dark.colorScheme;
      expect(_colour(tester, _in(_row('KBZPay'), '-Ks500')), scheme.error);
      expect(_colour(tester, _in(_row('Wallet'), 'Ks7,000')), scheme.onSurface);
      expect(_colour(tester, _in(_row('Wallet'), 'Ks9,000')), AppTheme.darkAccent);
    });

    testWidgets('$kind: no section with one account, an older server or the family book', (tester) async {
      for (final accounts in [null, <Map<String, dynamic>>[], [_two.first]]) {
        await _pump(tester, accounts: accounts, allCurrencies: all);
        expect(tester.takeException(), isNull);
        expect(_section, findsNothing, reason: '$accounts');
        expect(find.textContaining('Ks7,000'), findsWidgets, reason: 'the report itself is there');
      }
      await _pump(tester, accounts: _two, allCurrencies: all, family: true);
      expect(_section, findsNothing);
      expect(find.text('KBZPay'), findsNothing);
    });

    for (final lang in ['en', 'my']) {
      testWidgets('$kind: the section fits every phone and text size, $lang', (tester) async {
        final accounts = [
          _account('Savings for the house at the KBZ bank no',
              endBalance: -987654321000,
              income: 987654321000,
              spending: 987654321000,
              movedIn: 987654321000,
              movedOut: 987654321000,
              paidForFamily: 987654321000),
          _account('Cash'),
        ];
        final problems = <String>[];
        var at = '';
        final report = FlutterError.onError;
        for (final width in [320.0, 360.0, 400.0]) {
          for (final scale in [1.0, 1.3, 2.0]) {
            at = '${width.toInt()} dp x$scale';
            // Only the section's errors: the rest of the report is not looked at here.
            FlutterError.onError = (details) {
              if (details.toString().contains('by_account_card.dart')) {
                problems.add('$at: ${details.exceptionAsString().split('\n').first}');
              }
            };
            try {
              await _pump(tester, accounts: accounts, allCurrencies: all, width: width, scale: scale, lang: lang);
              expect(_section, findsOneWidget, reason: at);
              await tester.ensureVisible(_section);
              await tester.pumpAndSettle();
            } finally {
              FlutterError.onError = report;
            }
            for (final text in find.descendant(of: _section, matching: find.byType(RichText)).evaluate()) {
              final paragraph = text.renderObject! as RenderParagraph;
              final drawn = paragraph.text.toPlainText();
              final rect = MatrixUtils.transformRect(paragraph.getTransformTo(null), Offset.zero & paragraph.size);
              if (rect.left < -0.5 || rect.right > width + 0.5) problems.add('$at: "$drawn" leaves the screen');
              if (RegExp(r'Ks\d').hasMatch(drawn) && paragraph.didExceedMaxLines) problems.add('$at: "$drawn" is cut');
            }
          }
        }
        expect(problems, isEmpty);
      });
    }
  }

  test('a report without by_account reads as none', () {
    expect((FinancialReport.fromJson(_report(null)) as dynamic).byAccount, isEmpty);
    expect((CurrencyReport.fromJson(_currency(null)) as dynamic).byAccount, isEmpty);
  });
}
