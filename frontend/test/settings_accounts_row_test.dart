import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/theme_provider.dart';
import 'package:frontend/screens/settings/settings_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/widgets/app_list_row.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _FakeNotifications extends NotificationProvider {
  @override
  Future<void> fetchUnreadCount() async {}
}

class _FamilyBook extends BookModeProvider {
  @override
  bool get isFamily => true;
}

Map<String, Object> _account(String name, int position, {bool archived = false}) => {
      'id': 'a$position',
      'name': name,
      'kind': 'cash',
      'currency': 'mmk',
      'balance': 1000,
      'position': position,
      'archived': archived,
    };

http.Response _answer(Object body, [int status = 200]) =>
    http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json; charset=utf-8'});

late Future<http.Response> Function() _respond;
int _requests = 0;
final _mock = MockClient((request) {
  expect(request.url.path, '/api/accounts');
  _requests++;
  return _respond();
});

void _answers(List<Object> accounts) => _respond = () async => _answer({'accounts': accounts});

Finder get _row => find.byKey(SettingsScreen.accountsRowKey);
String? _subtitle(WidgetTester tester) => tester.widget<AppListRow>(_row).subtitle;

Future<void> _pump(
  WidgetTester tester, {
  AccountProvider? accounts,
  bool withAccounts = true,
  bool family = false,
  Locale locale = const Locale('en'),
  double width = 360,
}) async {
  tester.view.physicalSize = Size(width * 3, 2600 * 3);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => AuthProvider()),
      ChangeNotifierProvider<ThemeProvider>(create: (_) => ThemeProvider()),
      ChangeNotifierProvider<NotificationProvider>(create: (_) => _FakeNotifications()),
      if (withAccounts) ChangeNotifierProvider<AccountProvider>.value(value: accounts ?? AccountProvider()),
      if (family) ChangeNotifierProvider<BookModeProvider>(create: (_) => _FamilyBook()),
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
      routes: {'/accounts': (_) => const Scaffold(body: Text('Accounts page'))},
      home: SettingsScreen(),
    ),
  ));
  await tester.pumpAndSettle();
}

void main() {
  setUp(() {
    SharedPreferences.setMockInitialValues({'access_token': 'tok'});
    ApiService.httpClientOverride = _mock;
    _requests = 0;
    _answers([_account('KBZPay', 1), _account('Old bank', 2, archived: true), _account('Cash', 0)]);
  });
  tearDown(() => ApiService.httpClientOverride = null);

  for (final locale in const [Locale('en'), Locale('my')]) {
    for (final family in [false, true]) {
      testWidgets('Accounts row ($locale, family: $family): above Currency, names in order, opens Accounts',
          (tester) async {
        final l = AppLocalizations(locale);
        await _pump(tester, locale: locale, family: family);
        expect(find.descendant(of: _row, matching: find.text(l.accountsTitle)), findsOneWidget);
        expect(_subtitle(tester), 'Cash, KBZPay', reason: 'own order, archived left out');
        expect(find.descendant(of: _row, matching: find.byIcon(Icons.account_balance_wallet_rounded)), findsOneWidget);
        expect(find.descendant(of: _row, matching: find.byIcon(Icons.chevron_right_rounded)), findsOneWidget);
        final currency = find.widgetWithText(AppListRow, l.currency);
        // Directly above: only the divider between them.
        expect(tester.getRect(currency).top - tester.getRect(_row).bottom, inInclusiveRange(0, 17));
        await tester.tap(_row);
        await tester.pumpAndSettle();
        expect(find.text('Accounts page'), findsOneWidget);
      });
    }

    for (final width in [320.0, 360.0]) {
      for (final scale in [1.0, 2.0]) {
        testWidgets('Accounts row ($locale, $width dp, text x$scale): one line, cut with an ellipsis', (tester) async {
          tester.platformDispatcher.textScaleFactorTestValue = scale;
          addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
          _answers([for (var i = 0; i < 8; i++) _account('A rather long account name $i', i)]);
          // Settings has overflows of its own at these sizes (the profile card); only the rows' are counted.
          final errors = <String>[];
          final report = FlutterError.onError;
          FlutterError.onError = (details) => errors.add(details.toString());
          try {
            await _pump(tester, locale: locale, width: width);
          } finally {
            FlutterError.onError = report;
          }
          expect(errors.where((e) => e.contains('app_list_row.dart')), isEmpty);
          final names = find.descendant(of: _row, matching: find.textContaining('A rather long'));
          final text = tester.widget<Text>(names);
          expect(text.maxLines, 1);
          expect(text.overflow, TextOverflow.ellipsis);
          expect(tester.getRect(names).right, lessThanOrEqualTo(width));
        });
      }
    }
  }

  testWidgets('loading: no subtitle until the names are here, and one request only', (tester) async {
    final gate = Completer<http.Response>();
    _respond = () => gate.future;
    await _pump(tester);
    expect(_subtitle(tester), isNull);
    gate.complete(_answer({
      'accounts': [_account('Cash', 0)]
    }));
    await tester.pumpAndSettle();
    expect(_subtitle(tester), 'Cash');
    expect(_requests, 1);
  });

  testWidgets('already loading: Settings does not ask again', (tester) async {
    final gate = Completer<http.Response>();
    _respond = () => gate.future;
    final accounts = AccountProvider();
    unawaited(accounts.load());
    await _pump(tester, accounts: accounts);
    gate.complete(_answer({'accounts': []}));
    await tester.pumpAndSettle();
    expect(_requests, 1);
  });

  testWidgets('already loaded: Settings does not ask again', (tester) async {
    final accounts = AccountProvider();
    await tester.runAsync(accounts.load);
    await _pump(tester, accounts: accounts);
    expect(_subtitle(tester), 'Cash, KBZPay');
    expect(_requests, 1);
  });

  testWidgets('failed load: no subtitle and no error', (tester) async {
    _respond = () async => _answer({'detail': 'Server broke'}, 500);
    await _pump(tester);
    expect(_requests, 1);
    expect(_subtitle(tester), isNull);
    expect(find.textContaining('Server broke'), findsNothing);
    expect(find.textContaining('Failed'), findsNothing);
    expect(find.byType(SnackBar), findsNothing);
  });

  testWidgets('no accounts, or only archived ones: no subtitle', (tester) async {
    _answers([_account('Old bank', 0, archived: true)]);
    await _pump(tester);
    expect(_requests, 1);
    expect(_subtitle(tester), isNull);
  });

  testWidgets('no AccountProvider in the tree: Settings still works, the row has no subtitle', (tester) async {
    await _pump(tester, withAccounts: false);
    expect(tester.takeException(), isNull);
    expect(_subtitle(tester), isNull);
    expect(_requests, 0);
  });
}
