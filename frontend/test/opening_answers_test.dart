import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/main.dart' show MyApp;
import 'package:frontend/models/chat.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/goal.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/platform/platform_info.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/auth/suspended_screen.dart';
import 'package:frontend/screens/home/home_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/fcm_service.dart';
import 'package:frontend/widgets/hero_card.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:package_info_plus/package_info_plus.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// The app asks once when it opens (`GET /api/opening`) and answers its own
/// first requests from that.

http.Response _json(Object? body, [int status = 200]) =>
    http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json; charset=utf-8'});

String _two(int n) => n.toString().padLeft(2, '0');
String _day(DateTime d) => '${d.year}-${_two(d.month)}-${_two(d.day)}';

String get _weekAddress {
  final now = DateTime.now();
  return '/api/transactions?limit=10000&skip=0&transaction_type=outflow'
      '&start_date=${_day(DateTime(now.year, now.month, now.day - 6))}T00:00:00.000&end_date=${_day(now)}';
}

/// What Home and the app root ask for once a stored sign-in is there, as they
/// ask for it (Home reads `goals/summary`, not `goals/summary/all-currencies`).
List<String> _addresses({String lang = 'en'}) => [
      '/api/auth/me',
      '/api/app/config?lang=$lang',
      '/api/plan',
      '/api/family',
      '/api/transactions?limit=30&skip=0',
      _weekAddress,
      '/api/dashboard/balance?currency=mmk',
      '/api/goals/summary',
      '/api/goals?status_filter=active',
      '/api/notifications/unread-count',
      '/api/budgets?active_only=true',
      '/api/chat/history?limit=50',
      '/api/accounts',
      '/api/categories/inflow',
      '/api/categories/outflow',
    ];

const _name = 'အေးအေး';
const _note = 'နေ့လယ်စာ';

/// A small server: what it holds, and every request it saw.
late List<String> _seen;
late List<String?> _seenTokens;
late double _held;

/// The answer to `/api/opening`; null: as agreed.
late FutureOr<http.Response> Function()? _opening;

/// The answer to the renewal of the sign-in; null: the token `renewed`.
late FutureOr<http.Response> Function()? _renewal;

/// The answer to `/api/auth/me` itself; null: the person.
late FutureOr<http.Response> Function()? _me;

/// Left out of the opening answer.
late Set<String> _leftOut;

Map<String, dynamic> _entry(String id, double amount) => {
      'id': id,
      'book_id': 'u1',
      'type': 'outflow',
      'main_category': 'Food',
      'sub_category': 'Lunch',
      'date': '${_day(DateTime.now())}T00:00:00',
      'amount': amount,
      'currency': 'mmk',
      'description': _note,
      'created_at': '2026-12-20T12:00:00Z',
      'updated_at': '2026-12-20T12:00:00Z',
    };

Object? _bodyOf(Uri url) => switch (url.path) {
      '/api/auth/me' => {
          'id': 'u1',
          'name': _name,
          'email': 'aye@example.com',
          'created_at': '2026-12-01T00:00:00Z',
          'is_verified': true,
          'default_currency': 'mmk',
          'welcome_done': true,
        },
      '/api/app/config' => {
          'maintenance': {'on': false, 'message': null, 'back_by': null, 'can_enter': false},
          'paused': <String, dynamic>{},
          'announcement': null,
        },
      '/api/app/check-version' => {
          'is_up_to_date': true, 'force_update': false, 'latest_version': '1.0.0', 'message': '', //
        },
      '/api/auth/renew-session' => {'access_token': 'renewed', 'token_type': 'bearer'},
      '/api/family' => {'family': null, 'members': [], 'invites': []},
      '/api/dashboard/balance' => {
          'currency': 'mmk',
          'balance': _held,
          'available_balance': _held,
          'total_inflow': _held,
          'total_outflow': 0,
        },
      '/api/goals/summary' => {
          'total_goals': 0, 'active_goals': 0, 'achieved_goals': 0, //
          'total_allocated': 0, 'total_target': 0, 'overall_progress': 0,
        },
      '/api/transactions' => [_entry('t1', 1500)],
      '/api/categories/inflow' || '/api/categories/outflow' => <Object>[],
      '/api/goals' || '/api/budgets' || '/api/chat/history' => <Object>[],
      '/api/notifications/unread-count' => {'unread_count': 3},
      '/api/accounts' => {'accounts': [], 'last_used': {}, 'family_wallet': null},
      _ => <String, dynamic>{},
    };

http.Response _agreed(Uri url) => _json({
      'parts': {
        for (final address in _addresses(lang: url.queryParameters['lang']!))
          if (!_leftOut.contains(address)) address: _bodyOf(Uri.parse(address)),
      },
    });

Future<http.Response> _serve(http.Request request) async {
  final url = request.url;
  _seen.add('${request.method} ${url.path}${url.hasQuery ? '?${url.query}' : ''}');
  _seenTokens.add(request.headers['Authorization']);
  if (url.path == '/api/opening') return await _opening?.call() ?? _agreed(url);
  if (url.path == '/api/auth/renew-session') return await _renewal?.call() ?? _json(_bodyOf(url));
  if (url.path == '/api/auth/login') {
    return _json({
      'access_token': 'bs-token',
      'token_type': 'bearer',
      'user': {..._bodyOf(Uri.parse('/api/auth/me')) as Map, 'id': 'u2', 'email': 'b@example.com'},
    });
  }
  if (url.path == '/api/auth/me') return await _me?.call() ?? _json(_bodyOf(url));
  if (request.method == 'POST' && url.path == '/api/transactions') return _json(_entry('new', 700));
  return _json(_bodyOf(url));
}

int _count(String request) => _seen.where((r) => r == request).length;
const _openingRequest = 'GET /api/opening?lang=en';
const _meRequest = 'GET /api/auth/me';

/// The requests for one of the addresses the opening answers.
List<String> get _asked {
  final paths = {for (final a in _addresses()) Uri.parse(a).path};
  return _seen.where((r) => r.startsWith('GET ') && paths.contains(Uri.parse(r.substring(4)).path)).toList();
}

String _tokenIssuedAt(DateTime issuedAt) {
  String part(Map<String, Object?> json) => base64Url.encode(utf8.encode(jsonEncode(json))).replaceAll('=', '');
  return '${part({'alg': 'HS256'})}.${part({'uid': 'u1', 'iat': issuedAt.millisecondsSinceEpoch ~/ 1000})}.s';
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  late DateTime clock;

  setUp(() {
    PlatformInfo.isWeb = true; // no pushes, unless a test wants them
    SharedPreferences.setMockInitialValues({'access_token': 't'});
    PackageInfo.setMockInitialValues(
        appName: 'Toe Pwar', packageName: 'p', version: '1.0.0', buildNumber: '1', buildSignature: '');
    clock = DateTime(2026, 12, 27, 9);
    ApiService.resetOpening(now: () => clock);
    ApiService.currentLanguage = 'en';
    ApiService.bookMode = BookMode.personal;
    _seen = [];
    _seenTokens = [];
    _held = 5000;
    _opening = null;
    _me = null;
    _renewal = null;
    _leftOut = {};
    ApiService.httpClientOverride = MockClient(_serve);
  });

  tearDown(() {
    PlatformInfo.isWeb = kIsWeb;
    FCMService().setTokenForTest(null);
    ApiService.httpClientOverride = null;
    ApiService.resetOpening();
    ApiService.timezoneOverride = null;
    ApiService.currentLanguage = 'en';
    ApiService.bookMode = BookMode.personal;
    ApiService.onSessionExpired = null;
    ApiService.onAccountSuspended = null;
    ApiService.onAppControlSignal = null;
  });

  Future<AuthProvider> open() async {
    final auth = AuthProvider();
    addTearDown(auth.dispose);
    await auth.checkAuthStatus();
    return auth;
  }

  /// Every request of the opening, as the app root and Home make them.
  Future<void> askAll() async {
    final money = TransactionProvider();
    await Future.wait([
      ApiService.getAppConfig(lang: 'en'),
      ApiService.getPlanStatus(),
      ApiService.getFamily(),
      money.fetchTransactions(limit: 30),
      money.fetchWeekSpending(),
      money.fetchBalance(currency: Currency.mmk),
      ApiService.getGoalsSummary(),
      ApiService.getGoals(statusFilter: GoalStatus.active),
      ApiService.getUnreadNotificationCount(),
      ApiService.getBudgets(activeOnly: true),
      ApiService.getChatHistory(limit: 50),
      ApiService.getAccounts(),
      ApiService.getCategories(TransactionType.inflow),
      ApiService.getCategories(TransactionType.outflow),
    ]);
    expect(money.balance!.balance, 5000);
    expect(money.transactions.single.description, _note);
    expect(money.weekOutflows, hasLength(1));
  }

  Future<void> save() => ApiService.createTransaction(
        type: TransactionType.outflow,
        mainCategory: 'Food',
        subCategory: 'Lunch',
        date: DateTime(2026, 12, 27),
        amount: 700,
        currency: Currency.mmk,
      );

  group('one opening', () {
    test('is one request, and what it brought answers the others', () async {
      final auth = await open();
      expect(auth.isAuthenticated, isTrue);
      expect(auth.user!.name, _name, reason: 'Myanmar text comes through');
      await askAll();
      expect(_seen, [_openingRequest]);
      expect(_seenTokens, ['Bearer t']);
    });

    test('is asked in the language of the app', () async {
      ApiService.currentLanguage = 'my';
      await open();
      expect(_seen, ['GET /api/opening?lang=my']);
      await ApiService.getAppConfig(lang: 'my');
      expect(_seen, hasLength(1));
    });

    test('has the patience of the sign-in calls', () {
      expect(ApiService.timeoutFor(Uri.parse('http://x/api/opening?lang=en')), const Duration(seconds: 60));
    });

    test('is only for a stored session: none signed out, none with a password', () async {
      SharedPreferences.setMockInitialValues({});
      final auth = await open();
      expect(auth.isAuthenticated, isFalse);
      await auth.login(email: 'a@b.com', password: 'pw');
      expect(_seen, ['POST /api/auth/login']);
    });
  });

  group('an answer serves', () {
    test('once', () async {
      await open();
      await ApiService.getAccounts();
      expect(_count('GET /api/accounts'), 0);
      await ApiService.getAccounts();
      expect(_count('GET /api/accounts'), 1);
    });

    test('for 20 seconds', () async {
      await open();
      clock = clock.add(const Duration(seconds: 20));
      await ApiService.getAccounts();
      expect(_count('GET /api/accounts'), 0);
      clock = clock.add(const Duration(milliseconds: 1));
      await ApiService.getFamily();
      expect(_count('GET /api/family'), 1);
    });

    test('not after the clock was set back', () async {
      await open();
      clock = clock.subtract(const Duration(minutes: 1));
      await ApiService.getAccounts();
      expect(_count('GET /api/accounts'), 1);
    });

    test('whatever the order and the writing of the query', () async {
      _opening = () => _json({
            'parts': {
              '/api/auth/me': _bodyOf(Uri.parse('/api/auth/me')),
              '/api/transactions?skip=0&limit=30': [],
              _weekAddress.replaceAll(':', '%3A'): [],
            },
          });
      await open();
      expect(await ApiService.getTransactions(limit: 30), isEmpty);
      final money = TransactionProvider();
      await money.fetchWeekSpending();
      expect(money.weekKnown, isTrue);
      expect(_seen, [_openingRequest]);
    });

    test('only the very same address', () async {
      await open();
      await ApiService.getTransactions(limit: 31);
      await ApiService.getBalance(currency: Currency.thb);
      await ApiService.getChatHistory();
      expect(_asked, [
        'GET /api/transactions?limit=31&skip=0',
        'GET /api/dashboard/balance?currency=thb',
        'GET /api/chat/history?limit=20',
      ]);
    });

    test('never the family book, and the personal book still after it', () async {
      await open();
      ApiService.bookMode = BookMode.family;
      await ApiService.getTransactions(limit: 30);
      expect(_count('GET /api/transactions?limit=30&skip=0'), 1);
      ApiService.bookMode = BookMode.personal;
      await ApiService.getTransactions(limit: 30);
      expect(_count('GET /api/transactions?limit=30&skip=0'), 1);
    });

    test('only the sign-in that asked', () async {
      await open();
      // Stored behind the app's back (another browser tab).
      (await SharedPreferences.getInstance()).setString('access_token', 'other');
      await ApiService.getAccounts();
      expect(_count('GET /api/accounts'), 1);
      expect(_seenTokens.last, 'Bearer other');
    });

    test('only the timezone that asked', () async {
      ApiService.timezoneOverride = () async => 'Asia/Yangon';
      await open();
      await ApiService.getAccounts();
      expect(_count('GET /api/accounts'), 0);
      ApiService.timezoneOverride = () async => 'Asia/Bangkok';
      await ApiService.getFamily();
      expect(_count('GET /api/family'), 1);
    });
  });

  group('what is left is dropped', () {
    test('when an entry is saved', () async {
      await open();
      await save();
      await askAll();
      expect(_asked, hasLength(14));
    });

    test('when a chat message is sent, which goes its own way', () async {
      // Its own client, so no request of it is seen here: nothing listens there.
      await open();
      await expectLater(
          HttpOverrides.runWithHttpOverrides(
              () => ApiService.streamChatMessage(message: 'hi', mode: ChatMode.standard).drain<void>(), _NoNetwork()),
          throwsA(isA<ApiException>()));
      await ApiService.getChatHistory(limit: 50);
      expect(_count('GET /api/chat/history?limit=50'), 1);
    });

    test('not by the calls the app makes by itself when it opens', () async {
      await open();
      await ApiService.checkAppVersion(currentVersion: '1.0.0', platform: 'android');
      await ApiService.updateFCMToken('push-1');
      await ApiService.deleteFCMToken(fcmToken: 'push-0');
      await ApiService.updateLanguage('en');
      await ApiService.markWelcomeDone();
      expect(_seen, hasLength(6));
      await askAll();
      expect(_seen, hasLength(6));
    });

    test('at sign-out', () async {
      final auth = await open();
      await auth.logout();
      (await SharedPreferences.getInstance()).setString('access_token', 't');
      await ApiService.getAccounts();
      expect(_count('GET /api/accounts'), 1);
    });

    test('when the opening answer comes after the sign-out', () async {
      final late = Completer<http.Response>();
      _opening = () => late.future;
      final auth = AuthProvider();
      addTearDown(auth.dispose);
      final checking = auth.checkAuthStatus();
      await pumpEventQueue();
      expect(_seen, [_openingRequest]);
      await auth.logout();
      late.complete(_agreed(Uri.parse('/api/opening?lang=en')));
      await checking;
      expect(auth.isAuthenticated, isFalse);
      expect(_seen, [_openingRequest], reason: 'nobody is asked for any more');

      (await SharedPreferences.getInstance()).setString('access_token', 't');
      await ApiService.getAccounts();
      expect(_count('GET /api/accounts'), 1);
    });

    test('when something was changed while the opening was on its way', () async {
      final late = Completer<http.Response>();
      _opening = () => late.future;
      final opening = ApiService.askOpening();
      await pumpEventQueue();
      await save();
      late.complete(_agreed(Uri.parse('/api/opening?lang=en')));
      await opening;
      await ApiService.getAccounts();
      expect(_count('GET /api/accounts'), 1);
    });
  });

  group('a sign-in older than a day is renewed:', () {
    const renewalRequest = 'POST /api/auth/renew-session';
    late String old;

    setUp(() {
      old = _tokenIssuedAt(DateTime.now().subtract(const Duration(days: 2)));
      SharedPreferences.setMockInitialValues({'access_token': old});
    });

    test('the new token gets all that the old one brought', () async {
      await open();
      await pumpEventQueue();
      expect(await ApiService.getToken(), 'renewed');
      await askAll();
      expect(_seen, [_openingRequest, renewalRequest]);
      expect(_seenTokens, everyElement('Bearer $old'));
      // Each of them once, as ever.
      await ApiService.getAccounts();
      expect(_count('GET /api/accounts'), 1);
      expect(_seenTokens.last, 'Bearer renewed');
    });

    test('while that is on its way the old one gets them', () async {
      final late = Completer<http.Response>();
      _renewal = () => late.future;
      await open();
      await pumpEventQueue();
      await ApiService.getAccounts();
      late.complete(_json({'access_token': 'renewed', 'token_type': 'bearer'}));
      await pumpEventQueue();
      expect(await ApiService.getToken(), 'renewed');
      await ApiService.getFamily();
      expect(_seen, [_openingRequest, renewalRequest]);
    });

    test('a renewal that fails leaves them to the old token', () async {
      _renewal = () => http.Response('oops', 500);
      await open();
      await pumpEventQueue();
      expect(await ApiService.getToken(), old);
      await askAll();
      expect(_seen, [_openingRequest, renewalRequest]);
    });

    test('a sign-out meanwhile leaves nothing, to neither token', () async {
      final late = Completer<http.Response>();
      _renewal = () => late.future;
      final auth = await open();
      await pumpEventQueue();
      expect(_seen, [_openingRequest, renewalRequest]);
      await auth.logout();
      late.complete(_json({'access_token': 'renewed', 'token_type': 'bearer'}));
      await pumpEventQueue();
      expect(await ApiService.getToken(), isNull);
      final prefs = await SharedPreferences.getInstance();
      for (final token in [old, 'renewed']) {
        await prefs.setString('access_token', token);
        await ApiService.getAccounts();
      }
      expect(_count('GET /api/accounts'), 2);
    });

    test('another person who signs in right after it gets nothing of them', () async {
      final auth = await open();
      await pumpEventQueue();
      expect(await ApiService.getToken(), 'renewed');
      expect(await auth.login(email: 'b@example.com', password: 'pw'), isTrue);
      expect(auth.user!.id, 'u2');
      _seen.clear();
      _seenTokens.clear();
      await askAll();
      expect(_asked, hasLength(14));
      expect(_seenTokens, everyElement('Bearer bs-token'));
    });

    test('answers of another sign-in do not go over', () async {
      await ApiService.askOpening();
      await (await SharedPreferences.getInstance()).setString('access_token', 'other');
      expect(await ApiService.replaceTokenIfMatches('other', 'renewed'), isTrue);
      await ApiService.getAccounts();
      expect(_count('GET /api/accounts'), 1);
    });

    test('an opening still on its way then is not kept', () async {
      final late = Completer<http.Response>();
      _opening = () => late.future;
      final opening = ApiService.askOpening();
      await pumpEventQueue();
      expect(await ApiService.replaceTokenIfMatches(old, 'renewed'), isTrue);
      late.complete(_agreed(Uri.parse('/api/opening?lang=en')));
      await opening;
      await ApiService.getAccounts();
      expect(_count('GET /api/accounts'), 1);
      expect(_seenTokens.last, 'Bearer renewed');
    });

    test('a new password still drops them', () async {
      await open();
      await pumpEventQueue();
      await ApiService.changePassword(currentPassword: 'a', newPassword: 'b', confirmPassword: 'b');
      await ApiService.getAccounts();
      expect(_count('GET /api/accounts'), 1);
    });
  });

  group('without the agreed answer the app goes on as before:', () {
    final answers = <String, http.Response Function()>{
      'an older server (404)': () => _json({'detail': 'Not Found'}, 404),
      'an error (500)': () => http.Response('oops', 500),
      'broken JSON': () => http.Response('{"parts": {"/api/auth/me": {', 200),
      'bytes that are no text': () => http.Response.bytes([0xff, 0xfe, 0x00], 200),
      'no parts': () => _json({'detail': 'hello'}),
      'parts of another shape': () => _json({'parts': []}),
      'an address that is none': () => _json({
            'parts': {'http://[': {}, '/api/accounts': {}},
          }),
      'nothing in the parts': () => _json({
            'parts': {for (final a in _addresses()) a: null},
          }),
    };
    answers.forEach((name, answer) {
      test(name, () async {
        _opening = answer;
        final auth = await open();
        expect(auth.user!.name, _name);
        await askAll();
        expect(_count(_openingRequest), 1);
        expect(_asked, hasLength(15));
      });
    });

    test('a part that was left out is asked for itself', () async {
      _leftOut = {'/api/accounts'};
      await open();
      await askAll();
      expect(_seen, [_openingRequest, 'GET /api/accounts']);
    });

    test('left out is who the person is', () async {
      _leftOut = {'/api/auth/me'};
      final auth = await open();
      expect(auth.isAuthenticated, isTrue);
      expect(_seen, [_openingRequest, _meRequest]);
    });
  });

  group('no answer at all:', () {
    for (final (name, error, message) in [
      ('offline', const SocketException('no route'), () => ApiService.networkErrorMessage),
      ('a time-out', TimeoutException('slow'), () => ApiService.timeoutMessage),
      ('a broken connection', http.ClientException('gone'), () => '${ApiService.networkErrorMessage} (gone)'),
    ]) {
      test('$name keeps the sign-in and offers to try again, without waiting twice', () async {
        _opening = () => throw error;
        final auth = await open();
        expect(_seen, [_openingRequest]);
        expect(auth.isAuthenticated, isFalse);
        expect(auth.sessionRestoreFailed, isTrue);
        expect(auth.sessionRestoreError, message());
        expect(auth.isAuthChecking, isFalse);
        expect(await ApiService.getToken(), 't');

        _opening = null;
        await auth.checkAuthStatus();
        expect(auth.isAuthenticated, isTrue);
        expect(_count(_meRequest), 0);
      });
    }
  });

  group('a refusal is handled once:', () {
    late List<String> told;

    setUp(() {
      told = [];
      ApiService.onSessionExpired = (_) => told.add('expired');
      ApiService.onAccountSuspended = (_) => told.add('suspended');
      ApiService.onAppControlSignal = () => told.add('maintenance');
    });

    test('401 signs out', () async {
      // A token of its own: ApiService tells of each one once per run.
      SharedPreferences.setMockInitialValues({'access_token': 'refused'});
      _opening = _me = () => _json({'detail': 'Invalid token'}, 401);
      final auth = await open();
      expect(_seen, [_openingRequest, _meRequest]);
      expect(told, ['expired']);
      expect(auth.sessionRestoreFailed, isFalse);
      expect(await ApiService.getToken(), isNull);
    });

    test('423 is the suspended account', () async {
      _opening = _me = () => _json({
            'detail': {'code': 'account_suspended', 'message': 'Suspended'},
          }, 423);
      final auth = await open();
      expect(_seen, [_openingRequest, _meRequest]);
      expect(told, ['suspended']);
      expect(auth.suspended, AccountSuspension.withSession);
      expect(await ApiService.getToken(), 't');
    });

    test('503 is the maintenance', () async {
      _opening = _me = () => _json({
            'detail': {'code': 'maintenance', 'message': 'Back soon'},
          }, 503);
      final auth = await open();
      expect(_seen, [_openingRequest, _meRequest]);
      expect(told, ['maintenance']);
      expect(auth.sessionRestoreFailed, isTrue);
    });

    test('the opening alone tells nobody', () async {
      for (final status in [401, 403, 423, 503]) {
        _opening = () => _json({
              'detail': {'code': 'account_suspended', 'message': 'email not verified'},
            }, status);
        await ApiService.askOpening();
      }
      expect(told, isEmpty);
    });
  });

  group('the whole app', () {
    Future<void> settle(WidgetTester tester) async {
      for (var i = 0; i < 20; i++) {
        await tester.pump(const Duration(milliseconds: 100));
      }
    }

    Future<void> start(WidgetTester tester) async {
      tester.view.physicalSize = const Size(390, 2600) * 3;
      tester.view.devicePixelRatio = 3;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(MyApp(key: UniqueKey()));
      await settle(tester);
    }

    /// Asked for all the same: the first look at the maintenance switch, which
    /// doesn't wait for the sign-in.
    const early = 'GET /api/app/config?lang=en';

    testWidgets('opens on Home with one request for all that the opening brings', (tester) async {
      await start(tester);
      expect(find.byType(HomeScreen), findsOneWidget);
      expect(find.text('Ks5,000'), findsWidgets);
      expect(_seen, unorderedEquals([early, _openingRequest]));
    });

    testWidgets('on a phone too, with its version check and its pushes', (tester) async {
      PlatformInfo.isWeb = false;
      FCMService().setTokenForTest('push-1');
      await start(tester);
      expect(find.byType(HomeScreen), findsOneWidget);
      expect(find.text('Ks5,000'), findsWidgets);
      expect(
          _seen,
          unorderedEquals([
            early,
            _openingRequest,
            'POST /api/app/check-version',
            'POST /api/auth/update-fcm-token',
          ]));
    });

    testWidgets('and with a sign-in older than a day', (tester) async {
      PlatformInfo.isWeb = false;
      FCMService().setTokenForTest('push-1');
      SharedPreferences.setMockInitialValues(
          {'access_token': _tokenIssuedAt(DateTime.now().subtract(const Duration(days: 2)))});
      await start(tester);
      expect(find.text('Ks5,000'), findsWidgets);
      expect(
          _seen,
          unorderedEquals([
            early,
            _openingRequest,
            'POST /api/auth/renew-session',
            'POST /api/app/check-version',
            'POST /api/auth/update-fcm-token',
          ]));
    });

    testWidgets('pulling Home down, and an entry saved right after, read from the server', (tester) async {
      await start(tester);
      _seen.clear();
      _held = 4300;
      await tester.runAsync(save);
      final money = Provider.of<TransactionProvider>(tester.element(find.byType(HomeScreen)), listen: false);
      await tester.runAsync(() => money.fetchBalance(currency: Currency.mmk));
      await tester.pump();
      expect(find.text('Ks4,300'), findsWidgets);
      expect(_count('GET /api/dashboard/balance?currency=mmk'), 1);

      _seen.clear();
      await tester.drag(find.byType(HeroCard), const Offset(0, 1500));
      await settle(tester);
      expect(_count('GET /api/transactions?limit=30&skip=0'), 1);
      expect(_count(_openingRequest), 0);
    });

    testWidgets('with an older server it opens as before', (tester) async {
      _opening = () => _json({'detail': 'Not Found'}, 404);
      await start(tester);
      expect(find.byType(HomeScreen), findsOneWidget);
      expect(find.text('Ks5,000'), findsWidgets);
      expect(_asked.toSet(), hasLength(15));
    });

    testWidgets('a suspended account sees its screen', (tester) async {
      _opening = _me = () => _json({
            'detail': {'code': 'account_suspended', 'message': 'Suspended'},
          }, 423);
      await start(tester);
      expect(find.byType(SuspendedScreen), findsOneWidget);
      // Two checks, as before there was an opening: the screen takes the place
      // of a fresh start of the app. Each asks both once.
      expect(_count(_openingRequest), 2);
      expect(_count(_meRequest), 2);
    });
  });
}

/// Every connection fails, as offline.
class _NoNetwork extends HttpOverrides {
  @override
  HttpClient createHttpClient(SecurityContext? context) =>
      super.createHttpClient(context)..connectionFactory = (_, _, _) => throw const SocketException('offline');
}
