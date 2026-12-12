import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/screens/accounts/accounts_screen.dart';
import 'package:frontend/screens/accounts/move_money_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

final List<http.Request> requests = [];
bool _deleteRefused = false;
List<Map<String, dynamic>>? _wallets;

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
    ApiService.httpClientOverride = MockClient((request) async {
      requests.add(request);
      if (request.method == 'GET' && request.url.path == '/api/accounts') {
        return _json({
          'accounts': [
            acct('a', 'Cash', 'mmk', 1000),
            acct('b', 'KBZPay', 'mmk', -250, position: 1, kind: 'mobile_wallet'),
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
    expect(find.text('K1,000'), findsOneWidget);
    expect(find.text('-K250'), findsOneWidget);
    // Total of all three, archived included: 1000 - 250 + 70.
    expect(find.text('K820'), findsOneWidget);
  });

  testWidgets('a negative balance is in the error colour', (tester) async {
    await _pump(tester);
    final scheme = Theme.of(tester.element(find.text('Cash'))).colorScheme;
    expect(tester.widget<Text>(find.text('-K250')).style!.color, scheme.error);
    expect(tester.widget<Text>(find.text('K1,000')).style!.color, isNot(scheme.error));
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
    expect(find.text(l.accountTotal), findsOneWidget);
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
      expect(find.text('Family wallet (MMK)'), findsOneWidget);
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
      expect(find.text('Family wallet (MMK)'), findsOneWidget);
      expect(find.byKey(AccountsScreen.walletMenuKey('w1')), findsNothing);
    });
  });
}
