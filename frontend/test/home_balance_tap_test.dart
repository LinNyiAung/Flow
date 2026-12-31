import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/budget.dart';
import 'package:frontend/models/goal.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/budget_provider.dart';
import 'package:frontend/providers/chat_provider.dart';
import 'package:frontend/providers/goal_provider.dart';
import 'package:frontend/providers/insight_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/providers/theme_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/home/home_screen.dart';
import 'package:frontend/screens/settings/settings_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/widgets/hero_card.dart';
import 'package:frontend/widgets/stat_tile.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _FakeTransactions extends TransactionProvider {
  _FakeTransactions(this.fixed);
  final List<Transaction> fixed;
  int balanceFetches = 0;
  int listFetches = 0;
  int weekFetches = 0;
  @override
  List<Transaction> get transactions => fixed;
  @override
  List<Transaction> get weekOutflows => const [];
  @override
  Balance? get balance => Balance(
    currency: Currency.mmk,
    balance: 2500000,
    availableBalance: 2000000,
    allocatedToGoals: 500000,
    totalInflow: 3000000,
    totalOutflow: 500000,
  );
  @override
  bool get isLoading => false;
  @override
  Future<void> fetchTransactions({
    int? limit,
    int? skip,
    TransactionType? type,
    DateTime? startDate,
    DateTime? endDate,
    Currency? currency,
  }) async {
    listFetches++;
  }
  @override
  Future<void> fetchWeekSpending({DateTime? today}) async {
    weekFetches++;
  }
  @override
  Future<void> fetchBalance({Currency? currency}) async {
    balanceFetches++;
  }
}

class _FakeBudgets extends BudgetProvider {
  _FakeBudgets(this.fixed);
  final List<Budget> fixed;
  int fetches = 0;
  @override
  List<Budget> get budgets => fixed;
  @override
  List<Budget> get activeBudgets => fixed;
  @override
  bool get isLoading => false;
  @override
  Future<void> fetchBudgets({
    bool activeOnly = false,
    BudgetPeriod? period,
    Currency? currency,
  }) async {
    fetches++;
  }
  @override
  Future<void> fetchMultiCurrencySummary() async {}
}

class _FakeGoals extends GoalProvider {
  _FakeGoals(this.fixed);
  final List<Goal> fixed;
  @override
  List<Goal> get goals => fixed;
  @override
  List<Goal> get activeGoals => fixed;
  @override
  bool get isLoading => false;
  @override
  Future<void> fetchGoals({
    GoalStatus? statusFilter,
    Currency? currency,
  }) async {}
  @override
  Future<void> fetchSummary({Currency? currency}) async {}
  @override
  Future<void> fetchMultiCurrencySummary() async {}
}

class _FakeChat extends ChatProvider {
  @override
  Future<void> loadChatHistory() async {}
}

class _FakeNotifications extends NotificationProvider {
  @override
  Future<void> fetchUnreadCount() async {}
}

Budget _budget() {
  final now = DateTime.now();
  return Budget(
    id: 'b1',
    bookId: 'u1',
    name: 'Monthly essentials',
    period: BudgetPeriod.monthly,
    startDate: DateTime(now.year, now.month, 1),
    endDate: DateTime(now.year, now.month, now.day + 19, 23, 59),
    categoryBudgets: [],
    totalBudget: 1500,
    totalSpent: 188.5,
    remainingBudget: 1311.5,
    percentageUsed: 12.6,
    status: BudgetStatus.active,
    isActive: true,
    createdAt: now,
    updatedAt: now,
    currency: Currency.usd,
  );
}

Goal _goal() {
  final now = DateTime.now();
  return Goal(
    id: 'g1',
    bookId: 'u1',
    name: 'New laptop',
    targetAmount: 5800,
    currentAmount: 1200,
    goalType: GoalType.large_purchase,
    status: GoalStatus.active,
    progressPercentage: 20.7,
    createdAt: now,
    updatedAt: now,
    currency: Currency.usd,
  );
}

Transaction _salary() {
  final now = DateTime.now();
  return Transaction(
    id: 't1',
    bookId: 'u1',
    type: TransactionType.inflow,
    mainCategory: 'Employment Income',
    subCategory: 'Salary',
    date: now,
    amount: 1800000,
    currency: Currency.mmk,
    createdAt: now,
    updatedAt: now,
  );
}

class _FamilyBook extends BookModeProvider {
  @override
  bool get isFamily => true;
}

/// The budgets of the last [_pumpHome].
late _FakeBudgets _budgets;

Future<_FakeTransactions> _pumpHome(
  WidgetTester tester, {
  bool family = false,
  Locale locale = const Locale('en'),
  double width = 390,
}) async {
  tester.view.physicalSize = Size(width * 3, 2600 * 3);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  final tx = _FakeTransactions([_salary()]);
  _budgets = _FakeBudgets([_budget()]);
  await tester.pumpWidget(
    MultiProvider(
      providers: [
        ChangeNotifierProvider<AuthProvider>(create: (_) => AuthProvider()),
        ChangeNotifierProvider<TransactionProvider>.value(value: tx),
        ChangeNotifierProvider<BudgetProvider>.value(value: _budgets),
        ChangeNotifierProvider<ThemeProvider>(create: (_) => ThemeProvider()),
        ChangeNotifierProvider<AccountProvider>(create: (_) => AccountProvider()),
        ChangeNotifierProvider<GoalProvider>(
          create: (_) => _FakeGoals([_goal()]),
        ),
        ChangeNotifierProvider<ChatProvider>(create: (_) => _FakeChat()),
        ChangeNotifierProvider<InsightProvider>(
          create: (_) => InsightProvider(),
        ),
        ChangeNotifierProvider<NotificationProvider>(
          create: (_) => _FakeNotifications(),
        ),
        ChangeNotifierProvider<PlanProvider>(create: (_) => PlanProvider()),
        if (family)
          ChangeNotifierProvider<BookModeProvider>(
            create: (_) => _FamilyBook(),
          ),
      ],
      child: MaterialApp(
        locale: locale,
        localizationsDelegates: const [
          AppLocalizations.delegate,
          GlobalMaterialLocalizations.delegate,
          GlobalWidgetsLocalizations.delegate,
          GlobalCupertinoLocalizations.delegate,
        ],
        supportedLocales: const [Locale('en'), Locale('my')],
        routes: {
          '/settings': (context) => SettingsScreen(),
          '/accounts': (context) => Scaffold(
            appBar: AppBar(title: const Text('Accounts page')),
            body: TextButton(
              onPressed: () => Navigator.pop(context),
              child: const Text('back'),
            ),
          ),
        },
        home: const HomeScreen(),
      ),
    ),
  );
  await tester.pumpAndSettle();
  return tx;
}

final _noAccounts = MockClient((request) async =>
    http.Response(jsonEncode({'accounts': []}), 200, headers: {'content-type': 'application/json'}));

Future<void> _openSettings(WidgetTester tester, {required bool viaDrawer}) async {
  if (viaDrawer) {
    await tester.tap(find.byIcon(Icons.menu_rounded));
    await tester.pumpAndSettle();
    await tester.tap(find.byIcon(Icons.settings_rounded));
  } else {
    // The avatar (no signed-in user here, so it shows "U").
    await tester.tap(find.descendant(of: find.byType(AppBar), matching: find.text('U')));
  }
  await tester.pumpAndSettle();
  expect(find.byType(SettingsScreen), findsOneWidget);
}

/// The round badge around the first [symbol] text, and that text.
(Finder, Finder) _badge(String symbol) {
  final circle = find.byWidgetPredicate((w) {
    final decoration = w is Container ? w.decoration : null;
    return decoration is BoxDecoration && decoration.shape == BoxShape.circle;
  });
  final text = find.descendant(of: circle, matching: find.text(symbol));
  return (find.ancestor(of: text, matching: circle), text);
}

/// [symbol] is on one line and inside its round badge, clear of its edge.
void _expectInBadge(WidgetTester tester, String symbol) {
  final (badge, text) = _badge(symbol);
  final paragraph = tester.renderObject<RenderParagraph>(find.descendant(of: text, matching: find.byType(RichText)));
  final rows = {
    for (final b in paragraph.getBoxesForSelection(TextSelection(baseOffset: 0, extentOffset: symbol.length))) b.top
  };
  expect(rows, hasLength(1), reason: 'on one line');
  final circle = tester.getRect(badge);
  final sign = tester.getRect(text); // as drawn, scaling included
  expect(sign.left, greaterThan(circle.left + 1));
  expect(sign.right, lessThan(circle.right - 1));
  expect(sign.top, greaterThan(circle.top + 1));
  expect(sign.bottom, lessThan(circle.bottom - 1));
  expect((sign.center - circle.center).distance, lessThan(0.01), reason: 'centred');
}

/// [symbol] is drawn at [size], in the middle of its round badge of [badgeSize].
void _expectOwnSize(WidgetTester tester, String symbol, {required double badgeSize, required Size size}) {
  final (badge, text) = _badge(symbol);
  final sign = tester.getRect(text);
  expect(tester.getSize(badge), Size.square(badgeSize));
  expect(sign.width, moreOrLessEquals(size.width, epsilon: 0.05));
  expect(sign.height, moreOrLessEquals(size.height, epsilon: 0.05));
  expect((sign.center - tester.getCenter(badge)).distance, lessThan(0.01), reason: 'centred');
}

/// Opens "All Currency Balances" from the currency chip on the balance card.
Future<void> _openBalances(WidgetTester tester) async {
  ApiService.httpClientOverride = MockClient((request) async => http.Response(
        jsonEncode(request.url.path == '/api/dashboard/balance'
            ? {
                'balances': {
                  'mmk': {'currency': 'mmk', 'balance': 2500000, 'available_balance': 2500000},
                },
              }
            : {}),
        200,
        headers: {'content-type': 'application/json; charset=utf-8'},
      ));
  addTearDown(() => ApiService.httpClientOverride = null);
  await _pumpHome(tester);
  await tester.tap(
    find.descendant(of: find.byType(HeroCard), matching: find.byIcon(Icons.expand_more_rounded)),
  );
  await tester.pumpAndSettle();
  expect(find.text(AppLocalizations(const Locale('en')).allCurrencyBalances), findsOneWidget);
}

void main() {
  setUp(() => SharedPreferences.setMockInitialValues({}));

  testWidgets(
    'Personal: the balance is a button that opens /accounts and Home refreshes on return',
    (tester) async {
      final semantics = tester.ensureSemantics();
      final tx = await _pumpHome(tester);
      try {
        final hero = find.bySemanticsLabel(RegExp('Accounts'));
        expect(hero, findsOneWidget);
        expect(
          find.ancestor(
            of: find.textContaining('2,500,000').first,
            matching: find.byType(InkWell),
          ),
          findsWidgets,
        );
        // The press ink is drawn above the card's fill: the InkWell's Material is the card itself.
        final ink = find
            .descendant(
              of: find.byType(HeroCard),
              matching: find.byType(InkWell),
            )
            .first;
        final material = tester.widget<Material>(
          find.ancestor(of: ink, matching: find.byType(Material)).first,
        );
        expect(
          material.color,
          Theme.of(tester.element(hero)).colorScheme.primaryContainer,
        );
        expect(material.borderRadius, BorderRadius.circular(24));
        expect(
          tester.widget<InkWell>(ink).borderRadius,
          BorderRadius.circular(24),
        );
        // The currency chip inside the card keeps its own tap.
        await tester.tap(
          find.descendant(
            of: find.byType(HeroCard),
            matching: find.byIcon(Icons.expand_more_rounded),
          ),
        );
        await tester.pumpAndSettle();
        expect(find.text('Accounts page'), findsNothing);
        final before = tx.balanceFetches;
        await tester.tap(hero);
        await tester.pumpAndSettle();
        expect(find.text('Accounts page'), findsOneWidget);
        await tester.tap(find.text('back'));
        await tester.pumpAndSettle();
        expect(find.text('Accounts page'), findsNothing);
        expect(
          tx.balanceFetches,
          greaterThan(before),
          reason: 'balances are fetched again after returning',
        );
      } finally {
        semantics.dispose();
      }
    },
  );

  for (final scale in [2.0, 3.12]) {
    testWidgets('All Currency Balances: at text scale $scale the sign "Ks" stays on one line, inside its round badge',
        (tester) async {
      await _openBalances(tester);
      tester.platformDispatcher.textScaleFactorTestValue = scale;
      addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
      await tester.pumpAndSettle();
      _expectInBadge(tester, 'Ks');
    });
  }

  testWidgets('All Currency Balances: at normal text size the sign is drawn at its own size, centred, still read out',
      (tester) async {
    final semantics = tester.ensureSemantics();
    await _openBalances(tester);
    // Font size 14 x 0.8 on a 390 dp screen; in the test font a letter is as wide as that, plus the theme's spacing.
    _expectOwnSize(tester, 'Ks', badgeSize: 32, size: const Size(22.9, 16));
    expect(tester.getSemantics(_badge('Ks').$2).label, 'Ks');
    semantics.dispose();
  });

  for (final locale in const [Locale('en'), Locale('my')]) {
    final l = AppLocalizations(locale);
    Finder onCard(Finder matching) => find.descendant(of: find.byType(HeroCard), matching: matching);

    testWidgets('Personal ($locale): the card says it opens Accounts; the words do what the card does', (tester) async {
      final tx = await _pumpHome(tester, locale: locale);
      final label = onCard(find.text(l.accountsTitle));
      expect(label, findsOneWidget);
      expect(onCard(find.byIcon(Icons.chevron_right_rounded)), findsOneWidget);
      // Under the figure and the tiles.
      expect(tester.getRect(label).top, greaterThan(tester.getRect(find.byType(StatTile).first).bottom));
      final before = tx.balanceFetches;
      await tester.tap(label);
      await tester.pumpAndSettle();
      expect(find.text('Accounts page'), findsOneWidget);
      await tester.tap(find.text('back'));
      await tester.pumpAndSettle();
      expect(tx.balanceFetches, greaterThan(before));
    });

    testWidgets('Personal ($locale): the card is read with "Accounts" once, and the rest as before', (tester) async {
      final semantics = tester.ensureSemantics();
      await _pumpHome(tester, locale: locale);
      final node = find.bySemanticsLabel(RegExp(l.accountsTitle));
      expect(node, findsOneWidget);
      final read = tester.getSemantics(node);
      expect(l.accountsTitle.allMatches(read.label), hasLength(1));
      for (final part in [l.availableToSpend, '2,000,000', '2,500,000', l.inflow, '3,000,000', l.outflow, '500,000']) {
        expect(read.label, contains(part));
      }
      semantics.dispose();
    });

    testWidgets('Family ($locale): the card has no Accounts label', (tester) async {
      await _pumpHome(tester, family: true, locale: locale);
      expect(find.text(l.accountsTitle), findsNothing);
      expect(onCard(find.byIcon(Icons.chevron_right_rounded)), findsNothing);
    });

    for (final width in [320.0, 360.0]) {
      for (final scale in [1.0, 2.0]) {
        testWidgets('Card ($locale, $width dp, text x$scale): the Accounts label fits', (tester) async {
          tester.platformDispatcher.textScaleFactorTestValue = scale;
          addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
          await _pumpHome(tester, locale: locale, width: width);
          expect(tester.takeException(), isNull);
          final card = tester.getRect(find.byType(HeroCard));
          final label = tester.getRect(onCard(find.text(l.accountsTitle)));
          expect(label.left, greaterThanOrEqualTo(card.left + 20));
          expect(label.right, lessThanOrEqualTo(card.right - 20));
        });
      }
    }
  }

  // Home -> Settings (the avatar, or the menu) -> its menu -> Accounts -> back -> back.
  for (final viaDrawer in [false, true]) {
    for (final family in [false, true]) {
      testWidgets(
          'Accounts opened from the menu on Settings (${viaDrawer ? 'menu' : 'avatar'}, family: $family): Home is read again',
          (tester) async {
        ApiService.httpClientOverride = _noAccounts;
        addTearDown(() => ApiService.httpClientOverride = null);
        final tx = await _pumpHome(tester, family: family);
        await _openSettings(tester, viaDrawer: viaDrawer);
        final before = [tx.balanceFetches, tx.listFetches, tx.weekFetches, _budgets.fetches];
        await tester.tap(find.byIcon(Icons.menu_rounded));
        await tester.pumpAndSettle();
        await tester.tap(find.descendant(of: find.byType(Drawer), matching: find.text(AppLocalizations(const Locale('en')).accountsTitle)));
        await tester.pumpAndSettle();
        expect(find.text('Accounts page'), findsOneWidget);
        // A move was made there.
        await tester.tap(find.text('back'));
        await tester.pumpAndSettle();
        await tester.binding.handlePopRoute(); // Settings shows the menu button, not a back one
        await tester.pumpAndSettle();
        expect(find.byType(HeroCard), findsOneWidget);
        expect([tx.balanceFetches, tx.listFetches, tx.weekFetches, _budgets.fetches],
            [for (final n in before) n + 1]);
      });
    }
  }

  for (final family in [false, true]) {
    testWidgets('Accounts opened from the menu (family: $family): Home is read again', (tester) async {
      final tx = await _pumpHome(tester, family: family);
      final before = [tx.balanceFetches, tx.listFetches, tx.weekFetches, _budgets.fetches];
      await tester.tap(find.byIcon(Icons.menu_rounded));
      await tester.pumpAndSettle();
      await tester.tap(find.descendant(
        of: find.byType(Drawer),
        matching: find.text(AppLocalizations(const Locale('en')).accountsTitle),
      ));
      await tester.pumpAndSettle();
      expect(find.text('Accounts page'), findsOneWidget);
      expect([tx.balanceFetches, tx.listFetches, tx.weekFetches, _budgets.fetches], before);
      await tester.tap(find.text('back'));
      await tester.pumpAndSettle();
      expect(find.byType(HeroCard), findsOneWidget);
      expect([tx.balanceFetches, tx.listFetches, tx.weekFetches, _budgets.fetches], [for (final n in before) n + 1]);
    });
  }

  testWidgets('A visit to Settings without Accounts reads nothing again', (tester) async {
    ApiService.httpClientOverride = _noAccounts;
    addTearDown(() => ApiService.httpClientOverride = null);
    final tx = await _pumpHome(tester);
    final before = [tx.balanceFetches, tx.listFetches, tx.weekFetches, _budgets.fetches];
    await _openSettings(tester, viaDrawer: false);
    await tester.binding.handlePopRoute(); // Settings shows the menu button, not a back one
    await tester.pumpAndSettle();
    expect([tx.balanceFetches, tx.listFetches, tx.weekFetches, _budgets.fetches], before);
  });

  testWidgets('Family: the balance does nothing', (tester) async {
    final semantics = tester.ensureSemantics();
    try {
      await _pumpHome(tester, family: true);
      expect(find.bySemanticsLabel(RegExp('Accounts')), findsNothing);
      await tester.tap(find.textContaining('2,500,000').first);
      await tester.pumpAndSettle();
      expect(find.text('Accounts page'), findsNothing);
    } finally {
      semantics.dispose();
    }
  });
}
