import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/main.dart' show AuthWrapper;
import 'package:frontend/models/app_config.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/platform/platform_info.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/app_control_provider.dart';
import 'package:frontend/providers/app_version_provider.dart';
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
import 'package:frontend/screens/auth/login_screen.dart';
import 'package:frontend/screens/auth/suspended_screen.dart';
import 'package:frontend/screens/home/home_screen.dart';
import 'package:frontend/screens/maintenance/maintenance_screen.dart';
import 'package:frontend/screens/settings/settings_screen.dart';
import 'package:frontend/screens/transactions/add_transaction_screen.dart';
import 'package:frontend/screens/welcome/welcome_guide_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'support/fake_push.dart';

/// The welcome guide: who sees it, when, and what it saves.

final _en = AppLocalizations(const Locale('en'));

/// The server: one person, their accounts and reminder.
class _Server {
  Object? welcomeDone = false; // null: an older server, which leaves it out
  String currency = 'mmk';
  final List<Map<String, dynamic>> accounts = [];
  bool knowsReminder = true;
  String? reminder;
  bool suspended = false;

  final List<http.Request> requests = [];

  /// The next answers to `METHOD /path` in place of the usual ones.
  final Map<String, List<FutureOr<http.Response> Function()>> next = {};

  /// Save keys already used, with the account each one stored.
  final Map<String, String> keys = {};

  List<http.Request> calls(String method, String path) =>
      [for (final r in requests) if (r.method == method && r.url.path == path) r];

  Map<String, dynamic> get user => {
        'id': 'u1',
        'name': 'Aye',
        'email': 'aye@example.com',
        'created_at': '2026-12-20T00:00:00Z',
        'is_verified': true,
        'default_currency': currency,
        if (welcomeDone != null) 'welcome_done': welcomeDone,
      };

  http.Response json(Object? body, [int status = 200]) =>
      http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json; charset=utf-8'});

  /// As the server: a name is there once in a currency, in capitals or not.
  bool _taken(Object? name, Object? currency, [Object? but]) => accounts.any((a) =>
      a['id'] != but && a['currency'] == currency && '${a['name']}'.toLowerCase() == '$name'.toLowerCase());

  /// Stores the account of [request], as the server does.
  http.Response create(http.Request request) {
    final body = jsonDecode(request.body) as Map<String, dynamic>;
    if (_taken(body['name'], body['currency'])) {
      return json({'detail': {'code': 'account_name_taken', 'message': 'Name taken'}}, 409);
    }
    final key = request.headers['Idempotency-Key']!;
    final id = 'a${accounts.length}';
    accounts.add({...body, 'id': id, 'balance': body['opening_balance'], 'position': accounts.length, 'archived': false});
    keys[key] = id;
    return json(accounts.last, 201);
  }

  Future<http.Response> serve(http.Request request) async {
    requests.add(request);
    final path = request.url.path;
    final waiting = next['${request.method} $path'];
    if (waiting != null && waiting.isNotEmpty) return waiting.removeAt(0)();
    if (suspended && path == '/api/auth/me') {
      return json({'detail': {'code': 'account_suspended', 'message': 'Suspended'}}, 423);
    }
    switch ('${request.method} $path') {
      case 'GET /api/auth/me':
        return json(user);
      case 'POST /api/auth/welcome-done':
        welcomeDone = true;
        return json(user);
      case 'PUT /api/auth/currency':
        currency = (jsonDecode(request.body) as Map)['default_currency'] as String;
        return json(user);
      case 'GET /api/accounts':
        return json({'accounts': accounts, 'last_used': {}, 'family_wallet': null});
      case 'POST /api/accounts':
        final stored = keys[request.headers['Idempotency-Key']];
        if (stored != null) {
          final body = jsonDecode(request.body) as Map<String, dynamic>;
          final account = accounts.firstWhere((a) => a['id'] == stored);
          if (body['opening_balance'] == account['opening_balance'] && body['name'] == account['name']) return json(account, 201);
          return json({'detail': {'code': 'already_saved', 'message': 'Already saved'}}, 409);
        }
        return create(request);
      case 'GET /api/notifications/preferences':
        return json(preferences);
      case 'PUT /api/notifications/preferences':
        reminder = (jsonDecode(request.body) as Map)['daily_reminder_time'] as String?;
        return json(preferences);
      case 'GET /api/transactions' || 'GET /api/budgets' || 'GET /api/goals':
        return json([]);
    }
    if (request.method == 'PATCH' && path.startsWith('/api/accounts/')) {
      final account = accounts.firstWhere((a) => a['id'] == path.split('/').last);
      final changed = {...account, ...jsonDecode(request.body) as Map<String, dynamic>};
      if (_taken(changed['name'], changed['currency'], account['id'])) {
        return json({'detail': {'code': 'account_name_taken', 'message': 'Name taken'}}, 409);
      }
      account.addAll(changed);
      return json(account);
    }
    return json({});
  }

  Map<String, dynamic> get preferences => {
        'user_id': 'u1',
        'preferences': <String, dynamic>{},
        'updated_at': '2026-12-20T00:00:00Z',
        if (knowsReminder) 'daily_reminder_time': reminder,
      };
}

late _Server _server;

http.Response _lost() => throw const SocketException('gone');

/// Stores the account just sent, and loses the answer.
http.Response _storedButLost() {
  _server.create(_server.requests.last);
  return _lost();
}

/// The accounts the app itself has, read under the screen of [type].
AccountProvider _appAccounts(WidgetTester tester, Type type) =>
    Provider.of<AccountProvider>(tester.element(find.byType(type, skipOffstage: false)), listen: false);

class _Notifications extends NotificationProvider {
  @override
  Future<void> fetchUnreadCount() async {}
}

Future<AuthProvider> _pump(WidgetTester tester, Widget home,
    {AppControlProvider? control,
    AuthProvider? auth,
    ThemeData? theme,
    double width = 390,
    double text = 1}) async {
  tester.view.physicalSize = Size(width, 844) * 3;
  tester.platformDispatcher.textScaleFactorTestValue = text;
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  final signIn = auth ?? AuthProvider();
  await tester.pumpWidget(MultiProvider(
    key: UniqueKey(),
    providers: [
      ChangeNotifierProvider<AuthProvider>.value(value: signIn),
      if (control != null) ChangeNotifierProvider<AppControlProvider>.value(value: control),
      ChangeNotifierProvider<AppVersionProvider>(create: (_) => AppVersionProvider()),
      ChangeNotifierProvider<BookModeProvider>(create: (_) => BookModeProvider()),
      ChangeNotifierProvider<ThemeProvider>(create: (_) => ThemeProvider()),
      ChangeNotifierProvider<NotificationProvider>(create: (_) => _Notifications()),
      ChangeNotifierProvider<AccountProvider>(create: (_) => AccountProvider()),
      ChangeNotifierProvider<TransactionProvider>(create: (_) => TransactionProvider()),
      ChangeNotifierProvider<BudgetProvider>(create: (_) => BudgetProvider()),
      ChangeNotifierProvider<GoalProvider>(create: (_) => GoalProvider()),
      ChangeNotifierProvider<ChatProvider>(create: (_) => ChatProvider()),
      ChangeNotifierProvider<InsightProvider>(create: (_) => InsightProvider()),
      ChangeNotifierProvider<PlanProvider>(create: (_) => PlanProvider()),
    ],
    child: MaterialApp(
      theme: theme,
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      supportedLocales: const [Locale('en'), Locale('my')],
      home: home,
    ),
  ));
  await tester.pumpAndSettle();
  return signIn;
}

final _guide = find.byType(WelcomeGuideScreen);
final _next = find.byKey(WelcomeGuideScreen.nextKey);
final _skip = find.byKey(WelcomeGuideScreen.skipKey);
final _back = find.byKey(WelcomeGuideScreen.backKey);
final _goOn = find.byKey(WelcomeGuideScreen.goOnKey);

Finder _amount(String name) => find.byKey(WelcomeGuideScreen.amountKey(name));
Finder _name(String line) => find.byKey(WelcomeGuideScreen.nameKey(line));

Future<void> _rename(WidgetTester tester, String line, String name) async {
  await tester.ensureVisible(_name(line));
  await tester.enterText(_name(line), name);
  await tester.pumpAndSettle();
}

/// "Add another account", of [kind].
Future<void> _addOne(WidgetTester tester, String kind) async {
  await _tap(tester, find.byKey(WelcomeGuideScreen.addAccountKey));
  await _tap(tester, find.byKey(WelcomeGuideScreen.kindKey(kind)));
}

/// The accounts the server has: name, kind and opening balance.
List<Object?> get _stored => [for (final a in _server.accounts) (a['name'], a['kind'], a['opening_balance'])];

Future<void> _tap(WidgetTester tester, Finder target) async {
  await tester.ensureVisible(target);
  await tester.pumpAndSettle();
  await tester.tap(target);
  await tester.pumpAndSettle();
}

Future<void> _type(WidgetTester tester, String account, String amount) async {
  await tester.ensureVisible(_amount(account));
  await tester.enterText(_amount(account), amount);
  await tester.pumpAndSettle();
}

/// Opens the guide on the accounts page.
Future<AuthProvider> _onAccounts(WidgetTester tester) async {
  final auth = await _pump(tester, const AuthWrapper());
  await _tap(tester, _next);
  await _tap(tester, _next);
  expect(find.text(_en.welcomeAccountsTitle), findsOneWidget);
  return auth;
}

void main() {
  setUp(() {
    // No version check and no permission to ask for in the browser.
    PlatformInfo.isWeb = true;
    SharedPreferences.setMockInitialValues({'access_token': 't'});
    _server = _Server();
    ApiService.httpClientOverride = MockClient(_server.serve);
  });
  tearDown(() {
    PlatformInfo.isWeb = kIsWeb;
    ApiService.httpClientOverride = null;
  });

  group('who sees it', () {
    testWidgets('a new person, in place of Home, and once', (tester) async {
      final auth = await _pump(tester, const AuthWrapper());
      expect(_guide, findsOneWidget);
      expect(find.text(_en.welcomeHelloTitle), findsOneWidget);
      expect(find.byType(HomeScreen), findsNothing);

      await _tap(tester, _skip);
      expect(_guide, findsNothing);
      expect(find.byType(HomeScreen), findsOneWidget);
      expect(_server.calls('POST', '/api/auth/welcome-done'), hasLength(1));

      // The same person signs in on another phone.
      await _pump(tester, const AuthWrapper());
      expect(_guide, findsNothing);
      auth.dispose();
    });

    for (final (name, done) in [('is done', true), ('is missing (an older server)', null)]) {
      testWidgets('not one whose welcome_done $name', (tester) async {
        _server.welcomeDone = done;
        await _pump(tester, const AuthWrapper());
        expect(_guide, findsNothing);
        expect(find.byType(HomeScreen), findsOneWidget);
        expect(_server.calls('POST', '/api/auth/welcome-done'), isEmpty);
      });
    }

    testWidgets('after signing in, not before', (tester) async {
      SharedPreferences.setMockInitialValues({});
      await _pump(tester, const AuthWrapper());
      expect(find.byType(LoginScreen), findsOneWidget);
      expect(_guide, findsNothing);
    });

    testWidgets('maintenance and a suspended account come first', (tester) async {
      final control = AppControlProvider(
        fetcher: () async => AppConfig.fromJson({
          'maintenance': {'on': true, 'message': 'Back soon', 'back_by': null, 'can_enter': false},
          'paused': <String, String>{},
          'announcement': null,
        }),
      );
      await control.refresh();
      await _pump(tester, const AuthWrapper(), control: control);
      expect(find.byType(MaintenanceScreen), findsOneWidget);
      expect(_guide, findsNothing);

      _server.suspended = true;
      await _pump(tester, const AuthWrapper());
      expect(find.byType(SuspendedScreen), findsOneWidget);
      expect(_guide, findsNothing);
    });
  });

  testWidgets('Next stays where it is from page to page, with Back beside it', (tester) async {
    // The app's own buttons are as wide as they can be.
    await _pump(
      tester,
      const AuthWrapper(),
      theme: ThemeData(
        filledButtonTheme: FilledButtonThemeData(
          style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(52)),
        ),
      ),
    );
    final at = tester.getRect(_next);
    await _tap(tester, _next);
    expect(tester.getRect(_next), at);
    expect(tester.getCenter(_back).dy, moreOrLessEquals(at.center.dy, epsilon: 1));
    expect(tester.getRect(_back).right, lessThan(at.left));
  });

  group('leaving it', () {
    testWidgets('Skip is on every page', (tester) async {
      for (var page = 0; page < 5; page++) {
        _server = _Server();
        ApiService.httpClientOverride = MockClient(_server.serve);
        SharedPreferences.setMockInitialValues({'access_token': 't'});
        await _pump(tester, const AuthWrapper());
        for (var i = 0; i < page; i++) {
          await _tap(tester, _next);
        }
        expect(find.bySemanticsLabel(_en.welcomePage(page + 1, 5)), findsOneWidget);
        await _tap(tester, _skip);
        expect(find.byType(HomeScreen), findsOneWidget, reason: 'page ${page + 1}');
        expect(_server.calls('POST', '/api/auth/welcome-done'), hasLength(1));
      }
    });

    testWidgets('a failed welcome-done lets the person on, and is tried again later', (tester) async {
      _server.next['POST /api/auth/welcome-done'] = [_lost, _lost];
      final auth = await _pump(tester, const AuthWrapper());
      await _tap(tester, _skip);
      expect(find.byType(HomeScreen), findsOneWidget);
      expect(_server.welcomeDone, isFalse);

      // The server still says it is not done: the guide stays away.
      await auth.refreshUserSilently();
      await tester.pumpAndSettle();
      expect(_guide, findsNothing);
      expect(_server.calls('POST', '/api/auth/welcome-done'), hasLength(2));
      expect(_server.welcomeDone, isFalse);
      await auth.updateProfile(name: 'Aye');
      await tester.pumpAndSettle();
      expect(_guide, findsNothing);

      // The app is started again.
      await _pump(tester, const AuthWrapper());
      expect(_guide, findsNothing);
      expect(find.byType(HomeScreen), findsOneWidget);
      expect(_server.calls('POST', '/api/auth/welcome-done'), hasLength(3));
      expect(_server.welcomeDone, isTrue);

      // Said once it is stored, and not again.
      await _pump(tester, const AuthWrapper());
      expect(_server.calls('POST', '/api/auth/welcome-done'), hasLength(3));
    });

    testWidgets('what one person left is not taken for another on the same phone', (tester) async {
      SharedPreferences.setMockInitialValues({
        'access_token': 't',
        'pending_welcome_done': ['someone-else'],
      });
      await _pump(tester, const AuthWrapper());
      expect(_guide, findsOneWidget);
      expect(_server.calls('POST', '/api/auth/welcome-done'), isEmpty);
    });

    testWidgets('Skip works while a save is waiting for its answer', (tester) async {
      await _onAccounts(tester);
      final answer = Completer<http.Response>();
      _server.next['POST /api/accounts'] = [() => answer.future];
      await _type(tester, 'cash', '5000');
      await tester.tap(_next);
      await tester.pump();
      await tester.tap(_skip);
      await tester.pumpAndSettle();
      expect(find.byType(HomeScreen), findsOneWidget);
      answer.complete(_server.json({'detail': 'down'}, 500));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
    });

    testWidgets('Skip while an account is being added: Home shows it once it is', (tester) async {
      await _onAccounts(tester);
      final answer = Completer<http.Response>();
      _server.next['POST /api/accounts'] = [() => answer.future];
      await _type(tester, 'cash', '5000');
      await tester.tap(_next);
      await tester.pump();
      final request = _server.requests.last;
      await tester.tap(_skip);
      await tester.pumpAndSettle();
      expect(_appAccounts(tester, HomeScreen).accounts, isEmpty);
      final read = _server.calls('GET', '/api/transactions').length;
      answer.complete(_server.create(request));
      await tester.pumpAndSettle();
      expect(_appAccounts(tester, HomeScreen).accounts, hasLength(1));
      expect(_server.calls('GET', '/api/transactions').length, greaterThan(read), reason: "Home's figures");
      expect(tester.takeException(), isNull);
    });

    testWidgets('the last page: a first entry on top of Home, or just Home', (tester) async {
      for (final entry in [true, false]) {
        _server.welcomeDone = false;
        await _pump(tester, const AuthWrapper());
        for (var i = 0; i < 4; i++) {
          await _tap(tester, _next);
        }
        expect(find.text(_en.welcomeReadyTitle), findsOneWidget);
        expect(_next, findsNothing);
        await _tap(tester, find.text(entry ? _en.welcomeFirstEntry : _en.welcomeGoHome));
        expect(find.byType(AddTransactionScreen), entry ? findsOneWidget : findsNothing);
        expect(find.byType(HomeScreen, skipOffstage: false), findsOneWidget);
        expect(_server.welcomeDone, isTrue);
      }
    });

    testWidgets("the phone's back goes a page back, and never out of a save", (tester) async {
      await _onAccounts(tester);
      await tester.binding.handlePopRoute();
      await tester.pumpAndSettle();
      expect(find.text(_en.welcomeCurrencyTitle), findsOneWidget);
      await _tap(tester, _back);
      expect(find.text(_en.welcomeHelloTitle), findsOneWidget);
      expect(_back, findsNothing);
    });
  });

  group('the currency', () {
    testWidgets('is saved when the page is left, only if it was changed', (tester) async {
      await _pump(tester, const AuthWrapper());
      await _tap(tester, _next);
      await _tap(tester, _next);
      expect(_server.calls('PUT', '/api/auth/currency'), isEmpty);
      await _tap(tester, _back);
      await _tap(tester, find.text(Currency.thb.labelFor('en')));
      expect(_server.calls('PUT', '/api/auth/currency'), isEmpty);
      await _tap(tester, _next);
      expect(_server.currency, 'thb');
      expect(find.text(_en.welcomeAccountsTitle), findsOneWidget);
      expect(find.textContaining(Currency.thb.symbol), findsWidgets);
    });

    testWidgets('a failed save is said, and can be tried again or left', (tester) async {
      await _pump(tester, const AuthWrapper());
      await _tap(tester, _next);
      expect(_goOn, findsNothing);
      await _tap(tester, find.text(Currency.usd.labelFor('en')));
      _server.next['PUT /api/auth/currency'] = [
        () => _server.json({'detail': 'The server is down'}, 500),
        () => _server.json({'detail': 'The server is down'}, 500),
      ];
      await _tap(tester, _next);
      expect(find.text(_en.welcomeCurrencyTitle), findsOneWidget);
      expect(find.textContaining('The server is down'), findsOneWidget);
      await _tap(tester, _next);
      expect(find.text(_en.welcomeCurrencyTitle), findsOneWidget);
      await _tap(tester, _goOn);
      expect(find.text(_en.welcomeAccountsTitle), findsOneWidget);
      // The amounts are asked for in the currency the person has.
      expect(find.textContaining(Currency.mmk.symbol), findsWidgets);
      await _tap(tester, _back);
      await _tap(tester, _next);
      expect(_server.currency, 'mmk');
    });
  });

  group('the currency, stored without an answer', () {
    http.Response storedButLost() {
      _server.currency = 'thb';
      return _lost();
    }

    Future<void> choose(WidgetTester tester) async {
      await _pump(tester, const AuthWrapper());
      await _tap(tester, _next);
      await _tap(tester, find.text(Currency.thb.labelFor('en')));
      _server.next['PUT /api/auth/currency'] = [storedButLost];
      await _tap(tester, _next);
      expect(find.text(_en.welcomeCurrencyTitle), findsOneWidget);
    }

    testWidgets('left: the app has the one the server has', (tester) async {
      await choose(tester);
      await _tap(tester, _goOn);
      expect(find.text(_en.welcomeAccountsTitle), findsOneWidget);
      expect(find.textContaining(Currency.thb.symbol), findsWidgets);
    });

    testWidgets('skipped: the same', (tester) async {
      await choose(tester);
      await _tap(tester, _skip);
      final auth = Provider.of<AuthProvider>(tester.element(find.byType(HomeScreen)), listen: false);
      expect(auth.defaultCurrency, Currency.thb);
    });

    testWidgets('and the older one chosen again: that one is sent', (tester) async {
      await choose(tester);
      await _tap(tester, find.text(Currency.mmk.labelFor('en')));
      await _tap(tester, _next);
      expect(_server.currency, 'mmk');
      expect(find.text(_en.welcomeAccountsTitle), findsOneWidget);
    });
  });

  group('the accounts', () {
    testWidgets('only the ones filled in are added, each with its own key, and never twice', (tester) async {
      await _onAccounts(tester);
      await _type(tester, 'cash', '50,000');
      await _type(tester, 'wave', '12000');
      await _tap(tester, _next);
      expect(find.text(_en.welcomeReminderTitle), findsOneWidget);
      expect([for (final a in _server.accounts) (a['name'], a['kind'], a['currency'], a['opening_balance'])], [
        (_en.accountKindName('cash'), 'cash', 'mmk', 50000),
        ('WavePay', 'mobile_wallet', 'mmk', 12000),
      ]);
      expect(_server.keys, hasLength(2));

      // Back and on again: nothing more is sent.
      await _tap(tester, _back);
      expect(tester.widget<TextField>(_amount('cash')).controller!.text, '50,000');
      await _tap(tester, _next);
      expect(_server.calls('POST', '/api/accounts'), hasLength(2));

      // Changed after it was added: the same account gets the new amount, and
      // the new currency.
      await _tap(tester, _back);
      await _type(tester, 'cash', '60000');
      await _tap(tester, _next);
      expect(_server.calls('POST', '/api/accounts'), hasLength(2));
      expect(_server.accounts.first['opening_balance'], 60000);
      await _tap(tester, _back);
      await _tap(tester, _back);
      await _tap(tester, find.text(Currency.thb.labelFor('en')));
      await _tap(tester, _next);
      await _tap(tester, _next);
      expect([for (final a in _server.accounts) a['currency']], ['thb', 'thb']);
      expect(_server.accounts, hasLength(2));
    });

    testWidgets('an answer that was lost: tried again with the same key', (tester) async {
      await _onAccounts(tester);
      await _type(tester, 'cash', '5000');
      await _type(tester, 'kbz', '7000');
      // Stored, but the answer never comes.
      _server.next['POST /api/accounts'] = [
        () {
          _server.create(_server.requests.last);
          return _lost();
        }
      ];
      await _tap(tester, _next);
      expect(find.text(_en.welcomeAccountsTitle), findsOneWidget);
      expect(_goOn, findsOneWidget);
      await _tap(tester, _next);
      expect(find.text(_en.welcomeReminderTitle), findsOneWidget);
      expect([for (final a in _server.accounts) a['name']], [_en.accountKindName('cash'), 'KBZPay']);
      final keys = [for (final r in _server.calls('POST', '/api/accounts')) r.headers['Idempotency-Key']];
      expect(keys[0], keys[1]);
      expect(keys[2], isNot(keys[0]));
    });

    testWidgets('a lost answer, then another amount: one account, with the newer amount', (tester) async {
      await _onAccounts(tester);
      await _type(tester, 'cash', '5000');
      _server.next['POST /api/accounts'] = [
        () {
          _server.create(_server.requests.last);
          return _lost();
        }
      ];
      await _tap(tester, _next);
      await _type(tester, 'cash', '6500');
      await _tap(tester, _next);
      expect(find.text(_en.welcomeReminderTitle), findsOneWidget);
      expect(_server.accounts, hasLength(1));
      expect(_server.accounts.single['opening_balance'], 6500);
    });

    for (final skipped in [false, true]) {
      testWidgets('a lost answer, then ${skipped ? 'Skip' : 'Go on'}: the app has the account that was stored',
          (tester) async {
        await _onAccounts(tester);
        await _type(tester, 'cash', '5000');
        _server.next['POST /api/accounts'] = [_storedButLost];
        await _tap(tester, _next);
        if (skipped) {
          await _tap(tester, _skip);
        } else {
          await _tap(tester, _goOn);
          expect(_appAccounts(tester, WelcomeGuideScreen).accounts, hasLength(1),
              reason: 'a notice tapped over the guide may open a form that needs them');
          await _tap(tester, _next);
          await _tap(tester, find.text(_en.welcomeGoHome));
        }
        expect(find.byType(HomeScreen), findsOneWidget);
        expect(_server.accounts, hasLength(1));
        final accounts = _appAccounts(tester, HomeScreen);
        expect([for (final a in accounts.accounts) a.id], ['a0']);
        expect(accounts.loaded, isTrue);
      });
    }

    testWidgets('a lost answer and no network after it: the old list is not taken for the true one', (tester) async {
      await _onAccounts(tester);
      await _type(tester, 'cash', '5000');
      _server.next['POST /api/accounts'] = [_storedButLost];
      _server.next['GET /api/accounts'] = [_lost, _lost];
      await _tap(tester, _next);
      await _tap(tester, _goOn);
      expect(_appAccounts(tester, WelcomeGuideScreen).loaded, isFalse);
      // The network is back: whoever needs them reads them.
      _server.next.clear();
      await _tap(tester, _skip);
      expect(_appAccounts(tester, HomeScreen).accounts, hasLength(1));
    });

    testWidgets('a lost answer, then the amount is taken out: the account holds nothing', (tester) async {
      await _onAccounts(tester);
      await _type(tester, 'cash', '5000');
      _server.next['POST /api/accounts'] = [_storedButLost];
      await _tap(tester, _next);
      await _type(tester, 'cash', '');
      // It can't be told yet whether it was stored: not passed over.
      _server.next['GET /api/accounts'] = [_lost];
      await _tap(tester, _next);
      expect(find.text(_en.welcomeAccountsTitle), findsOneWidget);
      expect(_goOn, findsOneWidget);
      await _tap(tester, _next);
      expect(find.text(_en.welcomeReminderTitle), findsOneWidget);
      expect(_server.accounts.single['opening_balance'], 0);
      expect(_appAccounts(tester, WelcomeGuideScreen).accounts.single.openingBalance, 0);
    });

    testWidgets('a try that never came to the server, then the amount is taken out: no account', (tester) async {
      await _onAccounts(tester);
      await _type(tester, 'cash', '5000');
      _server.next['POST /api/accounts'] = [_lost];
      await _tap(tester, _next);
      await _type(tester, 'cash', '');
      await _tap(tester, _next);
      expect(find.text(_en.welcomeReminderTitle), findsOneWidget);
      expect(_server.accounts, isEmpty);
    });

    testWidgets('a change that was stored without an answer, then changed back: the older amount again', (tester) async {
      await _onAccounts(tester);
      await _type(tester, 'cash', '5000');
      await _tap(tester, _next);
      await _tap(tester, _back);
      await _type(tester, 'cash', '9000');
      _server.next['PATCH /api/accounts/a0'] = [
        () {
          _server.accounts.single['opening_balance'] = 9000;
          return _lost();
        }
      ];
      await _tap(tester, _next);
      expect(_goOn, findsOneWidget);
      await _type(tester, 'cash', '5000');
      await _tap(tester, _next);
      expect(find.text(_en.welcomeReminderTitle), findsOneWidget);
      expect(_server.accounts.single['opening_balance'], 5000);
    });

    testWidgets('Myanmar digits are the digits they are', (tester) async {
      await _onAccounts(tester);
      await _type(tester, 'cash', '\u1045\u1040,\u1040\u1040\u1040');
      expect(tester.widget<TextField>(_amount('cash')).controller!.text, '50,000');
      await _tap(tester, _next);
      expect(_server.accounts.single['opening_balance'], 50000);
    });

    testWidgets('what can be read in two ways is asked about, not guessed', (tester) async {
      await _onAccounts(tester);
      for (final (typed, said) in [
        ('1,5000', _en.amountAmbiguousFormat),
        ('-500', _en.pleaseEnterAValidAmount),
        ('12,50', _en.amountTooManyDecimals('MMK')),
      ]) {
        await _type(tester, 'cash', typed);
        await _tap(tester, _next);
        expect(find.textContaining(said), findsOneWidget, reason: typed);
      }
      expect(_server.accounts, isEmpty);
      await _type(tester, 'cash', '0');
      await _tap(tester, _next);
      expect(_server.accounts.single['opening_balance'], 0);
    });

    testWidgets('each has its own name, which can be changed; a name alone is an account too', (tester) async {
      await _onAccounts(tester);
      expect(tester.widget<TextField>(_name('kbz')).controller!.text, 'KBZPay');
      await _rename(tester, 'bank', ' AYA savings ');
      await _type(tester, 'bank', '900000');
      await _rename(tester, 'wave', 'Shop wallet');
      await _tap(tester, _next);
      expect(find.text(_en.welcomeReminderTitle), findsOneWidget);
      expect(_stored, [('AYA savings', 'bank', 900000), ('Shop wallet', 'mobile_wallet', 0)]);

      // Back and on again: nothing is sent. Another name: the same account gets it.
      await _tap(tester, _back);
      await _tap(tester, _next);
      expect(_server.calls('POST', '/api/accounts'), hasLength(2));
      expect(_server.calls('PATCH', '/api/accounts/a0'), isEmpty);
      await _tap(tester, _back);
      await _rename(tester, 'bank', 'CB Bank');
      await _tap(tester, _next);
      expect(_stored, [('CB Bank', 'bank', 900000), ('Shop wallet', 'mobile_wallet', 0)]);
      expect(jsonDecode(_server.calls('PATCH', '/api/accounts/a0').single.body), {'name': 'CB Bank'});
    });

    testWidgets('as many more as wanted are added, of the kind chosen; one can be taken out', (tester) async {
      await _onAccounts(tester);
      await _addOne(tester, 'bank');
      expect(tester.widget<TextField>(_name('new1')).focusNode!.hasFocus, isTrue);
      await _rename(tester, 'new1', 'AYA Bank');
      await _type(tester, 'new1', '700,000');
      await _addOne(tester, 'mobile_wallet');
      await _rename(tester, 'new2', 'CB Pay');
      await _addOne(tester, 'other');
      await _rename(tester, 'new3', 'Gold');
      await _type(tester, 'new3', '5');
      await _tap(tester, find.byKey(WelcomeGuideScreen.removeKey('new3')));
      expect(_name('new3'), findsNothing);
      // One that nothing was typed into is no account.
      await _addOne(tester, 'cash');
      // The four that are always there stay.
      expect(find.byKey(WelcomeGuideScreen.removeKey('cash')), findsNothing);
      await _tap(tester, _next);
      expect(find.text(_en.welcomeReminderTitle), findsOneWidget);
      expect(_stored, [('AYA Bank', 'bank', 700000), ('CB Pay', 'mobile_wallet', 0)]);
      expect(_server.keys, hasLength(2));
      // It is an account now: no longer taken out here.
      await _tap(tester, _back);
      expect(find.byKey(WelcomeGuideScreen.removeKey('new1')), findsNothing);
      expect(find.byKey(WelcomeGuideScreen.removeKey('new4')), findsOneWidget);
    });

    testWidgets('each box says which type of account it is, also under another name', (tester) async {
      await _onAccounts(tester);
      Finder type(String line, String kind) =>
          find.descendant(of: _name(line), matching: find.text(_en.accountKindName(kind)));
      await _rename(tester, 'bank', 'AYA savings');
      await _addOne(tester, 'other');
      for (final (line, kind) in [
        ('bank', 'bank'),
        ('kbz', 'mobile_wallet'),
        ('wave', 'mobile_wallet'),
        ('new1', 'other'),
      ]) {
        expect(type(line, kind), findsOneWidget, reason: line);
      }
      // Cash: its type, and the name it starts with.
      expect(type('cash', 'cash'), findsNWidgets(2));
    });

    testWidgets('a long name shows its start again once it is left', (tester) async {
      await _onAccounts(tester);
      ScrollPosition name() => tester
          .state<ScrollableState>(find.descendant(of: _name('bank'), matching: find.byType(Scrollable)))
          .position;
      await _rename(tester, 'bank', 'A bank with quite a long name of forty..');
      expect(name().pixels, greaterThan(0));
      await _type(tester, 'bank', '5');
      expect(name().pixels, 0);
    });

    testWidgets('the list of kinds closed: nothing is added', (tester) async {
      await _onAccounts(tester);
      await _tap(tester, find.byKey(WelcomeGuideScreen.addAccountKey));
      Navigator.of(tester.element(find.byType(BottomSheet))).pop();
      await tester.pumpAndSettle();
      expect(_name('new1'), findsNothing);
    });

    testWidgets('a name that is missing or there twice is said, and nothing is sent', (tester) async {
      await _onAccounts(tester);
      await _type(tester, 'cash', '5000');
      await _addOne(tester, 'bank');
      await _type(tester, 'new1', '100');
      await _tap(tester, _next);
      expect(find.textContaining(_en.accountNameNeeded), findsOneWidget);
      await _rename(tester, 'new1', 'cash');
      await _tap(tester, _next);
      expect(find.text(_en.accountNameTwice('cash')), findsOneWidget);
      expect(_server.calls('POST', '/api/accounts'), isEmpty);
      await _rename(tester, 'new1', 'Yoma');
      await _tap(tester, _next);
      expect(_stored, [(_en.accountKindName('cash'), 'cash', 5000), ('Yoma', 'bank', 100)]);
    });

    testWidgets('names of accounts that were added change over, and move on', (tester) async {
      await _onAccounts(tester);
      for (final (line, amount) in [('cash', '1'), ('bank', '2'), ('kbz', '3'), ('wave', '4')]) {
        await _type(tester, line, amount);
      }
      await _tap(tester, _next);
      await _tap(tester, _back);
      // Two change over; one takes the name that a later one gives up, which a
      // new one takes on.
      await _rename(tester, 'kbz', 'WavePay');
      await _rename(tester, 'wave', 'KBZPay');
      await _rename(tester, 'cash', 'bank');
      await _rename(tester, 'bank', 'Savings');
      await _addOne(tester, 'cash');
      await _rename(tester, 'new1', _en.accountKindName('cash'));
      await _tap(tester, _next);
      expect(find.text(_en.welcomeReminderTitle), findsOneWidget);
      expect(_stored, [
        ('bank', 'cash', 1),
        ('Savings', 'bank', 2),
        ('WavePay', 'mobile_wallet', 3),
        ('KBZPay', 'mobile_wallet', 4),
        (_en.accountKindName('cash'), 'cash', 0),
      ]);
    });

    testWidgets('names that change over, cut off halfway: right after the next try', (tester) async {
      await _onAccounts(tester);
      await _type(tester, 'kbz', '3');
      await _type(tester, 'wave', '4');
      await _tap(tester, _next);
      await _tap(tester, _back);
      await _rename(tester, 'kbz', 'WavePay');
      await _rename(tester, 'wave', 'KBZPay');
      _server.next['PATCH /api/accounts/a1'] = [_lost];
      await _tap(tester, _next);
      expect(_goOn, findsOneWidget);
      await _tap(tester, _next);
      expect(find.text(_en.welcomeReminderTitle), findsOneWidget);
      expect(_stored, [('WavePay', 'mobile_wallet', 3), ('KBZPay', 'mobile_wallet', 4)]);
    });

    for (final reached in [true, false]) {
      testWidgets('one added whose answer was lost ${reached ? 'after' : 'before'} it was stored, then emptied',
          (tester) async {
        await _onAccounts(tester);
        await _addOne(tester, 'bank');
        await _rename(tester, 'new1', 'AYA');
        await _type(tester, 'new1', '5000');
        _server.next['POST /api/accounts'] = [reached ? _storedButLost : _lost];
        await _tap(tester, _next);
        await _rename(tester, 'new1', '');
        await _type(tester, 'new1', '');
        await _tap(tester, _next);
        if (reached) {
          // It is an account, so it has a name.
          expect(find.textContaining(_en.accountNameNeeded), findsOneWidget);
          await _rename(tester, 'new1', 'AYA');
          await _tap(tester, _next);
          expect(_stored, [('AYA', 'bank', 0)]);
        } else {
          expect(_stored, isEmpty);
        }
        expect(find.text(_en.welcomeReminderTitle), findsOneWidget);
        await _tap(tester, _back);
        expect(find.byKey(WelcomeGuideScreen.removeKey('new1')), reached ? findsNothing : findsOneWidget);
      });
    }

    testWidgets('after a name, the keyboard goes to its amount', (tester) async {
      await _onAccounts(tester);
      await _addOne(tester, 'bank');
      await _rename(tester, 'new1', 'AYA');
      await tester.testTextInput.receiveAction(TextInputAction.next);
      await tester.pumpAndSettle();
      expect(tester.widget<TextField>(_amount('new1')).focusNode!.hasFocus, isTrue);
    });

    testWidgets('a name that is too long for the server is said, and nothing is sent', (tester) async {
      await _onAccounts(tester);
      await _type(tester, 'cash', '5000');
      // 21 letters with their signs, 42 as the server counts.
      await _rename(tester, 'bank', '\u1000\u102d' * 21);
      await _tap(tester, _next);
      expect(find.textContaining(_en.accountNameTooLong), findsOneWidget);
      expect(_server.calls('POST', '/api/accounts'), isEmpty);
      await _rename(tester, 'bank', '\u1000\u102d' * 20);
      await _tap(tester, _next);
      expect(_server.accounts, hasLength(2));
    });

    testWidgets('a name of one that is left empty can be used for another', (tester) async {
      await _onAccounts(tester);
      await _rename(tester, 'cash', 'KBZPay');
      await _type(tester, 'cash', '10');
      await _tap(tester, _next);
      expect(_stored, [('KBZPay', 'cash', 10)]);
    });

    for (final reached in [true, false]) {
      testWidgets('an answer lost ${reached ? 'after' : 'before'} it was stored, then another name: one account',
          (tester) async {
        await _onAccounts(tester);
        await _addOne(tester, 'bank');
        await _rename(tester, 'new1', 'AYA');
        await _type(tester, 'new1', '5000');
        _server.next['POST /api/accounts'] = [reached ? _storedButLost : _lost];
        await _tap(tester, _next);
        expect(_goOn, findsOneWidget);
        // It may be an account: not taken out here.
        expect(find.byKey(WelcomeGuideScreen.removeKey('new1')), findsNothing);
        await _rename(tester, 'new1', 'AYA Bank');
        await _tap(tester, _next);
        expect(find.text(_en.welcomeReminderTitle), findsOneWidget);
        expect(_stored, [('AYA Bank', 'bank', 5000)]);
      });
    }

    testWidgets('a name that the server refuses: its reason is shown', (tester) async {
      await _onAccounts(tester);
      await _type(tester, 'cash', '5000');
      _server.next['POST /api/accounts'] = [
        () => _server.json({'detail': {'code': 'account_name_taken', 'message': 'Name taken'}}, 409)
      ];
      await _tap(tester, _next);
      expect(find.text('${_en.accountKindName('cash')}: Name taken'), findsOneWidget);
      await _tap(tester, _next);
      expect(_server.accounts, hasLength(1));
    });

    // That everything fits is in small_screen_fit_test.dart.
    for (final (width, text) in [(320.0, 1.0), (390.0, 1.0), (390.0, 2.0), (700.0, 1.0)]) {
      testWidgets('name and amount beside each other where there is room: ${width.toInt()} wide, text x$text',
          (tester) async {
        await _pump(tester, const AuthWrapper(), width: width, text: text);
        await _tap(tester, _next);
        await _tap(tester, _next);
        final beside = tester.getTopLeft(_name('cash')).dy == tester.getTopLeft(_amount('cash')).dy;
        expect(beside, width > 320 && text == 1);
      });
    }

    testWidgets('an amount that is no amount is said, and nothing is sent', (tester) async {
      await _onAccounts(tester);
      await _type(tester, 'cash', '5000');
      await _type(tester, 'bank', '1.2.3');
      await _tap(tester, _next);
      expect(find.text(_en.welcomeAccountsTitle), findsOneWidget);
      expect(find.textContaining(_en.pleaseEnterAValidAmount), findsOneWidget);
      await _type(tester, 'bank', '10.50');
      await _tap(tester, _next);
      expect(find.textContaining(_en.amountTooManyDecimals('MMK')), findsOneWidget);
      expect(_server.accounts, isEmpty);
      await _type(tester, 'bank', '');
      await _tap(tester, _next);
      expect(_server.accounts, hasLength(1));
    });

    testWidgets('a person who has accounts is not asked for them', (tester) async {
      _server.accounts.add({'id': 'x', 'name': 'Old', 'kind': 'cash', 'currency': 'mmk', 'archived': true});
      await _pump(tester, const AuthWrapper());
      await _tap(tester, _next);
      await _tap(tester, _next);
      expect(find.text(_en.welcomeReminderTitle), findsOneWidget);
      expect(find.bySemanticsLabel(_en.welcomePage(3, 4)), findsOneWidget);
      await _tap(tester, _back);
      expect(find.text(_en.welcomeCurrencyTitle), findsOneWidget);
    });

    testWidgets('not known whether there are any: nothing can be added until it is', (tester) async {
      _server.next['GET /api/accounts'] = [_lost, _lost];
      await _onAccounts(tester);
      expect(_amount('cash'), findsNothing);
      expect(find.text(_en.voiceMoveAccountsLoadFailed), findsOneWidget);
      // It can be passed by.
      await _tap(tester, _next);
      expect(find.text(_en.welcomeReminderTitle), findsOneWidget);
      await _tap(tester, _back);
      await _tap(tester, find.text(_en.tryAgain));
      expect(_amount('cash'), findsNothing);
      await _tap(tester, find.text(_en.tryAgain));
      expect(_amount('cash'), findsOneWidget);
    });
  });

  group('the reminder', () {
    testWidgets('is off until it is turned on, and saved when the page is left', (tester) async {
      await _onAccounts(tester);
      await _tap(tester, _next);
      await _tap(tester, _next);
      expect(_server.calls('PUT', '/api/notifications/preferences'), isEmpty);
      await _tap(tester, _back);
      await _tap(tester, find.byType(Switch));
      expect(_server.reminder, isNull);
      await _tap(tester, _next);
      expect(_server.reminder, '20:00');
      expect(find.text(_en.welcomeReadyTitle), findsOneWidget);
    });

    testWidgets('a failed save is said, and left it is off again', (tester) async {
      await _onAccounts(tester);
      await _tap(tester, _next);
      _server.next['PUT /api/notifications/preferences'] = [_lost];
      await _tap(tester, find.byType(Switch));
      await _tap(tester, _next);
      expect(find.text(_en.welcomeReminderTitle), findsOneWidget);
      await _tap(tester, _goOn);
      expect(find.text(_en.welcomeReadyTitle), findsOneWidget);
      await _tap(tester, _back);
      expect(tester.widget<Switch>(find.byType(Switch)).value, isFalse);
    });

    testWidgets('stored without an answer: left, it shows what the server has; changed back, that is sent',
        (tester) async {
      http.Response storedButLost() {
        _server.reminder = '20:00';
        return _lost();
      }

      await _onAccounts(tester);
      await _tap(tester, _next);
      _server.next['PUT /api/notifications/preferences'] = [storedButLost];
      await _tap(tester, find.byType(Switch));
      await _tap(tester, _next);
      await _tap(tester, _goOn);
      expect(find.text(_en.welcomeReadyTitle), findsOneWidget);
      await _tap(tester, _back);
      expect(tester.widget<Switch>(find.byType(Switch)).value, isTrue);

      await _tap(tester, find.byType(Switch));
      _server.next['PUT /api/notifications/preferences'] = [
        () {
          _server.reminder = null;
          return _lost();
        }
      ];
      await _tap(tester, _next);
      await _tap(tester, find.byType(Switch));
      await _tap(tester, _next);
      expect(find.text(_en.welcomeReadyTitle), findsOneWidget);
      expect(_server.reminder, '20:00');
    });

    testWidgets('notifications are not allowed on the phone: said, and it can be put right from there',
        (tester) async {
      PlatformInfo.isWeb = false;
      var allowed = 0;
      final asked = <String>[];
      final push = FakePush()..install();
      const channel = MethodChannel('flutter.baseflow.com/permissions/methods');
      tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(channel, (call) async {
        switch (call.method) {
          case 'checkPermissionStatus':
            return allowed;
          case 'requestPermissions':
            asked.add('ask');
            return {(call.arguments as List).single: allowed};
          case 'openAppSettings':
            asked.add('settings');
            return true;
        }
        return null;
      });
      addTearDown(() => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(channel, null));
      final auth = AuthProvider();
      await auth.checkAuthStatus();
      await _pump(tester, const WelcomeGuideScreen(), auth: auth);
      for (var i = 0; i < 3; i++) {
        await _tap(tester, _next);
      }
      expect(find.text(_en.welcomeReminderTitle), findsOneWidget);
      expect(find.text(_en.dailyReminderBlocked), findsOneWidget);
      await _tap(tester, find.text(_en.openSettings));
      expect(asked, ['ask', 'settings']);
      expect(_server.calls('POST', '/api/auth/update-fcm-token'), isEmpty);
      // Allowed there: seen when the app is back, and the device registered.
      allowed = 1;
      push.allowed = true;
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pumpAndSettle();
      expect(find.text(_en.dailyReminderBlocked), findsNothing);
      expect(_server.calls('POST', '/api/auth/update-fcm-token'), hasLength(1));
      expect(push.asked, 0);
    });

    testWidgets("refused in the phone's own question: not sent to its settings, only by the next tap", (tester) async {
      PlatformInfo.isWeb = false;
      var asks = true;
      final asked = <String>[];
      FakePush().install();
      const channel = MethodChannel('flutter.baseflow.com/permissions/methods');
      tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(channel, (call) async {
        if (call.method == 'openAppSettings') {
          asked.add('settings');
          return true;
        }
        if (call.method != 'requestPermissions') return 0;
        asked.add('ask');
        if (asks) {
          // The phone's question goes over the app.
          tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
          tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
        }
        return {(call.arguments as List).single: 0};
      });
      addTearDown(() => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(channel, null));
      final auth = AuthProvider();
      await auth.checkAuthStatus();
      await _pump(tester, const WelcomeGuideScreen(), auth: auth);
      for (var i = 0; i < 3; i++) {
        await _tap(tester, _next);
      }
      await _tap(tester, find.text(_en.openSettings));
      expect(asked, ['ask']);
      expect(find.text(_en.dailyReminderBlocked), findsOneWidget);
      // The phone doesn't ask any more.
      asks = false;
      await _tap(tester, find.text(_en.openSettings));
      expect(asked, ['ask', 'ask', 'settings']);
    });

    testWidgets('allowed when the guide asks: this device is registered for the notices right then', (tester) async {
      PlatformInfo.isWeb = false;
      var allowed = 0;
      final push = FakePush()..install();
      const channel = MethodChannel('flutter.baseflow.com/permissions/methods');
      tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(channel, (call) async {
        if (call.method != 'requestPermissions') return allowed;
        allowed = 1;
        push.allowed = true;
        return {(call.arguments as List).single: 1};
      });
      addTearDown(() => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(channel, null));
      final auth = AuthProvider();
      await auth.checkAuthStatus();
      await _pump(tester, const WelcomeGuideScreen(), auth: auth);
      for (var i = 0; i < 3; i++) {
        await _tap(tester, _next);
      }
      expect(_server.calls('POST', '/api/auth/update-fcm-token'), isEmpty);
      await _tap(tester, find.text(_en.openSettings));
      expect(find.text(_en.dailyReminderBlocked), findsNothing);
      // The phone's own question went over the app, which is back now.
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pumpAndSettle();
      final sent = _server.calls('POST', '/api/auth/update-fcm-token');
      expect([for (final call in sent) jsonDecode(call.body)], [
        {'fcm_token': 'push-1'}
      ]);
    });

    testWidgets('a server that knows none: no such page', (tester) async {
      _server.knowsReminder = false;
      await _onAccounts(tester);
      await _tap(tester, _next);
      expect(find.text(_en.welcomeReadyTitle), findsOneWidget);
    });
  });

  group('from Settings', () {
    Future<void> open(WidgetTester tester) async {
      _server.welcomeDone = true;
      final auth = AuthProvider();
      await auth.checkAuthStatus();
      await _pump(tester, SettingsScreen(), auth: auth);
      await tester.scrollUntilVisible(find.text(_en.welcomeGuide), 200, scrollable: find.byType(Scrollable).first);
      await _tap(tester, find.text(_en.welcomeGuide));
      expect(_guide, findsOneWidget);
    }

    testWidgets('opens again, and Skip comes back to Settings', (tester) async {
      _server.accounts.add({'id': 'x', 'name': 'Old', 'kind': 'cash', 'currency': 'mmk', 'archived': false});
      await open(tester);
      await _tap(tester, _next);
      await _tap(tester, _next);
      expect(find.text(_en.welcomeReminderTitle), findsOneWidget);
      await _tap(tester, _skip);
      expect(_guide, findsNothing);
      expect(find.byType(SettingsScreen), findsOneWidget);
      expect(_server.calls('POST', '/api/auth/welcome-done'), isEmpty);
    });

    testWidgets('back on the first page closes it', (tester) async {
      await open(tester);
      await tester.binding.handlePopRoute();
      await tester.pumpAndSettle();
      expect(_guide, findsNothing);
      expect(find.byType(SettingsScreen), findsOneWidget);
    });
  });
}
