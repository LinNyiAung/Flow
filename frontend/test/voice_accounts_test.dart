import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/models/voice_image_models.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/transactions/image_input_screen.dart';
import 'package:frontend/screens/transactions/read_entries.dart';
import 'package:frontend/screens/transactions/voice_input_screen.dart';
import 'package:frontend/screens/transactions/voice_move_card.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/widgets/entries_save.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

final List<http.Request> _requests = [];
late List<Map<String, dynamic>> _accounts;
bool _batchFails = false;
bool _accountsFail = false;
late ThemeData _light;

final _en = AppLocalizations(const Locale('en'));

http.Response _json(Object? body, [int status = 200]) =>
    http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json; charset=utf-8'});

Map<String, dynamic> _acct(String id, String name, String currency, {int position = 0, bool archived = false}) => {
      'id': id,
      'name': name,
      'kind': 'cash',
      'currency': currency,
      'opening_balance': 0,
      'balance': 100,
      'position': position,
      'archived': archived,
      'last_used_at': null,
    };

http.Response _answer(http.Request request) {
  final path = request.url.path;
  if (path == '/api/accounts' && request.method == 'GET') {
    if (_accountsFail) return _json({'detail': 'down'}, 500);
    return _json({'accounts': _accounts, 'last_used': {'mmk': 'b'}, 'family_wallet': null});
  }
  if (path == '/api/transactions/batch-create') {
    if (_batchFails) {
      return _json({'detail': {'code': 'move_invalid', 'message': 'That move is not allowed.'}}, 422);
    }
    return _json({'transactions': [], 'moves': []});
  }
  if (path == '/api/transactions' && request.method == 'POST') {
    return _json({
      'id': 't1',
      'book_id': 'u1',
      'type': 'outflow',
      'main_category': 'Food',
      'sub_category': 'Lunch',
      'date': '2026-11-10T12:00:00Z',
      'amount': 12,
      'currency': 'mmk',
      'created_at': '2026-11-10T12:00:00Z',
      'updated_at': '2026-11-10T12:00:00Z',
      'for_whom': <String>[],
    });
  }
  if (path == '/api/dashboard/balance') {
    final one = {'currency': 'mmk', 'balance': 0, 'available_balance': 0};
    return _json(request.url.queryParameters.containsKey('currency') ? one : {'balances': {'mmk': one}});
  }
  if (path == '/api/transactions') return _json([]);
  return _json({});
}

ExtractedTransactionData _entry(double amount,
        {String? accountId, Currency currency = Currency.mmk, TransactionType type = TransactionType.outflow, DateTime? date}) =>
    ExtractedTransactionData(
      type: type,
      mainCategory: 'Food',
      subCategory: 'Lunch',
      date: date ?? DateTime(2026, 11, 10),
      amount: amount,
      currency: currency,
      confidence: 0.9,
      accountId: accountId,
    );

ExtractedTransactionData _move(double amount, {String? from, String? to, Currency currency = Currency.mmk, DateTime? date}) =>
    ExtractedTransactionData(
      type: TransactionType.outflow,
      mainCategory: '',
      subCategory: '',
      date: date ?? DateTime(2026, 11, 10),
      amount: amount,
      currency: currency,
      confidence: 0.9,
      kind: 'move',
      accountId: from,
      toAccountId: to,
    );

/// The voice screen's recording pulse repeats forever, so pumpAndSettle would never return.
Future<void> _settle(WidgetTester tester) async {
  for (var i = 0; i < 6; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

/// A family the person is in; never asks the server.
class _Family extends FamilyProvider {
  _Family() {
    debugApply(const FamilyOverview(family: Family(id: 'f1', name: 'Aung family')));
  }
  @override
  Future<void> refresh() async {}
}

Future<void> _pump(WidgetTester tester, Widget screen, {bool family = false}) async {
  tester.view.physicalSize = const Size(390 * 3, 1400 * 3);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => AuthProvider()),
      ChangeNotifierProvider<TransactionProvider>(create: (_) => TransactionProvider()),
      ChangeNotifierProvider<PlanProvider>(create: (_) => PlanProvider()),
      ChangeNotifierProvider<AccountProvider>(create: (_) => AccountProvider()),
      if (family) ChangeNotifierProvider<FamilyProvider>(create: (_) => _Family()),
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
  await _settle(tester);
  await tester.tap(find.text('open'));
  await _settle(tester);
}

Widget _voice(List<ExtractedTransactionData> items) => VoiceInputScreen(
      initialExtraction: MultipleExtractedTransactions(
        transactions: items,
        totalCount: items.length,
        overallConfidence: 0.9,
      ),
    );

Future<void> _tap(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await _settle(tester);
  await tester.tap(finder);
  await _settle(tester);
}

Finder get _save => find.byKey(saveTickedKey);

bool _saveEnabled(WidgetTester tester) => tester.widget<FilledButton>(_save).onPressed != null;

/// The calendar day [days] from today, at [hour]:[minute].
DateTime _day(int days, [int hour = 12, int minute = 0]) {
  final now = DateTime.now();
  return DateTime(now.year, now.month, now.day + days, hour, minute);
}

/// The calendar day of a sent date, as `yyyy-mm-dd`.
String _iso(Object? date) => '$date'.substring(0, 10);

/// The text of the date row on move card [index].
String _cardDate(WidgetTester tester, int index) => tester
    .widget<Text>(find.descendant(of: find.byKey(VoiceMoveCard.dateKey(index)), matching: find.byType(Text)))
    .data!;

String _shown(WidgetTester tester, DateTime date) =>
    AppDates.full(tester.element(find.byKey(VoiceMoveCard.dateKey(0))), date);

Map<String, dynamic> _batchBody() {
  final sent = _requests.where((r) => r.url.path == '/api/transactions/batch-create').single;
  return jsonDecode(sent.body) as Map<String, dynamic>;
}

/// The name shown in the account field under item [index]'s entry card.
String _fieldName(WidgetTester tester, int index) {
  final card = find.byKey(VoiceInputScreen.itemKey(index));
  final texts = tester
      .widgetList<Text>(find.descendant(
          of: find.descendant(of: card, matching: find.byKey(AccountPickerField.fieldKey)), matching: find.byType(Text)))
      .map((t) => t.data ?? '')
      .toList();
  return texts.last;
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
    _batchFails = false;
    _accountsFail = false;
    _accounts = [
      _acct('a', 'Cash', 'mmk'),
      _acct('b', 'KBZPay', 'mmk', position: 1),
      _acct('o', 'Old bank', 'mmk', position: 2, archived: true),
      _acct('d', 'Dollar jar', 'usd', position: 3),
    ];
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

  group('voice review', () {
    testWidgets('an extracted move shows as a move card, not an entry', (tester) async {
      await _pump(tester, _voice([_entry(4500), _move(50000, from: 'b', to: 'a')]));
      expect(find.byKey(VoiceInputScreen.itemKey(0)), findsOneWidget);
      expect(find.byKey(VoiceMoveCard.cardKey(1)), findsOneWidget);
      expect(find.byKey(VoiceInputScreen.itemKey(1)), findsNothing);
      expect(find.text(_en.moveBetweenMine), findsOneWidget);
      expect(find.descendant(of: find.byKey(VoiceMoveCard.fromKey(1)), matching: find.text('KBZPay')), findsOneWidget);
      expect(find.descendant(of: find.byKey(VoiceMoveCard.toKey(1)), matching: find.text('Cash')), findsOneWidget);
      expect(_saveEnabled(tester), isTrue);
    });

    testWidgets('an unmatched side blocks saving with a message until it is chosen', (tester) async {
      await _pump(tester, _voice([_move(50000, from: 'b')]));
      expect(find.text(_en.voiceMoveChooseAccounts), findsOneWidget);
      expect(_saveEnabled(tester), isFalse);

      await _tap(tester, find.byKey(VoiceMoveCard.toKey(0)));
      expect(find.byKey(AccountPickerField.choiceKey('b')), findsNothing, reason: 'the from-account is not offered');
      expect(find.byKey(AccountPickerField.choiceKey('o')), findsNothing, reason: 'archived');
      expect(find.byKey(AccountPickerField.choiceKey('d')), findsNothing, reason: 'another currency');
      await _tap(tester, find.byKey(AccountPickerField.choiceKey('a')));

      expect(find.text(_en.voiceMoveChooseAccounts), findsNothing);
      expect(_saveEnabled(tester), isTrue);
    });

    testWidgets('a currency with fewer than two accounts blocks the move, and unticking it lets the rest save',
        (tester) async {
      await _pump(tester, _voice([_entry(4500, accountId: 'a'), _move(20, from: 'd', currency: Currency.usd)]));
      expect(find.text(_en.voiceMoveNeedsTwoAccounts), findsOneWidget);
      expect(_saveEnabled(tester), isFalse);

      await _tap(tester, find.byKey(VoiceMoveCard.tickKey(1)));
      expect(find.text(_en.voiceMoveNeedsTwoAccounts), findsNothing);
      expect(_saveEnabled(tester), isTrue);
      await _tap(tester, _save);

      final body = _batchBody();
      expect(body['transactions'], hasLength(1));
      expect(body['moves'], isEmpty, reason: 'an unticked move is not sent');
    });

    testWidgets("accounts that couldn't be read say so, not that two are needed, and can be retried",
        (tester) async {
      _accountsFail = true;
      await _pump(tester, _voice([_move(50000, from: 'b', to: 'a')]));
      expect(find.text(_en.voiceMoveNeedsTwoAccounts), findsNothing);
      expect(find.text(_en.voiceMoveAccountsLoadFailed), findsOneWidget);
      expect(_saveEnabled(tester), isFalse);

      _accountsFail = false;
      await _tap(tester, find.byKey(const ValueKey('voice-accounts-retry')));
      expect(find.text(_en.voiceMoveAccountsLoadFailed), findsNothing);
      expect(_saveEnabled(tester), isTrue);
    });

    test('while the accounts are loading a move is blocked without a message', () {
      final problem = voiceMoveProblem(AccountProvider(), _move(50000, from: 'b', to: 'a'));
      expect(problem, VoiceMoveProblem.accountsLoading);
      expect(voiceMoveMessage(_en, problem), isNull);
    });

    testWidgets('while the accounts load the move is calm: a spinner on Save, no red fields, nothing to tap',
        (tester) async {
      final held = Completer<http.Response>();
      ApiService.httpClientOverride = MockClient((request) async {
        _requests.add(request);
        if (request.url.path == '/api/accounts' && request.method == 'GET') return held.future;
        return _answer(request);
      });
      await _pump(tester, _voice([_move(50000, from: 'b', to: 'a')]));
      final spinner = find.descendant(of: _save, matching: find.byType(CircularProgressIndicator));
      final scheme = _light.colorScheme;
      Color borderOf(Key key) {
        final box = tester.widget<Container>(find.descendant(of: find.byKey(key), matching: find.byType(Container)).first);
        return ((box.decoration! as BoxDecoration).border! as Border).top.color;
      }

      expect(_saveEnabled(tester), isFalse);
      expect(spinner, findsOneWidget);
      expect(find.text(_en.moveChooseAccount), findsNothing);
      for (final key in [VoiceMoveCard.fromKey(0), VoiceMoveCard.toKey(0)]) {
        expect(borderOf(key), scheme.outline);
        await _tap(tester, find.byKey(key));
        expect(find.byType(BottomSheet), findsNothing);
      }

      held.complete(_json({'accounts': _accounts, 'last_used': {'mmk': 'b'}, 'family_wallet': null}));
      await _settle(tester);
      expect(find.descendant(of: find.byKey(VoiceMoveCard.fromKey(0)), matching: find.text('KBZPay')), findsOneWidget);
      expect(find.descendant(of: find.byKey(VoiceMoveCard.toKey(0)), matching: find.text('Cash')), findsOneWidget);
      expect(spinner, findsNothing);
      expect(_saveEnabled(tester), isTrue);
    });

    testWidgets("a move's date can be corrected before saving", (tester) async {
      await _pump(tester, _voice([_move(50000, from: 'b', to: 'a')]));
      await _tap(tester, find.byKey(VoiceMoveCard.dateKey(0)));
      expect(find.byType(DatePickerDialog), findsOneWidget);
      await _tap(tester, find.text('7'));
      await _tap(tester, find.text('OK'));

      await _tap(tester, _save);
      expect((_batchBody()['moves'] as List).single['date'], startsWith('2026-11-07'));
    });

    testWidgets("a move's date picker ends today, as in Move money", (tester) async {
      await _pump(tester, _voice([_move(50000, from: 'b', to: 'a', date: _day(0, 23, 59))]));
      await _tap(tester, find.byKey(VoiceMoveCard.dateKey(0)));
      final picker = tester.widget<DatePickerDialog>(find.byType(DatePickerDialog));
      expect(picker.lastDate, _day(0, 0));
      expect(picker.initialDate, _day(0, 0));
    });

    testWidgets('a move heard with a future date shows today and is saved with today', (tester) async {
      await _pump(tester, _voice([_move(50000, from: 'b', to: 'a', date: _day(1, 0))]));
      expect(_cardDate(tester, 0), _shown(tester, _day(0)));

      await _tap(tester, _save);
      expect(_iso((_batchBody()['moves'] as List).single['date']), _iso(_day(0).toIso8601String()));
    });

    testWidgets("a past move and a future entry keep the date they were heard with", (tester) async {
      await _pump(tester, _voice([
        _move(50000, from: 'b', to: 'a', date: _day(-1)),
        _entry(4500, accountId: 'a', date: _day(1)),
      ]));
      expect(_cardDate(tester, 0), _shown(tester, _day(-1)));

      await _tap(tester, _save);
      final body = _batchBody();
      expect(_iso((body['moves'] as List).single['date']), _iso(_day(-1).toIso8601String()));
      expect(_iso((body['transactions'] as List).single['date']), _iso(_day(1).toIso8601String()));
    });

    test('the selected total counts entries only, never moves', () {
      expect(voiceSelectedTotal([_entry(4500), _move(50000, from: 'b', to: 'a')]), '-Ks4,500');
      expect(voiceSelectedTotal([_move(50000, from: 'b', to: 'a')]), '0.00');
    });

    testWidgets('one batch call carries both the entries and the moves', (tester) async {
      await _pump(tester, _voice([_entry(4500, accountId: 'a'), _move(50000, from: 'b', to: 'a')]));
      await _tap(tester, _save);

      final body = _batchBody();
      final entries = body['transactions'] as List;
      final moves = body['moves'] as List;
      expect(entries, hasLength(1));
      expect(entries.single['amount'], 4500);
      expect(moves, hasLength(1));
      expect(moves.single['from_account_id'], 'b');
      expect(moves.single['to_account_id'], 'a');
      expect(moves.single['amount'], 50000);
      expect(moves.single['date'], isNotNull);
      expect(find.byType(VoiceInputScreen), findsNothing, reason: 'saved, so the screen closed');
    });

    testWidgets('an entry keeps its extracted account, and one without gets the default', (tester) async {
      await _pump(tester, _voice([_entry(4500, accountId: 'a'), _entry(1200)]));
      expect(_fieldName(tester, 0), 'Cash');
      expect(_fieldName(tester, 1), 'KBZPay', reason: 'the account last used in the currency');

      await _tap(tester, _save);
      final entries = _batchBody()['transactions'] as List;
      expect(entries[0]['account_id'], 'a');
      expect(entries[1]['account_id'], 'b');
    });

    testWidgets('an extracted account in another currency than the entry falls back to the default', (tester) async {
      await _pump(tester, _voice([_entry(4500, accountId: 'd')]));
      expect(_fieldName(tester, 0), 'KBZPay');
      await _tap(tester, _save);
      expect((_batchBody()['transactions'] as List).single['account_id'], 'b');
    });

    testWidgets("the server's refusal is shown as its message", (tester) async {
      _batchFails = true;
      await _pump(tester, _voice([_move(50000, from: 'b', to: 'a')]));
      await _tap(tester, _save);
      expect(find.text('That move is not allowed.'), findsOneWidget);
      expect(find.byType(VoiceInputScreen), findsOneWidget);
    });
  });

  group('receipt review', () {
    testWidgets('shows the account and saves the entry with it', (tester) async {
      await _pump(tester, ImageInputScreen(initialExtraction: _entry(12, accountId: 'a')));
      expect(find.byKey(AccountPickerField.fieldKey), findsOneWidget);
      expect(find.descendant(of: find.byKey(AccountPickerField.fieldKey), matching: find.text('Cash')), findsOneWidget);

      await _tap(tester, _save);
      final sent = _requests.where((r) => r.method == 'POST' && r.url.path == '/api/transactions').single;
      expect((jsonDecode(sent.body) as Map)['account_id'], 'a');
    });

    testWidgets('a receipt with no account read gets the default', (tester) async {
      await _pump(tester, ImageInputScreen(initialExtraction: _entry(12)));
      await _tap(tester, _save);
      final sent = _requests.where((r) => r.method == 'POST' && r.url.path == '/api/transactions').single;
      expect((jsonDecode(sent.body) as Map)['account_id'], 'b');
    });
  });

  group('family book (Ruling F-I1)', () {
    testWidgets('voice review offers and sends only the Family wallet, even for an own account read', (tester) async {
      await _pump(tester, VoiceInputScreen(book: BookMode.family, initialExtraction: MultipleExtractedTransactions(
        transactions: [_entry(4500, accountId: 'a'), _entry(1200)],
        totalCount: 2,
        overallConfidence: 0.9,
      )), family: true);
      expect(_fieldName(tester, 0), _en.accountFamilyWallet);
      expect(_fieldName(tester, 1), _en.accountFamilyWallet);

      await _tap(tester, find.descendant(
          of: find.byKey(VoiceInputScreen.itemKey(0)), matching: find.byKey(AccountPickerField.fieldKey)));
      expect(find.byKey(AccountPickerField.choiceKey(familyWalletId)), findsOneWidget);
      expect(find.byKey(AccountPickerField.choiceKey('a')), findsNothing, reason: 'batch-create pays nothing');
      expect(find.byKey(AccountPickerField.choiceKey('b')), findsNothing);
      await _tap(tester, find.byKey(AccountPickerField.choiceKey(familyWalletId)));

      await _tap(tester, _save);
      final entries = _batchBody()['transactions'] as List;
      expect(entries.map((e) => e['account_id']), [familyWalletId, familyWalletId]);
    });

    testWidgets('receipt review in the family book still offers paying from an own account', (tester) async {
      await _pump(tester, ImageInputScreen(book: BookMode.family, initialExtraction: _entry(12)), family: true);
      await _tap(tester, find.byKey(AccountPickerField.fieldKey));
      expect(find.byKey(AccountPickerField.choiceKey(familyWalletId)), findsOneWidget);
      expect(find.byKey(AccountPickerField.choiceKey('a')), findsOneWidget);
    });
  });
}
