import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/services/api_service.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

String _suspendedBody({String code = 'account_suspended'}) => jsonEncode({
      'detail': {'code': code, 'message': 'This account is suspended. Please contact us.'},
    });

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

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
