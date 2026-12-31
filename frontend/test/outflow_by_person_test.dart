import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/family_spending.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/screens/charts/outflow_analytics_screen.dart';
import 'package:frontend/screens/family/family_person_spending_screen.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/widgets/by_person_card.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// "Who we spent on" on Outflow Analytics, when the family book is open.

final _en = AppLocalizations(const Locale('en'));

class _Notifications extends NotificationProvider {
  @override
  Future<void> fetchUnreadCount() async {}
}

class _Auth extends AuthProvider {
  @override
  Currency get defaultCurrency => Currency.mmk;
}

class _Books extends BookModeProvider {
  _Books(this.isFamily);
  @override
  final bool isFamily;
}

final _now = DateTime.now();
DateTime _monthsAgo(int n) => n == 0 ? _now : DateTime(_now.year, _now.month - n, 1, 12);
DateTime _monthOf(DateTime d) => DateTime(d.year, d.month);

/// Mum's last entry is of two months ago, her first of five months ago.
final _entries = [
  (<String>[], 5000.0, 0),
  (['mum', 'ko'], 4000.0, 2),
  (['mum'], 1000.0, 5),
];

Future<List<Transaction>> _transactions({
  int limit = 50,
  int skip = 0,
  TransactionType? type,
  DateTime? startDate,
  DateTime? endDate,
  Currency? currency,
}) async =>
    [
      for (final (i, e) in _entries.indexed)
        Transaction(
          id: 't$i',
          bookId: 'fam',
          type: TransactionType.outflow,
          mainCategory: 'Food',
          subCategory: 'Groceries',
          date: _monthsAgo(e.$3),
          amount: e.$2,
          currency: currency!,
          forWhom: e.$1,
          createdAt: _now,
          updatedAt: _now,
        ),
    ];

/// The server's order: largest first.
const _rows = [
  BreakdownRow(memberId: 'dad', displayName: 'Dad', status: 'former', amount: 5500),
  BreakdownRow(displayName: 'Whole family', amount: 3500),
  BreakdownRow(memberId: 'mum', displayName: 'Mum', amount: 1000),
];

late List<(DateTime, DateTime, Currency?)> _asked;
late List<(DateTime, String?, Currency?)> _opened;
late Future<FamilyBreakdown> Function(Currency? currency) _answer;

Future<void> _pump(WidgetTester tester, {bool family = true, double width = 390, String lang = 'en', double text = 1}) async {
  SharedPreferences.setMockInitialValues({});
  tester.view.physicalSize = Size(width * 3, 2400 * 3);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  tester.platformDispatcher.textScaleFactorTestValue = text;
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => _Auth()),
      ChangeNotifierProvider<NotificationProvider>(create: (_) => _Notifications()),
      ChangeNotifierProvider<BookModeProvider>(create: (_) => _Books(family)),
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
      home: OutflowAnalyticsScreen(
        transactionLoader: _transactions,
        byPersonLoader: (start, end, {currency}) {
          _asked.add((start, end, currency));
          return _answer(currency);
        },
        personLoader: (month, {memberId, currency}) async {
          _opened.add((month, memberId, currency));
          return FamilyPersonSpending(
            currency: currency!,
            month: month,
            memberId: memberId,
            displayName: 'Mum',
            amount: 2000,
            trend: [for (var i = 5; i >= 0; i--) MonthAmount(month: DateTime(month.year, month.month - i), amount: 1)],
          );
        },
      ),
    ),
  ));
  await tester.pumpAndSettle();
}

final _card = find.byType(ByPersonCard);
Finder _row(String id) => find.byKey(ValueKey('by-person-row-$id'));
Finder _in(Finder parent, String text) => find.descendant(of: parent, matching: find.text(text));

Future<void> _tap(WidgetTester tester, Finder target) async {
  await tester.ensureVisible(target);
  await tester.pumpAndSettle();
  await tester.tap(target);
  await tester.pumpAndSettle();
}

void main() {
  setUp(() {
    _asked = [];
    _opened = [];
    _answer = (currency) async => FamilyBreakdown(currency: currency!, totalSpent: 10000, rows: _rows);
  });

  testWidgets('the family book: everyone with their amount and share, Whole family first', (tester) async {
    await _pump(tester);
    // The same days and currency as the page's own entries.
    expect(_asked.single, (DateTime(2020), DateUtils.dateOnly(DateTime.now()), Currency.mmk));
    expect(_in(_card, _en.whoWeSpentOn), findsOneWidget);
    for (final (id, name, amount, share) in [
      ('whole', _en.wholeFamily, 'Ks3,500', '35%'),
      ('dad', _en.familyFormerName('Dad'), 'Ks5,500', '55%'),
      ('mum', 'Mum', 'Ks1,000', '10%'),
    ]) {
      for (final text in [name, amount, share]) {
        expect(_in(_row(id), text), findsOneWidget, reason: '$id: $text');
      }
      expect(find.descendant(of: _row(id), matching: find.byIcon(Icons.chevron_right_rounded)), findsOneWidget);
    }
    final tops = [for (final id in ['whole', 'dad', 'mum']) tester.getTopLeft(_row(id)).dy];
    expect(tops, orderedEquals([...tops]..sort()));
  });

  testWidgets('the personal book has no such card and asks for nothing', (tester) async {
    await _pump(tester, family: false);
    expect(find.text('Food'), findsWidgets);
    expect(_card, findsNothing);
    expect(_asked, isEmpty);
  });

  testWidgets('another way to group the same entries asks nothing again; another currency does', (tester) async {
    await _pump(tester);
    await _tap(tester, find.text(_en.yearly));
    expect(_asked, hasLength(1));
    await _tap(tester, find.byIcon(Icons.currency_exchange_rounded));
    await _tap(tester, find.descendant(of: find.byType(BottomSheet), matching: find.textContaining('USD')));
    expect(_asked.last.$3, Currency.usd);
    expect(_in(_row('mum'), r'$1,000.00'), findsOneWidget);
  });

  testWidgets('a custom period asks for just those days', (tester) async {
    await _pump(tester);
    await _tap(tester, find.text(_en.custom));
    for (final label in [_en.startDate, _en.endDateNoOp]) {
      await _tap(tester, find.text(label));
      await _tap(tester, find.descendant(of: find.byType(DatePickerDialog), matching: find.byType(TextButton)).last);
    }
    final today = DateUtils.dateOnly(DateTime.now());
    expect(_asked.last, (today, today, Currency.mmk));
  });

  testWidgets('a tap opens the person at their last month with spending, back to their first', (tester) async {
    await _pump(tester);
    await _tap(tester, _row('mum'));
    expect(find.byType(FamilyPersonSpendingScreen), findsOneWidget);
    expect(_opened.single, (_monthOf(_monthsAgo(2)), 'mum', Currency.mmk));
    for (var i = 3; i <= 5; i++) {
      await _tap(tester, find.byKey(const Key('family-person-prev')));
      expect(_opened.last.$1, _monthOf(_monthsAgo(i)));
    }
    expect(tester.widget<IconButton>(find.byKey(const Key('family-person-prev'))).onPressed, isNull);
  });

  testWidgets('Whole family opens too, at this month', (tester) async {
    await _pump(tester);
    await _tap(tester, _row('whole'));
    expect(_opened.single, (_monthOf(_monthsAgo(0)), null, Currency.mmk));
    expect(find.text(_en.wholeFamily), findsOneWidget);
  });

  testWidgets('when it cannot load, the rest of the page stays and it can be tried again', (tester) async {
    _answer = (_) async => throw const FormatException('Unexpected character');
    await _pump(tester);
    expect(find.text('Food'), findsWidgets);
    expect(_in(_card, _en.genericErrorOccurred), findsOneWidget);
    expect(find.textContaining('Unexpected character'), findsNothing);
    _answer = (c) async => FamilyBreakdown(currency: c!, totalSpent: 10000, rows: _rows);
    await _tap(tester, find.byKey(const ValueKey('by-person-retry')));
    expect(_row('mum'), findsOneWidget);
  });

  testWidgets('nothing by person: no empty card', (tester) async {
    _answer = (c) async => FamilyBreakdown(currency: c!, totalSpent: 0, rows: const []);
    await _pump(tester);
    expect(find.text(_en.whoWeSpentOn), findsNothing);
  });

  testWidgets('an answer that comes late does not replace a newer one', (tester) async {
    final late = Completer<FamilyBreakdown>();
    _answer = (c) => late.future;
    await _pumpCard(tester, Currency.mmk);
    _answer = (c) async => FamilyBreakdown(currency: c!, totalSpent: 10000, rows: _rows);
    await _pumpCard(tester, Currency.usd);
    await tester.pumpAndSettle();
    late.complete(const FamilyBreakdown(
        currency: Currency.mmk, totalSpent: 7, rows: [BreakdownRow(memberId: 'x', displayName: 'Old', amount: 7)]));
    await tester.pumpAndSettle();
    expect(find.text('Old'), findsNothing);
    expect(_row('mum'), findsOneWidget);
  });

  for (final lang in ['en', 'my']) {
    testWidgets('$lang: a long name and a big amount fit a small phone with large text', (tester) async {
      _answer = (c) async => FamilyBreakdown(currency: c!, totalSpent: 1234567890, rows: const [
            BreakdownRow(memberId: 'long', displayName: 'ဒေါ်ခင်မြတ်မွန် နှင့် ကလေးများအားလုံး ရန်ကုန်', amount: 1234567890),
          ]);
      await _pump(tester, lang: lang, width: 320, text: 1.5);
      expect(tester.takeException(), isNull);
      expect(tester.getRect(_row('long')).right, lessThanOrEqualTo(320));
    });
  }
}

Future<void> _pumpCard(WidgetTester tester, Currency currency) async {
  await tester.pumpWidget(MaterialApp(
    localizationsDelegates: const [AppLocalizations.delegate, GlobalMaterialLocalizations.delegate, GlobalWidgetsLocalizations.delegate],
    home: Scaffold(
      body: ByPersonCard(
        start: DateTime(2020),
        end: DateTime(2026),
        currency: currency,
        loader: (start, end, {currency}) => _answer(currency),
        onSelected: (_) {},
      ),
    ),
  ));
  await tester.pump();
}
