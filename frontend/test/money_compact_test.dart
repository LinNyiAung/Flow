import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/utils/money.dart';

void main() {
  String kyat(num n) => formatMoneyCompact(n, Currency.mmk);
  String dollar(num n) => formatMoneyCompact(n, Currency.usd);

  test('the sign comes first; K, M and B mean thousand, million and billion', () {
    expect(kyat(936000), 'Ks936K');
    expect(kyat(1250000), 'Ks1.25M');
    expect(kyat(2500000000), 'Ks2.5B');
    expect(kyat(1000), 'Ks1K');
    expect(dollar(1500), r'$1.5K');
    expect(formatMoneyCompact(12000, Currency.thb), '฿12K');
  });

  test('zero, and what rounds to zero, has no minus', () {
    expect(kyat(0), 'Ks0');
    expect(kyat(-0.2), 'Ks0');
    expect(dollar(0), r'$0');
    expect(dollar(-0.001), r'$0');
  });

  test('a minus goes before the sign', () {
    expect(kyat(-936000), '-Ks936K');
    expect(dollar(-52.5), r'-$52.50');
  });

  test('below a thousand reads as formatMoney does; whole amounts drop the zeros', () {
    expect(formatMoneyCompact(300, Currency.thb), '฿300');
    expect(kyat(53), 'Ks53');
    expect(kyat(52.6), 'Ks53', reason: 'kyat has no decimals');
    expect(dollar(52.5), r'$52.50');
    expect(dollar(0.5), r'$0.50');
    expect(dollar(500), r'$500');
    expect(kyat(999.6), 'Ks1K', reason: 'rounds to a thousand');
    expect(dollar(999.6), r'$999.60');
  });

  test('a currency the list does not know has no sign', () {
    final unknown = Currency.fromString('zzz');
    expect(formatMoneyCompact(1500, unknown), '1.5K');
    expect(formatMoneyCompact(5, unknown), '5');
  });
}
