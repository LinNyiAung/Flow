import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/account.dart';

Account _account(String id, double balance, {String currency = 'mmk', bool archived = false}) =>
    Account(id: id, name: id, kind: 'cash', currency: currency, balance: balance, archived: archived);

void main() {
  group('balanceShares', () {
    test('each balance above zero is a part of those in its own currency', () {
      final shares = balanceShares([
        _account('a', 750),
        _account('b', 250),
        _account('c', 10, currency: 'usd'),
        _account('d', 30, currency: 'usd'),
      ]);
      expect(shares, {'a': 0.75, 'b': 0.25, 'c': 0.25, 'd': 0.75});
    });

    test('a balance at or below zero has no share and is not in the base', () {
      final shares = balanceShares([
        _account('a', 100),
        _account('b', 300),
        _account('c', -500),
        _account('d', 0),
        // Reads as Ks0.
        _account('e', 0.2),
      ]);
      expect(shares, {'a': 0.25, 'b': 0.75});
    });

    test('archived accounts are in the base and have a share', () {
      expect(balanceShares([_account('a', 100), _account('b', 100, archived: true)]), {'a': 0.5, 'b': 0.5});
    });

    test('one account above zero in a currency has nothing to compare with', () {
      expect(balanceShares([_account('a', 100), _account('b', -5), _account('c', 9, currency: 'usd')]), isEmpty);
    });
  });

  group('amountShares', () {
    test('shares of the amounts above zero, one alone being all of them', () {
      expect(amountShares({'a': 30, 'b': 10, 'c': 0}), {'a': 0.75, 'b': 0.25});
      expect(amountShares({'a': 30, 'b': -1}), {'a': 1.0});
      expect(amountShares({}), isEmpty);
    });
  });

  test('a share reads in whole percent, and under one percent as "<1%"', () {
    expect(shareLabel(1), '100%');
    expect(shareLabel(0.25), '25%');
    expect(shareLabel(0.666), '67%');
    expect(shareLabel(0.01), '1%');
    expect(shareLabel(0.0099), '<1%');
    expect(shareLabel(0.0001), '<1%');
    expect(shareLabel(0), '0%');
  });

  test('a share just short of all reads ">99%", never "100%"', () {
    expect(shareLabel(0.996), '>99%');
    expect(shareLabel(0.99999), '>99%');
    expect(shareLabel(0.994), '99%');
    expect(shareLabel(1), '100%');
  });
}
