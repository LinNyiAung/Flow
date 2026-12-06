import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/platform/platform_info.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/fcm_service.dart';
import 'package:frontend/services/pending_fcm_unregister.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

String _suspendedBody({String code = 'account_suspended'}) => jsonEncode({
      'detail': {'code': code, 'message': 'This account is suspended. Please contact us.'},
    });

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('auth provider', () {
    const userJson = {
      'id': 'u1',
      'name': 'Test',
      'email': 'test@example.com',
      'created_at': '2026-01-01T00:00:00Z',
      'is_verified': true,
    };

    /// The answers to `GET /api/auth/me`, in order (the last one repeats).
    late List<Future<http.Response> Function()> meAnswers;

    Future<http.Response> suspended() async => http.Response(_suspendedBody(), 423);
    Future<http.Response> signedIn() async => http.Response(jsonEncode(userJson), 200);

    late List<String> requested; // "METHOD path" of every call
    late int fcmDeleteStatus;

    setUp(() {
      PlatformInfo.isWeb = false;
      SharedPreferences.setMockInitialValues({'access_token': 'tok-a'});
      meAnswers = [suspended];
      requested = [];
      fcmDeleteStatus = 200;
      ApiService.httpClientOverride = MockClient((request) async {
        requested.add('${request.method} ${request.url.path}');
        switch (request.url.path) {
          case '/api/auth/fcm-token':
            return fcmDeleteStatus == 423
                ? http.Response(_suspendedBody(), 423)
                : http.Response('{}', fcmDeleteStatus);
          case '/api/auth/me':
            final answer =
                meAnswers.length > 1 ? meAnswers.removeAt(0) : meAnswers.first;
            return answer();
          case '/api/auth/login':
            return http.Response(_suspendedBody(), 423);
          default:
            return http.Response('{}', 200);
        }
      });
      FCMService().setTokenForTest('push-1');
    });

    tearDown(() {
      PlatformInfo.isWeb = kIsWeb;
      ApiService.httpClientOverride = null;
      FCMService().setTokenForTest(null);
    });

    Future<AuthProvider> restored() async {
      final auth = AuthProvider();
      await auth.checkAuthStatus();
      return auth;
    }

    test('restore answered 423 suspended: withSession, token kept, no retry screen', () async {
      final auth = await restored();
      expect(auth.suspended, AccountSuspension.withSession);
      expect(auth.sessionRestoreFailed, isFalse);
      expect(auth.isAuthenticated, isFalse);
      expect(await ApiService.getToken(), 'tok-a');
    });

    test('login answered 423 suspended: atSignIn, no error, no token', () async {
      SharedPreferences.setMockInitialValues({});
      final auth = AuthProvider();
      final ok = await auth.login(email: 'a@b.com', password: 'pw');
      expect(ok, isFalse);
      expect(auth.suspended, AccountSuspension.atSignIn);
      expect(auth.error, isNull);
      expect(await ApiService.getToken(), isNull);
    });

    test('handleAccountSuspended ignores a token that is not stored', () async {
      SharedPreferences.setMockInitialValues({'access_token': 'tok-b'});
      final auth = AuthProvider();
      expect(await auth.handleAccountSuspended('tok-a'), isFalse);
      expect(auth.suspended, isNull);
    });

    test('handleAccountSuspended is idempotent', () async {
      final auth = AuthProvider();
      var notified = 0;
      auth.addListener(() => notified++);
      expect(await auth.handleAccountSuspended('tok-a'), isTrue);
      expect(auth.suspended, AccountSuspension.withSession);
      expect(notified, 1);
      expect(await auth.handleAccountSuspended('tok-a'), isFalse);
      expect(notified, 1);
    });

    test('check again: cleared goes back to a signed-in user', () async {
      meAnswers = [suspended, signedIn];
      final auth = await restored();
      expect(auth.suspended, AccountSuspension.withSession);
      expect(await auth.checkSuspendedAgain(), SuspendedCheck.cleared);
      expect(auth.suspended, isNull);
      expect(auth.isAuthenticated, isTrue);
    });

    test('check again with a user already loaded re-registers pushes and keeps trial state', () async {
      meAnswers = [
        () async => http.Response(jsonEncode({...userJson, 'is_trial': true, 'trial_ends_at': '2030-01-01T00:00:00Z'}), 200),
        signedIn,
      ];
      final auth = await restored();
      expect(auth.isAuthenticated, isTrue);
      expect(await auth.handleAccountSuspended('tok-a'), isTrue);
      expect(auth.suspended, AccountSuspension.withSession);
      await Future<void>.delayed(const Duration(milliseconds: 50));
      requested.clear();

      expect(await auth.checkSuspendedAgain(), SuspendedCheck.cleared);
      await Future<void>.delayed(const Duration(milliseconds: 50));

      expect(auth.suspended, isNull);
      expect(auth.user!.isTrial, isTrue);
      expect(requested, contains('POST /api/auth/update-fcm-token'));
    });

    test('signing out while suspended does not save an FCM unregister to retry', () async {
      meAnswers = [signedIn];
      final auth = await restored();
      await auth.handleAccountSuspended('tok-a');
      fcmDeleteStatus = 423;
      await auth.logout();
      await Future<void>.delayed(const Duration(milliseconds: 50));
      expect(requested, contains('DELETE /api/auth/fcm-token'));
      expect(await PendingFcmUnregister.load(), isNull);
    });

    test('check again: still suspended', () async {
      final auth = await restored();
      expect(await auth.checkSuspendedAgain(), SuspendedCheck.stillSuspended);
      expect(auth.suspended, AccountSuspension.withSession);
    });

    test('check again offline keeps the token', () async {
      final auth = await restored();
      meAnswers = [() async => throw const SocketException('offline')];
      expect(await auth.checkSuspendedAgain(), SuspendedCheck.unreachable);
      expect(auth.suspended, AccountSuspension.withSession);
      expect(await ApiService.getToken(), 'tok-a');
    });

    test('logout clears the suspension', () async {
      final auth = await restored();
      await auth.logout();
      expect(auth.suspended, isNull);
    });

    test('backToSignIn clears atSignIn', () async {
      SharedPreferences.setMockInitialValues({});
      final auth = AuthProvider();
      await auth.login(email: 'a@b.com', password: 'pw');
      expect(auth.suspended, AccountSuspension.atSignIn);
      auth.backToSignIn();
      expect(auth.suspended, isNull);
    });

    test('backToSignIn leaves a suspension that holds a session', () async {
      final auth = await restored();
      auth.backToSignIn();
      expect(auth.suspended, AccountSuspension.withSession);
    });
  });

  group('client', () {
    late List<String> signalled;

    setUp(() {
      signalled = [];
      SharedPreferences.setMockInitialValues({'access_token': 'tok-a'});
      ApiService.onAccountSuspended = signalled.add;
    });

    tearDown(() {
      ApiService.onAccountSuspended = null;
      ApiService.httpClientOverride = null;
    });

    test('a 423 account_suspended on an authenticated call signals the stored token', () async {
      ApiService.httpClientOverride =
          MockClient((request) async => http.Response(_suspendedBody(), 423));
      Object? error;
      try {
        await ApiService.getCurrentUser();
      } catch (e) {
        error = e;
      }
      expect(signalled, ['tok-a']);
      expect(error, isA<ApiException>());
      expect((error as ApiException).isAccountSuspended, isTrue);
    });

    test('another 423 code does not signal', () async {
      ApiService.httpClientOverride =
          MockClient((request) async => http.Response(_suspendedBody(code: 'locked'), 423));
      await expectLater(ApiService.getCurrentUser(), throwsA(isA<ApiException>()));
      expect(signalled, isEmpty);
    });

    test('a 423 on change-password and delete-account signals', () async {
      for (final path in ['/api/auth/change-password', '/api/auth/delete-account']) {
        signalled.clear();
        final request = http.Request('POST', Uri.parse('https://x.test$path'))
          ..headers['Authorization'] = 'Bearer tok-a';
        await ApiService.checkAccountSuspended(request, 423, _suspendedBody());
        expect(signalled, ['tok-a'], reason: path);
      }
    });

    test('a 423 for a token that is no longer stored does not signal', () async {
      ApiService.httpClientOverride = MockClient((request) async {
        SharedPreferences.setMockInitialValues({'access_token': 'tok-b'});
        return http.Response(_suspendedBody(), 423);
      });
      await expectLater(ApiService.getCurrentUser(), throwsA(isA<ApiException>()));
      expect(signalled, isEmpty);
    });

    test('a 423 on the login call does not signal', () async {
      ApiService.httpClientOverride =
          MockClient((request) async => http.Response(_suspendedBody(), 423));
      Object? error;
      try {
        await ApiService.login(email: 'a@b.com', password: 'pw');
      } catch (e) {
        error = e;
      }
      expect(signalled, isEmpty);
      expect(error, isA<ApiException>());
      expect((error as ApiException).isAccountSuspended, isTrue);
      expect(error.message, 'This account is suspended. Please contact us.');
    });

    test('getPublicOwnerContact reads owner_contact without auth', () async {
      http.BaseRequest? seen;
      ApiService.httpClientOverride = MockClient((request) async {
        seen = request;
        return http.Response(
          jsonEncode({
            'prices': {},
            'owner_contact': {'viber': '+959123456789'},
          }),
          200,
        );
      });
      final contact = await ApiService.getPublicOwnerContact();
      expect(seen!.url.path, '/api/plan/public');
      expect(seen!.headers.containsKey('Authorization'), isFalse);
      expect(contact.viber, '+959123456789');
    });

    test('getPublicOwnerContact throws on a 500', () async {
      ApiService.httpClientOverride = MockClient((request) async => http.Response('oops', 500));
      await expectLater(ApiService.getPublicOwnerContact(), throwsA(isA<ApiException>()));
    });
  });
}
