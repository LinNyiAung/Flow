import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/notification.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/services/currency_directory.dart';
import 'package:frontend/utils/money.dart';
import 'package:shared_preferences/shared_preferences.dart';

Map<String, dynamic> _item(String code, String symbol, String name, String? nameMy, int decimals, int position,
        {bool active = true}) =>
    {
      'code': code,
      'symbol': symbol,
      'name': name,
      'name_my': nameMy,
      'decimals': decimals,
      'position': position,
      'active': active,
    };

final _fourItems = [
  _item('mmk', 'Ks', 'Myanmar Kyat', 'မြန်မာကျပ်', 0, 1),
  _item('usd', '\$', 'US Dollar', 'အမေရိကန်ဒေါ်လာ', 2, 2),
  _item('thb', '฿', 'Thai Baht', 'ထိုင်းဘတ်', 2, 3),
  _item('xts', 'X', 'Test Coin', null, 3, 4, active: false),
];

List<Currency> _four() => _fourItems.map(Currency.fromJson).toList();

void main() {
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    CurrencyDirectory.reset();
  });

  test('before anything loads, the built-ins are the list in position order', () {
    expect(CurrencyDirectory.all.map((c) => c.code), ['mmk', 'usd', 'thb']);
    expect(CurrencyDirectory.active.map((c) => c.code), ['mmk', 'usd', 'thb']);
  });

  test('formatting follows the currency', () {
    expect(formatMoney(1000, Currency.fromString('mmk')), 'Ks1,000');
    expect(formatMoney(12.5, Currency.fromString('usd')), '\$12.50');
  });

  test('an unknown code has no symbol, 2 decimals, and is not usd', () {
    final sgd = Currency.fromString('sgd');
    expect(sgd.displayCode, 'SGD');
    expect(sgd.symbol, '');
    expect(formatMoney(5, sgd), '5.00');
    expect(sgd == Currency.usd, isFalse);
    expect(Currency.fromString('SGD') == sgd, isTrue);
  });

  test('refresh brings the new list, keeps a saved copy and formats by decimals', () async {
    CurrencyDirectory.loader = () async => _four();
    var bumps = 0;
    void listener() => bumps++;
    CurrencyDirectory.changes.addListener(listener);
    addTearDown(() => CurrencyDirectory.changes.removeListener(listener));
    await CurrencyDirectory.refresh();

    expect(CurrencyDirectory.all.length, 4);
    expect(CurrencyDirectory.active.map((c) => c.code), ['mmk', 'usd', 'thb']);
    expect(formatMoney(1.5, CurrencyDirectory.byCode('xts')!), 'X1.500');
    expect(Currency.fromString('XTS').decimals, 3);
    expect(bumps, 1);

    final prefs = await SharedPreferences.getInstance();
    final saved = jsonDecode(prefs.getString('currency_list_v1')!) as List;
    expect(saved.length, 4);
  });

  test('a failed refresh keeps what is known; loadSaved restores the saved copy', () async {
    SharedPreferences.setMockInitialValues({'currency_list_v1': jsonEncode(_fourItems)});
    CurrencyDirectory.loader = () async => throw Exception('offline');
    await CurrencyDirectory.loadSaved();
    await CurrencyDirectory.refresh();
    expect(CurrencyDirectory.byCode('xts'), isNotNull);
    expect(CurrencyDirectory.all.length, 4);
  });

  test('nameFor picks the Myanmar name when there is one', () {
    expect(Currency.mmk.nameFor('my'), 'မြန်မာကျပ်');
    expect(Currency.mmk.nameFor('en'), 'Myanmar Kyat');
    final plain = Currency.fromJson(_item('xts', 'X', 'Test Coin', null, 3, 4));
    expect(plain.nameFor('my'), 'Test Coin');
  });

  test('a notice carries label and category_id', () {
    final n = AppNotification.fromJson({
      'id': 'n1',
      'user_id': 'u1',
      'type': 'unusual_spending',
      'title': 't',
      'message': 'm',
      'subject_id': null,
      'label': 'Food',
      'category_id': 'c1',
      'currency': 'mmk',
      'created_at': '2026-12-14T00:00:00Z',
      'is_read': false,
    });
    expect(n.label, 'Food');
    expect(n.categoryId, 'c1');
    expect(n.getCurrencySymbol(), 'Ks');
  });

  test('a person with no default currency starts in kyat, as on the server', () {
    final json = {'id': 'u', 'name': 'Su', 'email': 'su@example.com', 'created_at': '2026-12-26T00:00:00Z'};
    expect(User.fromJson(json).defaultCurrency, Currency.mmk);
    expect(User.fromJson({...json, 'default_currency': 'usd'}).defaultCurrency, Currency.usd);
    expect(User(id: 'u', name: 'Su', email: 'su@example.com', createdAt: DateTime(2026)).defaultCurrency,
        Currency.mmk);
  });
}
