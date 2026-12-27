import 'dart:convert';

import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/screens/accounts/account_edit_sheet.dart';
import 'package:frontend/screens/accounts/accounts_screen.dart';
import 'package:frontend/screens/accounts/move_money_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/widgets/hero_card.dart';
import 'package:frontend/widgets/stat_tile.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

final List<http.Request> requests = [];
bool _deleteRefused = false;
int _failGetsFrom = 0; // GETs of /api/accounts from this count on fail (0 = never)
int _getCount = 0;
bool _bArchived = false;
List<Map<String, dynamic>>? _accounts; // in place of the usual three
double _openingA = 1000.0;
List<Map<String, dynamic>>? _wallets;
Duration _putTime = Duration.zero; // how long the server takes to save an order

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

Future<void> _pump(WidgetTester tester, {String lang = 'en', FamilyProvider? family}) async {
  tester.view.physicalSize = const Size(390 * 3, 900 * 3);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider(create: (_) => AccountProvider()),
      if (family != null) ChangeNotifierProvider<FamilyProvider>.value(value: family),
    ],
    child: MaterialApp(
      locale: Locale(lang),
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      supportedLocales: const [Locale('en'), Locale('my')],
      home: const AccountsScreen(),
    ),
  ));
  await tester.pumpAndSettle();
}

void main() {
  setUp(() {
    SharedPreferences.setMockInitialValues({'access_token': 'tok'});
    requests.clear();
    _deleteRefused = false;
    _wallets = null;
    _putTime = Duration.zero;
    _failGetsFrom = 0;
    _getCount = 0;
    _bArchived = false;
    _accounts = null;
    _openingA = 1000.0;
    ApiService.httpClientOverride = MockClient((request) async {
      requests.add(request);
      if (request.method == 'PUT' && _putTime > Duration.zero) {
        await Future<void>.delayed(_putTime);
        final ids = (jsonDecode(request.body)['ids'] as List).cast<String>();
        _accounts = [for (final id in ids) _accounts!.firstWhere((a) => a['id'] == id)];
      }
      if (request.method == 'GET' && request.url.path == '/api/accounts') {
        _getCount++;
        if (_failGetsFrom != 0 && _getCount >= _failGetsFrom) return _json({'detail': 'down'}, 500);
        return _json({
          'accounts': _accounts ?? [
            {...acct('a', 'Cash', 'mmk', 1000), 'opening_balance': _openingA},
            acct('b', 'KBZPay', 'mmk', -250, position: 1, kind: 'mobile_wallet', archived: _bArchived),
            acct('c', 'Old bank', 'mmk', 70, position: 2, archived: true, kind: 'bank'),
          ],
          'last_used': {},
          'family_wallet': _wallets,
        });
      }
      if (request.method == 'DELETE' && _deleteRefused) {
        return _json({
          'detail': {'code': 'account_has_entries', 'message': 'This account has entries.'}
        }, 409);
      }
      if (request.method == 'POST' && request.url.path == '/api/accounts/b/archive') {
        _bArchived = true;
        return _json(acct('b', 'KBZPay', 'mmk', -250, archived: true));
      }
      if (request.method == 'POST' && request.url.path == '/api/accounts/b/restore') {
        _bArchived = false;
        return _json(acct('b', 'KBZPay', 'mmk', -250));
      }
      if (request.method == 'PATCH' && request.url.path == '/api/accounts/a') {
        return _json(acct('a', 'Cash', 'mmk', 1000));
      }
      if (request.url.path == '/api/accounts/w1/set-balance') {
        return _json({'account': acct('w1', 'Family wallet', 'mmk', 900, kind: 'family_wallet'), 'correction': null});
      }
      if (request.url.path == '/api/accounts/a/set-balance') {
        return _json({'account': acct('a', 'Cash', 'mmk', 1500), 'correction': null});
      }
      return _json({});
    });
  });

  tearDown(() => ApiService.httpClientOverride = null);

  testWidgets('shows the active accounts and a total per currency', (tester) async {
    await _pump(tester);
    expect(find.text('Cash'), findsOneWidget);
    expect(find.text('KBZPay'), findsOneWidget);
    expect(find.text('Ks1,000'), findsOneWidget);
    expect(find.text('-Ks250'), findsOneWidget);
    // Total of all three, archived included: 1000 - 250 + 70.
    expect(find.text('Ks820'), findsOneWidget);
  });

  testWidgets('a negative balance is in the error colour', (tester) async {
    await _pump(tester);
    final scheme = Theme.of(tester.element(find.text('Cash'))).colorScheme;
    expect(tester.widget<Text>(find.text('-Ks250')).style!.color, scheme.error);
    expect(tester.widget<Text>(find.text('Ks1,000')).style!.color, isNot(scheme.error));
  });

  testWidgets('the archived section starts collapsed and opens on tap', (tester) async {
    await _pump(tester);
    expect(find.text('Old bank'), findsNothing);
    await tester.tap(find.text('Archived (1)'));
    await tester.pumpAndSettle();
    expect(find.text('Old bank'), findsOneWidget);
  });

  testWidgets('Set real balance posts the typed figure and reloads', (tester) async {
    await _pump(tester);
    await tester.tap(find.byIcon(Icons.more_vert).first);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Set real balance'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), '1,500');
    await tester.tap(find.text('Save'));
    await tester.pumpAndSettle();
    final post = requests.singleWhere((r) => r.method == 'POST');
    expect(post.url.path, '/api/accounts/a/set-balance');
    expect(jsonDecode(post.body), {'balance': 1500});
    expect(requests.where((r) => r.method == 'GET' && r.url.path == '/api/accounts').length, 2);
    expect(find.text('Balance updated'), findsOneWidget);
  });

  testWidgets('a refused delete shows the server message', (tester) async {
    _deleteRefused = true;
    await _pump(tester);
    await tester.tap(find.byIcon(Icons.more_vert).first);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Delete'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Delete').last);
    await tester.pumpAndSettle();
    expect(find.text('This account has entries.'), findsOneWidget);
  });

  testWidgets('Archive posts /archive, reloads, and the row moves under the archived header', (tester) async {
    await _pump(tester);
    await tester.tap(find.byIcon(Icons.more_vert).at(1));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Archive'));
    await tester.pumpAndSettle();
    expect(requests.singleWhere((r) => r.method == 'POST').url.path, '/api/accounts/b/archive');
    expect(requests.where((r) => r.method == 'GET' && r.url.path == '/api/accounts').length, 2);
    expect(find.text('KBZPay'), findsNothing);
    expect(find.text('Archived (2)'), findsOneWidget);
    await tester.tap(find.text('Archived (2)'));
    await tester.pumpAndSettle();
    expect(find.text('KBZPay'), findsOneWidget);
  });

  testWidgets('Restore posts /restore and the row leaves the archived section', (tester) async {
    _bArchived = true;
    await _pump(tester);
    await tester.tap(find.text('Archived (2)'));
    await tester.pumpAndSettle();
    // Rows in order: Cash (active), then the archived KBZPay and Old bank.
    await tester.tap(find.byIcon(Icons.more_vert).at(1));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Restore'));
    await tester.pumpAndSettle();
    expect(requests.singleWhere((r) => r.method == 'POST').url.path, '/api/accounts/b/restore');
    expect(find.text('Archived (1)'), findsOneWidget);
  });

  testWidgets('a failed reload with accounts on screen shows a banner, and Try again reloads', (tester) async {
    _failGetsFrom = 2;
    await _pump(tester);
    expect(find.byKey(const ValueKey('accounts-reload-error')), findsNothing);
    await tester.tap(find.byIcon(Icons.more_vert).at(1));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Archive'));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('accounts-reload-error')), findsOneWidget);
    expect(find.text('Try Again'), findsOneWidget);
    expect(find.text('Cash'), findsOneWidget, reason: 'the old list stays');
    expect(find.text(AppLocalizations(const Locale('en')).accountsReloadFailed), findsOneWidget);
    expect(find.textContaining('down'), findsNothing, reason: 'no raw error text');
    _failGetsFrom = 0;
    await tester.tap(find.text('Try Again'));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('accounts-reload-error')), findsNothing);
  });

  testWidgets('the edit sheet shows a kyat opening balance without ".0" and saves the typed figures', (tester) async {
    await _pump(tester);
    await tester.tap(find.byIcon(Icons.more_vert).first);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Edit account'));
    await tester.pumpAndSettle();
    expect(find.byType(AccountEditSheet), findsOneWidget);
    final fields = find.descendant(of: find.byType(AccountEditSheet), matching: find.byType(TextField));
    expect(tester.widget<TextField>(fields.at(1)).controller!.text, '1000');
    await tester.enterText(fields.at(0), 'Wallet');
    await tester.enterText(fields.at(1), '2,500');
    await tester.tap(find.text('Save'));
    await tester.pumpAndSettle();
    final patch = requests.singleWhere((r) => r.method == 'PATCH');
    expect(patch.url.path, '/api/accounts/a');
    final body = jsonDecode(patch.body) as Map<String, dynamic>;
    expect(body['name'], 'Wallet');
    expect(body['opening_balance'], 2500);
  });

  testWidgets('a stored 1000.5 kyat opening shows as 1000.5 and a rename-only save does not send it', (tester) async {
    _openingA = 1000.5;
    await _pump(tester);
    await tester.tap(find.byIcon(Icons.more_vert).first);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Edit account'));
    await tester.pumpAndSettle();
    final fields = find.descendant(of: find.byType(AccountEditSheet), matching: find.byType(TextField));
    expect(tester.widget<TextField>(fields.at(1)).controller!.text, '1000.5');
    await tester.enterText(fields.at(0), 'Renamed');
    await tester.tap(find.text('Save'));
    await tester.pumpAndSettle();
    final body = jsonDecode(requests.singleWhere((r) => r.method == 'PATCH').body) as Map<String, dynamic>;
    expect(body['name'], 'Renamed');
    expect(body.containsKey('opening_balance'), isFalse);
  });

  test('openingBalanceText follows the currency decimals, ungrouped', () {
    expect(openingBalanceText(1000, Currency.mmk), '1000');
    expect(openingBalanceText(12.5, Currency.usd), '12.50');
    expect(openingBalanceText(12.34, Currency.usd), '12.34');
    expect(openingBalanceText(1000.5, Currency.mmk), '1000.5');
    expect(openingBalanceText(1234567, Currency.mmk), '1234567');
  });

  testWidgets('one currency is the big total, the others are in tiles under it', (tester) async {
    _accounts = [
      acct('a', 'Cash', 'mmk', 1000),
      acct('b', 'Dollars', 'usd', 5, position: 1),
      acct('c', 'Baht', 'thb', 40, position: 2),
      acct('d', 'More dollars', 'usd', 2.5, position: 3),
    ];
    await _pump(tester);
    final hero = tester.widget<HeroCard>(find.byType(HeroCard));
    expect((hero.label, hero.value), ('Total · MMK', 'Ks1,000'));
    final tiles = tester.widgetList<StatTile>(find.byType(StatTile));
    expect([for (final t in tiles) (t.label, t.value)], [('USD', r'$7.50'), ('THB', '฿40.00')]);
  });

  testWidgets('Change order shows handles in place of the menus; a drag saves the new order', (tester) async {
    await _pump(tester);
    expect(find.byIcon(Icons.drag_handle_rounded), findsNothing);
    await tester.tap(find.text('Change order'));
    await tester.pumpAndSettle();
    expect(find.byIcon(Icons.drag_handle_rounded), findsNWidgets(2));
    expect(find.byIcon(Icons.more_vert), findsNothing);

    // A tap opens nothing now.
    await tester.tap(find.text('Cash'));
    await tester.pumpAndSettle();
    expect(find.byType(AccountsScreen), findsOneWidget);

    final drag = await tester.startGesture(tester.getCenter(find.byIcon(Icons.drag_handle_rounded).first));
    await tester.pump(const Duration(milliseconds: 100));
    for (var i = 0; i < 10; i++) {
      await drag.moveBy(const Offset(0, 10));
      await tester.pump(const Duration(milliseconds: 50));
    }
    await drag.up();
    await tester.pumpAndSettle();
    final put = requests.singleWhere((r) => r.method == 'PUT');
    expect(put.url.path, '/api/accounts/order');
    expect(jsonDecode(put.body), {
      'ids': ['b', 'a']
    });

    await tester.tap(find.text('Done'));
    await tester.pumpAndSettle();
    expect(find.byIcon(Icons.drag_handle_rounded), findsNothing);
    expect(find.byIcon(Icons.more_vert), findsNWidgets(2));
  });

  testWidgets('a drag with the mouse draws no error when the pointer is over the row as it lands', (tester) async {
    _accounts = [for (final (i, id) in ['a', 'b', 'c', 'd'].indexed) acct(id, 'Account $id', 'mmk', 100, position: i)];
    _putTime = const Duration(milliseconds: 150);
    await _pump(tester);
    await tester.tap(find.text('Change order'));
    await tester.pumpAndSettle();
    final handle = tester.getCenter(find.byIcon(Icons.drag_handle_rounded).first);
    final mouse = await tester.createGesture(kind: PointerDeviceKind.mouse);
    addTearDown(mouse.removePointer);
    await mouse.addPointer(location: handle);
    await mouse.down(handle);
    await tester.pump(const Duration(milliseconds: 16));
    for (var i = 0; i < 6; i++) {
      await mouse.moveBy(const Offset(0, 16));
      await tester.pump(const Duration(milliseconds: 16));
    }
    await mouse.up();
    await tester.pump(const Duration(milliseconds: 16));
    await mouse.moveBy(const Offset(-200, 0));
    await tester.pump(const Duration(milliseconds: 16));
    await mouse.moveBy(const Offset(200, 0));
    for (var i = 0; i < 60; i++) {
      await tester.pump(const Duration(milliseconds: 16));
      expect(tester.takeException(), isNull);
    }
    expect(jsonDecode(requests.singleWhere((r) => r.method == 'PUT').body), {
      'ids': ['b', 'a', 'c', 'd']
    });
    // What a handle is for is read out.
    expect(find.byWidgetPredicate((w) => w is Semantics && w.properties.label == 'Drag to reorder'), findsNWidgets(4));
  });

  testWidgets('one account has no order to change', (tester) async {
    _bArchived = true;
    await _pump(tester);
    expect(find.text('Your accounts'), findsOneWidget);
    expect(find.text('Change order'), findsNothing);
  });

  testWidgets('pulling down reads the accounts again', (tester) async {
    await _pump(tester);
    await tester.drag(find.byType(HeroCard), const Offset(0, 500));
    await tester.pumpAndSettle();
    expect(_getCount, 2);
  });

  testWidgets('the Move money button opens the move screen', (tester) async {
    await _pump(tester);
    await tester.tap(find.byKey(const ValueKey('accounts-move-money')));
    await tester.pumpAndSettle();
    expect(find.byType(MoveMoneyScreen), findsOneWidget);
  });

  testWidgets('the Myanmar locale shows the Myanmar labels', (tester) async {
    await _pump(tester, lang: 'my');
    final l = AppLocalizations(const Locale('my'));
    expect(find.text(l.accountsTitle), findsOneWidget);
    expect(find.text('${l.accountTotal} · MMK'), findsOneWidget);
    expect(find.text(l.accountsYours), findsOneWidget);
    expect(find.text(l.accountsChangeOrder), findsOneWidget);
    expect(find.text(l.accountArchivedSection(1)), findsOneWidget);
    expect(l.accountsTitle, isNot('Accounts'));
  });

  group('m1: the family wallet line', () {
    FamilyProvider family({required bool readOnly}) =>
        FamilyProvider()..debugApply(FamilyOverview(family: Family(id: 'f1', name: 'Aung', readOnly: readOnly)));

    testWidgets('Set real balance on the wallet posts to the wallet id and reloads', (tester) async {
      _wallets = [
        {'id': 'w1', 'currency': 'mmk', 'balance': 400},
      ];
      await _pump(tester, family: family(readOnly: false));
      expect(find.text('Family wallet'), findsOneWidget);
      await tester.tap(find.byKey(AccountsScreen.walletMenuKey('w1')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Set real balance'));
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField), '900');
      await tester.tap(find.text('Save'));
      await tester.pumpAndSettle();
      final post = requests.singleWhere((r) => r.method == 'POST');
      expect(post.url.path, '/api/accounts/w1/set-balance');
      expect(jsonDecode(post.body), {'balance': 900});
      expect(requests.where((r) => r.method == 'GET' && r.url.path == '/api/accounts').length, 2);
      expect(find.text('Balance updated'), findsOneWidget);
    });

    testWidgets('a read-only family shows the wallet line without the menu', (tester) async {
      _wallets = [
        {'id': 'w1', 'currency': 'mmk', 'balance': 400},
      ];
      await _pump(tester, family: family(readOnly: true));
      expect(find.text('Family wallet'), findsOneWidget);
      expect(find.byKey(AccountsScreen.walletMenuKey('w1')), findsNothing);
    });
  });
}
