import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/account.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/accounts/move_money_screen.dart';
import 'package:frontend/screens/transactions/move_detail_view.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/move_route.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

final List<http.Request> _requests = [];
late List<Map<String, dynamic>> _accounts;
late bool _inFamily;
late double _walletBalance;
http.Response Function()? _moveAnswer;
late ThemeData _light;

final _en = AppLocalizations(const Locale('en'));

http.Response _json(Object? body, [int status = 200]) =>
    http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json; charset=utf-8'});

Map<String, dynamic> _acct(String id, String name, String currency,
        {int position = 0, bool archived = false, String kind = 'cash', double balance = 100000}) =>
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

class _Family extends FamilyProvider {
  _Family() {
    debugApply(FamilyOverview(
      family: const Family(id: 'f', name: 'Aung family'),
      myMemberId: 'm1',
      myRole: FamilyMember.roleMember,
      members: [
        const FamilyMember(id: 'm1', displayName: 'Dad', kind: 'account', role: 'member', isMe: true),
        const FamilyMember(id: 'm2', displayName: 'Mum', kind: 'account', role: 'owner'),
      ],
    ));
  }
  @override
  Future<void> refresh() async {}
}

Future<AccountProvider> _pump(
  WidgetTester tester,
  Widget screen, {
  bool familyMode = false,
  void Function(Object? result)? onResult,
}) async {
  tester.view.physicalSize = const Size(390 * 3, 1000 * 3);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  final accounts = AccountProvider();
  final books = BookModeProvider();
  if (familyMode) await books.setMode(BookMode.family);
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => AuthProvider()),
      ChangeNotifierProvider<TransactionProvider>(create: (_) => TransactionProvider()),
      ChangeNotifierProvider<AccountProvider>.value(value: accounts),
      ChangeNotifierProvider<FamilyProvider>.value(value: _Family()),
      ChangeNotifierProvider<BookModeProvider>.value(value: books),
    ],
    child: MaterialApp(
      theme: _light,
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      supportedLocales: const [Locale('en'), Locale('my')],
      home: Builder(
        builder: (context) => Scaffold(
          body: Center(
            child: TextButton(
              onPressed: () async {
                final result = await Navigator.push(context, MaterialPageRoute(builder: (_) => screen));
                onResult?.call(result);
              },
              child: const Text('open'),
            ),
          ),
        ),
      ),
    ),
  ));
  await tester.pumpAndSettle();
  await tester.tap(find.text('open'));
  await tester.pumpAndSettle();
  // The screens read the accounts as they open: let that answer arrive.
  for (var i = 0; i < 3; i++) {
    await tester.pump(const Duration(milliseconds: 50));
  }
  await tester.pumpAndSettle();
  return accounts;
}

Future<void> _tap(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.pumpAndSettle();
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

Future<void> _choose(WidgetTester tester, Key field, String id) async {
  await _tap(tester, find.byKey(field));
  await _tap(tester, find.byKey(AccountPickerField.choiceKey(id)));
}

Map<String, dynamic> _posted() => jsonDecode(_requests.singleWhere((r) => r.method == 'POST' && r.url.path == '/api/moves').body)
    as Map<String, dynamic>;

Transaction _leg(
  String id,
  TransactionType type, {
  String? moveId = 'mv1',
  String kind = 'own_accounts',
  String? accountId,
  FamilyMemberRef? addedBy,
}) {
  final d = DateTime(2026, 11, 10, 12);
  return Transaction(
    id: id,
    bookId: 'u1',
    type: type,
    mainCategory: 'Transfer',
    subCategory: 'Between my accounts',
    date: d,
    amount: 500,
    currency: Currency.mmk,
    createdAt: d,
    updatedAt: d,
    accountId: accountId,
    moveId: moveId,
    moveKind: kind,
    addedBy: addedBy,
  );
}

void main() {
  setUpAll(() async {
    GoogleFonts.config.allowRuntimeFetching = false;
    runZonedGuarded(() {
      _light = AppTheme.light;
      // Load the fonts the screens ask for here, not inside the first test.
      for (final w in FontWeight.values) {
        GoogleFonts.manrope(fontWeight: w);
        AppTheme.money(28, weight: w);
      }
    }, (error, _) {
      if (!'$error'.contains('Manrope')) throw error;
    });
    await Future<void>.delayed(const Duration(milliseconds: 300));
  });

  setUp(() {
    SharedPreferences.setMockInitialValues({'access_token': 'tok'});
    _requests.clear();
    _moveAnswer = null;
    _inFamily = false;
    _walletBalance = 100000;
    _accounts = [
      _acct('a', 'Cash', 'mmk'),
      _acct('b', 'KBZPay', 'mmk', position: 1, kind: 'mobile_wallet'),
      _acct('o', 'Old bank', 'mmk', position: 2, archived: true, kind: 'bank'),
      _acct('d', 'Dollar jar', 'usd', position: 3),
      _acct('e', 'Euro-ish', 'usd', position: 4),
    ];
    ApiService.bookMode = BookMode.personal;
    ApiService.httpClientOverride = MockClient((request) async {
      _requests.add(request);
      final path = request.url.path;
      if (path == '/api/accounts' && request.method == 'GET') {
        return _json({
          'accounts': _accounts,
          'last_used': {},
          'family_wallet': _inFamily
              ? [
                  {'id': 'w', 'currency': 'mmk', 'balance': _walletBalance}
                ]
              : null,
        });
      }
      if (path == '/api/moves' && request.method == 'POST') {
        return _moveAnswer?.call() ?? _json({'move_id': 'mv1', 'kind': 'own_accounts'});
      }
      if (path.startsWith('/api/moves/') && request.method == 'DELETE') {
        return _json({'message': 'Move undone', 'move_id': 'mv1'});
      }
      if (path == '/api/dashboard/balance') {
        final one = {'currency': 'mmk', 'balance': 0, 'available_balance': 0};
        return _json(request.url.queryParameters.containsKey('currency') ? one : {'balances': {'mmk': one}});
      }
      if (path == '/api/transactions') return _json([]);
      return _json({});
    });
  });

  tearDown(() {
    ApiService.httpClientOverride = null;
    ApiService.bookMode = BookMode.personal;
  });

  group('Move money', () {
    testWidgets('the to-side offers the from-account\'s currency, without it and without archived ones', (tester) async {
      await _pump(tester, const MoveMoneyScreen());
      await _choose(tester, MoveMoneyScreen.fromKey, 'a');
      await _tap(tester, find.byKey(MoveMoneyScreen.toKey));
      expect(find.byKey(AccountPickerField.choiceKey('b')), findsOneWidget);
      expect(find.byKey(AccountPickerField.choiceKey('a')), findsNothing, reason: 'the from-account');
      expect(find.byKey(AccountPickerField.choiceKey('o')), findsNothing, reason: 'archived');
      expect(find.byKey(AccountPickerField.choiceKey('d')), findsNothing, reason: 'another currency');
      expect(find.byKey(AccountPickerField.choiceKey(familyWalletId)), findsNothing, reason: 'no family');
    });

    testWidgets('changing the from-account to another currency drops a to-pick that no longer fits', (tester) async {
      await _pump(tester, const MoveMoneyScreen());
      await _choose(tester, MoveMoneyScreen.fromKey, 'a');
      await _choose(tester, MoveMoneyScreen.toKey, 'b');
      expect(find.text('KBZPay'), findsOneWidget);
      await _choose(tester, MoveMoneyScreen.fromKey, 'd');
      expect(find.text('KBZPay'), findsNothing);
      expect(find.text(_en.moveChooseAccount), findsOneWidget);
    });

    testWidgets('posts from, to, amount, date and note, then closes with true', (tester) async {
      Object? result;
      final accounts = await _pump(tester, const MoveMoneyScreen(), onResult: (r) => result = r);
      await _choose(tester, MoveMoneyScreen.fromKey, 'a');
      await _choose(tester, MoveMoneyScreen.toKey, 'b');
      await tester.enterText(find.byKey(MoveMoneyScreen.amountKey), '1500');
      await tester.enterText(find.byKey(MoveMoneyScreen.noteKey), 'Top up');
      await tester.pump();
      final reads = _requests.where((r) => r.url.path == '/api/accounts').length;
      await _tap(tester, find.byKey(MoveMoneyScreen.submitKey));

      final body = _posted();
      expect(body['from_account_id'], 'a');
      expect(body['to_account_id'], 'b');
      expect(body['amount'], 1500);
      expect(body['description'], 'Top up');
      final date = DateTime.parse(body['date'] as String);
      final today = DateTime.now();
      expect([date.year, date.month, date.day], [today.year, today.month, today.day]);
      expect(result, isTrue);
      expect(find.byType(MoveMoneyScreen), findsNothing);
      expect(_requests.where((r) => r.url.path == '/api/accounts').length, greaterThan(reads), reason: 'balances read again');
      expect(accounts.accounts, isNotEmpty);
    });

    testWidgets('kyat is whole: a decimal point is marked, not dropped (12.5 is not 125)', (tester) async {
      await _pump(tester, const MoveMoneyScreen());
      await _choose(tester, MoveMoneyScreen.fromKey, 'a');
      await _choose(tester, MoveMoneyScreen.toKey, 'b');
      for (final typed in ['12.', '12.5']) {
        await tester.enterText(find.byKey(MoveMoneyScreen.amountKey), typed);
        await tester.pump();
      }
      await _tap(tester, find.byKey(MoveMoneyScreen.submitKey));
      expect(find.text(_en.amountTooManyDecimals('MMK')), findsOneWidget);
      expect(_requests.where((r) => r.method == 'POST'), isEmpty);
    });

    testWidgets('the family wallet is on offer to a member, and goes as the literal family_wallet', (tester) async {
      _inFamily = true;
      await _pump(tester, const MoveMoneyScreen());
      await _choose(tester, MoveMoneyScreen.fromKey, 'a');
      await _choose(tester, MoveMoneyScreen.toKey, familyWalletId);
      await tester.enterText(find.byKey(MoveMoneyScreen.amountKey), '700');
      await tester.pump();
      await _tap(tester, find.byKey(MoveMoneyScreen.submitKey));
      expect(_posted()['to_account_id'], 'family_wallet');
    });

    testWidgets('out of the family wallet: the currency is the to-account\'s, and the wallet is not offered as to', (tester) async {
      _inFamily = true;
      await _pump(tester, const MoveMoneyScreen());
      await _choose(tester, MoveMoneyScreen.fromKey, familyWalletId);
      await _tap(tester, find.byKey(MoveMoneyScreen.toKey));
      expect(find.byKey(AccountPickerField.choiceKey(familyWalletId)), findsNothing);
      expect(find.byKey(AccountPickerField.choiceKey('d')), findsOneWidget, reason: 'any currency until one is chosen');
      await _tap(tester, find.byKey(AccountPickerField.choiceKey('b')));
      await tester.enterText(find.byKey(MoveMoneyScreen.amountKey), '300');
      await tester.pump();
      await _tap(tester, find.byKey(MoveMoneyScreen.submitKey));
      expect(_posted()['from_account_id'], 'family_wallet');
      expect(_posted()['to_account_id'], 'b');
    });

    Future<void> fill(WidgetTester tester, String from, String to, String amount) async {
      await _choose(tester, MoveMoneyScreen.fromKey, from);
      await _choose(tester, MoveMoneyScreen.toKey, to);
      await tester.enterText(find.byKey(MoveMoneyScreen.amountKey), amount);
      await tester.pump();
      await _tap(tester, find.byKey(MoveMoneyScreen.submitKey));
    }

    Iterable<http.Request> moves() => _requests.where((r) => r.method == 'POST' && r.url.path == '/api/moves');

    testWidgets('more than the account holds: asks first; Cancel sends nothing, going on sends it', (tester) async {
      _accounts[1] = _acct('b', 'KBZPay', 'mmk', position: 1, balance: 245000);
      Object? result;
      await _pump(tester, const MoveMoneyScreen(), onResult: (r) => result = r);
      await fill(tester, 'b', 'a', '300000');
      const question = 'KBZPay holds Ks245,000. Move anyway?';
      expect(find.text(question), findsOneWidget);
      expect(moves(), isEmpty);

      await _tap(tester, find.text(_en.dialogCancel));
      expect(find.text(question), findsNothing);
      expect(find.byType(MoveMoneyScreen), findsOneWidget);
      expect(moves(), isEmpty);

      await _tap(tester, find.byKey(MoveMoneyScreen.submitKey));
      await _tap(tester, find.byKey(MoveMoneyScreen.moveAnywayKey));
      expect(_posted()['amount'], 300000);
      expect(result, isTrue);
    });

    testWidgets('all of what it holds is moved without a question', (tester) async {
      await _pump(tester, const MoveMoneyScreen());
      await fill(tester, 'a', 'b', '100000');
      expect(_posted()['amount'], 100000);
    });

    testWidgets('the family wallet is asked about too, by its balance in the currency', (tester) async {
      _inFamily = true;
      _walletBalance = 500;
      await _pump(tester, const MoveMoneyScreen());
      await fill(tester, familyWalletId, 'b', '700');
      expect(find.text(_en.moveMoreThanHeld(_en.accountFamilyWallet, 'Ks500')), findsOneWidget);
      expect(moves(), isEmpty);
    });

    testWidgets('a refusal shows the server\'s message and the screen stays', (tester) async {
      _moveAnswer = () => _json({
            'detail': {'code': 'account_archived', 'message': 'That account is archived.'}
          }, 409);
      Object? result = 'open';
      await _pump(tester, const MoveMoneyScreen(), onResult: (r) => result = r);
      await _choose(tester, MoveMoneyScreen.fromKey, 'a');
      await _choose(tester, MoveMoneyScreen.toKey, 'b');
      await tester.enterText(find.byKey(MoveMoneyScreen.amountKey), '10');
      await tester.pump();
      await _tap(tester, find.byKey(MoveMoneyScreen.submitKey));
      expect(find.text('That account is archived.'), findsOneWidget);
      expect(find.byType(MoveMoneyScreen), findsOneWidget);
      expect(result, 'open');
    });

    testWidgets('after a refusal the button works again and a second tap sends a second POST', (tester) async {
      _moveAnswer = () => _json({
            'detail': {'code': 'account_archived', 'message': 'That account is archived.'}
          }, 409);
      await _pump(tester, const MoveMoneyScreen());
      await _choose(tester, MoveMoneyScreen.fromKey, 'a');
      await _choose(tester, MoveMoneyScreen.toKey, 'b');
      await tester.enterText(find.byKey(MoveMoneyScreen.amountKey), '10');
      await tester.pump();
      await _tap(tester, find.byKey(MoveMoneyScreen.submitKey));
      expect(find.text('That account is archived.'), findsOneWidget);
      expect(tester.widget<FilledButton>(find.byKey(MoveMoneyScreen.submitKey)).onPressed, isNotNull);
      await _tap(tester, find.byKey(MoveMoneyScreen.submitKey));
      expect(_requests.where((r) => r.method == 'POST' && r.url.path.contains('move')).length, 2);
    });

    testWidgets('only archived accounts: the screen says to add an account', (tester) async {
      _accounts = [_acct('o', 'Old bank', 'mmk', archived: true, kind: 'bank')];
      await _pump(tester, const MoveMoneyScreen());
      expect(find.text(_en.moveNeedsAccounts), findsOneWidget);
      expect(find.byKey(MoveMoneyScreen.fromKey), findsNothing);
    });

    testWidgets('an archived account can be emptied: offered (marked) as from, never as to', (tester) async {
      await _pump(tester, const MoveMoneyScreen());
      await _tap(tester, find.byKey(MoveMoneyScreen.fromKey));
      final archived = find.byKey(AccountPickerField.choiceKey('o'));
      expect(archived, findsOneWidget);
      expect(find.descendant(of: archived, matching: find.text(_en.accountArchivedTag)), findsOneWidget);
      expect(
          find.descendant(of: find.byKey(AccountPickerField.choiceKey('a')), matching: find.text(_en.accountArchivedTag)),
          findsNothing);
      await _tap(tester, archived);
      expect(find.descendant(of: find.byKey(MoveMoneyScreen.fromKey), matching: find.text('Old bank (Archived)')),
          findsOneWidget);

      await _tap(tester, find.byKey(MoveMoneyScreen.toKey));
      expect(find.byKey(AccountPickerField.choiceKey('o')), findsNothing, reason: 'never into an archived account');
      await _tap(tester, find.byKey(AccountPickerField.choiceKey('a')));
      await tester.enterText(find.byKey(MoveMoneyScreen.amountKey), '70');
      await tester.pump();
      await _tap(tester, find.byKey(MoveMoneyScreen.submitKey));
      expect(_posted()['from_account_id'], 'o');
      expect(_posted()['to_account_id'], 'a');
    });

    testWidgets('Move is off until both accounts and an amount are chosen', (tester) async {
      await _pump(tester, const MoveMoneyScreen());
      FilledButton button() => tester.widget<FilledButton>(find.byKey(MoveMoneyScreen.submitKey));
      expect(button().onPressed, isNull);
      await _choose(tester, MoveMoneyScreen.fromKey, 'a');
      await _choose(tester, MoveMoneyScreen.toKey, 'b');
      expect(button().onPressed, isNull, reason: 'no amount');
      await tester.enterText(find.byKey(MoveMoneyScreen.amountKey), '5');
      await tester.pump();
      expect(button().onPressed, isNotNull);
    });
  });

  group('Move detail', () {
    testWidgets('a personal move shows From and To by account name, with Undo', (tester) async {
      final out = _leg('l1', TransactionType.outflow, accountId: 'a');
      final into = _leg('l2', TransactionType.inflow, accountId: 'b');
      final accounts = await _pump(tester, MoveDetailView(transaction: out, siblings: [out, into]));
      await accounts.load();
      await tester.pumpAndSettle();
      expect(find.text('${_en.moveFrom}: Cash'), findsOneWidget);
      expect(find.text('${_en.moveTo}: KBZPay'), findsOneWidget);
      expect(find.byKey(MoveDetailView.undoKey), findsOneWidget);
    });

    testWidgets('it reads the accounts when nothing has yet (a reloaded page), and only then', (tester) async {
      int reads() => _requests.where((r) => r.method == 'GET' && r.url.path == '/api/accounts').length;
      final out = _leg('l1', TransactionType.outflow, accountId: 'a');
      final into = _leg('l2', TransactionType.inflow, accountId: 'b');
      final accounts = await _pump(tester, MoveDetailView(transaction: out, siblings: [out, into]));
      expect(find.text('${_en.moveFrom}: Cash'), findsOneWidget);
      expect(find.text('${_en.moveTo}: KBZPay'), findsOneWidget);
      expect(reads(), 1);

      await tester.tap(find.byTooltip(_en.goBack));
      await tester.pumpAndSettle();
      await tester.tap(find.text('open'));
      await tester.pumpAndSettle();
      expect(accounts.loaded, isTrue);
      expect(reads(), 1);
    });

    for (final (familyMode, book) in [(true, null), (false, BookMode.family)]) {
      testWidgets('a leg of the family book asks for no accounts (family mode: $familyMode)', (tester) async {
        final leg = _leg('l1', TransactionType.inflow,
            kind: 'family_wallet', accountId: 'a', addedBy: const FamilyMemberRef(memberId: 'm2', displayName: 'Mum'));
        await _pump(tester, MoveDetailView(transaction: leg, book: book), familyMode: familyMode);
        expect(find.byType(MoveDetailView), findsOneWidget);
        expect(_requests.where((r) => r.url.path == '/api/accounts'), isEmpty);
      });
    }

    testWidgets('Undo calls DELETE /api/moves/{id} and closes', (tester) async {
      Object? result;
      final out = _leg('l1', TransactionType.outflow, accountId: 'a');
      await _pump(tester, MoveDetailView(transaction: out), onResult: (r) => result = r);
      await _tap(tester, find.byKey(MoveDetailView.undoKey));
      await _tap(tester, find.byKey(MoveDetailView.undoConfirmKey));
      expect(_requests.where((r) => r.method == 'DELETE').single.url.path, '/api/moves/mv1');
      expect(result, MoveDetailView.undoneResult);
    });

    testWidgets('the family wallet leg of someone else\'s move has no Undo, and shows no personal account', (tester) async {
      final leg = _leg('l1', TransactionType.inflow,
          kind: 'family_wallet',
          accountId: 'a', // a personal id must never be shown in the family book
          addedBy: const FamilyMemberRef(memberId: 'm2', displayName: 'Mum'));
      await _pump(tester, MoveDetailView(transaction: leg), familyMode: true);
      expect(find.byKey(MoveDetailView.undoKey), findsNothing);
      expect(find.text(_en.transferOnlyMakerUndo), findsOneWidget);
      expect(find.text('${_en.moveFrom}: Mum'), findsOneWidget);
      expect(find.text('${_en.moveTo}: ${_en.accountFamilyWallet}'), findsOneWidget);
      expect(find.textContaining('Cash'), findsNothing);
    });

    testWidgets('a leg I made in the family book can be undone', (tester) async {
      final leg = _leg('l1', TransactionType.inflow,
          kind: 'family_wallet', addedBy: const FamilyMemberRef(memberId: 'm1', displayName: 'Dad'));
      await _pump(tester, MoveDetailView(transaction: leg), familyMode: true);
      expect(find.byKey(MoveDetailView.undoKey), findsOneWidget);
    });
  });

  group('Move rows', () {
    // The route text only needs ids and names.
    final list = [
      Account.fromJson({'id': 'a', 'name': 'Cash', 'kind': 'cash', 'currency': 'mmk'}),
      Account.fromJson({'id': 'b', 'name': 'KBZPay', 'kind': 'cash', 'currency': 'mmk'}),
    ];
    test('both legs of a move between own accounts read From → To', () {
      final out = _leg('l1', TransactionType.outflow, accountId: 'a');
      final into = _leg('l2', TransactionType.inflow, accountId: 'b');
      for (final leg in [out, into]) {
        expect(moveRouteText(_en, leg, familyBook: false, accounts: list, siblings: [out, into]), 'Cash → KBZPay');
      }
    });

    test('without the other leg it falls back to Between my accounts', () {
      final out = _leg('l1', TransactionType.outflow, accountId: 'a');
      expect(moveRouteText(_en, out, familyBook: false, accounts: list), _en.moveBetweenMine);
    });

    test('a wallet move names the family wallet', () {
      final out = _leg('l1', TransactionType.outflow, kind: 'family_wallet', accountId: 'b');
      final into = _leg('l2', TransactionType.inflow, kind: 'family_wallet', accountId: 'b');
      expect(moveRouteText(_en, out, familyBook: false, accounts: list), 'KBZPay → ${_en.accountFamilyWallet}');
      expect(moveRouteText(_en, into, familyBook: false, accounts: list), '${_en.accountFamilyWallet} → KBZPay');
    });
  });
}
