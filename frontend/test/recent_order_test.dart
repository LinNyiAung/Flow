import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/services/api_service.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

Map<String, dynamic> _entry(String id, String date, {String created = '2026-12-20T08:00:00Z'}) => {
      'id': id,
      'book_id': 'u1',
      'type': 'outflow',
      'main_category': 'Food',
      'sub_category': 'Lunch',
      'date': date,
      'amount': 12,
      'currency': 'mmk',
      'created_at': created,
      'updated_at': created,
    };

/// Home's recent list keeps the server's order: date, then recorded, then id.
void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  late Map<String, dynamic> answer;
  late List<Map<String, dynamic>> week;
  late int balances;
  late TransactionProvider provider;

  List<String> ids() => [for (final t in provider.transactions) t.id];

  setUp(() async {
    SharedPreferences.setMockInitialValues({'access_token': 'tok'});
    week = [];
    balances = 0;
    ApiService.bookMode = BookMode.personal;
    ApiService.httpClientOverride = MockClient((request) async {
      Object body = {'balances': <String, dynamic>{}};
      if (request.url.path == '/api/dashboard/balance') balances++;
      if (request.url.path.startsWith('/api/transactions')) {
        body = request.method != 'GET'
            ? answer
            : request.url.queryParameters.containsKey('start_date')
                ? week
                : [
                    _entry('c', '2026-12-26T09:00:00'),
                    _entry('b', '2026-12-26T00:00:00'),
                    _entry('a', '2026-12-10T00:00:00'),
                  ];
      }
      return http.Response(jsonEncode(body), 200, headers: {'content-type': 'application/json'});
    });
    provider = TransactionProvider();
    await provider.fetchTransactions();
    expect(ids(), ['c', 'b', 'a']);
  });

  tearDown(() => ApiService.httpClientOverride = null);

  Future<void> add(String id, String date, {String created = '2026-12-26T10:00:00Z', BookMode? book}) async {
    answer = _entry(id, date, created: created);
    expect(
        await provider.createTransaction(
          type: TransactionType.outflow,
          mainCategory: 'Food',
          subCategory: 'Lunch',
          date: DateTime.parse(date),
          amount: 12,
          currency: Currency.mmk,
          bookOverride: book,
        ),
        isTrue);
  }

  Future<void> move(String id, String date, {BookMode? book}) async {
    answer = _entry(id, date);
    expect(
        await provider.updateTransaction(transactionId: id, date: DateTime.parse(date), bookOverride: book), isTrue);
  }

  test('a new entry goes where its date puts it', () async {
    await add('old', '2026-12-01T12:00:00');
    expect(ids(), ['c', 'b', 'a', 'old']);
    await add('mid', '2026-12-15T12:00:00');
    expect(ids(), ['c', 'b', 'mid', 'a', 'old']);
    await add('now', '2026-12-26T12:00:00');
    expect(ids().first, 'now');
  });

  test('on the same date and time the one recorded last is first', () async {
    await add('later', '2026-12-26T00:00:00');
    expect(ids(), ['c', 'later', 'b', 'a']);
  });

  test('an entry whose date changes moves with it', () async {
    await move('c', '2026-12-05T00:00:00');
    expect(ids(), ['b', 'a', 'c']);
    await move('a', '2026-12-26T18:00:00');
    expect(ids(), ['a', 'b', 'c']);
  });

  test('an entry that was not listed joins when its new date is recent, and not otherwise', () async {
    await move('x', '2026-12-01T00:00:00');
    expect(ids(), ['c', 'b', 'a']);
    await move('x', '2026-12-20T00:00:00');
    expect(ids(), ['c', 'b', 'x', 'a']);
  });

  group('with older entries left on the server', () {
    setUp(() async {
      await provider.fetchTransactions(limit: 3);
      expect(ids(), ['c', 'b', 'a']);
    });

    test('an added entry older than the rows here is not listed, and still counts in the totals', () async {
      week = [_entry('old', '2026-12-01T12:00:00')];
      balances = 0;
      await add('old', '2026-12-01T12:00:00');
      expect(ids(), ['c', 'b', 'a']);
      expect(balances, 1);
      expect([for (final t in provider.weekOutflows) t.id], ['old']);
      await add('mid', '2026-12-15T12:00:00');
      expect(ids(), ['c', 'b', 'mid', 'a']);
    });

    test('a listed entry moved before them leaves the list', () async {
      await move('b', '2026-12-05T00:00:00');
      expect(ids(), ['c', 'a']);
    });

    test('the oldest one here stays when its date does', () async {
      await move('a', '2026-12-10T00:00:00');
      expect(ids(), ['c', 'b', 'a']);
    });
  });

  test('an entry of the other book never joins', () async {
    await add('f', '2026-12-26T12:00:00', book: BookMode.family);
    await move('g', '2026-12-26T12:00:00', book: BookMode.family);
    expect(ids(), ['c', 'b', 'a']);
  });
}
