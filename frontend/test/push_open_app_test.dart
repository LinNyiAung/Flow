import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/main.dart' show MyApp;
import 'package:frontend/platform/platform_info.dart';
import 'package:frontend/providers/app_control_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/screens/auth/login_screen.dart';
import 'package:frontend/screens/home/home_screen.dart';
import 'package:frontend/screens/maintenance/maintenance_screen.dart';
import 'package:frontend/screens/notifications/notifications_screen.dart';
import 'package:frontend/screens/transactions/add_transaction_screen.dart';
import 'package:frontend/screens/update/force_update_screen.dart';
import 'package:frontend/screens/welcome/welcome_guide_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/fcm_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:package_info_plus/package_info_plus.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// A tapped push and the whole app: when it opens, over what, and for whom.

final _en = AppLocalizations(const Locale('en'));

/// Who the server takes the next sign-in, or the stored one, to be.
late String _person;
late bool _welcomeDone;
late bool _maintenance;

/// The answer to the version check.
late FutureOr<Map<String, dynamic>> Function() _version;

http.Response _json(Object? body, [int status = 200]) =>
    http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json; charset=utf-8'});

Map<String, dynamic> get _user => {
      'id': _person,
      'name': 'Aye',
      'email': '$_person@example.com',
      'created_at': '2026-12-20T00:00:00Z',
      'is_verified': true,
      'default_currency': 'mmk',
      'welcome_done': _welcomeDone,
    };

Future<http.Response> _serve(http.Request request) async => switch (request.url.path) {
      '/api/app/config' => _json({
          'maintenance': {'on': _maintenance, 'message': 'Back soon', 'back_by': null, 'can_enter': false},
          'paused': <String, dynamic>{},
          'announcement': null,
        }),
      '/api/app/check-version' => _json(await _version()),
      '/api/auth/login' => _json({'access_token': 'new', 'token_type': 'bearer', 'user': _user}),
      '/api/auth/me' || '/api/auth/welcome-done' => _json(_user),
      '/api/accounts' => _json({'accounts': [], 'last_used': {}, 'family_wallet': null}),
      '/api/family' => _json({'family': null, 'members': [], 'invites': []}),
      '/api/notifications/unread-count' => _json({'unread_count': 0}),
      '/api/transactions' || '/api/budgets' || '/api/goals' || '/api/notifications' => _json([]),
      _ => _json({}),
    };

/// Waits as long as things take, but not for what never stops (a spinner).
Future<void> _settle(WidgetTester tester) async {
  for (var i = 0; i < 20; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

Future<void> _start(WidgetTester tester) async {
  tester.view.physicalSize = const Size(390, 844) * 3;
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MyApp(key: UniqueKey()));
  await _settle(tester);
}

void _tapReminder() => FCMService().handleNotificationNavigationForTest({'type': 'daily_reminder'});

T _provided<T>(WidgetTester tester) =>
    Provider.of<T>(tester.element(find.byType(Scaffold, skipOffstage: false).first), listen: false);

final _entry = find.byType(AddTransactionScreen);

void main() {
  setUp(() {
    PlatformInfo.isWeb = true;
    SharedPreferences.setMockInitialValues({'access_token': 't', 'push_last_person': 'u1'});
    _person = 'u1';
    _welcomeDone = true;
    _maintenance = false;
    _version = () => {'is_up_to_date': true, 'force_update': false, 'latest_version': '1.0.0', 'message': ''};
    PackageInfo.setMockInitialValues(
        appName: 'Toe Pwar', packageName: 'p', version: '1.0.0', buildNumber: '1', buildSignature: '');
    ApiService.httpClientOverride = MockClient(_serve);
  });
  tearDown(() {
    // Nothing may wait for the next test.
    FCMService().setOpenFromPushHandler((_) => true);
    FCMService().setOpenFromPushHandler(null);
    PlatformInfo.isWeb = kIsWeb;
    ApiService.httpClientOverride = null;
  });

  testWidgets('the app started by the tap: opens over Home', (tester) async {
    _tapReminder();
    await _start(tester);
    expect(_entry, findsOneWidget);
    expect(find.byType(HomeScreen, skipOffstage: false), findsOneWidget);
  });

  testWidgets('a new person: opens over the guide, which is still there after it', (tester) async {
    _welcomeDone = false;
    _tapReminder();
    await _start(tester);
    expect(_entry, findsOneWidget);
    await tester.binding.handlePopRoute();
    await _settle(tester);
    expect(_entry, findsNothing);
    expect(find.byType(WelcomeGuideScreen), findsOneWidget);
    expect(find.text(_en.welcomeHelloTitle), findsOneWidget);
  });

  testWidgets('a reloaded page is over the guide too', (tester) async {
    _welcomeDone = false;
    tester.platformDispatcher.defaultRouteNameTestValue = '/notifications';
    addTearDown(tester.platformDispatcher.clearDefaultRouteNameTestValue);
    await _start(tester);
    expect(find.byType(NotificationsScreen), findsOneWidget);
    await tester.binding.handlePopRoute();
    await _settle(tester);
    expect(find.byType(WelcomeGuideScreen), findsOneWidget);
  });

  testWidgets('maintenance: waits until it is over', (tester) async {
    _maintenance = true;
    _tapReminder();
    await _start(tester);
    expect(find.byType(MaintenanceScreen), findsOneWidget);
    expect(_entry, findsNothing);

    _maintenance = false;
    unawaited(_provided<AppControlProvider>(tester).refresh());
    await _settle(tester);
    expect(_entry, findsOneWidget);
  });

  testWidgets('tapped when maintenance has begun: the same', (tester) async {
    await _start(tester);
    _maintenance = true;
    unawaited(_provided<AppControlProvider>(tester).refresh());
    await _settle(tester);
    _tapReminder();
    await _settle(tester);
    expect(_entry, findsNothing);
    _maintenance = false;
    unawaited(_provided<AppControlProvider>(tester).refresh());
    await _settle(tester);
    expect(_entry, findsOneWidget);
  });

  testWidgets('the version check: waits for its answer, and stays behind a forced update', (tester) async {
    PlatformInfo.isWeb = false;
    final answer = Completer<Map<String, dynamic>>();
    _version = () => answer.future;
    _tapReminder();
    await _start(tester);
    expect(_entry, findsNothing);
    answer.complete({'is_up_to_date': false, 'force_update': true, 'latest_version': '9.0.0', 'message': 'Update'});
    await _settle(tester);
    expect(find.byType(ForceUpdateScreen), findsOneWidget);
    expect(_entry, findsNothing);
  });

  testWidgets('the version check that says all is well, or fails: opens then', (tester) async {
    PlatformInfo.isWeb = false;
    for (final fails in [false, true]) {
      final answer = Completer<Map<String, dynamic>>();
      _version = () => answer.future;
      _tapReminder();
      await _start(tester);
      expect(_entry, findsNothing);
      fails
          ? answer.completeError(http.ClientException('gone'))
          : answer.complete({'is_up_to_date': true, 'force_update': false, 'latest_version': '1.0.0', 'message': ''});
      await _settle(tester);
      expect(_entry, findsOneWidget, reason: 'fails: $fails');
      await tester.pumpWidget(const SizedBox());
    }
  });

  group('tapped while signed out', () {
    Future<void> signIn(WidgetTester tester, String person) async {
      _person = person;
      unawaited(_provided<AuthProvider>(tester).login(email: '$person@example.com', password: 'x'));
      await _settle(tester);
      expect(find.byType(HomeScreen, skipOffstage: false), findsOneWidget);
    }

    for (final (person, opens) in [('u1', true), ('u2', false)]) {
      testWidgets('${opens ? 'the same' : 'another'} person signs in: ${opens ? 'opens' : 'does not open'}',
          (tester) async {
        SharedPreferences.setMockInitialValues({'push_last_person': 'u1'});
        await _start(tester);
        expect(find.byType(LoginScreen), findsOneWidget);
        _tapReminder();
        await _settle(tester);
        expect(_entry, findsNothing);
        await signIn(tester, person);
        expect(_entry, opens ? findsOneWidget : findsNothing);
      });
    }

    testWidgets('a phone where nobody was signed in: does not open', (tester) async {
      SharedPreferences.setMockInitialValues({});
      _tapReminder();
      await _start(tester);
      await signIn(tester, 'u1');
      expect(_entry, findsNothing);
      // From now on the pushes are theirs.
      _tapReminder();
      await _settle(tester);
      expect(_entry, findsOneWidget);
    });

    testWidgets('one person left the app, a notice of theirs is tapped, another signs in', (tester) async {
      await _start(tester);
      await _provided<AuthProvider>(tester).logout();
      await _settle(tester);
      _tapReminder();
      await signIn(tester, 'u2');
      expect(_entry, findsNothing);
      expect((await SharedPreferences.getInstance()).getString('push_last_person'), 'u2');
    });
  });
}
