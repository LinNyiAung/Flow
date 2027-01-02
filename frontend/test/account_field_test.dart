import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/transactions/add_transaction_screen.dart';
import 'package:frontend/screens/transactions/edit_transaction_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/entry_account_note.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/widgets/entry_form.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

final List<http.Request> _requests = [];
late List<Map<String, dynamic>> _accounts;
late Map<String, String> _lastUsed;
bool _accountsFail = false;
late ThemeData _light;

final _en = AppLocalizations(const Locale('en'));

http.Response _json(Object? body, [int status = 200]) =>
    http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json; charset=utf-8'});

Map<String, dynamic> _acct(String id, String name, String currency,
        {int position = 0, bool archived = false, String kind = 'cash'}) =>
    {
      'id': id,
      'name': name,
      'kind': kind,
      'currency': currency,
      'opening_balance': 0,
      'balance': 100,
      'position': position,
      'archived': archived,
      'last_used_at': null,
    };

Map<String, dynamic> _txJson({String id = 't1', String? accountId}) => {
      'id': id,
      'book_id': 'u1',
      'type': 'outflow',
      'main_category': 'Food & Daily Living',
      'sub_category': 'Restaurants',
      'date': '2026-11-10T12:00:00Z',
      'description': null,
      'amount': 12,
      'currency': 'mmk',
      'created_at': '2026-11-10T12:00:00Z',
      'updated_at': '2026-11-10T12:00:00Z',
      'account_id': accountId,
      'for_whom': <String>[],
    };

http.Response _answer(http.Request request) {
  final path = request.url.path;
  if (path == '/api/accounts' && request.method == 'GET') {
    if (_accountsFail) return _json({'detail': 'down'}, 500);
    return _json({'accounts': _accounts, 'last_used': _lastUsed, 'family_wallet': null});
  }
  if (path == '/api/transactions' && request.method == 'POST') return _json(_txJson());
  if (path.startsWith('/api/transactions/') && request.method == 'PUT') return _json(_txJson(id: path.split('/').last));
  if (path.startsWith('/api/categories/')) {
    return _json([
      {
        'main_category': 'Food & Daily Living',
        'sub_categories': ['Restaurants'],
      }
    ]);
  }
  if (path == '/api/dashboard/balance') {
    final one = {'currency': 'mmk', 'balance': 0, 'available_balance': 0};
    return _json(request.url.queryParameters.containsKey('currency') ? one : {'balances': {'mmk': one}});
  }
  if (path == '/api/transactions') return _json([]);
  return _json({});
}

Iterable<http.Request> _sent(String method, String path) =>
    _requests.where((r) => r.method == method && r.url.path == path);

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
  bool family = false,
  bool familyMode = false,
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
      ChangeNotifierProvider<PlanProvider>(create: (_) => PlanProvider()),
      ChangeNotifierProvider<AccountProvider>.value(value: accounts),
      if (family) ChangeNotifierProvider<FamilyProvider>.value(value: _Family()),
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
              onPressed: () => Navigator.push(context, MaterialPageRoute(builder: (_) => screen)),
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
  return accounts;
}

Widget _add() => AddTransactionScreen(
      categoriesLoader: (_) async => [
        Category(mainCategory: 'Food & Daily Living', subCategories: ['Restaurants']),
      ],
    );

Future<void> _tap(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.pumpAndSettle();
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

/// The text of the field's chosen account (its label sits above it).
String _fieldName(WidgetTester tester) {
  final texts = tester
      .widgetList<Text>(find.descendant(of: find.byKey(AccountPickerField.fieldKey), matching: find.byType(Text)))
      .map((t) => t.data ?? '')
      .toList();
  return texts.last;
}

Future<void> _pick(WidgetTester tester, Currency currency) async {
  await _tap(tester, find.byKey(EntryFormPage.currencyKey));
  await _tap(tester, find.byKey(AddTransactionScreen.currencyKey(currency)));
}

Future<void> _mmk(WidgetTester tester) => _pick(tester, Currency.mmk);

/// Picks the category's tile, types 12 and taps Save.
Future<void> _fillAndSave(WidgetTester tester) async {
  await _tap(tester, find.byKey(const ValueKey('category-tile-Restaurants')));
  for (final key in ['1', '2']) {
    await tester.ensureVisible(find.byKey(ValueKey('keypad-$key')));
    await tester.tap(find.byKey(ValueKey('keypad-$key')));
    await tester.pump();
  }
  await tester.tap(find.byKey(EntryFormPage.saveKey));
  await tester.pumpAndSettle();
}

void main() {
  setUpAll(() async {
    GoogleFonts.config.allowRuntimeFetching = false;
    runZonedGuarded(() => _light = AppTheme.light, (error, _) {
      if (!'$error'.contains('Manrope')) throw error;
    });
    await Future<void>.delayed(const Duration(milliseconds: 300));
  });

  setUp(() {
    SharedPreferences.setMockInitialValues({'access_token': 'tok'});
    _requests.clear();
    _accountsFail = false;
    _accounts = [
      _acct('a', 'Cash', 'mmk'),
      _acct('b', 'KBZPay', 'mmk', position: 1, kind: 'mobile_wallet'),
      _acct('o', 'Old bank', 'mmk', position: 2, archived: true, kind: 'bank'),
      _acct('d', 'Dollar jar', 'usd', position: 3),
    ];
    _lastUsed = {'mmk': 'b'};
    ApiService.bookMode = BookMode.personal;
    ApiService.httpClientOverride = MockClient((request) async {
      _requests.add(request);
      return _answer(request);
    });
  });

  tearDown(() {
    ApiService.httpClientOverride = null;
    ApiService.bookMode = BookMode.personal;
  });

  group('New entry: the account field', () {
    testWidgets('is labelled Paid from, and pre-filled with the account last used in the currency', (tester) async {
      await _pump(tester, _add());
      await _mmk(tester);
      expect(find.text(_en.accountPaidFrom), findsOneWidget);
      expect(_fieldName(tester), 'KBZPay');
    });

    testWidgets('an income entry says Received into', (tester) async {
      await _pump(tester, _add());
      await _tap(tester, find.text(_en.inflow));
      expect(find.text(_en.accountReceivedInto), findsOneWidget);
    });

    testWidgets('offers the non-archived accounts in the currency only', (tester) async {
      await _pump(tester, _add());
      await _mmk(tester);
      await _tap(tester, find.byKey(AccountPickerField.fieldKey));
      expect(find.byKey(AccountPickerField.choiceKey('a')), findsOneWidget);
      expect(find.byKey(AccountPickerField.choiceKey('b')), findsOneWidget);
      expect(find.byKey(AccountPickerField.choiceKey('o')), findsNothing, reason: 'archived');
      expect(find.byKey(AccountPickerField.choiceKey('d')), findsNothing, reason: 'another currency');
    });

    testWidgets('switching the currency re-picks the default, even over a pick', (tester) async {
      await _pump(tester, _add());
      await _mmk(tester);
      await _tap(tester, find.byKey(AccountPickerField.fieldKey));
      await _tap(tester, find.byKey(AccountPickerField.choiceKey('a')));
      expect(_fieldName(tester), 'Cash');

      await _pick(tester, Currency.usd);
      expect(_fieldName(tester), 'Dollar jar');
      await _mmk(tester);
      expect(_fieldName(tester), 'KBZPay', reason: 'the default again, not the earlier pick');
    });

    testWidgets('the save body carries the chosen account_id', (tester) async {
      await _pump(tester, _add());
      await _mmk(tester);
      await _tap(tester, find.byKey(AccountPickerField.fieldKey));
      await _tap(tester, find.byKey(AccountPickerField.choiceKey('a')));
      await _fillAndSave(tester);
      final body = jsonDecode(_sent('POST', '/api/transactions').single.body) as Map;
      expect(body['account_id'], 'a');
      expect(body['currency'], 'mmk');
    });

    testWidgets('the default is sent when nothing was picked, and the accounts are read again after', (tester) async {
      await _pump(tester, _add());
      await _mmk(tester);
      final before = _sent('GET', '/api/accounts').length;
      await _fillAndSave(tester);
      expect((jsonDecode(_sent('POST', '/api/transactions').single.body) as Map)['account_id'], 'b');
      expect(_sent('GET', '/api/accounts').length, greaterThan(before));
    });

    testWidgets('no account in the currency: Save opens Add an account first, and nothing is posted', (tester) async {
      await _pump(tester, _add());
      await _pick(tester, Currency.thb);
      expect(find.text(_en.accountAdd), findsOneWidget, reason: 'the field says so');
      await _fillAndSave(tester);
      expect(find.text(_en.accountName), findsOneWidget, reason: 'the Add an account sheet');
      expect(find.text(_en.accountNeededToSave), findsOneWidget, reason: 'it says why it opened');
      expect(_sent('POST', '/api/transactions'), isEmpty);
    });

    testWidgets('Add account that the person opened themselves gives no reason', (tester) async {
      await _pump(tester, _add());
      await _pick(tester, Currency.thb);
      await _tap(tester, find.byKey(AccountPickerField.fieldKey));
      expect(find.text(_en.accountName), findsOneWidget);
      expect(find.text(_en.accountNeededToSave), findsNothing);
    });

    testWidgets('Family book: Family wallet is the default, and my own accounts are offered', (tester) async {
      final accounts = await _pump(tester, _add(), family: true, familyMode: true);
      await _mmk(tester);
      expect(_fieldName(tester), _en.accountFamilyWallet);
      await _tap(tester, find.byKey(AccountPickerField.fieldKey));
      expect(find.byKey(AccountPickerField.choiceKey(familyWalletId)), findsOneWidget);
      expect(find.byKey(AccountPickerField.choiceKey('a')), findsOneWidget);
      expect(find.byKey(AccountPickerField.choiceKey('o')), findsNothing);
      await _tap(tester, find.byKey(AccountPickerField.choiceKey('a')));
      expect(_fieldName(tester), 'Cash');
      await _fillAndSave(tester);

      expect((jsonDecode(_sent('POST', '/api/transactions').single.body) as Map)['account_id'], 'a');
      // Never remembered: the last used account is still the server's.
      expect(accounts.lastUsed, {'mmk': 'b'});
    });

    testWidgets('Family book, income: only the Family wallet is offered, and an own-account pick falls back to it', (tester) async {
      await _pump(tester, _add(), family: true, familyMode: true);
      await _mmk(tester);
      await _tap(tester, find.byKey(AccountPickerField.fieldKey));
      await _tap(tester, find.byKey(AccountPickerField.choiceKey('a')));
      expect(_fieldName(tester), 'Cash');

      await _tap(tester, find.text(_en.inflow));
      expect(find.text(_en.accountReceivedInto), findsOneWidget);
      expect(_fieldName(tester), _en.accountFamilyWallet);
      await _tap(tester, find.byKey(AccountPickerField.fieldKey));
      expect(find.byKey(AccountPickerField.choiceKey(familyWalletId)), findsOneWidget);
      expect(find.byKey(AccountPickerField.choiceKey('a')), findsNothing);
      await _tap(tester, find.byKey(AccountPickerField.choiceKey(familyWalletId)));
      await _fillAndSave(tester);
      expect((jsonDecode(_sent('POST', '/api/transactions').single.body) as Map)['account_id'], 'family_wallet');
    });

    testWidgets('accounts that fail to load: Save goes on without an account, no Add an account prompt', (tester) async {
      _accountsFail = true;
      await _pump(tester, _add());
      await _mmk(tester);
      expect(find.byKey(AccountPickerField.fieldKey), findsOneWidget, reason: 'a placeholder, not a blank box');
      await _fillAndSave(tester);
      expect(find.text(_en.accountName), findsNothing);
      final body = jsonDecode(_sent('POST', '/api/transactions').single.body) as Map;
      expect(body.containsKey('account_id'), isFalse);
    });

    testWidgets('Family book: the wallet goes as the literal family_wallet, and is not remembered', (tester) async {
      await _pump(tester, _add(), family: true, familyMode: true);
      await _mmk(tester);
      await _fillAndSave(tester);
      expect((jsonDecode(_sent('POST', '/api/transactions').single.body) as Map)['account_id'], 'family_wallet');

      // A new entry starts on the wallet again.
      _requests.clear();
      await _pump(tester, _add(), family: true, familyMode: true);
      await _mmk(tester);
      expect(_fieldName(tester), _en.accountFamilyWallet);
    });
  });

  group('Edit entry: the account', () {
    Transaction entry({
      String? accountId = 'a',
      String? paidByMoveId,
      String? paidFrom,
      FamilyMemberRef? addedBy,
    }) {
      final d = DateTime(2026, 11, 10, 12);
      return Transaction(
        id: 't1',
        bookId: 'u1',
        type: TransactionType.outflow,
        mainCategory: 'Food & Daily Living',
        subCategory: 'Restaurants',
        date: d,
        amount: 12,
        currency: Currency.mmk,
        createdAt: d,
        updatedAt: d,
        accountId: accountId,
        paidByMoveId: paidByMoveId,
        paidFromAccountId: paidFrom,
        addedBy: addedBy,
      );
    }

    Future<void> save(WidgetTester tester) async {
      await tester.tap(find.byKey(EntryFormPage.saveKey));
      await tester.pumpAndSettle();
    }

    testWidgets('shows the entry\'s account and sends none when it was not changed', (tester) async {
      await _pump(tester, EditTransactionScreen(transaction: entry()));
      expect(_fieldName(tester), 'Cash');
      await save(tester);
      expect((jsonDecode(_sent('PUT', '/api/transactions/t1').single.body) as Map).containsKey('account_id'), isFalse);
    });

    testWidgets('an archived account stays on the entry, and is shown', (tester) async {
      await _pump(tester, EditTransactionScreen(transaction: entry(accountId: 'o')));
      expect(_fieldName(tester), 'Old bank');
      await save(tester);
      expect((jsonDecode(_sent('PUT', '/api/transactions/t1').single.body) as Map).containsKey('account_id'), isFalse);
    });

    testWidgets('moving it to another account sends account_id', (tester) async {
      await _pump(tester, EditTransactionScreen(transaction: entry()));
      await _tap(tester, find.byKey(AccountPickerField.fieldKey));
      await _tap(tester, find.byKey(AccountPickerField.choiceKey('b')));
      await save(tester);
      expect((jsonDecode(_sent('PUT', '/api/transactions/t1').single.body) as Map)['account_id'], 'b');
    });

    testWidgets('the payer of a family bill sees their own account and sends it, never the wallet', (tester) async {
      await _pump(
        tester,
        EditTransactionScreen(
            transaction: entry(
                accountId: 'wallet-id',
                paidByMoveId: 'pm1',
                paidFrom: 'b',
                addedBy: const FamilyMemberRef(memberId: 'm1', displayName: 'Dad'))),
        family: true,
        familyMode: true,
      );
      expect(_fieldName(tester), 'KBZPay');
      await save(tester);
      expect((jsonDecode(_sent('PUT', '/api/transactions/t1').single.body) as Map)['account_id'], 'b');
    });

    for (final (name, currency, expectName, expectSent) in [
      ('has an account in the new currency: it is picked and sent', Currency.usd, 'Dollar jar', 'd'),
      ('has none in the new currency: the Family wallet shows and is sent', Currency.thb, null, 'family_wallet'),
    ]) {
      testWidgets('the payer changes the currency and $name', (tester) async {
        await _pump(
          tester,
          EditTransactionScreen(
              transaction: entry(
                  accountId: 'wallet-id',
                  paidByMoveId: 'pm1',
                  paidFrom: 'b',
                  addedBy: const FamilyMemberRef(memberId: 'm1', displayName: 'Dad'))),
          family: true,
          familyMode: true,
        );
        await _tap(tester, find.byKey(EntryFormPage.currencyKey));
        await _tap(tester, find.byType(DropdownButtonFormField<Currency>));
        await _tap(tester, find.textContaining('${currency.name} (${currency.displayCode})').last);
        await tester.enterText(find.byType(TextField).last, '2');
        await _tap(tester, find.text(_en.convert));
        expect(_fieldName(tester), expectName ?? _en.accountFamilyWallet);
        await save(tester);
        expect((jsonDecode(_sent('PUT', '/api/transactions/t1').single.body) as Map)['account_id'], expectSent);
      });
    }

    testWidgets('another member\'s payment: Paid by (name), read-only, no account sent', (tester) async {
      await _pump(
        tester,
        EditTransactionScreen(
            transaction: entry(
                accountId: 'wallet-id',
                paidByMoveId: 'pm1',
                addedBy: const FamilyMemberRef(memberId: 'm2', displayName: 'Mum'))),
        family: true,
        familyMode: true,
      );
      expect(find.byKey(PaidByLine.lineKey), findsOneWidget);
      final paid = tester.widget<PaidByLine>(find.byKey(PaidByLine.lineKey));
      expect((paid.label, paid.value), (_en.accountPaidFrom, 'Mum'));
      expect(find.bySemanticsLabel(_en.accountPaidBy('Mum')), findsOneWidget, reason: 'read aloud in one');
      expect(find.byKey(AccountPickerField.fieldKey), findsNothing);
    });

    testWidgets('another member\'s unpaid family entry: a read-only Paid from: Family wallet line, no picker', (tester) async {
      await _pump(
        tester,
        EditTransactionScreen(
            transaction: entry(
                accountId: 'wallet-id', addedBy: const FamilyMemberRef(memberId: 'm2', displayName: 'Mum'))),
        family: true,
        familyMode: true,
      );
      final wallet = find.byKey(WalletLine.lineKey);
      expect(find.descendant(of: wallet, matching: find.text(_en.accountPaidFrom)), findsOneWidget);
      expect(find.descendant(of: wallet, matching: find.text(_en.accountFamilyWallet)), findsOneWidget);
      expect(find.byKey(AccountPickerField.fieldKey), findsNothing);
      // Nothing can be saved: no account can be sent either.
      expect(find.byKey(EntryFormPage.saveKey), findsNothing);
      expect(_sent('PUT', '/api/transactions/t1'), isEmpty);
    });
  });

  group('Rows', () {
    final d = DateTime(2026, 11, 10);
    Transaction row({String? paidByMoveId, String? accountId, bool family = false}) => Transaction(
          id: 'x',
          bookId: family ? 'f' : 'u1',
          type: TransactionType.outflow,
          mainCategory: 'Bills',
          subCategory: 'Power',
          date: d,
          amount: 5,
          currency: Currency.mmk,
          createdAt: d,
          updatedAt: d,
          accountId: accountId,
          paidByMoveId: paidByMoveId,
          addedBy: family ? const FamilyMemberRef(memberId: 'm2', displayName: 'Mum') : null,
        );

    /// What a row's subtitle adds, worked out where the providers are.
    Future<String?> noteFor(WidgetTester tester, Transaction t, {required bool familyBook}) async {
      String? note;
      final accounts = await _pump(
        tester,
        Builder(builder: (context) {
          note = entryAccountNote(context, _en, t, familyBook: familyBook);
          return const SizedBox();
        }),
        family: true,
      );
      await accounts.load();
      await tester.pumpAndSettle();
      return note;
    }

    testWidgets('a family row shows Paid by and never an account name', (tester) async {
      // Even if a personal account id leaked into a family row, its name is not shown.
      expect(await noteFor(tester, row(paidByMoveId: 'pm1', accountId: 'a', family: true), familyBook: true),
          _en.accountPaidBy('Mum'));
    });

    testWidgets('a family row nobody paid from an account has no note', (tester) async {
      expect(await noteFor(tester, row(accountId: 'a', family: true), familyBook: true), isNull);
    });

    testWidgets('a personal row shows its account name', (tester) async {
      expect(await noteFor(tester, row(accountId: 'b'), familyBook: false), 'KBZPay');
    });
  });
}
