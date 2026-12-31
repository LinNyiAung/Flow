import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/budget.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/budget_provider.dart';
import 'package:frontend/providers/chat_provider.dart';
import 'package:frontend/providers/goal_provider.dart';
import 'package:frontend/providers/insight_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/providers/theme_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/budgets/budget_detail_screen.dart';
import 'package:frontend/screens/budgets/budgets_screen.dart';
import 'package:frontend/screens/home/home_screen.dart';
import 'package:frontend/screens/settings/settings_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// What Home shows of the budgets does not depend on the Budgets page's
/// filter, and the page's own list always matches its chips.

String _day(DateTime d) => d.toIso8601String().substring(0, 10);

/// A budget of 100 as the server sends it: one over its limit is `exceeded`
/// while it runs, and `is_active` says only whether today is one of its days.
/// A running one ends in [daysLeft] days.
Map<String, dynamic> _budget(String name, String currency,
    {double spent = 10, BudgetStatus? status, int daysLeft = 20}) {
  status ??= spent > 100 ? BudgetStatus.exceeded : BudgetStatus.active;
  final running = status == BudgetStatus.active || status == BudgetStatus.exceeded;
  final now = DateTime.now();
  final start = now.add(Duration(
      days: switch (status) { BudgetStatus.completed => -60, BudgetStatus.upcoming => 10, _ => daysLeft - 25 }));
  return {
    'id': name,
    'book_id': 'u1',
    'name': name,
    'period': 'monthly',
    'start_date': _day(start),
    'end_date': _day(start.add(const Duration(days: 25))),
    'category_budgets': [],
    'total_budget': 100,
    'total_spent': spent,
    'remaining_budget': 100 - spent,
    'percentage_used': spent,
    'status': status.name,
    'is_active': running,
    'created_at': now.toIso8601String(),
    'updated_at': now.toIso8601String(),
    'currency': currency,
  };
}

/// The budgets the server holds.
late List<Map<String, dynamic>> _stored;

/// The query of every budget list read, in order.
final _reads = <Map<String, String>>[];

/// Every budget list read fails while true.
bool _offline = false;

/// Holds back the next list read with this query until it completes.
final _gates = <(Map<String, String>, Completer<void>)>[];

Completer<void> _holdNext(Map<String, String> query) {
  final gate = Completer<void>();
  _gates.add((query, gate));
  return gate;
}

/// Holds back the answer to the next new budget, which the server has by then.
Completer<void>? _holdPost;

/// The status the server gives a new budget.
BudgetStatus? _newStatus;

const _active = {'active_only': 'true'};
const _all = {'active_only': 'false'};
const _dollars = {'active_only': 'true', 'currency': 'usd'};

http.Response _answer(Object body) =>
    http.Response(jsonEncode(body), 200, headers: {'content-type': 'application/json; charset=utf-8'});

final _mock = MockClient((request) async {
  final path = request.url.path;
  if (path == '/api/budgets' && request.method == 'GET') {
    final q = request.url.queryParameters;
    _reads.add(q);
    final answer = _offline
        ? http.Response('{}', 500)
        : _answer([
            for (final b in _stored)
              if ((q['active_only'] != 'true' || b['is_active'] == true) &&
                  (q['currency'] == null || b['currency'] == q['currency']))
                b
          ]);
    final held = _gates.indexWhere((g) => g.$1.toString() == q.toString());
    if (held != -1) await _gates.removeAt(held).$2.future;
    return answer;
  }
  if (path == '/api/budgets' && request.method == 'POST') {
    final sent = jsonDecode(request.body) as Map<String, dynamic>;
    final made = _budget(sent['name'], sent['currency'], status: _newStatus);
    _stored.insert(0, made);
    await _holdPost?.future;
    return _answer(made);
  }
  if (path == '/api/budgets/summary/all-currencies') {
    return _answer({
      'total_budgets': _stored.length,
      'active_budgets': 0,
      'completed_budgets': 0,
      'exceeded_budgets': 0,
      'upcoming_budgets': 0,
      'currency_summaries': [],
    });
  }
  if (path == '/api/accounts') return _answer({'accounts': []});
  final one = RegExp(r'^/api/budgets/([^/]+)(/refresh)?$').firstMatch(path);
  final at = one == null ? -1 : _stored.indexWhere((b) => b['id'] == Uri.decodeComponent(one[1]!));
  if (at == -1) return http.Response('{}', 404);
  if (request.method == 'DELETE') _stored.removeAt(at);
  if (request.method == 'PUT') _stored[at] = {..._stored[at], ...jsonDecode(request.body) as Map<String, dynamic>};
  return _answer(request.method == 'DELETE' ? {} : _stored[at]);
});

List<String> _names(Iterable<Budget> budgets) => [for (final b in budgets) b.name];

final _l = AppLocalizations(const Locale('en'));
final _navigator = GlobalKey<NavigatorState>();

/// Home, with its first read done.
Future<BudgetProvider> _pump(WidgetTester tester) async {
  tester.view.physicalSize = const Size(400 * 3, 2600 * 3);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  final budgets = BudgetProvider();
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => AuthProvider()),
      ChangeNotifierProvider<ThemeProvider>(create: (_) => ThemeProvider()),
      ChangeNotifierProvider<TransactionProvider>(create: (_) => TransactionProvider()),
      ChangeNotifierProvider<GoalProvider>(create: (_) => GoalProvider()),
      ChangeNotifierProvider<ChatProvider>(create: (_) => ChatProvider()),
      ChangeNotifierProvider<InsightProvider>(create: (_) => InsightProvider()),
      ChangeNotifierProvider<NotificationProvider>(create: (_) => NotificationProvider()),
      ChangeNotifierProvider<PlanProvider>(create: (_) => PlanProvider()),
      ChangeNotifierProvider<AccountProvider>(create: (_) => AccountProvider()),
      ChangeNotifierProvider<BudgetProvider>.value(value: budgets),
    ],
    child: MaterialApp(
      navigatorKey: _navigator,
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      supportedLocales: const [Locale('en'), Locale('my')],
      routes: {
        '/budgets': (_) => BudgetsScreen(),
        '/settings': (_) => SettingsScreen(),
        '/accounts': (_) => const Scaffold(body: Text('Accounts page')),
      },
      home: const HomeScreen(),
    ),
  ));
  await tester.pumpAndSettle();
  return budgets;
}

Future<void> _open(WidgetTester tester, String route) async {
  _navigator.currentState!.pushNamed(route);
  await tester.pumpAndSettle();
}

Future<void> _back(WidgetTester tester) async {
  _navigator.currentState!.pop();
  await tester.pumpAndSettle();
}

/// The chip named [chip] (the summary card and the badges say "Active" too).
Future<void> _choose(WidgetTester tester, String chip) async {
  await tester.tap(find.descendant(of: find.byType(AnimatedContainer), matching: find.text(chip)));
  await tester.pump();
}

Future<void> _chooseDollars(WidgetTester tester) async {
  await tester.tap(find.text(_l.allCurrencies));
  await tester.pumpAndSettle();
  await tester.tap(find.textContaining('${Currency.usd.symbol} ${Currency.usd.displayCode} ·'));
  await tester.pump();
}

/// [name] on [screen], under other screens or not.
Finder _on(Type screen, String name) =>
    find.descendant(of: find.byType(screen, skipOffstage: false), matching: find.text(name, skipOffstage: false), skipOffstage: false);

void _expectHome({List<String> shows = const [], List<String> not = const []}) {
  for (final n in shows) {
    expect(_on(HomeScreen, n), findsOneWidget, reason: 'Home shows $n');
  }
  for (final n in not) {
    expect(_on(HomeScreen, n), findsNothing, reason: 'Home does not show $n');
  }
}

void _expectPage({List<String> shows = const [], List<String> not = const []}) {
  for (final n in shows) {
    expect(_on(BudgetsScreen, n), findsOneWidget, reason: 'the Budgets page shows $n');
  }
  for (final n in not) {
    expect(_on(BudgetsScreen, n), findsNothing, reason: 'the Budgets page does not show $n');
  }
}

void main() {
  setUp(() {
    SharedPreferences.setMockInitialValues({'access_token': 'tok'});
    ApiService.httpClientOverride = _mock;
    _stored = [_budget('Food', 'mmk'), _budget('Trip', 'usd'), _budget('Old', 'usd', status: BudgetStatus.completed)];
    _reads.clear();
    _gates.clear();
    _offline = false;
    _holdPost = null;
    _newStatus = null;
  });
  tearDown(() => ApiService.httpClientOverride = null);

  group('Home', () {
    testWidgets('keeps its budgets while the Budgets page is filtered and after leaving it', (tester) async {
      await _pump(tester);
      _expectHome(shows: ['Food', 'Trip']);
      await _open(tester, '/budgets');
      await _chooseDollars(tester);
      await tester.pumpAndSettle();
      _expectPage(shows: ['Trip'], not: ['Food']);
      _expectHome(shows: ['Food', 'Trip']);
      _offline = true; // nothing can be read again
      await _back(tester);
      _expectHome(shows: ['Food', 'Trip'], not: ['Old']);
    });

    testWidgets('keeps its insight about a budget over its cap', (tester) async {
      _stored[0] = _budget('Food', 'mmk', spent: 130);
      await _pump(tester);
      expect(find.textContaining('Food', skipOffstage: false), findsNWidgets(2), reason: 'the preview and the insight');
      await _open(tester, '/budgets');
      await _chooseDollars(tester);
      await tester.pumpAndSettle();
      await _back(tester);
      expect(find.textContaining('Food', skipOffstage: false), findsNWidgets(2));
    });

    testWidgets('a budget over its limit comes first and gives the insight, which opens its details', (tester) async {
      _stored = [
        _budget('Rent', 'mmk', spent: 90),
        _budget('Trip', 'usd', spent: 40),
        _budget('Food', 'mmk', spent: 130),
      ];
      await _pump(tester);
      _expectHome(shows: ['Food', 'Rent'], not: ['Trip']);
      expect(tester.getTopLeft(_on(HomeScreen, 'Food')).dy, lessThan(tester.getTopLeft(_on(HomeScreen, 'Rent')).dy));
      expect(find.text('130%'), findsOneWidget);
      expect(find.textContaining('20 days remaining'), findsNWidgets(2));

      final insight = find.text('Food is 30% over its cap with 20 days to go.');
      expect(insight, findsOneWidget);
      await tester.tap(insight);
      await tester.pumpAndSettle();
      expect(tester.widget<BudgetDetailScreen>(find.byType(BudgetDetailScreen)).budget.name, 'Food');
    });

    for (final daysLeft in [0, 1]) {
      testWidgets('over its limit with $daysLeft day(s) left: the insight leaves the days out', (tester) async {
        _stored = [_budget('Food', 'mmk', spent: 130, daysLeft: daysLeft)];
        await _pump(tester);
        expect(find.text('Food is 30% over its cap.'), findsOneWidget);
        expect(find.textContaining('days to go'), findsNothing);
      });
    }

    for (final (daysLeft, words) in [(0, '0 days remaining'), (1, '1 day remaining'), (2, '2 days remaining')]) {
      testWidgets('$daysLeft day(s) left: Home and the budget itself say "$words"', (tester) async {
        _stored = [_budget('Food', 'mmk', daysLeft: daysLeft)];
        await _pump(tester);
        expect(find.textContaining(words), findsOneWidget);

        await _open(tester, '/budgets');
        await tester.tap(find.text('Food'));
        await tester.pumpAndSettle();
        final budget = find.byType(BudgetDetailScreen);
        expect(find.descendant(of: budget, matching: find.textContaining(words)), findsOneWidget);
        expect(find.descendant(of: budget, matching: find.text(words.replaceAll(' remaining', '')), skipOffstage: false),
            findsOneWidget);
      });
    }

    testWidgets('a budget with one category over its limit is still shown', (tester) async {
      _stored = [_budget('Food', 'mmk', spent: 40, status: BudgetStatus.exceeded)];
      await _pump(tester);
      _expectHome(shows: ['Food']);
      expect(find.textContaining('over its cap'), findsNothing, reason: 'its total is within the limit');
    });

    testWidgets('less than half a percent over: no insight about "0%"', (tester) async {
      _stored = [_budget('Food', 'mmk', spent: 100.4)];
      await _pump(tester);
      _expectHome(shows: ['Food']);
      expect(find.textContaining('over its cap'), findsNothing);
    });

    testWidgets('a budget that has not begun or has ended is never shown, over its limit or not', (tester) async {
      _stored = [
        _budget('Food', 'mmk'),
        _budget('Soon', 'usd', status: BudgetStatus.upcoming),
        _budget('Old', 'usd', spent: 130, status: BudgetStatus.completed),
      ];
      await _pump(tester);
      await _open(tester, '/budgets');
      await _choose(tester, _l.filterChipAll); // its answer has them all
      await tester.pumpAndSettle();
      _expectPage(shows: ['Food', 'Soon', 'Old']);
      await _back(tester);
      _expectHome(shows: ['Food'], not: ['Soon', 'Old']);
      expect(find.textContaining('over its cap'), findsNothing);
    });

    testWidgets('a filtered answer landing after the page is closed changes nothing', (tester) async {
      final budgets = await _pump(tester);
      await _open(tester, '/budgets');
      final gate = _holdNext(_dollars);
      await _chooseDollars(tester);
      await tester.pump(const Duration(milliseconds: 500));
      _navigator.currentState!.pop();
      await tester.pump();
      await tester.pump(const Duration(seconds: 1));
      gate.complete();
      await tester.pumpAndSettle();
      _expectHome(shows: ['Food', 'Trip']);
      expect(_names(budgets.budgets), ['Food', 'Trip']);
      expect(budgets.isLoading, isFalse);
    });

    testWidgets('is read again too after Accounts from the menu on Settings, over a filtered page', (tester) async {
      await _pump(tester);
      await _open(tester, '/budgets');
      await _chooseDollars(tester);
      await tester.pumpAndSettle();
      await _open(tester, '/settings');
      await tester.tap(find.byIcon(Icons.menu_rounded));
      await tester.pumpAndSettle();
      await tester.tap(find.descendant(of: find.byType(Drawer), matching: find.text(_l.accountsTitle)));
      await tester.pumpAndSettle();
      _reads.clear();
      _stored.insert(0, _budget('New kyat', 'mmk'));
      await _back(tester);
      expect(_reads, [_dollars, _active]);
      _expectHome(shows: ['New kyat']);
      await _back(tester);
      _expectPage(shows: ['Trip'], not: ['Food', 'New kyat']);
    });
  });

  group('the Budgets page', () {
    testWidgets('no filter: one read serves both', (tester) async {
      await _pump(tester);
      _reads.clear();
      _stored.insert(0, _budget('New kyat', 'mmk'));
      await _open(tester, '/budgets');
      expect(_reads, [_active]);
      _expectPage(shows: ['New kyat', 'Food', 'Trip'], not: ['Old']);
      await _back(tester);
      _expectHome(shows: ['New kyat']);
    });

    testWidgets('"All": one read serves both, and Home shows only the active ones', (tester) async {
      await _pump(tester);
      await _open(tester, '/budgets');
      _reads.clear();
      await _choose(tester, _l.filterChipAll);
      await tester.pumpAndSettle();
      expect(_reads, [_all]);
      _expectPage(shows: ['Food', 'Trip', 'Old']);
      _expectHome(shows: ['Food', 'Trip'], not: ['Old']);
      await _back(tester);
      _expectHome(shows: ['Food', 'Trip'], not: ['Old']);
    });

    testWidgets("Home's own read landing late does not replace a filtered list", (tester) async {
      final gate = _holdNext(_active);
      final budgets = await _pump(tester);
      await _open(tester, '/budgets');
      await _chooseDollars(tester);
      await tester.pumpAndSettle();
      _expectPage(shows: ['Trip'], not: ['Food']);
      gate.complete();
      await tester.pumpAndSettle();
      _expectPage(shows: ['Trip'], not: ['Food']);
      expect(_names(budgets.activeBudgets), ['Food', 'Trip']);
    });

    testWidgets("Home's read landing first does not end the wait for the page's own", (tester) async {
      final home = _holdNext(_active);
      final budgets = await _pump(tester);
      await _open(tester, '/budgets');
      final page = _holdNext(_dollars);
      await _chooseDollars(tester);
      await tester.pump(const Duration(milliseconds: 500));
      home.complete();
      await tester.pump(const Duration(milliseconds: 100));
      expect(budgets.isLoading, isTrue);
      _expectPage(not: ['Food']);
      page.complete();
      await tester.pumpAndSettle();
      _expectPage(shows: ['Trip'], not: ['Food']);
    });

    testWidgets('answers in the wrong order: the chips decide', (tester) async {
      await _pump(tester);
      await _open(tester, '/budgets');
      final all = _holdNext(_all);
      await _choose(tester, _l.filterChipAll);
      await _choose(tester, _l.active);
      await tester.pump(const Duration(milliseconds: 200));
      all.complete();
      await tester.pumpAndSettle();
      _expectPage(shows: ['Food', 'Trip'], not: ['Old']);
    });

    testWidgets('a read that fails after a chip leaves no budget the chips rule out', (tester) async {
      await _pump(tester);
      await _open(tester, '/budgets');
      _offline = true;
      await _chooseDollars(tester);
      await tester.pumpAndSettle();
      _expectPage(shows: ['Trip'], not: ['Food']);
    });

    testWidgets("opening a budget's details keeps the filter", (tester) async {
      await _pump(tester);
      await _open(tester, '/budgets');
      await _chooseDollars(tester);
      await tester.pumpAndSettle();
      _reads.clear();
      await tester.tap(find.text('Trip'));
      await tester.pumpAndSettle();
      expect(find.byType(BudgetDetailScreen), findsOneWidget);
      expect(_reads, [_dollars, _active]);
      await _back(tester);
      _expectPage(shows: ['Trip'], not: ['Food', 'Old']);
      _expectHome(shows: ['Food', 'Trip']);
    });

    testWidgets("opening a budget's details from the unfiltered list reads once and keeps ended ones out",
        (tester) async {
      await _pump(tester);
      await _open(tester, '/budgets');
      _reads.clear();
      await tester.tap(find.text('Trip'));
      await tester.pumpAndSettle();
      expect(_reads, [_active]);
      await _back(tester);
      _expectPage(shows: ['Food', 'Trip'], not: ['Old']);
    });

    testWidgets('a second Budgets page closed: the first shows its own chips again', (tester) async {
      await _pump(tester);
      await _open(tester, '/budgets');
      await _choose(tester, _l.filterChipAll);
      await tester.pumpAndSettle();
      await _open(tester, '/budgets');
      await _chooseDollars(tester);
      await tester.pumpAndSettle();
      await _back(tester);
      _expectPage(shows: ['Food', 'Trip', 'Old']);
    });

    testWidgets('opened again after a filter, with no network: the active budgets', (tester) async {
      await _pump(tester);
      await _open(tester, '/budgets');
      await _chooseDollars(tester);
      await tester.pumpAndSettle();
      await _back(tester);
      _offline = true;
      await _open(tester, '/budgets');
      _expectPage(shows: ['Food', 'Trip'], not: ['Old']);
    });
  });

  group('a changed budget reaches both lists while the page is filtered', () {
    late BudgetProvider budgets;
    setUp(() async {
      budgets = BudgetProvider();
      await budgets.fetchBudgets(activeOnly: true);
      budgets.showView(Object(), activeOnly: true, currency: Currency.usd);
      await budgets.fetchBudgets(activeOnly: true, currency: Currency.usd);
      expect(_names(budgets.budgets), ['Trip']);
    });

    Future<void> create(String name, Currency currency) => budgets.createBudget(
          name: name,
          period: BudgetPeriod.monthly,
          startDate: DateTime.now(),
          categoryBudgets: [],
          totalBudget: 100,
          currency: currency,
        );

    test('created', () async {
      await create('Second trip', Currency.usd);
      expect(_names(budgets.budgets), ['Second trip', 'Trip']);
      expect(_names(budgets.activeBudgets), ['Second trip', 'Food', 'Trip']);
    });

    test('created in another currency: not in the filtered list', () async {
      await create('Rent', Currency.mmk);
      expect(_names(budgets.budgets), ['Trip']);
      expect(_names(budgets.activeBudgets), ['Rent', 'Food', 'Trip']);
    });

    test('changed', () async {
      await budgets.updateBudget(budgetId: 'Trip', name: 'Holiday');
      expect(_names(budgets.budgets), ['Holiday']);
      expect(_names(budgets.activeBudgets), ['Food', 'Holiday']);
    });

    test('deleted', () async {
      await budgets.deleteBudget('Trip');
      expect(budgets.budgets, isEmpty);
      expect(_names(budgets.activeBudgets), ['Food']);
    });
  });

  group('answers in the wrong order:', () {
    late BudgetProvider budgets;
    late Object page;

    double spent(Iterable<Budget> list, String name) => list.firstWhere((b) => b.name == name).totalSpent;
    void spend(String name, double amount) {
      final i = _stored.indexWhere((b) => b['name'] == name);
      _stored[i] = _budget(name, _stored[i]['currency'], spent: amount);
    }

    Future<void> create(String name, Currency currency) => budgets.createBudget(
          name: name,
          period: BudgetPeriod.monthly,
          startDate: DateTime.now(),
          categoryBudgets: [],
          totalBudget: 100,
          currency: currency,
        );

    /// The Budgets page is open on dollars; both lists are read.
    setUp(() async {
      budgets = BudgetProvider();
      page = Object();
      await budgets.fetchBudgets(activeOnly: true);
      budgets.showView(page, activeOnly: true, currency: Currency.usd);
      await budgets.fetchBudgets(activeOnly: true, currency: Currency.usd);
      _reads.clear();
    });

    test("an older one does not replace Home's newer figures", () async {
      final late = _holdNext(_active);
      final first = budgets.reload();
      await pumpEventQueue();
      spend('Food', 95);
      await budgets.reload();
      expect(spent(budgets.activeBudgets, 'Food'), 95);
      late.complete();
      await first;
      expect(spent(budgets.activeBudgets, 'Food'), 95);
      expect(_reads, [_dollars, _active, _dollars, _active], reason: 'nothing to read again');
    });

    test("an older one does not replace the page's newer figures", () async {
      final late = _holdNext(_dollars);
      final first = budgets.reload();
      await pumpEventQueue();
      spend('Trip', 95);
      await budgets.reload();
      late.complete();
      await first;
      expect(spent(budgets.budgets, 'Trip'), 95);
      expect(budgets.isLoading, isFalse);
      expect(_reads, hasLength(4));
    });

    test("one from before a chip was changed and changed back does not either", () async {
      final late = _holdNext(_dollars);
      final first = budgets.fetchBudgets(activeOnly: true, currency: Currency.usd);
      await pumpEventQueue();
      spend('Trip', 95);
      budgets.showView(page, activeOnly: true);
      await budgets.fetchBudgets(activeOnly: true);
      budgets.showView(page, activeOnly: true, currency: Currency.usd);
      expect(spent(budgets.budgets, 'Trip'), 95);
      late.complete();
      await first;
      expect(spent(budgets.budgets, 'Trip'), 95);
    });

    // A change the server confirmed while both reads were on their way: their
    // answers are from before it.
    Future<void> changeDuringReads(Future<void> Function() change) async {
      final page = _holdNext(_dollars), home = _holdNext(_active);
      final reading = budgets.reload();
      await pumpEventQueue();
      await change();
      spend('Food', 60); // only a new read can know this
      _reads.clear();
      page.complete();
      home.complete();
      await reading;
      expect(_reads, [_dollars, _active], reason: 'each list is read again, once');
      expect(spent(budgets.activeBudgets, 'Food'), 60);
      expect(budgets.isLoading, isFalse);
    }

    test('a deleted budget does not come back', () async {
      await changeDuringReads(() => budgets.deleteBudget('Trip'));
      expect(budgets.budgets, isEmpty);
      expect(_names(budgets.activeBudgets), ['Food']);
    });

    test('a new budget stays', () async {
      await changeDuringReads(() => create('Second trip', Currency.usd));
      expect(_names(budgets.budgets), ['Second trip', 'Trip']);
      expect(_names(budgets.activeBudgets), ['Second trip', 'Food', 'Trip']);
    });

    test('a changed budget keeps its change', () async {
      await changeDuringReads(() => budgets.updateBudget(budgetId: 'Trip', name: 'Holiday'));
      expect(_names(budgets.budgets), ['Holiday']);
      expect(_names(budgets.activeBudgets), ['Food', 'Holiday']);
    });

    test('several reads outdated by one change are read again once', () async {
      final gates = [for (var i = 0; i < 3; i++) _holdNext(_active)];
      final reading = [for (var i = 0; i < 3; i++) budgets.fetchBudgets(activeOnly: true)];
      await pumpEventQueue();
      await budgets.deleteBudget('Trip');
      _reads.clear();
      for (final gate in gates) {
        gate.complete();
      }
      await Future.wait(reading);
      expect(_reads, [_active]);
      expect(_names(budgets.activeBudgets), ['Food']);
    });

    test('a read begun after the change is enough', () async {
      final late = _holdNext(_active);
      final first = budgets.fetchBudgets(activeOnly: true);
      await pumpEventQueue();
      await budgets.deleteBudget('Trip');
      await budgets.fetchBudgets(activeOnly: true);
      _reads.clear();
      late.complete();
      await first;
      expect(_reads, isEmpty);
      expect(_names(budgets.activeBudgets), ['Food']);
    });

    test('a new budget that a read already brought is not listed twice', () async {
      // The server has it, and its answer to the read overtakes the one to the
      // request that made it.
      final made = _holdPost = Completer<void>();
      final creating = create('Second trip', Currency.usd);
      await pumpEventQueue();
      await budgets.reload();
      expect(_names(budgets.budgets), ['Second trip', 'Trip']);
      made.complete();
      await creating;
      expect(_names(budgets.budgets), ['Second trip', 'Trip']);
      expect(_names(budgets.activeBudgets), ['Second trip', 'Food', 'Trip']);
    });

    test('a budget made before another person signed in does not reach their lists', () async {
      final made = _holdPost = Completer<void>();
      final creating = create('Second trip', Currency.usd);
      await pumpEventQueue();
      budgets.reset();
      made.complete();
      await creating;
      expect(budgets.budgets, isEmpty);
      expect(budgets.activeBudgets, isEmpty);
    });

    test('a change that fails after another person signed in does not touch what they see', () async {
      final made = _holdPost = Completer<void>();
      final creating = create('Second trip', Currency.usd);
      await pumpEventQueue();
      budgets.reset();
      final theirs = _holdNext(_active);
      final reading = budgets.reload();
      made.completeError('down');
      await creating;
      expect(budgets.error, isNull);
      expect(budgets.isLoading, isTrue, reason: 'their own read is still on its way');
      theirs.complete();
      await reading;
      expect(budgets.isLoading, isFalse);
    });

    testWidgets('a budget deleted from its details while Home is still being read stays away', (tester) async {
      final provider = await _pump(tester);
      await _open(tester, '/budgets');
      await _chooseDollars(tester);
      await tester.pumpAndSettle();
      final home = _holdNext(_active);
      // Not pumpAndSettle: it would wait for the held answer until it times out.
      Future<void> settle() async {
        for (var i = 0; i < 10; i++) {
          await tester.pump(const Duration(milliseconds: 100));
        }
      }

      await tester.tap(find.text('Trip'));
      await settle();
      expect(find.byType(BudgetDetailScreen), findsOneWidget);
      expect(_gates, isEmpty, reason: "Home's read is on its way");
      await provider.deleteBudget('Trip');
      _navigator.currentState!.pop();
      await settle();
      home.complete();
      await tester.pumpAndSettle();
      await _back(tester);
      _expectHome(shows: ['Food'], not: ['Trip']);
    });
  });

  group('the open page', () {
    late BudgetProvider budgets;
    setUp(() async {
      budgets = BudgetProvider();
      budgets.showView(Object(), activeOnly: true, currency: Currency.usd);
      await budgets.fetchBudgets(activeOnly: true, currency: Currency.usd);
    });

    test('on "Active" does not list a new budget that begins later', () async {
      _newStatus = BudgetStatus.upcoming;
      await budgets.createBudget(
        name: 'Next trip',
        period: BudgetPeriod.monthly,
        startDate: DateTime.now().add(const Duration(days: 10)),
        categoryBudgets: [],
        totalBudget: 100,
        currency: Currency.usd,
      );
      expect(_names(budgets.budgets), ['Trip']);
      expect(budgets.activeBudgets, isEmpty);
    });

    test("does not hear of an error in Home's read", () async {
      _offline = true;
      await budgets.fetchBudgets(activeOnly: true);
      expect(budgets.error, isNull);
      await budgets.fetchBudgets(activeOnly: true, currency: Currency.usd);
      expect(budgets.error, isNotNull, reason: 'its own is shown');
    });

    test('does not hear of an error in a read it has since repeated', () async {
      _offline = true;
      final late = _holdNext(_dollars);
      final first = budgets.fetchBudgets(activeOnly: true, currency: Currency.usd);
      await pumpEventQueue();
      _offline = false;
      await budgets.fetchBudgets(activeOnly: true, currency: Currency.usd);
      late.complete();
      await first;
      expect(budgets.error, isNull);
      expect(_names(budgets.budgets), ['Trip']);
    });
  });

  test('reset() clears both lists and drops the answers still on their way', () async {
    final budgets = BudgetProvider();
    await budgets.fetchBudgets(activeOnly: true);
    budgets.showView(Object(), activeOnly: true, currency: Currency.usd);
    final page = _holdNext(_dollars), home = _holdNext(_active);
    final reading = budgets.reload();
    budgets.reset();
    expect(budgets.budgets, isEmpty);
    expect(budgets.activeBudgets, isEmpty);
    expect(budgets.isLoading, isFalse);
    page.complete();
    home.complete();
    await reading;
    expect(budgets.budgets, isEmpty);
    expect(budgets.activeBudgets, isEmpty);
    expect(budgets.isLoading, isFalse);
  });
}
