import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/account.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/services/api_service.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

final List<http.Request> requests = [];
late Map<String, dynamic> overview;

http.Response _json(Object? body, [int status = 200]) =>
    http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json; charset=utf-8'});

Map<String, dynamic> acct(String id, String name, String currency, num balance,
        {int position = 0, bool archived = false, String kind = 'cash'}) =>
    {
      'id': id,
      'name': name,
      'kind': kind,
      'currency': currency,
      'opening_balance': 0,
      'balance': balance,
      'position': position,
      'archived': archived,
      'last_used_at': null,
    };

void main() {
  setUp(() {
    SharedPreferences.setMockInitialValues({'access_token': 'tok'});
    requests.clear();
    overview = {
      'accounts': [
        acct('b', 'KBZPay', 'mmk', 5000, position: 1, kind: 'mobile_wallet'),
        acct('a', 'Cash', 'mmk', 1000, position: 0),
        acct('c', 'Old', 'mmk', 70, position: 2, archived: true),
        acct('d', 'USD box', 'usd', 12.5, position: 3),
      ],
      'last_used': {'mmk': 'b'},
      'family_wallet': [
        {'id': 'w', 'currency': 'mmk', 'balance': 300},
      ],
    };
    ApiService.httpClientOverride = MockClient((request) async {
      requests.add(request);
      final path = request.url.path;
      if (request.method == 'GET' && path == '/api/accounts') return _json(overview);
      if (path.endsWith('/set-balance')) {
        return _json({'account': acct('a', 'Cash', 'mmk', 2500), 'correction': null});
      }
      return _json({});
    });
  });

  tearDown(() => ApiService.httpClientOverride = null);

  test('parses GET /api/accounts, sorted by position', () async {
    final p = AccountProvider();
    await p.load();
    expect([for (final a in p.accounts) a.id], ['a', 'b', 'c', 'd']);
    expect(p.accounts[1].kind, 'mobile_wallet');
    expect(p.accounts[3].balance, 12.5);
    expect(p.accounts[2].archived, isTrue);
    expect(p.lastUsed, {'mmk': 'b'});
    expect(p.familyWallet!.single.balance, 300);
    expect(p.totals(), {'mmk': 6070.0, 'usd': 12.5});
  });

  test('readAgain: the old list is nobody\'s answer until the new one is there', () async {
    final p = AccountProvider();
    await p.load();
    final reading = p.readAgain();
    expect(p.loaded, isFalse);
    await reading;
    expect(p.loaded, isTrue);

    ApiService.httpClientOverride = MockClient((_) async => throw http.ClientException('gone'));
    await p.readAgain();
    expect(p.loaded, isFalse);
    expect(p.error, isNotNull);
  });

  test('a person outside a family has no family wallet', () async {
    overview['family_wallet'] = null;
    final p = AccountProvider();
    await p.load();
    expect(p.familyWallet, isNull);
  });

  test('defaultFor prefers the last used account and skips archived ones', () async {
    final p = AccountProvider();
    await p.load();
    expect(p.defaultFor('mmk')!.id, 'b');
    expect(p.defaultFor('usd')!.id, 'd');
    expect(p.defaultFor('thb'), isNull);

    overview['last_used'] = {'mmk': 'c'}; // the last used one was archived since
    await p.load();
    expect(p.defaultFor('mmk')!.id, 'a');
  });

  test('defaultFor without a last used takes the first non-archived by position', () async {
    overview['last_used'] = {};
    (overview['accounts'] as List)[1] = acct('a', 'Cash', 'mmk', 1000, position: 0, archived: true);
    final p = AccountProvider();
    await p.load();
    expect(p.defaultFor('mmk')!.id, 'b');
  });

  test('setBalance posts the typed figure and reloads', () async {
    final p = AccountProvider();
    await p.load();
    final correction = await p.setBalance('a', 2500.5);
    expect(correction, isNull);
    final post = requests.singleWhere((r) => r.method == 'POST');
    expect(post.url.path, '/api/accounts/a/set-balance');
    expect(jsonDecode(post.body), {'balance': 2500.5});
    expect(requests.where((r) => r.method == 'GET').length, 2);
  });

  test('a refusal throws the server message', () async {
    ApiService.httpClientOverride = MockClient((request) async => _json({
          'detail': {'code': 'account_has_entries', 'message': 'It has entries.'}
        }, 409));
    final p = AccountProvider();
    expect(() => p.delete('a'), throwsA(predicate((e) => e is ApiException && e.message == 'It has entries.')));
  });

  test('reset clears the lists', () async {
    final p = AccountProvider();
    await p.load();
    p.reset();
    expect(p.accounts, isEmpty);
    expect(p.familyWallet, isNull);
    expect(p.loaded, isFalse);
  });

  test('Account.fromJson reads lastUsedAt', () {
    final a = Account.fromJson({...acct('a', 'Cash', 'mmk', 1), 'last_used_at': '2026-12-01T03:00:00+00:00'});
    expect(a.lastUsedAt, isNotNull);
  });

  test('a load that a newer one replaced completes only when the newer one has', () async {
    await AccountProvider().load(); // warms the request headers so the calls go out in order
    final first = Completer<http.Response>();
    final second = Completer<http.Response>();
    var n = 0;
    ApiService.httpClientOverride = MockClient((request) => (n++ == 0 ? first : second).future);
    final p = AccountProvider();
    var firstDone = false;
    final f1 = p.load().then((_) => firstDone = true);
    final f2 = p.load();
    await Future<void>.delayed(const Duration(milliseconds: 100)); // both requests are out
    expect(n, 2);
    first.complete(_json({
      'accounts': [acct('o', 'Older', 'mmk', 1)],
      'last_used': {},
      'family_wallet': null,
    }));
    await Future<void>.delayed(const Duration(milliseconds: 100));
    expect(firstDone, isFalse, reason: 'nothing is applied yet, so a caller must keep waiting');
    expect(p.loaded, isFalse);
    second.complete(_json({
      'accounts': [acct('n', 'Newer', 'mmk', 2)],
      'last_used': {},
      'family_wallet': null,
    }));
    await f1.timeout(const Duration(seconds: 5));
    expect(p.loaded, isTrue);
    expect([for (final a in p.accounts) a.id], ['n']);
    await f2;
  });

  test('two loads answered out of order: the provider keeps the later call\'s data', () async {
    await AccountProvider().load(); // warms the request headers so the calls go out in order
    final first = Completer<http.Response>();
    final second = Completer<http.Response>();
    var n = 0;
    ApiService.httpClientOverride = MockClient((request) => (n++ == 0 ? first : second).future);
    final p = AccountProvider();
    final f1 = p.load();
    final f2 = p.load();
    await Future<void>.delayed(const Duration(milliseconds: 100)); // both requests are out
    expect(n, 2);
    second.complete(_json({
      'accounts': [acct('n', 'Newer', 'mmk', 2)],
      'last_used': {},
      'family_wallet': null,
    }));
    await f2;
    first.complete(_json({
      'accounts': [acct('o', 'Older', 'mmk', 1)],
      'last_used': {},
      'family_wallet': null,
    }));
    await f1;
    expect(p.error, isNull);
    expect([for (final a in p.accounts) a.id], ['n']);
    expect(p.isLoading, isFalse);
    expect(p.loaded, isTrue);
  });
}
