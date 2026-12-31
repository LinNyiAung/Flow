import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/budget_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/theme_provider.dart';
import 'package:frontend/screens/budgets/budgets_screen.dart';
import 'package:frontend/screens/settings/settings_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _FakeNotifications extends NotificationProvider {
  @override
  Future<void> fetchUnreadCount() async {}
}

http.Response _answer(Object body) =>
    http.Response(jsonEncode(body), 200, headers: {'content-type': 'application/json; charset=utf-8'});

/// The query of every budget list read, in order.
final _reads = <Map<String, String>>[];

final _mock = MockClient((request) async {
  switch (request.url.path) {
    case '/api/budgets':
      _reads.add(request.url.queryParameters);
      return _answer([]);
    case '/api/budgets/summary/all-currencies':
      return _answer({
        'total_budgets': 0,
        'active_budgets': 0,
        'completed_budgets': 0,
        'exceeded_budgets': 0,
        'upcoming_budgets': 0,
        'currency_summaries': [],
      });
    case '/api/accounts':
      return _answer({'accounts': []});
    default:
      return http.Response('{}', 404);
  }
});

final _l = AppLocalizations(Locale('en'));
final _navigator = GlobalKey<NavigatorState>();

Future<BudgetProvider> _pump(WidgetTester tester) async {
  tester.view.physicalSize = const Size(400 * 3, 2600 * 3);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  final budgets = BudgetProvider();
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => AuthProvider()),
      ChangeNotifierProvider<ThemeProvider>(create: (_) => ThemeProvider()),
      ChangeNotifierProvider<NotificationProvider>(create: (_) => _FakeNotifications()),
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
      home: const Scaffold(body: Text('Home page')),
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

/// Settings, Accounts from its menu, and back twice, from whatever is shown.
Future<void> _visitAccounts(WidgetTester tester) async {
  await _open(tester, '/settings');
  await tester.tap(find.byIcon(Icons.menu_rounded));
  await tester.pumpAndSettle();
  await tester.tap(find.descendant(of: find.byType(Drawer), matching: find.text(_l.accountsTitle)));
  await tester.pumpAndSettle();
  expect(find.text('Accounts page'), findsOneWidget);
  _reads.clear();
  await _back(tester);
  await _back(tester);
}

Future<void> _chooseAll(WidgetTester tester) async {
  await tester.tap(find.text(_l.filterChipAll));
  await tester.pumpAndSettle();
}

Future<void> _chooseDollars(WidgetTester tester) async {
  await tester.tap(find.text(_l.allCurrencies));
  await tester.pumpAndSettle();
  await tester.tap(find.textContaining('${Currency.usd.symbol} ${Currency.usd.displayCode} ·'));
  await tester.pumpAndSettle();
}

void main() {
  setUp(() {
    SharedPreferences.setMockInitialValues({'access_token': 'tok'});
    ApiService.httpClientOverride = _mock;
    _reads.clear();
  });
  tearDown(() => ApiService.httpClientOverride = null);

  testWidgets('no filter chosen: the active budgets are read', (tester) async {
    await _pump(tester);
    await _open(tester, '/budgets');
    await _visitAccounts(tester);
    expect(_reads, [
      {'active_only': 'true'}
    ]);
  });

  testWidgets('"All" chosen: the list still matches the chips', (tester) async {
    await _pump(tester);
    await _open(tester, '/budgets');
    await _chooseAll(tester);
    await _visitAccounts(tester);
    expect(_reads, [
      {'active_only': 'false'}
    ]);
  });

  testWidgets('a currency chosen: the list still matches the chips', (tester) async {
    await _pump(tester);
    await _open(tester, '/budgets');
    await _chooseDollars(tester);
    await _visitAccounts(tester);
    expect(_reads, [
      {'active_only': 'true', 'currency': Currency.usd.code},
      {'active_only': 'true'}, // Home's own list, which the currency must not narrow
    ]);
  });

  testWidgets('another screen reading the list in between does not change what is repeated', (tester) async {
    final budgets = await _pump(tester);
    await _open(tester, '/budgets');
    await _chooseAll(tester);
    await tester.runAsync(() => budgets.fetchBudgets(activeOnly: true));
    await _visitAccounts(tester);
    expect(_reads, [
      {'active_only': 'false'}
    ]);
  });

  testWidgets('Budgets closed: its filter is forgotten, so Home gets the active budgets', (tester) async {
    await _pump(tester);
    await _open(tester, '/budgets');
    await _chooseAll(tester);
    await _chooseDollars(tester);
    await _back(tester);
    await _visitAccounts(tester);
    expect(_reads, [
      {'active_only': 'true'}
    ]);
  });

  testWidgets('two Budgets screens: the one left open decides', (tester) async {
    await _pump(tester);
    await _open(tester, '/budgets');
    await _chooseAll(tester);
    await _open(tester, '/budgets');
    await _chooseDollars(tester);
    await _back(tester);
    await _visitAccounts(tester);
    expect(_reads, [
      {'active_only': 'false'}
    ]);
  });

  test('reset() forgets the filter', () async {
    final budgets = BudgetProvider();
    budgets.showView(Object(), activeOnly: false, currency: Currency.usd);
    budgets.reset();
    await budgets.reload();
    expect(_reads, [
      {'active_only': 'true'}
    ]);
  });
}
