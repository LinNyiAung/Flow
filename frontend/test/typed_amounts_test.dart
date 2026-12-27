import 'dart:convert';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart' show RenderParagraph;
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/account.dart';
import 'package:frontend/models/budget.dart';
import 'package:frontend/models/goal.dart';
import 'package:frontend/models/transaction.dart' show Category;
import 'package:frontend/models/user.dart';
import 'package:frontend/platform/platform_info.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/budget_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/goal_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/accounts/account_edit_sheet.dart';
import 'package:frontend/screens/accounts/accounts_screen.dart';
import 'package:frontend/screens/accounts/move_money_screen.dart';
import 'package:frontend/screens/budgets/create_budget_screen.dart';
import 'package:frontend/screens/budgets/edit_budget_screen.dart';
import 'package:frontend/screens/goals/add_goal_screen.dart';
import 'package:frontend/screens/goals/goal_detail_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/typed_amount.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Every form's amount field reads what is typed in the same way: Myanmar
/// digits are digits, "12,500" is grouped, and what can't be read for sure is
/// marked at the field instead of becoming another amount.

final _en = AppLocalizations(const Locale('en'));
final _my = AppLocalizations(const Locale('my'));

/// "12,500" in Myanmar digits.
const _grouped = '\u1041\u1042,\u1045\u1040\u1040';

/// The bodies of everything that was to be stored.
final List<Map<String, dynamic>> _sent = [];
double _opening = 1000;
double _target = 500000;
double _held = 100000;

http.Response _json(Object? body, [int status = 200]) =>
    http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json; charset=utf-8'});

Map<String, dynamic> _acct(String id, String name, [String currency = 'mmk']) => {
      'id': id,
      'name': name,
      'kind': 'cash',
      'currency': currency,
      'opening_balance': _opening,
      'balance': 100000,
      'position': 0,
      'archived': false,
    };

Map<String, dynamic> _goalJson() => {
      'id': 'g1',
      'book_id': 'u1',
      'name': 'Bike',
      'target_amount': _target,
      'current_amount': _held,
      'goal_type': 'savings',
      'status': 'active',
      'progress_percentage': 20,
      'created_at': '2026-11-10T12:00:00Z',
      'updated_at': '2026-11-10T12:00:00Z',
      'currency': 'mmk',
    };

Budget _budget(double cap) => Budget(
      id: 'b1',
      bookId: 'u1',
      name: 'December',
      period: BudgetPeriod.monthly,
      startDate: DateTime(2026, 12),
      endDate: DateTime(2026, 12, 31),
      categoryBudgets: [
        CategoryBudget(
          mainCategory: 'Food',
          allocatedAmount: cap,
          spentAmount: 0,
          percentageUsed: 0,
          isExceeded: false,
        ),
      ],
      totalBudget: cap,
      totalSpent: 0,
      remainingBudget: cap,
      percentageUsed: 0,
      status: BudgetStatus.active,
      isActive: true,
      createdAt: DateTime(2026, 12),
      updatedAt: DateTime(2026, 12),
      currency: Currency.mmk,
    );

Future<http.Response> _serve(http.Request request) async {
  final path = request.url.path;
  if (request.method != 'GET') _sent.add(jsonDecode(request.body) as Map<String, dynamic>);
  if (path == '/api/accounts' && request.method == 'GET') {
    return _json({
      'accounts': [_acct('a', 'Cash'), _acct('b', 'KBZPay'), _acct('d', 'Dollars', 'usd'), _acct('e', 'Safe', 'usd')],
      'last_used': <String, String>{},
      'family_wallet': null,
    });
  }
  if (path.endsWith('/set-balance')) return _json({'account': _acct('a', 'Cash'), 'correction': null});
  if (path.startsWith('/api/accounts')) return _json(_acct('a', 'Cash'));
  if (path == '/api/moves') return _json({'move_id': 'mv1', 'kind': 'own_accounts'});
  if (path == '/api/dashboard/balance') {
    return _json({'currency': 'mmk', 'balance': 900000, 'available_balance': 900000});
  }
  if (path == '/api/goals/g1/history') return _json({'items': [], 'total': 0});
  if (path.startsWith('/api/goals')) return _json(_goalJson());
  if (path.startsWith('/api/categories/')) {
    return _json([
      {
        'main_category': 'Food',
        'sub_categories': ['Restaurants'],
      }
    ]);
  }
  return _json({});
}

Future<void> _settle(WidgetTester tester) async {
  for (var i = 0; i < 12; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

late AppLocalizations _l;

/// Opens [open] from a first page.
Future<void> _open(WidgetTester tester, Future<Object?> Function(BuildContext context) open) async {
  await tester.pumpWidget(MultiProvider(
    key: UniqueKey(),
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => AuthProvider()),
      ChangeNotifierProvider<TransactionProvider>(create: (_) => TransactionProvider()),
      ChangeNotifierProvider<PlanProvider>(create: (_) => PlanProvider()),
      ChangeNotifierProvider<AccountProvider>(create: (_) => AccountProvider()),
      ChangeNotifierProvider<GoalProvider>(create: (_) => GoalProvider()),
      ChangeNotifierProvider<BudgetProvider>(create: (_) => BudgetProvider()),
      ChangeNotifierProvider<FamilyProvider>(create: (_) => FamilyProvider()),
      ChangeNotifierProvider<BookModeProvider>(create: (_) => BookModeProvider()),
      ChangeNotifierProvider<NotificationProvider>(create: (_) => NotificationProvider()),
    ],
    child: MaterialApp(
      locale: _l.locale,
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      supportedLocales: const [Locale('en'), Locale('my')],
      home: Builder(
        builder: (context) => Scaffold(
          body: Center(child: TextButton(onPressed: () => open(context), child: const Text('open'))),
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

Future<void> _tap(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.pump();
  await tester.tap(finder);
  await _settle(tester);
}

Future<void> _choose(WidgetTester tester, Key field, String id) async {
  await _tap(tester, find.byKey(field));
  await _tap(tester, find.byKey(AccountPickerField.choiceKey(id)));
}

Finder _inSheet(Finder finder) => find.descendant(of: find.byType(BottomSheet), matching: finder);
Finder _inBar(String text) => find.descendant(of: find.byType(AppBar), matching: find.text(text));

/// One amount field: how its form opens with all the rest filled in, the field,
/// its Save, and the amount that Save sent (null: none).
class _Field {
  const _Field({required this.open, required this.field, required this.save, required this.sent});
  final Future<void> Function(WidgetTester tester) open;
  final Finder Function() field;
  final Finder Function() save;
  final Object? Function() sent;
}

Object? _body(String name) => _sent.isEmpty ? null : _sent.last[name];

/// A cap is sent with its budget: what the form shows once its sheet closed.
Object? _cap() =>
    find.byType(BottomSheet).evaluate().isEmpty && find.textContaining('Ks12,500').evaluate().isNotEmpty ? 12500 : null;

final _capField = _inSheet(find.byType(TextField));
final _capSave = _inSheet(find.byType(FilledButton));

Future<void> _openGoal(WidgetTester tester) =>
    _openPage(tester, GoalDetailScreen(goal: Goal.fromJson(_goalJson())));

final Map<String, _Field> _fields = {
  "a new account's opening balance": _Field(
    open: (tester) async {
      await _open(tester, (context) => AccountEditSheet.show(context));
      await tester.enterText(find.byType(TextField).first, 'New');
    },
    field: () => find.byType(TextField).last,
    save: () => find.byType(FilledButton),
    sent: () => _body('opening_balance'),
  ),
  "an account's opening balance": _Field(
    open: (tester) =>
        _open(tester, (context) => AccountEditSheet.show(context, account: Account.fromJson(_acct('a', 'Cash')))),
    field: () => find.byType(TextField).last,
    save: () => find.byType(FilledButton),
    sent: () => _body('opening_balance'),
  ),
  'the real balance': _Field(
    open: (tester) async {
      await _openPage(tester, const AccountsScreen());
      await _tap(tester, find.byIcon(Icons.more_vert).first);
      await _tap(tester, find.text(_l.accountSetBalance));
    },
    field: () => find.byType(TextField),
    save: () => find.text(_l.save),
    sent: () => _body('balance'),
  ),
  'a move': _Field(
    open: (tester) async {
      await _openPage(tester, const MoveMoneyScreen());
      await _choose(tester, MoveMoneyScreen.fromKey, 'a');
      await _choose(tester, MoveMoneyScreen.toKey, 'b');
    },
    field: () => find.byKey(MoveMoneyScreen.amountKey),
    save: () => find.byKey(MoveMoneyScreen.submitKey),
    sent: () => _body('amount'),
  ),
  "a new goal's target": _Field(
    open: (tester) async {
      await _openPage(tester, AddGoalScreen());
      await tester.enterText(find.byType(TextFormField).at(0), 'Bike');
    },
    field: () => find.byType(TextFormField).at(1),
    save: () => _inBar(_l.createGoal),
    sent: () => _body('target_amount'),
  ),
  "a new goal's first amount": _Field(
    open: (tester) async {
      await _openPage(tester, AddGoalScreen());
      await tester.enterText(find.byType(TextFormField).at(0), 'Bike');
      await tester.enterText(find.byType(TextFormField).at(1), '500000');
    },
    field: () => find.byType(TextFormField).at(2),
    save: () => _inBar(_l.createGoal),
    sent: () => _body('initial_contribution'),
  ),
  "a goal's changed target": _Field(
    open: (tester) async {
      await _openGoal(tester);
      await _tap(tester, find.byIcon(Icons.edit_rounded));
    },
    field: () => _inSheet(find.byType(TextField)).last,
    save: () => _inSheet(find.widgetWithText(ElevatedButton, _l.save)),
    sent: () => _body('target_amount'),
  ),
  'money for a goal': _Field(
    open: (tester) async {
      await _openGoal(tester);
      await _tap(tester, find.text(_l.manageFunds));
    },
    field: () => _inSheet(find.byType(TextField)),
    save: () => _inSheet(find.widgetWithText(ElevatedButton, _l.add)),
    sent: () => _body('amount'),
  ),
  "a new budget's cap": _Field(
    open: (tester) async {
      await _openPage(tester, CreateBudgetScreen());
      await _tap(tester, find.text(_l.add));
      await _tap(tester, _inSheet(find.text('Food')));
    },
    field: () => _capField,
    save: () => _capSave,
    sent: _cap,
  ),
  "a budget's changed cap": _Field(
    open: (tester) async {
      await _openPage(
        tester,
        EditBudgetScreen(
          budget: _budget(500),
          categoriesLoader: (_) async => [Category(mainCategory: 'Food', subCategories: const [])],
        ),
      );
      await _tap(tester, find.byIcon(Icons.edit_rounded).last);
    },
    field: () => _capField,
    save: () => _capSave,
    sent: _cap,
  ),
};

/// As somebody does it, key by key.
Future<void> _type(WidgetTester tester, Finder field, String text) async {
  await tester.ensureVisible(field);
  await tester.showKeyboard(field);
  await tester.enterText(field, '');
  final box = tester.widget<EditableText>(find.descendant(of: field, matching: find.byType(EditableText)));
  for (final char in text.split('')) {
    tester.testTextInput.enterText(box.controller.text + char);
    await tester.pump();
  }
}

void _size(WidgetTester tester, Size size, [double text = 1]) {
  tester.view.physicalSize = size * 3;
  tester.view.devicePixelRatio = 3;
  tester.platformDispatcher.textScaleFactorTestValue = text;
  addTearDown(tester.view.reset);
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
}

void main() {
  setUp(() {
    PlatformInfo.isWeb = true;
    SharedPreferences.setMockInitialValues({'access_token': 'tok'});
    _sent.clear();
    _opening = 1000;
    _target = 500000;
    _held = 100000;
    _l = _en;
    ApiService.httpClientOverride = MockClient(_serve);
  });
  tearDown(() {
    PlatformInfo.isWeb = kIsWeb;
    ApiService.httpClientOverride = null;
  });

  group('readTypedAmount', () {
    double? value(String text, {Currency currency = Currency.usd, bool zero = false, bool minus = false}) =>
        readTypedAmount(text, currency, _en, zero: zero, minus: minus).value;
    String? problem(String text, {Currency currency = Currency.usd, bool zero = false, bool minus = false}) {
      final read = readTypedAmount(text, currency, _en, zero: zero, minus: minus);
      expect(read.value == null, read.problem != null, reason: 'one or the other: $text');
      return read.problem;
    }

    test('reads as the other forms do', () {
      expect(value('12,500'), 12500);
      expect(value(' 1,500.50 '), 1500.5);
      expect(value('12,50'), 12.5, reason: 'a decimal comma, never 1250');
      expect(problem('1,5000'), _en.amountAmbiguousFormat);
      expect(problem('12.345'), _en.pleaseEnterAValidAmount);
      expect(problem(''), _en.pleaseEnterAValidAmount);
    });

    test("no more decimals than the currency has, but for the amount that is stored already", () {
      expect(problem('12,50', currency: Currency.mmk), _en.amountTooManyDecimals('MMK'));
      expect(problem('12.5', currency: Currency.mmk), _en.amountTooManyDecimals('MMK'));
      expect(value('12.00', currency: Currency.mmk), 12);
      expect(readTypedAmount('1000.5', Currency.mmk, _en, stored: 1000.5).value, 1000.5);
      expect(readTypedAmount('1000.7', Currency.mmk, _en, stored: 1000.5).value, isNull);
      const three = Currency(code: 'xts', symbol: 'X', name: 'Three', decimals: 3);
      expect(value('1.555', currency: three), 1.555);
      expect(value('1,555', currency: three), 1555);
      expect(problem('1.5555', currency: three), _en.pleaseEnterAValidAmount);
      expect(readTypedAmount('12.5', null, _en).value, 12.5, reason: 'the currency is not known yet');
    });

    test('nothing and less than nothing only where they make sense', () {
      expect(problem('0'), _en.pleaseEnterAValidAmount);
      expect(value('0', zero: true), 0);
      expect(problem('-20'), _en.pleaseEnterAValidAmount);
      expect(value('-20', minus: true), -20);
      expect(value('-1,500.50', minus: true), -1500.5);
      expect(value('-0', zero: true, minus: true)!.isNegative, isFalse);
      expect(problem('--20', minus: true), _en.pleaseEnterAValidAmount);
      expect(problem('2-0', minus: true), _en.pleaseEnterAValidAmount);
      expect(problem('-1,5000', minus: true), _en.amountAmbiguousFormat);
    });
  });

  for (final MapEntry(key: name, value: field) in _fields.entries) {
    group(name, () {
      testWidgets('Myanmar digits and grouping commas are taken', (tester) async {
        _size(tester, const Size(390, 1500));
        await field.open(tester);
        await _type(tester, field.field(), _grouped);
        await _tap(tester, field.save());
        expect(field.sent(), 12500);
      });

      testWidgets('what is not an amount in kyat is marked, and nothing is sent', (tester) async {
        _size(tester, const Size(390, 1500));
        await field.open(tester);
        for (final (typed, problem) in [
          ('12,50', _en.amountTooManyDecimals('MMK')),
          ('12.5', _en.amountTooManyDecimals('MMK')),
          ('1,5000', _en.amountAmbiguousFormat),
        ]) {
          await _type(tester, field.field(), typed);
          await _tap(tester, field.save());
          expect(find.text(problem), findsOneWidget, reason: typed);
          expect(_sent, isEmpty, reason: typed);
        }
      });

      // The other forms have rows that are too wide for this without it.
      final small = name == 'a move' || name.contains('balance');
      testWidgets(small ? 'the longest of it fits a small phone in Myanmar with large text' : 'the longest of it is not cut',
          (tester) async {
        _l = _my;
        small ? _size(tester, const Size(320, 640), 2) : _size(tester, const Size(500, 1500));
        await field.open(tester);
        await _type(tester, field.field(), '1,5000');
        await _tap(tester, field.save());
        final said = find.text(_my.amountAmbiguousFormat);
        expect(said, findsOneWidget);
        final text = tester.renderObject<RenderParagraph>(find.descendant(of: said, matching: find.byType(RichText)));
        expect(text.didExceedMaxLines, isFalse);
      });
    });
  }

  testWidgets('dollars keep their cents, typed with a dot or a comma', (tester) async {
    _size(tester, const Size(390, 1500));
    for (final typed in ['12.50', '12,50']) {
      _sent.clear();
      await _openPage(tester, const MoveMoneyScreen());
      await _choose(tester, MoveMoneyScreen.fromKey, 'd');
      await _choose(tester, MoveMoneyScreen.toKey, 'e');
      await _type(tester, find.byKey(MoveMoneyScreen.amountKey), typed);
      await _tap(tester, find.byKey(MoveMoneyScreen.submitKey));
      expect(_body('amount'), 12.5);
    }
  });

  testWidgets('a move that goes from dollars to kyat keeps what was typed, and says so', (tester) async {
    _size(tester, const Size(390, 1500));
    await _openPage(tester, const MoveMoneyScreen());
    await _choose(tester, MoveMoneyScreen.fromKey, 'd');
    await _type(tester, find.byKey(MoveMoneyScreen.amountKey), '12.50');
    await _choose(tester, MoveMoneyScreen.fromKey, 'a');
    await _choose(tester, MoveMoneyScreen.toKey, 'b');
    expect(find.text('12.50'), findsOneWidget);
    await _tap(tester, find.byKey(MoveMoneyScreen.submitKey));
    expect(find.text(_en.amountTooManyDecimals('MMK')), findsOneWidget);
    expect(_sent, isEmpty);
  });

  testWidgets('an account may be below zero, and at zero', (tester) async {
    _size(tester, const Size(390, 1500));
    for (final (typed, sent) in [('-1,500', -1500), ('0', 0)]) {
      for (final name in ["an account's opening balance", 'the real balance']) {
        _sent.clear();
        final field = _fields[name]!;
        await field.open(tester);
        await _type(tester, field.field(), typed);
        await _tap(tester, field.save());
        expect(field.sent(), sent, reason: '$name: $typed');
      }
    }
  });

  testWidgets('kyat with a half, stored by an older app, can be left as it is', (tester) async {
    _size(tester, const Size(390, 1500));
    _target = 1000.5;
    var field = _fields["a goal's changed target"]!;
    await field.open(tester);
    await _tap(tester, field.save());
    expect(field.sent(), 1000.5);

    // And a goal that holds one can be emptied.
    _sent.clear();
    _held = 700.5;
    field = _fields['money for a goal']!;
    await field.open(tester);
    await _tap(tester, _inSheet(find.text(_en.withdraw)).first);
    await _type(tester, field.field(), '700.5');
    await _tap(tester, _inSheet(find.widgetWithText(ElevatedButton, _en.withdraw)));
    expect((_body('amount') as num).abs(), 700.5);

    await _openPage(
      tester,
      EditBudgetScreen(
        budget: _budget(1000.5),
        categoriesLoader: (_) async => [Category(mainCategory: 'Food', subCategories: const [])],
      ),
    );
    await _tap(tester, find.byIcon(Icons.edit_rounded).last);
    await _tap(tester, _capSave);
    expect(find.byType(BottomSheet), findsNothing);
  });
}
