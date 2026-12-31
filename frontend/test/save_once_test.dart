import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/account.dart';
import 'package:frontend/models/budget.dart';
import 'package:frontend/models/feedback.dart';
import 'package:frontend/models/goal.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/models/voice_image_models.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/budget_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/feedback_provider.dart';
import 'package:frontend/providers/goal_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/accounts/account_edit_sheet.dart';
import 'package:frontend/screens/accounts/move_money_screen.dart';
import 'package:frontend/screens/budgets/create_budget_screen.dart';
import 'package:frontend/screens/family/family_screen.dart';
import 'package:frontend/screens/goals/add_goal_screen.dart';
import 'package:frontend/screens/goals/goal_detail_screen.dart';
import 'package:frontend/screens/goals/goals_screen.dart';
import 'package:frontend/screens/settings/feedback_screen.dart';
import 'package:frontend/screens/transactions/add_transaction_screen.dart';
import 'package:frontend/screens/transactions/image_input_screen.dart';
import 'package:frontend/screens/transactions/read_entries.dart';
import 'package:frontend/screens/transactions/voice_input_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/widgets/entry_form.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// What becomes of a save on its way.
enum _Fate { answered, noAnswer, lost, gateway, maintenance, unreadable, refused, alreadySaved }

const _creating = {
  '/api/transactions',
  '/api/transactions/batch-create',
  '/api/moves',
  '/api/goals',
  '/api/goals/g1/contribute',
  '/api/budgets',
  '/api/accounts',
  '/api/family/placeholders',
  '/api/feedback',
};

final List<http.Request> _requests = [];

/// The saves among them.
List<http.Request> get _saves =>
    [for (final r in _requests) if (r.method == 'POST' && _creating.contains(r.url.path)) r];

/// The next saves' fates, in order; then every one is answered.
final List<_Fate> _fates = [];

/// Set: this request waits for it.
(String, Completer<void>)? _held;

/// What the server lists; a save that is answered doesn't change them.
List<Object?> _accounts = const [];
double _goalHolds = 100;
late ThemeData _light;

final _en = AppLocalizations(const Locale('en'));
const _openerSays = 'the opener says saved';

http.Response _json(Object? body, [int status = 200]) =>
    http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json; charset=utf-8'});

Map<String, dynamic> _acct(String id, String name, [String currency = 'mmk']) => {
      'id': id,
      'name': name,
      'kind': 'cash',
      'currency': currency,
      'opening_balance': 0,
      'balance': 100000,
      'position': 0,
      'archived': false,
    };

const _entryJson = {
  'id': 't1',
  'book_id': 'u1',
  'type': 'outflow',
  'main_category': 'Food & Daily Living',
  'sub_category': 'Restaurants',
  'date': '2026-11-10T12:00:00Z',
  'amount': 12,
  'currency': 'mmk',
  'created_at': '2026-11-10T12:00:00Z',
  'updated_at': '2026-11-10T12:00:00Z',
  'account_id': 'a',
};

Map<String, dynamic> _goalJson() => {
      'id': 'g1',
      'book_id': 'u1',
      'name': 'Bike',
      'target_amount': 500,
      'current_amount': _goalHolds,
      'goal_type': 'savings',
      'status': 'active',
      'progress_percentage': 20,
      'created_at': '2026-11-10T12:00:00Z',
      'updated_at': '2026-11-10T12:00:00Z',
      'currency': 'mmk',
    };

const _budgetJson = {
  'id': 'b1',
  'book_id': 'u1',
  'name': 'December',
  'period': 'monthly',
  'start_date': '2026-12-01',
  'end_date': '2026-12-31',
  'category_budgets': [],
  'total_budget': 500,
  'total_spent': 0,
  'remaining_budget': 500,
  'percentage_used': 0,
  'status': 'active',
  'is_active': true,
  'created_at': '2026-12-01T00:00:00Z',
  'updated_at': '2026-12-01T00:00:00Z',
  'currency': 'mmk',
};

const _familyJson = {
  'family': {'id': 'f1', 'name': 'Aung family', 'read_only': false},
  'me': {'member_id': 'm1', 'role': 'owner'},
  'members': [
    {'id': 'm1', 'display_name': 'Maya', 'kind': 'account', 'role': 'owner', 'status': 'active', 'is_me': true},
  ],
  'invites': [],
  'limits': {'max_members': 6, 'max_placeholders': 20},
};

http.Response _answer(http.Request request) {
  final path = request.url.path;
  final get = request.method == 'GET';
  switch (path) {
    case '/api/accounts':
      return get
          ? _json({'accounts': _accounts, 'last_used': <String, String>{}, 'family_wallet': null})
          : _json(_acct('n', 'New'));
    case '/api/transactions/batch-create':
      return _json({'transactions': [_entryJson], 'moves': []});
    case '/api/transactions':
      return _json(get ? [] : _entryJson);
    case '/api/moves':
      return _json({'move_id': 'mv1', 'kind': 'own_accounts'});
    case '/api/dashboard/balance':
      final one = {'currency': 'mmk', 'balance': 9000, 'available_balance': 9000};
      return _json(request.url.queryParameters.containsKey('currency') ? one : {'balances': {'mmk': one}});
    case '/api/goals':
      return _json(get ? [_goalJson()] : _goalJson());
    case '/api/goals/g1' || '/api/goals/g1/contribute':
      return _json(_goalJson());
    case '/api/goals/g1/history':
      return _json({'items': [], 'total': 0});
    case '/api/budgets':
      return _json(get ? [_budgetJson] : _budgetJson);
    case '/api/family' || '/api/family/placeholders':
      return _json(_familyJson);
    case '/api/transactions/transcribe-audio':
      return _json({'transcription': 'Lunch 12 kyat'});
    case '/api/transactions/extract-multiple-from-image' || '/api/transactions/extract-multiple-from-text':
      return _json({
        'transactions': [
          {..._read.toJson(), 'confidence': 0.9}
        ],
      });
  }
  if (path.startsWith('/api/categories/')) {
    return _json([
      {
        'main_category': 'Food & Daily Living',
        'sub_categories': ['Restaurants'],
      }
    ]);
  }
  return _json({});
}

Future<http.Response> _serve(http.Request request) async {
  _requests.add(request);
  final held = _held;
  if (held != null && held.$1 == '${request.method} ${request.url.path}') await held.$2.future;
  if (request.method != 'POST' || !_creating.contains(request.url.path) || _fates.isEmpty) return _answer(request);
  switch (_fates.removeAt(0)) {
    case _Fate.answered:
      return _answer(request);
    case _Fate.noAnswer:
      return Completer<http.Response>().future;
    case _Fate.lost:
      throw http.ClientException('Connection closed before full header was received');
    case _Fate.gateway:
      return http.Response('<html>502 Bad Gateway</html>', 502);
    case _Fate.maintenance:
      return _json({'detail': {'code': 'maintenance', 'message': 'Back at noon'}}, 503);
    case _Fate.unreadable:
      return http.Response('{"id": "t1", "boo', 200);
    case _Fate.refused:
      return _json({'detail': {'code': 'no', 'message': 'Not now'}}, 400);
    case _Fate.alreadySaved:
      return _json({'detail': {'code': 'already_saved', 'message': 'From the server'}}, 409);
  }
}

String? _key(http.Request request) => request.headers['Idempotency-Key'];

/// The voice screen's recording pulse never ends, so no pumpAndSettle.
Future<void> _settle(WidgetTester tester) async {
  for (var i = 0; i < 12; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

late GoalProvider _goals;
Object? _result;
bool _returned = false;

/// Opens [open] from a first page, which says so when it answers true (as the
/// app's lists do).
Future<void> _open(WidgetTester tester, Future<Object?> Function(BuildContext context) open) async {
  tester.view.physicalSize = const Size(390 * 3, 1500 * 3);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  _result = null;
  _returned = false;
  _goals = GoalProvider();
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => AuthProvider()),
      ChangeNotifierProvider<TransactionProvider>(create: (_) => TransactionProvider()),
      ChangeNotifierProvider<PlanProvider>(create: (_) => PlanProvider()),
      ChangeNotifierProvider<AccountProvider>(create: (_) => AccountProvider()),
      ChangeNotifierProvider<GoalProvider>(create: (_) => _goals),
      ChangeNotifierProvider<BudgetProvider>(create: (_) => BudgetProvider()),
      ChangeNotifierProvider<FamilyProvider>(create: (_) => FamilyProvider()),
      ChangeNotifierProvider<FeedbackProvider>(create: (_) => FeedbackProvider()),
      ChangeNotifierProvider<BookModeProvider>(create: (_) => BookModeProvider()),
      ChangeNotifierProvider<NotificationProvider>(create: (_) => NotificationProvider()),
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
                _result = await open(context);
                _returned = true;
                if (_result == true && context.mounted) {
                  ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text(_openerSays)));
                }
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
  await _settle(tester);
}

Future<void> _openPage(WidgetTester tester, Widget page) =>
    _open(tester, (context) => Navigator.push<Object?>(context, MaterialPageRoute(builder: (_) => page)));

Finder _inBar(String text) => find.descendant(of: find.byType(AppBar), matching: find.text(text));

final _read = ExtractedTransactionData(
  type: TransactionType.outflow,
  mainCategory: 'Food & Daily Living',
  subCategory: 'Restaurants',
  date: DateTime(2026, 11, 10),
  amount: 12,
  currency: Currency.mmk,
  confidence: 0.9,
);

MultipleExtractedTransactions _readings(List<ExtractedTransactionData> items) =>
    MultipleExtractedTransactions(transactions: items, totalCount: items.length, overallConfidence: 0.9);

ExtractedTransactionData _moveReading(DateTime date) => ExtractedTransactionData(
      type: TransactionType.outflow,
      mainCategory: '',
      subCategory: '',
      date: date,
      amount: 7,
      currency: Currency.mmk,
      confidence: 0.9,
      kind: 'move',
      accountId: 'a',
      toAccountId: 'b',
    );

/// A form that stores something: how it opens filled in, its Save, how the
/// person changes it, and what is read again once it was already saved.
class _Case {
  const _Case(this.path, {required this.open, required this.save, required this.change, required this.reads, this.message});

  final String path;
  final Future<void> Function(WidgetTester tester) open;
  final Finder Function() save;
  final Future<void> Function(WidgetTester tester) change;
  final List<String> reads;

  /// What is said when it was already saved; null: the common text.
  final String? message;
}

Future<void> _tapKey(WidgetTester tester, String key) async {
  await tester.tap(find.byKey(ValueKey('keypad-$key')));
  await tester.pump();
}

/// Ks12 on Restaurants.
Future<void> _newEntry(WidgetTester tester) async {
  await _openPage(
    tester,
    AddTransactionScreen(
      categoriesLoader: (_) async => [
        Category(mainCategory: 'Food & Daily Living', subCategories: ['Restaurants']),
      ],
    ),
  );
  await tester.tap(find.byKey(EntryFormPage.currencyKey));
  await _settle(tester);
  await tester.tap(find.byKey(AddTransactionScreen.currencyKey(Currency.mmk)));
  await _settle(tester);
  await tester.tap(find.byKey(const ValueKey('category-tile-Restaurants')));
  await _tapKey(tester, '1');
  await _tapKey(tester, '2');
}

final _manage =
    find.ancestor(of: find.text(_en.manageFunds), matching: find.byWidgetPredicate((w) => w is ElevatedButton));

Future<void> _openFunds(WidgetTester tester, String amount, {bool add = true}) async {
  await tester.tap(_manage);
  await _settle(tester);
  if (!add) await tester.tap(find.text(_en.withdraw));
  await tester.enterText(find.byType(TextField), amount);
  await tester.pump();
}

Finder _fundsButton(bool add) => find.widgetWithText(ElevatedButton, add ? _en.add : _en.withdraw);

_Case _funds({required bool add}) => _Case(
      '/api/goals/g1/contribute',
      open: (tester) async {
        await _openPage(tester, GoalDetailScreen(goal: Goal.fromJson(_goalJson())));
        await _openFunds(tester, '50', add: add);
      },
      save: () => _fundsButton(add),
      change: (tester) => tester.enterText(find.byType(TextField), '60'),
      reads: ['/api/dashboard/balance', '/api/goals/g1', '/api/goals/g1/history'],
    );

final Map<String, _Case> _cases = {
  'New entry': _Case(
    '/api/transactions',
    open: _newEntry,
    save: () => find.byKey(EntryFormPage.saveKey),
    change: (tester) => _tapKey(tester, '5'),
    reads: ['/api/transactions', '/api/dashboard/balance', '/api/accounts'],
  ),
  'receipt review': _Case(
    '/api/transactions',
    open: (tester) => _openPage(tester, ImageInputScreen(initialExtraction: _read)),
    save: () => find.byKey(saveTickedKey),
    change: (tester) async {
      await tester.tap(find.byKey(AccountPickerField.fieldKey));
      await _settle(tester);
      await tester.tap(find.byKey(AccountPickerField.choiceKey('b')));
      await _settle(tester);
    },
    reads: ['/api/transactions', '/api/dashboard/balance', '/api/accounts'],
  ),
  'voice review': _Case(
    '/api/transactions/batch-create',
    // The move was heard with a date to come, which is read as now.
    open: (tester) => _openPage(
        tester,
        VoiceInputScreen(
            initialExtraction: _readings([_read, _moveReading(DateTime.now().add(const Duration(days: 9)))]))),
    save: () => find.byKey(saveTickedKey),
    change: (tester) async {
      await tester.tap(find.byKey(VoiceInputScreen.tickKey(0)));
      await tester.pump();
    },
    reads: ['/api/transactions', '/api/dashboard/balance', '/api/accounts'],
  ),
  'Move money': _Case(
    '/api/moves',
    open: (tester) async {
      await _openPage(tester, const MoveMoneyScreen());
      for (final (field, id) in [(MoveMoneyScreen.fromKey, 'a'), (MoveMoneyScreen.toKey, 'b')]) {
        await tester.tap(find.byKey(field));
        await _settle(tester);
        await tester.tap(find.byKey(AccountPickerField.choiceKey(id)));
        await _settle(tester);
      }
      await tester.enterText(find.byKey(MoveMoneyScreen.amountKey), '500');
      await tester.pump();
    },
    save: () => find.byKey(MoveMoneyScreen.submitKey),
    change: (tester) => tester.enterText(find.byKey(MoveMoneyScreen.amountKey), '600'),
    reads: ['/api/accounts'],
  ),
  'new goal': _Case(
    '/api/goals',
    open: (tester) async {
      await _openPage(tester, AddGoalScreen());
      await tester.enterText(find.byType(TextFormField).at(0), 'Bike');
      await tester.enterText(find.byType(TextFormField).at(1), '500');
    },
    save: () => _inBar(_en.createGoal),
    change: (tester) => tester.enterText(find.byType(TextFormField).at(1), '700'),
    // The goals page, which opens it, reads the goals (see its own test).
    reads: ['/api/dashboard/balance'],
  ),
  'goal funds, Add': _funds(add: true),
  'goal funds, Withdraw': _funds(add: false),
  'new budget': _Case(
    '/api/budgets',
    open: (tester) async {
      await _openPage(tester, CreateBudgetScreen());
      await tester.enterText(find.widgetWithText(TextFormField, _en.budgetName), 'December');
      await tester.tap(find.text(_en.add));
      await _settle(tester);
      final sheet = find.byType(BottomSheet);
      await tester.tap(find.descendant(of: sheet, matching: find.text('Food & Daily Living')));
      await tester.pump();
      await tester.enterText(find.descendant(of: sheet, matching: find.byType(TextField)), '500');
      await tester.tap(find.descendant(of: sheet, matching: find.widgetWithText(FilledButton, _en.save)));
      await _settle(tester);
    },
    save: () => find.descendant(
        of: find.descendant(of: find.byType(AppBar), matching: find.byType(GestureDetector)),
        matching: find.text(_en.createBudget)),
    change: (tester) => tester.enterText(find.widgetWithText(TextFormField, _en.budgetName), 'January'),
    reads: ['/api/budgets'],
  ),
  'new account': _Case(
    '/api/accounts',
    open: (tester) async {
      await _open(tester, (context) async {
        await AccountEditSheet.show(context);
        return null;
      });
      await tester.enterText(find.byType(TextField).first, 'New');
    },
    save: () => find.widgetWithText(FilledButton, _en.save),
    change: (tester) => tester.enterText(find.byType(TextField).first, 'Newer'),
    reads: ['/api/accounts'],
  ),
  'family member': _Case(
    '/api/family/placeholders',
    open: (tester) async {
      await _openPage(tester, const FamilyScreen());
      await tester.ensureVisible(find.byKey(FamilyScreen.addNameKey));
      await tester.pump();
      await tester.tap(find.byKey(FamilyScreen.addNameKey));
      await _settle(tester);
      await tester.enterText(find.byKey(FamilyScreen.addNameFieldKey), 'Grandma');
      await tester.pump();
    },
    save: () => find.byKey(FamilyScreen.addNameSaveKey),
    change: (tester) => tester.enterText(find.byKey(FamilyScreen.addNameFieldKey), 'Grandpa'),
    reads: ['/api/family'],
  ),
  'feedback': _Case(
    '/api/feedback',
    open: (tester) async {
      await _openPage(tester, FeedbackScreen());
      await tester.tap(find.byIcon(Icons.star_border_rounded).last);
      await tester.enterText(find.byType(TextFormField), 'It works very well');
      await tester.pump();
    },
    save: () => find.widgetWithText(FilledButton, _en.submitFeedback),
    change: (tester) => tester.enterText(find.byType(TextFormField), 'It works very well now'),
    reads: [],
    message: _en.feedbackAlreadySent,
  ),
};

Future<void> _save(WidgetTester tester, _Case form) async {
  await tester.ensureVisible(form.save());
  await tester.pump();
  await tester.tap(form.save());
  await _settle(tester);
}

/// Past the longest time limit.
Future<void> _runOut(WidgetTester tester) async {
  await tester.pump(const Duration(seconds: 91));
  await _settle(tester);
}

Future<Object?> _errorOf(Future<Object?> Function() call) async {
  try {
    await call();
    return null;
  } catch (e) {
    return e;
  }
}

/// Every call that stores something, with [saveKey].
final Map<String, Future<Object?> Function(String? saveKey)> _calls = {
  'createTransaction': (key) => ApiService.createTransaction(
        type: TransactionType.outflow,
        mainCategory: 'Food',
        subCategory: 'Restaurants',
        date: DateTime(2026, 12, 1),
        amount: 5,
        currency: Currency.mmk,
        saveKey: key,
      ),
  'batchCreateTransactions': (key) => ApiService.batchCreateTransactions(transactions: [_read], saveKey: key),
  'createMove': (key) => ApiService.createMove(
      fromAccountId: 'a', toAccountId: 'b', amount: 5, date: DateTime(2026, 12, 1), saveKey: key),
  'createGoal': (key) => ApiService.createGoal(
      name: 'Bike', targetAmount: 500, goalType: GoalType.savings, currency: Currency.mmk, saveKey: key),
  'contributeToGoal': (key) => ApiService.contributeToGoal(goalId: 'g1', amount: 5, saveKey: key),
  'createBudget': (key) => ApiService.createBudget(
      name: 'December',
      period: BudgetPeriod.monthly,
      startDate: DateTime(2026, 12, 1),
      categoryBudgets: [],
      totalBudget: 500,
      currency: Currency.mmk,
      saveKey: key),
  'createAccount': (key) =>
      ApiService.createAccount(name: 'New', kind: 'cash', currency: Currency.mmk, saveKey: key),
  'addFamilyPlaceholder': (key) => ApiService.addFamilyPlaceholder('Grandma', saveKey: key),
  'submitFeedback': (key) async {
    await ApiService.submitFeedback(
        FeedbackCreate(category: FeedbackCategory.bug, message: 'It stops when I tap'),
        saveKey: key);
    return null;
  },
};

void main() {
  setUpAll(() async {
    GoogleFonts.config.allowRuntimeFetching = false;
    runZonedGuarded(() {
      _light = AppTheme.light;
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
    _fates.clear();
    _held = null;
    _goalHolds = 100;
    _accounts = [_acct('a', 'Cash'), _acct('b', 'KBZPay')];
    ApiService.bookMode = BookMode.personal;
    ApiService.httpClientOverride = MockClient(_serve);
  });

  tearDown(() {
    ApiService.httpClientOverride = null;
    ApiService.bookMode = BookMode.personal;
  });

  for (final MapEntry(key: name, value: form) in _cases.entries) {
    group(name, () {
      testWidgets('a time limit, then Save again: the same key and the same request', (tester) async {
        _fates.add(_Fate.noAnswer);
        await form.open(tester);
        await _save(tester, form);
        await _runOut(tester);
        expect(find.text(_en.saveMaybeStored), findsWidgets);
        await tester.pump(const Duration(seconds: 5));
        await _save(tester, form);

        expect(_saves.map((r) => r.url.path), [form.path, form.path]);
        expect(_key(_saves.first), matches(r'^[A-Za-z0-9_-]{16,64}$'));
        expect(_key(_saves.last), _key(_saves.first));
        expect(_saves.last.body, _saves.first.body);
        expect(form.save(), findsNothing, reason: 'the form closed');
      });

      testWidgets('what the first try said is gone once the second is saved', (tester) async {
        _fates.add(_Fate.noAnswer);
        await form.open(tester);
        await _save(tester, form);
        await _runOut(tester);
        expect(find.text(_en.saveMaybeStored), findsWidgets);
        await _save(tester, form);

        expect(_saves, hasLength(2));
        expect(find.text(_en.saveMaybeStored), findsNothing);
      });
      testWidgets('refused, corrected and sent again: the same key', (tester) async {
        _fates.add(_Fate.refused);
        await form.open(tester);
        await _save(tester, form);
        expect(find.text('Not now'), findsWidgets);
        await form.change(tester);
        await tester.pump(const Duration(seconds: 5));
        await _save(tester, form);

        expect(_saves, hasLength(2));
        expect(_saves.last.body, isNot(_saves.first.body));
        expect(_key(_saves.first), isNotNull);
        expect(_key(_saves.last), _key(_saves.first));
        expect(form.save(), findsNothing);
      });

      testWidgets('already saved: closes, reads again and says so, once', (tester) async {
        _fates.add(_Fate.alreadySaved);
        await form.open(tester);
        _requests.clear();
        await _save(tester, form);

        expect(form.save(), findsNothing);
        expect(_saves, hasLength(1), reason: 'nothing is sent again by itself');
        final read = [for (final r in _requests) if (r.method == 'GET') r.url.path];
        expect(read, containsAll(form.reads));
        expect(find.text(form.message ?? _en.saveAlreadyStored), findsOneWidget);
        await tester.pump(const Duration(seconds: 5));
        await _settle(tester);
        expect(find.byType(SnackBar), findsNothing, reason: 'and nothing else is waiting to be said');
      });
    });
  }

  testWidgets('a form closes with the result of a save when it was already saved', (tester) async {
    for (final name in ['New entry', 'receipt review', 'voice review', 'Move money', 'new goal', 'new budget']) {
      _fates.add(_Fate.alreadySaved);
      await _cases[name]!.open(tester);
      await _save(tester, _cases[name]!);
      expect(_returned, isTrue, reason: name);
      expect(_result, isTrue, reason: name);
      expect(find.text(_openerSays), findsNothing, reason: name);
      await tester.pumpWidget(const SizedBox());
    }
  });

  testWidgets('a goal that was already saved: the goals page reads its list again', (tester) async {
    await _openPage(tester, GoalsScreen());
    await tester.tap(find.byIcon(Icons.add_rounded).last);
    await _settle(tester);
    await tester.enterText(find.byType(TextFormField).at(0), 'Bike');
    await tester.enterText(find.byType(TextFormField).at(1), '500');
    _fates.add(_Fate.alreadySaved);
    _requests.clear();
    await _save(tester, _cases['new goal']!);
    expect(_requests.where((r) => r.method == 'GET' && r.url.path == '/api/goals'), isNotEmpty);
    expect(find.text(_en.goalCreatedSuccessfully), findsNothing);
    expect(find.text(_en.saveAlreadyStored), findsOneWidget);
  });

  testWidgets('each form has its own key', (tester) async {
    for (var i = 0; i < 2; i++) {
      await _newEntry(tester);
      await _save(tester, _cases['New entry']!);
      await tester.pumpWidget(const SizedBox());
    }
    expect(_saves, hasLength(2));
    expect(_key(_saves.first), isNot(_key(_saves.last)));
  });

  testWidgets('an account added from inside New entry is a save of its own', (tester) async {
    _accounts = [];
    await _newEntry(tester);
    _fates.addAll([_Fate.answered, _Fate.lost]);
    await tester.tap(find.byKey(EntryFormPage.saveKey));
    await _settle(tester);
    await tester.enterText(find.widgetWithText(TextField, _en.accountName), 'New');
    _accounts = [_acct('n', 'New')];
    await tester.tap(find.widgetWithText(FilledButton, _en.save));
    await _settle(tester);
    await tester.pump(const Duration(seconds: 5));
    await _save(tester, _cases['New entry']!);

    expect(_saves.map((r) => r.url.path), ['/api/accounts', '/api/transactions', '/api/transactions']);
    expect(_key(_saves[0]), isNotNull);
    expect(_key(_saves[0]), isNot(_key(_saves[1])));
    expect(_key(_saves[2]), _key(_saves[1]));
  });

  testWidgets('the account a save named is named again, whatever the default is by then', (tester) async {
    for (final name in ['New entry', 'receipt review', 'voice review']) {
      _requests.clear();
      _accounts = [_acct('a', 'Cash'), _acct('b', 'KBZPay')];
      _fates.add(_Fate.lost);
      await _cases[name]!.open(tester);
      await _save(tester, _cases[name]!);
      _accounts = [_acct('b', 'KBZPay'), _acct('a', 'Cash')];
      final context = tester.element(find.byType(Scaffold).last);
      await Provider.of<AccountProvider>(context, listen: false).load();
      await tester.pump(const Duration(seconds: 5));
      await _save(tester, _cases[name]!);
      expect(_saves, hasLength(2), reason: name);
      expect(_saves.first.body, contains('"account_id":"a"'), reason: name);
      expect(_saves.last.body, _saves.first.body, reason: name);
      await tester.pumpWidget(const SizedBox());
    }
  });

  group('another reading in the same screen is another save', () {
    late String file;

    setUp(() {
      file = '${Directory.systemTemp.createTempSync('reading').path}/second.png';
      File(file).writeAsBytesSync(base64Decode(
          'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=='));
      final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
      final channels = <String, Object? Function(String method)>{
        'plugins.flutter.io/image_picker': (_) => file,
        'plugins.flutter.io/path_provider': (_) => Directory.systemTemp.path,
        'com.llfbandit.record/messages': (method) => switch (method) {
              'hasPermission' => true,
              'stop' => file,
              _ => null,
            },
      };
      for (final MapEntry(key: name, value: answer) in channels.entries) {
        final channel = MethodChannel(name);
        messenger.setMockMethodCallHandler(channel, (call) async => answer(call.method));
        addTearDown(() => messenger.setMockMethodCallHandler(channel, null));
      }
    });

    /// Lets the system read the file, outside the test's own clock.
    Future<void> load(WidgetTester tester) async {
      for (var i = 0; i < 10; i++) {
        await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 20)));
        await tester.pump(const Duration(milliseconds: 100));
      }
    }

    testWidgets('a receipt', (tester) async {
      _fates.addAll([_Fate.lost, _Fate.lost]);
      final form = _cases['receipt review']!;
      await form.open(tester);
      await _save(tester, form);
      await tester.tap(find.text(_en.useDifferentPhotoButton));
      await _settle(tester);
      await tester.tap(find.text(_en.galleryListTileTitle));
      await _settle(tester);
      await load(tester);
      await _save(tester, form);
      await _save(tester, form);
      final keys = _saves.map(_key).toList();
      expect(keys, hasLength(3));
      expect(keys[1], isNot(keys[0]));
      expect(keys[2], keys[1]);
    });

    testWidgets('a recording', (tester) async {
      _fates.addAll([_Fate.lost, _Fate.lost]);
      final form = _cases['voice review']!;
      await form.open(tester);
      await _save(tester, form);
      await tester.tap(find.text(_en.startOver));
      await _settle(tester);
      await tester.tap(find.text(_en.discard));
      await _settle(tester);
      await tester.tap(find.byIcon(Icons.mic_rounded));
      await _settle(tester);
      await tester.tap(find.byIcon(Icons.stop_rounded));
      await _settle(tester);
      await load(tester);
      await _save(tester, form);
      await _save(tester, form);
      final keys = _saves.map(_key).toList();
      expect(keys, hasLength(3));
      expect(keys[1], isNot(keys[0]));
      expect(keys[2], keys[1]);
    });
  });

  test('an entry for the other book is sent again to that book with the same key', () async {
    _fates.add(_Fate.lost);
    final entries = TransactionProvider();
    for (final stored in [false, true]) {
      expect(
          await entries.createTransaction(
            type: TransactionType.outflow,
            mainCategory: 'Food & Daily Living',
            subCategory: 'Restaurants',
            date: DateTime(2026, 11, 10),
            amount: 12,
            currency: Currency.mmk,
            bookOverride: BookMode.family,
            saveKey: 'key-0123456789abcdef',
          ),
          stored);
    }
    expect(_saves.map(_key), everyElement('key-0123456789abcdef'));
    expect(_saves.map((r) => r.headers['X-Book']), ['family', 'family']);
    expect(_saves.last.body, _saves.first.body);
    expect(entries.transactions, isEmpty, reason: 'the list is the personal book');
  });

  testWidgets('changing an account stores nothing new: no key', (tester) async {
    await _open(tester, (context) async {
      await AccountEditSheet.show(context, account: Account.fromJson(_acct('a', 'Cash')));
      return null;
    });
    await tester.enterText(find.byType(TextField).first, 'Purse');
    await _save(tester, _cases['new account']!);
    final change = _requests.singleWhere((r) => r.method != 'GET');
    expect(change.url.path, '/api/accounts/a');
    expect(_key(change), isNull);
  });

  group('goal funds after the sheet was swiped away', () {
    Future<void> swipeAway(WidgetTester tester) async {
      await tester.tapAt(const Offset(195, 10));
      await _settle(tester);
      expect(find.byType(BottomSheet), findsNothing);
    }

    Future<void> send(WidgetTester tester, String amount, {bool add = true}) async {
      await _openFunds(tester, amount, add: add);
      await tester.tap(_fundsButton(add));
      await _settle(tester);
      if (find.byType(BottomSheet).evaluate().isNotEmpty) await swipeAway(tester);
    }

    Future<void> openGoal(WidgetTester tester) =>
        _open(
            tester,
            (context) => Navigator.push<Object?>(
                context, MaterialPageRoute(builder: (_) => GoalDetailScreen(goal: Goal.fromJson(_goalJson())))));

    testWidgets('the same amount the same way has the same key; another amount or way its own', (tester) async {
      _fates.addAll([_Fate.lost, _Fate.lost, _Fate.lost, _Fate.lost]);
      await openGoal(tester);
      await send(tester, '50');
      await send(tester, '60');
      await send(tester, '50', add: false);
      await send(tester, '50');
      await send(tester, '50', add: false);
      final keys = _saves.map(_key).toList();
      expect(keys.toSet(), hasLength(3));
      expect(keys[3], keys[0]);
      expect(keys[4], keys[2]);
    });

    testWidgets('also when the goal was left and opened again; once answered the next is a new one', (tester) async {
      _fates.add(_Fate.gateway);
      await openGoal(tester);
      await send(tester, '50');
      await tester.binding.handlePopRoute();
      await _settle(tester);
      await tester.tap(find.text('open'));
      await _settle(tester);
      await send(tester, '50');
      await tester.pump(const Duration(seconds: 5));
      await send(tester, '50');
      final keys = _saves.map(_key).toList();
      expect(keys[1], keys[0]);
      expect(keys[2], isNot(keys[0]));
    });

    testWidgets('a refusal keeps it: the first try may still arrive', (tester) async {
      _fates.addAll([_Fate.lost, _Fate.refused]);
      await openGoal(tester);
      for (var i = 0; i < 3; i++) {
        await send(tester, '50');
      }
      expect(_saves, hasLength(3));
      expect(_key(_saves.first), isNotNull);
      expect(_saves.map(_key).toSet(), hasLength(1));
    });

    testWidgets('a goal that shows another amount by now gets a new contribution', (tester) async {
      _fates.add(_Fate.lost);
      await openGoal(tester);
      await send(tester, '50');
      await tester.binding.handlePopRoute();
      await _settle(tester);
      _goalHolds = 150;
      await tester.tap(find.text('open'));
      await _settle(tester);
      await send(tester, '50');
      expect(_saves.map(_key).toSet(), hasLength(2));
    });

    testWidgets('signing out forgets it', (tester) async {
      _fates.add(_Fate.lost);
      await openGoal(tester);
      await send(tester, '50');
      _goals.reset();
      await send(tester, '50');
      expect(_saves.map(_key).toSet(), hasLength(2));
    });
  });

  group('a goal server that stores each key once', () {
    late GoalProvider goals;
    late double holds;
    late Map<String, double> stored;
    late bool lose;
    double? listed;

    http.Response goal() => _json({..._goalJson(), 'current_amount': holds});

    setUp(() {
      goals = GoalProvider();
      holds = 500;
      stored = {};
      lose = false;
      listed = null;
      ApiService.httpClientOverride = MockClient((request) async {
        if (request.url.path == '/api/goals') {
          await _held?.$2.future;
          return _json([{..._goalJson(), 'current_amount': listed ?? holds}]);
        }
        if (request.url.path != '/api/goals/g1/contribute') {
          return request.url.path == '/api/goals/g1' ? goal() : _json({});
        }
        final amount = ((jsonDecode(request.body) as Map)['amount'] as num).toDouble();
        if (!stored.containsKey(_key(request))) {
          stored[_key(request)!] = amount;
          holds += amount;
        }
        if (lose) throw http.ClientException('Connection closed');
        return goal();
      });
    });

    var sheets = 0;
    Future<bool> send(double amount, {required double shown, bool lost = false}) async {
      lose = lost;
      final ok = await goals.contributeToGoal(
          goalId: 'g1', amount: amount, shownAmount: shown, saveKey: 'sheet-${sheets++}-0123456789');
      lose = false;
      return ok;
    }

    test('back at the old amount after a withdrawal: adding again is a new contribution', () async {
      expect(await send(100, shown: 500, lost: true), isFalse);
      expect(await send(-100, shown: 500), isTrue);
      expect(holds, 500);
      expect(await send(100, shown: 500), isTrue);
      expect(holds, 600);
    });

    test('back at the old amount through somebody else: adding again is a new contribution', () async {
      await send(100, shown: 500, lost: true);
      await goals.getGoal('g1');
      holds = 500;
      await goals.getGoal('g1');
      await send(100, shown: 500);
      expect(holds, 600);
    });

    test('a screen that still shows the old amount sends the same key', () async {
      await send(100, shown: 500, lost: true);
      await goals.getGoal('g1');
      expect(await send(100, shown: 500), isTrue);
      expect(holds, 600);
    });

    test('nor does an older read that answers last', () async {
      final slow = Completer<void>();
      _held = ('GET /api/goals', slow);
      final older = goals.fetchGoals();
      final asItWas = holds;
      await send(100, shown: 500, lost: true);
      await goals.getGoal('g1');
      listed = asItWas;
      slow.complete();
      await older;
      await send(100, shown: 500);
      expect(holds, 600);
    });
    test('another contribution that was answered does not make a lost one new', () async {
      await send(50, shown: 500, lost: true);
      await send(60, shown: 500, lost: true);
      await send(50, shown: 500);
      await send(60, shown: 500);
      expect(holds, 610);
    });

    test('nor does a repeat that brings the amount it was shown', () async {
      await send(50, shown: 500, lost: true);
      await send(-50, shown: 500, lost: true);
      await send(50, shown: 500);
      await send(-50, shown: 500);
      expect(holds, 500);
      expect(stored, hasLength(2));
    });
  });

  group('no longer in the family', () {
    late GoalProvider goals;
    late TransactionProvider entries;

    setUp(() {
      goals = GoalProvider();
      entries = TransactionProvider();
      ApiService.bookMode = BookMode.family;
      // The app says it and starts the book anew, before the call returns.
      ApiService.onNoFamily = () {
        ApiService.bookMode = BookMode.personal;
        goals.reset();
        entries.reset();
      };
      ApiService.httpClientOverride = MockClient((request) async => request.method == 'POST'
          ? _json({'detail': {'code': 'no_family', 'message': 'You left'}}, 409)
          : _json([]));
      addTearDown(() {
        ApiService.bookMode = BookMode.personal;
        ApiService.onNoFamily = null;
      });
    });

    test('a goal and its funds: the form knows that the app has said it', () async {
      expect(
          await goals.createGoal(
              name: 'Bike', targetAmount: 500, goalType: GoalType.savings, currency: Currency.mmk, saveKey: 'k'),
          isFalse);
      expect(goals.errorReported, isTrue);
      goals.clearError();
      ApiService.bookMode = BookMode.family;
      expect(await goals.contributeToGoal(goalId: 'g1', amount: 5, shownAmount: 100, saveKey: 'k'), isFalse);
      expect(goals.errorReported, isTrue);
    });

    test('an entry: the form has the reason', () async {
      expect(
          await entries.createTransaction(
            type: TransactionType.outflow,
            mainCategory: 'Food & Daily Living',
            subCategory: 'Restaurants',
            date: DateTime(2026, 11, 10),
            amount: 12,
            currency: Currency.mmk,
            saveKey: 'k',
          ),
          isFalse);
      expect(entries.writeError, 'You left');
    });
  });
  group('what an answer means', () {
    for (final MapEntry(key: name, value: call) in _calls.entries) {
      test('$name: the key goes along, and only an answer from the server settles it', () async {
        for (final fate in [_Fate.lost, _Fate.gateway, _Fate.unreadable]) {
          _fates.add(fate);
          final error = await _errorOf(() => call('key-0123456789abcdef'));
          expect(error, isA<ApiException>(), reason: '$fate');
          expect((error as ApiException).message, _en.saveMaybeStored, reason: '$fate');
          expect(error.outcomeUnknown, isTrue, reason: '$fate');
        }
        for (final (fate, message) in [(_Fate.refused, 'Not now'), (_Fate.maintenance, 'Back at noon')]) {
          _fates.add(fate);
          final error = await _errorOf(() => call('key-0123456789abcdef')) as ApiException;
          expect(error.message, message);
          expect(error.outcomeUnknown, isFalse, reason: '$fate');
        }
        expect(await _errorOf(() => call('key-0123456789abcdef')), isNull);
        expect(_saves.map(_key).toSet(), {'key-0123456789abcdef'});
      });

      test('$name: without a key nothing changes', () async {
        _fates.add(_Fate.lost);
        final error = await _errorOf(() => call(null));
        expect('$error', contains(ApiService.networkErrorMessage));
        expect(_saves.single.headers.keys.map((k) => k.toLowerCase()), isNot(contains('idempotency-key')));
      });
    }
  });

  group('the answer to a repeat puts no second row in a list that has it', () {
    test('goals', () async {
      final goals = GoalProvider();
      Future<bool> create() => goals.createGoal(
          name: 'Bike', targetAmount: 500, goalType: GoalType.savings, currency: Currency.mmk, saveKey: 'k');
      await goals.fetchGoals();
      expect(await create(), isTrue);
      expect(goals.goals.map((g) => g.id), ['g1']);
    });

    test('entries', () async {
      final entries = TransactionProvider();
      for (var i = 0; i < 2; i++) {
        await entries.createTransaction(
          type: TransactionType.outflow,
          mainCategory: 'Food & Daily Living',
          subCategory: 'Restaurants',
          date: DateTime(2026, 11, 10),
          amount: 12,
          currency: Currency.mmk,
          saveKey: 'k',
        );
      }
      expect(entries.transactions.map((t) => t.id), ['t1']);
    });

    test('budgets', () async {
      final budgets = BudgetProvider();
      await budgets.fetchBudgets(activeOnly: true);
      await budgets.createBudget(
        name: 'December',
        period: BudgetPeriod.monthly,
        startDate: DateTime(2026, 12, 1),
        categoryBudgets: [],
        totalBudget: 500,
        currency: Currency.mmk,
        saveKey: 'k',
      );
      expect(budgets.budgets.map((b) => b.id), ['b1']);
    });

    test('accounts', () async {
      final accounts = AccountProvider();
      _accounts = [_acct('n', 'New')];
      await accounts.load();
      await accounts.create(name: 'New', kind: 'cash', currency: Currency.mmk, saveKey: 'k');
      expect(accounts.accounts.map((a) => a.id), ['n']);
    });
  });

  group('signing out while a save is on its way', () {
    test('its goal does not join the next person\'s list', () async {
      final goals = GoalProvider();
      _held = ('POST /api/goals', Completer<void>());
      final creating = goals.createGoal(
          name: 'Bike', targetAmount: 500, goalType: GoalType.savings, currency: Currency.mmk, saveKey: 'k');
      await Future<void>.delayed(const Duration(milliseconds: 20));
      goals.reset();
      _held!.$2.complete();
      await creating;
      expect(goals.goals, isEmpty);
    });

    test('nor does its entry', () async {
      final entries = TransactionProvider();
      _held = ('POST /api/transactions', Completer<void>());
      final creating = entries.createTransaction(
        type: TransactionType.outflow,
        mainCategory: 'Food & Daily Living',
        subCategory: 'Restaurants',
        date: DateTime(2026, 11, 10),
        amount: 12,
        currency: Currency.mmk,
        saveKey: 'k',
      );
      await Future<void>.delayed(const Duration(milliseconds: 20));
      entries.reset();
      _held!.$2.complete();
      await creating;
      expect(entries.transactions, isEmpty);
    });
  });

  test('the new texts are in both languages', () {
    final my = AppLocalizations(const Locale('my'));
    for (final (en, other) in [
      (_en.saveMaybeStored, my.saveMaybeStored),
      (_en.saveAlreadyStored, my.saveAlreadyStored),
      (_en.feedbackAlreadySent, my.feedbackAlreadySent),
    ]) {
      expect(en, isNotEmpty);
      expect(other, isNot(en));
      expect(other.codeUnits.any((c) => c >= 0x1000 && c <= 0x109f), isTrue);
    }
  });
}
