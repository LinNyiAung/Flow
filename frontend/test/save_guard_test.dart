import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/budget.dart';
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
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/accounts/account_edit_sheet.dart';
import 'package:frontend/screens/accounts/move_money_screen.dart';
import 'package:frontend/screens/budgets/create_budget_screen.dart';
import 'package:frontend/screens/budgets/edit_budget_screen.dart';
import 'package:frontend/screens/family/family_ui.dart';
import 'package:frontend/screens/goals/add_goal_screen.dart';
import 'package:frontend/screens/goals/goal_detail_screen.dart';
import 'package:frontend/screens/settings/change_password_screen.dart';
import 'package:frontend/screens/settings/edit_profile_screen.dart';
import 'package:frontend/screens/settings/feedback_screen.dart';
import 'package:frontend/screens/transactions/add_transaction_screen.dart';
import 'package:frontend/screens/transactions/edit_transaction_screen.dart';
import 'package:frontend/screens/transactions/image_input_screen.dart';
import 'package:frontend/screens/transactions/voice_input_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/widgets/app_bottom_sheet.dart';
import 'package:frontend/widgets/entry_form.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

final List<http.Request> _requests = [];

/// While set, the answers to this method and path wait for it.
(String, String)? _slow;
late Completer<void> _gate;
bool _refuse = false;
late ThemeData _light;

final _en = AppLocalizations(const Locale('en'));

http.Response _json(Object? body, [int status = 200]) =>
    http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json; charset=utf-8'});

Map<String, dynamic> _acct(String id, String name, String currency) => {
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

final _goalJson = {
  'id': 'g1',
  'book_id': 'u1',
  'name': 'Bike',
  'target_amount': 500,
  'current_amount': 100,
  'goal_type': 'savings',
  'status': 'active',
  'progress_percentage': 20,
  'created_at': '2026-11-10T12:00:00Z',
  'updated_at': '2026-11-10T12:00:00Z',
  'currency': 'mmk',
};

http.Response _answer(http.Request request) {
  final path = request.url.path;
  if (_refuse && request.method != 'GET') return _json({'detail': 'Not now'}, 400);
  if (path == '/api/accounts' && request.method == 'GET') {
    return _json({
      'accounts': [_acct('a', 'Cash', 'mmk'), _acct('b', 'KBZPay', 'mmk')],
      'last_used': {'mmk': 'a'},
      'family_wallet': null,
    });
  }
  if (path == '/api/accounts') return _json(_acct('n', 'New', 'mmk'));
  if (path == '/api/transactions/batch-create') return _json({'transactions': [], 'moves': []});
  if (path.startsWith('/api/transactions') && request.method != 'GET') return _json(_entryJson);
  if (path == '/api/transactions') return _json([]);
  if (path == '/api/moves') return _json({'move_id': 'mv1', 'kind': 'own_accounts'});
  if (path.startsWith('/api/categories/')) {
    return _json([
      {
        'main_category': 'Food & Daily Living',
        'sub_categories': ['Restaurants'],
      }
    ]);
  }
  if (path == '/api/dashboard/balance') {
    final one = {'currency': 'mmk', 'balance': 9000, 'available_balance': 9000};
    return _json(request.url.queryParameters.containsKey('currency') ? one : {'balances': {'mmk': one}});
  }
  if (path == '/api/feedback') return _json({});
  if (path.startsWith('/api/goals/') && path.endsWith('/history')) return _json({'items': [], 'total': 0});
  if (path.startsWith('/api/goals')) return _json(_goalJson);
  return _json({});
}

/// Holds back the answers to [method] [path] until `_gate` completes (made
/// here, inside the test, so that it completes on the test's clock).
void _hold(String method, String path) {
  _slow = (method, path);
  _gate = Completer<void>();
}

int _sent(String method, String path) =>
    _requests.where((r) => r.method == method && r.url.path == path).length;

/// The voice screen's recording pulse never ends, so no pumpAndSettle.
Future<void> _settle(WidgetTester tester) async {
  for (var i = 0; i < 10; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

Object? _result;
bool _returned = false;

/// Opens [screen] (or, with [open], whatever that opens) from a first page.
Future<void> _open(WidgetTester tester, Widget? screen,
    {Future<Object?> Function(BuildContext context)? open, AuthProvider? auth}) async {
  tester.view.physicalSize = const Size(390 * 3, 1400 * 3);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  _result = null;
  _returned = false;
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => auth ?? AuthProvider()),
      ChangeNotifierProvider<TransactionProvider>(create: (_) => TransactionProvider()),
      ChangeNotifierProvider<PlanProvider>(create: (_) => PlanProvider()),
      ChangeNotifierProvider<AccountProvider>(create: (_) => AccountProvider()),
      ChangeNotifierProvider<GoalProvider>(create: (_) => GoalProvider()),
      ChangeNotifierProvider<BudgetProvider>(create: (_) => BudgetProvider()),
      ChangeNotifierProvider<FamilyProvider>(create: (_) => FamilyProvider()),
      ChangeNotifierProvider<FeedbackProvider>(create: (_) => FeedbackProvider()),
      ChangeNotifierProvider<BookModeProvider>(create: (_) => BookModeProvider()),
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
                _result = open != null
                    ? await open(context)
                    : await Navigator.push<Object?>(context, MaterialPageRoute(builder: (_) => screen!));
                _returned = true;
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

Finder _inBar(String text) => find.descendant(of: find.byType(AppBar), matching: find.text(text));

Widget _newEntry() => AddTransactionScreen(
      categoriesLoader: (_) async => [
        Category(mainCategory: 'Food & Daily Living', subCategories: ['Restaurants']),
      ],
    );

/// Ks12 on Restaurants.
Future<void> _fillNewEntry(WidgetTester tester) async {
  await tester.tap(find.byKey(EntryFormPage.currencyKey));
  await _settle(tester);
  await tester.tap(find.byKey(AddTransactionScreen.currencyKey(Currency.mmk)));
  await _settle(tester);
  await tester.tap(find.byKey(const ValueKey('category-tile-Restaurants')));
  await tester.tap(find.byKey(const ValueKey('keypad-1')));
  await tester.tap(find.byKey(const ValueKey('keypad-2')));
  await tester.pump();
}

Transaction _entry() {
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
    accountId: 'a',
  );
}

final _read = ExtractedTransactionData(
  type: TransactionType.outflow,
  mainCategory: 'Food & Daily Living',
  subCategory: 'Restaurants',
  date: DateTime(2026, 11, 10),
  amount: 12,
  currency: Currency.mmk,
  confidence: 0.9,
);

Budget _budget() => Budget(
      id: 'b1',
      bookId: 'u1',
      name: 'November',
      period: BudgetPeriod.monthly,
      startDate: DateTime(2026, 11, 1),
      endDate: DateTime(2026, 11, 30),
      categoryBudgets: [
        CategoryBudget(mainCategory: 'Food', allocatedAmount: 500, spentAmount: 0, percentageUsed: 0, isExceeded: false),
      ],
      totalBudget: 500,
      totalSpent: 0,
      remainingBudget: 500,
      percentageUsed: 0,
      status: BudgetStatus.active,
      isActive: true,
      createdAt: DateTime(2026, 11, 1),
      updatedAt: DateTime(2026, 11, 1),
      currency: Currency.mmk,
    );

/// A bare form: Save runs [save]; "sheet" and "page" open one on top.
class _Form extends StatefulWidget {
  const _Form(this.save);

  final Future<void> Function(_FormState form) save;

  @override
  State<_Form> createState() => _FormState();
}

class _FormState extends State<_Form> with SaveGuard {
  @override
  Widget build(BuildContext context) => FormGuard(
        saving: isSaving,
        child: Scaffold(
          body: Column(children: [
            const Text('the form'),
            TextButton(onPressed: () => guardSave(() => widget.save(this)), child: const Text('save')),
            TextButton(
              onPressed: () => showModalBottomSheet<void>(context: context, builder: (_) => const Text('the sheet')),
              child: const Text('sheet'),
            ),
            TextButton(
              onPressed: () =>
                  Navigator.push(context, MaterialPageRoute<void>(builder: (_) => const Scaffold(body: Text('the page')))),
              child: const Text('page'),
            ),
            Text(isSaving ? 'busy' : 'free'),
          ]),
        ),
      );
}

/// The account calls of the settings forms: each waits for [gate].
class _Auth extends AuthProvider {
  final gate = Completer<void>();
  int calls = 0;

  Future<bool> _answer() async {
    calls++;
    await gate.future;
    return true;
  }

  @override
  Future<bool> changePassword(
          {required String currentPassword, required String newPassword, required String confirmPassword}) =>
      _answer();

  @override
  Future<bool> updateProfile({required String name}) => _answer();

  /// Refused.
  @override
  Future<bool> deleteAccount({required String password}) async => !await _answer();
}

/// The ways to put a sheet away by touch: a quick swipe and a slow drag, on its
/// content and on its handle, and a tap above it.
Future<void> _putAway(WidgetTester tester) async {
  final top = tester.getTopLeft(find.byType(BottomSheet)) + Offset(tester.getSize(find.byType(BottomSheet)).width / 2, 0);
  for (final from in [top + const Offset(0, 24), top + const Offset(0, 70)]) {
    await tester.flingFrom(from, const Offset(0, 500), 2000);
    await _settle(tester);
    if (find.byType(BottomSheet).evaluate().isEmpty) return;
    await tester.timedDragFrom(from, const Offset(0, 900), const Duration(seconds: 2));
    await _settle(tester);
    if (find.byType(BottomSheet).evaluate().isEmpty) return;
  }
  await tester.tapAt(const Offset(195, 10));
  await _settle(tester);
}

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
    _slow = null;
    _refuse = false;
    ApiService.bookMode = BookMode.personal;
    ApiService.httpClientOverride = MockClient((request) async {
      _requests.add(request);
      if (_slow == (request.method, request.url.path)) await _gate.future;
      return _answer(request);
    });
  });

  tearDown(() {
    ApiService.httpClientOverride = null;
    ApiService.bookMode = BookMode.personal;
  });

  group('the shared guard', () {
    testWidgets('two taps in one frame save once, and the lock is released when the save ends', (tester) async {
      var saves = 0;
      final answer = Completer<void>();
      await _open(tester, _Form((_) {
        saves++;
        return answer.future;
      }));
      await tester.tap(find.text('save'));
      await tester.tap(find.text('save'));
      await _settle(tester);
      expect(saves, 1);
      expect(find.text('busy'), findsOneWidget);
      answer.complete();
      await _settle(tester);
      expect(find.text('free'), findsOneWidget);
      await tester.tap(find.text('save'));
      await _settle(tester);
      expect(saves, 2);
    });

    testWidgets('while it saves nothing opens and back does nothing', (tester) async {
      final answer = Completer<void>();
      await _open(tester, _Form((_) => answer.future));
      await tester.tap(find.text('save'));
      await tester.pump();
      await tester.tap(find.text('sheet'), warnIfMissed: false);
      await tester.binding.handlePopRoute();
      await _settle(tester);
      expect(find.text('the sheet'), findsNothing);
      expect(find.text('the form'), findsOneWidget);
      answer.complete();
      await _settle(tester);
      await tester.binding.handlePopRoute();
      await _settle(tester);
      expect(find.text('the form'), findsNothing);
    });

    testWidgets('a sheet opened in the same tap as Save goes with the form, which returns its result', (tester) async {
      final answer = Completer<void>();
      await _open(tester, _Form((form) async {
        await answer.future;
        form.closeForm('saved');
      }));
      await tester.tap(find.text('save'));
      await tester.tap(find.text('sheet'));
      await _settle(tester);
      expect(find.text('the sheet'), findsOneWidget);
      answer.complete();
      await _settle(tester);
      expect(find.text('the sheet'), findsNothing);
      expect(find.text('the form'), findsNothing);
      expect(find.text('open'), findsOneWidget);
      expect(_result, 'saved');
    });

    testWidgets('a page opened on top stays; only the form goes', (tester) async {
      final answer = Completer<void>();
      await _open(tester, _Form((form) async {
        await answer.future;
        form.closeForm('saved');
      }));
      await tester.tap(find.text('save'));
      await tester.tap(find.text('page'));
      await _settle(tester);
      answer.complete();
      await _settle(tester);
      expect(find.text('the page'), findsOneWidget);
      expect(_result, 'saved');
      await tester.binding.handlePopRoute();
      await _settle(tester);
      expect(find.text('open'), findsOneWidget);
    });

    testWidgets('Save does nothing under a sheet that is already opening', (tester) async {
      var saves = 0;
      await _open(tester, _Form((_) async => saves++));
      await tester.tap(find.text('sheet'));
      await tester.tap(find.text('save'));
      await _settle(tester);
      expect(saves, 0);
    });
  });

  group('a form in a sheet', () {
    Future<void> openSheet(WidgetTester tester, Future<void> Function(_FormState form) save) => _open(tester, null,
        open: (context) => showAppBottomSheet<Object?>(
              context: context,
              builder: (_) => SizedBox(height: 400, child: _Form(save)),
            ));

    testWidgets('cannot be put away while it saves, and can again after a refusal', (tester) async {
      final answer = Completer<void>();
      await openSheet(tester, (_) => answer.future);
      await tester.tap(find.text('save'));
      await tester.pump();
      await _putAway(tester);
      expect(find.text('the form'), findsOneWidget);
      expect(find.text('busy'), findsOneWidget);

      answer.complete();
      await _settle(tester);
      expect(find.text('free'), findsOneWidget);
      await _putAway(tester);
      expect(find.text('the form'), findsNothing);
      expect(_returned, isTrue);
    });

    testWidgets('a question the save asks can be answered', (tester) async {
      await openSheet(tester, (form) async {
        final yes = await showDialog<bool>(
          context: form.context,
          builder: (context) => TextButton(onPressed: () => Navigator.pop(context, true), child: const Text('yes')),
        );
        form.closeForm(yes);
      });
      await tester.tap(find.text('save'));
      await _settle(tester);
      await tester.tap(find.text('yes'));
      await _settle(tester);
      expect(find.text('the form'), findsNothing);
      expect(_result, isTrue);
    });

    testWidgets('the account sheet shows a refusal, whatever was tried meanwhile', (tester) async {
      _hold('POST', '/api/accounts');
      _refuse = true;
      await _open(tester, null, open: (context) async {
        await AccountEditSheet.show(context);
        return null;
      });
      await tester.enterText(find.byType(TextField).first, 'New');
      await tester.tap(find.widgetWithText(FilledButton, _en.save));
      await tester.pump();
      await _putAway(tester);
      _gate.complete();
      await _settle(tester);
      expect(find.text('Not now'), findsOneWidget);
      expect(find.text('New'), findsOneWidget);
    });
  });

  group('Manage funds', () {
    const contribute = '/api/goals/g1/contribute';
    final manage = find.ancestor(of: find.text(_en.manageFunds), matching: find.byWidgetPredicate((w) => w is ElevatedButton));
    final add = find.widgetWithText(ElevatedButton, _en.add);

    Future<void> openFunds(WidgetTester tester, String amount) async {
      await tester.tap(manage);
      await _settle(tester);
      await tester.enterText(find.byType(TextField), amount);
    }

    /// Closes the sheet as a screen reader does, through its handle: the one
    /// way that needs no touch on it.
    Future<void> closeByHandle(WidgetTester tester) async {
      final handle = find.descendant(
          of: find.byType(BottomSheet),
          matching: find.byWidgetPredicate((w) => w is Semantics && w.properties.label == 'Dismiss'));
      tester.widget<Semantics>(handle).properties.onTap!();
      await _settle(tester);
      expect(find.byType(TextField), findsNothing);
    }

    testWidgets('while one is sent another cannot be, also when its sheet is gone', (tester) async {
      _hold('POST', contribute);
      await _open(tester, GoalDetailScreen(goal: Goal.fromJson(_goalJson)));
      await openFunds(tester, '50');
      await tester.tap(add);
      await tester.pump();
      await closeByHandle(tester);

      await tester.tap(manage);
      await _settle(tester);
      if (find.byType(TextField).evaluate().isNotEmpty) {
        await tester.enterText(find.byType(TextField), '50');
        await tester.tap(add);
        await _settle(tester);
      }
      expect(_sent('POST', contribute), 1);
      expect(find.byType(TextField), findsNothing);

      _gate.complete();
      await _settle(tester);
      expect(find.text(_en.fundsAddedSuccessfully), findsOneWidget);
      await openFunds(tester, '70');
      expect(find.text('70'), findsOneWidget);
    });

    testWidgets('a refusal keeps the sheet and the amount, says why in it, and can be sent again', (tester) async {
      _refuse = true;
      await _open(tester, GoalDetailScreen(goal: Goal.fromJson(_goalJson)));
      await openFunds(tester, '50');
      await tester.tap(add);
      await _settle(tester);
      expect(find.descendant(of: find.byType(BottomSheet), matching: find.text('Not now')), findsOneWidget);
      expect(find.byType(SnackBar), findsNothing);
      expect(find.text('50'), findsOneWidget);

      _refuse = false;
      await tester.tap(add);
      await _settle(tester);
      expect(_sent('POST', contribute), 2);
      expect(find.byType(BottomSheet), findsNothing);
    });

    testWidgets('a refusal after the sheet is gone is said on the screen', (tester) async {
      _hold('POST', contribute);
      _refuse = true;
      await _open(tester, GoalDetailScreen(goal: Goal.fromJson(_goalJson)));
      await openFunds(tester, '50');
      await tester.tap(add);
      await tester.pump();
      await closeByHandle(tester);
      _gate.complete();
      await _settle(tester);
      expect(find.widgetWithText(SnackBar, 'Not now'), findsOneWidget);
      expect(tester.widget<ElevatedButton>(manage).enabled, isTrue);
    });
  });

  group('the category sheet of a budget', () {
    final screens = {
      'create': () => CreateBudgetScreen(),
      'edit': () => EditBudgetScreen(
            budget: _budget(),
            categoriesLoader: (_) async => [
              Category(mainCategory: 'Food & Daily Living', subCategories: ['Restaurants']),
            ],
          ),
    };
    final sheet = find.byType(BottomSheet);
    Finder inSheet(String text) => find.descendant(of: sheet, matching: find.text(text));

    Future<void> save(WidgetTester tester) async {
      await tester.tap(find.descendant(of: sheet, matching: find.widgetWithText(FilledButton, _en.save)));
      await _settle(tester);
    }

    Future<void> add(WidgetTester tester, String amount) async {
      await tester.ensureVisible(find.text(_en.add));
      await tester.tap(find.text(_en.add));
      await _settle(tester);
      await tester.tap(inSheet('Food & Daily Living'));
      await tester.pump();
      await tester.enterText(find.descendant(of: sheet, matching: find.byType(TextField)), amount);
      await save(tester);
    }

    for (final MapEntry(key: name, value: screen) in screens.entries) {
      testWidgets('$name: the amount of a line can be changed on its own', (tester) async {
        await _open(tester, screen());
        await add(tester, '500');
        expect(sheet, findsNothing);
        final edit = find.byTooltip(_en.editNamed('Food & Daily Living'));
        await tester.ensureVisible(edit);
        await tester.tap(edit);
        await _settle(tester);
        await tester.enterText(find.descendant(of: sheet, matching: find.byType(TextField)), '700');
        await save(tester);
        expect(sheet, findsNothing);
        expect(find.text(formatMoney(700, Currency.mmk)), findsWidgets);
      });

      testWidgets('$name: what is wrong is said in the sheet', (tester) async {
        await _open(tester, screen());
        await add(tester, '500');
        await add(tester, '600');
        expect(inSheet(_en.categoryAlreadyExists), findsOneWidget);
        // Another choice takes the message away.
        await tester.tap(inSheet('Restaurants'));
        await tester.pump();
        expect(inSheet(_en.categoryAlreadyExists), findsNothing);
        await tester.binding.handlePopRoute();
        await _settle(tester);

        await tester.tap(find.text(_en.add));
        await _settle(tester);
        await save(tester);
        expect(inSheet(_en.validationMainCategoryRequired), findsOneWidget);
        expect(inSheet(_en.enterAmount), findsOneWidget);
        expect(find.byType(SnackBar), findsNothing);
      });
    }
  });

  testWidgets('the close arrow asks the route first', (tester) async {
    for (final screen in [
      CreateBudgetScreen(),
      EditBudgetScreen(budget: _budget(), categoriesLoader: (_) async => []),
      AddGoalScreen(),
    ]) {
      await _open(tester, PopScope(canPop: false, child: screen));
      await tester.tap(find.byTooltip(_en.close));
      await _settle(tester);
      expect(find.byType(screen.runtimeType), findsOneWidget, reason: '${screen.runtimeType}');
      await tester.pumpWidget(const SizedBox());
    }
  });

  group('New entry', () {
    testWidgets('a second tap while the accounts are read stores one entry', (tester) async {
      _hold('GET', '/api/accounts');
      await _open(tester, _newEntry());
      await _fillNewEntry(tester);
      final save = tester.getCenter(find.byKey(EntryFormPage.saveKey));
      for (var i = 0; i < 2; i++) {
        await tester.tapAt(save);
        await tester.pump(const Duration(milliseconds: 80));
      }
      _gate.complete();
      await _settle(tester);
      expect(_sent('POST', '/api/transactions'), 1);
      expect(_result, isTrue);
    });

    testWidgets('two taps in one frame store one entry', (tester) async {
      await _open(tester, _newEntry());
      await _fillNewEntry(tester);
      await tester.tap(find.byKey(EntryFormPage.saveKey));
      await tester.tap(find.byKey(EntryFormPage.saveKey));
      await _settle(tester);
      expect(_sent('POST', '/api/transactions'), 1);
    });

    testWidgets('a slow save: no sheet opens, back stays, then the form closes with its result', (tester) async {
      _hold('POST', '/api/transactions');
      await _open(tester, _newEntry());
      await _fillNewEntry(tester);
      await tester.tap(find.byKey(EntryFormPage.saveKey));
      await tester.pump(const Duration(milliseconds: 100));
      await tester.tap(find.byKey(EntryFormPage.moreKey), warnIfMissed: false);
      await tester.tap(find.byIcon(Icons.close_rounded), warnIfMissed: false);
      await tester.binding.handlePopRoute();
      await _settle(tester);
      expect(find.text(_en.pickCategoryTitle), findsNothing);
      expect(find.byType(AddTransactionScreen), findsOneWidget);
      _gate.complete();
      await _settle(tester);
      expect(find.byType(AddTransactionScreen), findsNothing);
      expect(_result, isTrue);
    });

    testWidgets('a category sheet opened with the same tap does not stay behind', (tester) async {
      _hold('POST', '/api/transactions');
      await _open(tester, _newEntry());
      await _fillNewEntry(tester);
      await tester.tap(find.byKey(EntryFormPage.saveKey));
      await tester.tap(find.byKey(EntryFormPage.moreKey));
      await _settle(tester);
      expect(find.text(_en.pickCategoryTitle), findsOneWidget);
      _gate.complete();
      await _settle(tester);
      expect(find.text(_en.pickCategoryTitle), findsNothing);
      expect(find.byType(AddTransactionScreen), findsNothing);
      expect(_result, isTrue);
    });

    testWidgets('a cancelled account choice hands Save back', (tester) async {
      await _open(tester, _newEntry());
      await _fillNewEntry(tester);
      await tester.tap(find.byKey(EntryFormPage.currencyKey));
      await _settle(tester);
      await tester.tap(find.byKey(AddTransactionScreen.currencyKey(Currency.thb)));
      await _settle(tester);
      for (var i = 0; i < 2; i++) {
        await tester.tap(find.byKey(EntryFormPage.saveKey));
        await _settle(tester);
        expect(find.text(_en.accountName), findsOneWidget, reason: 'Add an account, try ${i + 1}');
        await tester.binding.handlePopRoute();
        await _settle(tester);
        expect(find.text(_en.accountName), findsNothing);
      }
      expect(_sent('POST', '/api/transactions'), 0);
    });

    testWidgets('a refused save says why and can be sent again', (tester) async {
      _refuse = true;
      await _open(tester, _newEntry());
      await _fillNewEntry(tester);
      await tester.tap(find.byKey(EntryFormPage.saveKey));
      await _settle(tester);
      expect(find.byType(AddTransactionScreen), findsOneWidget);
      _refuse = false;
      await tester.tap(find.byKey(EntryFormPage.saveKey));
      await _settle(tester);
      expect(_sent('POST', '/api/transactions'), 2);
      expect(_result, isTrue);
    });
  });

  group('leaving with something unsaved', () {
    Future<void> back(WidgetTester tester, {required bool arrow}) async {
      if (arrow) {
        await tester.tap(find.descendant(of: find.byType(AppBar), matching: find.byType(IconButton)).first);
      } else {
        await tester.binding.handlePopRoute();
      }
      await _settle(tester);
    }

    Future<void> key(WidgetTester tester, String label) async {
      final finder = label == '⌫' ? find.byIcon(Icons.backspace_rounded) : find.text(label);
      await tester.ensureVisible(finder.last);
      await tester.tap(finder.last);
      await tester.pump();
    }

    for (final arrow in [true, false]) {
      final way = arrow ? 'the arrow' : 'system back';
      testWidgets('Edit entry, $way: asks; Keep editing stays with the change, Discard leaves', (tester) async {
        await _open(tester, EditTransactionScreen(transaction: _entry()));
        await key(tester, '5');
        expect(find.text('125'), findsOneWidget);
        await back(tester, arrow: arrow);
        expect(find.text(_en.discardChanges), findsOneWidget);
        await tester.tap(find.text(_en.keepEditing));
        await _settle(tester);
        expect(find.text('125'), findsOneWidget);
        await back(tester, arrow: arrow);
        await tester.tap(find.text(_en.discard));
        await _settle(tester);
        expect(find.byType(EditTransactionScreen), findsNothing);
        expect(_returned, isTrue);
        expect(_result, isNull);
        expect(_requests.where((r) => r.method == 'PUT'), isEmpty);
      });

      testWidgets('Edit entry, $way: nothing changed, or changed back: no question', (tester) async {
        for (final touched in [false, true]) {
          await _open(tester, EditTransactionScreen(transaction: _entry()));
          if (touched) {
            await key(tester, '5');
            await key(tester, '⌫');
          }
          await back(tester, arrow: arrow);
          expect(find.text(_en.discardChanges), findsNothing);
          expect(find.byType(EditTransactionScreen), findsNothing);
          await tester.pumpWidget(const SizedBox());
        }
      });
    }

    testWidgets('Edit entry: another account or note counts too', (tester) async {
      await _open(tester, EditTransactionScreen(transaction: _entry()));
      await tester.tap(find.byKey(AccountPickerField.fieldKey));
      await _settle(tester);
      await tester.tap(find.byKey(AccountPickerField.choiceKey('b')));
      await _settle(tester);
      await back(tester, arrow: true);
      expect(find.text(_en.discardChanges), findsOneWidget);
      await tester.pumpWidget(const SizedBox());

      await _open(tester, EditTransactionScreen(transaction: _entry()));
      await tester.tap(find.byIcon(Icons.notes_rounded));
      await _settle(tester);
      await tester.enterText(find.byType(TextField), 'Lunch');
      await tester.tap(find.widgetWithText(FilledButton, _en.doneLabel));
      await _settle(tester);
      await back(tester, arrow: true);
      expect(find.text(_en.discardChanges), findsOneWidget);
    });

    testWidgets('New entry: an amount or a category asks; an untouched form does not', (tester) async {
      for (final (label, asks) in [(null, false), ('keypad-7', true), ('category-tile-Restaurants', true)]) {
        await _open(tester, _newEntry());
        if (label != null) await tester.tap(find.byKey(ValueKey(label)));
        await tester.pumpAndSettle();
        await back(tester, arrow: label == 'keypad-7');
        expect(find.text(_en.discardChanges), asks ? findsOneWidget : findsNothing, reason: '$label');
        expect(find.byType(AddTransactionScreen), asks ? findsOneWidget : findsNothing, reason: '$label');
        await tester.pumpWidget(const SizedBox());
      }
    });

    testWidgets('a read entry opened to correct asks only once it was changed', (tester) async {
      for (final changed in [false, true]) {
        await _open(tester, AddTransactionScreen(categoriesLoader: (_) async => [], draft: _read));
        if (changed) await key(tester, '5');
        await back(tester, arrow: true);
        expect(find.text(_en.discardChanges), changed ? findsOneWidget : findsNothing);
        await tester.pumpWidget(const SizedBox());
      }
    });
  });

  group('the other forms: two taps in one frame make one request, and the form closes', () {
    Future<void> twice(WidgetTester tester, Finder save, String method, String path) async {
      await tester.ensureVisible(save);
      await tester.pump();
      await tester.tap(save);
      await tester.tap(save);
      await _settle(tester);
      expect(_sent(method, path), 1);
      expect(_returned, isTrue, reason: 'the form closed');
      expect(find.text('open'), findsOneWidget, reason: 'and nothing under it did');
    }

    testWidgets('Edit entry', (tester) async {
      await _open(tester, EditTransactionScreen(transaction: _entry()));
      await twice(tester, find.byKey(EntryFormPage.saveKey), 'PUT', '/api/transactions/t1');
      expect(_result, isTrue);
    });

    testWidgets('receipt review', (tester) async {
      await _open(tester, ImageInputScreen(initialExtraction: _read));
      await twice(tester, find.byType(FilledButton).last, 'POST', '/api/transactions');
      expect(_result, isTrue);
    });

    testWidgets('voice review', (tester) async {
      await _open(tester,
          VoiceInputScreen(initialExtraction: MultipleExtractedTransactions(transactions: [_read], totalCount: 1, overallConfidence: 0.9)));
      await twice(tester, find.byType(FilledButton).last, 'POST', '/api/transactions/batch-create');
      expect(_result, isTrue);
    });

    testWidgets('Move money', (tester) async {
      await _open(tester, const MoveMoneyScreen());
      for (final (field, id) in [(MoveMoneyScreen.fromKey, 'a'), (MoveMoneyScreen.toKey, 'b')]) {
        await tester.tap(find.byKey(field));
        await _settle(tester);
        await tester.tap(find.byKey(AccountPickerField.choiceKey(id)));
        await _settle(tester);
      }
      await tester.enterText(find.byKey(MoveMoneyScreen.amountKey), '500');
      await twice(tester, find.byKey(MoveMoneyScreen.submitKey), 'POST', '/api/moves');
      expect(_result, isTrue);
    });

    testWidgets('new goal', (tester) async {
      await _open(tester, AddGoalScreen());
      await tester.enterText(find.byType(TextFormField).at(0), 'Bike');
      await tester.enterText(find.byType(TextFormField).at(1), '500');
      await twice(tester, _inBar(_en.createGoal), 'POST', '/api/goals');
      expect(_result, isTrue);
    });

    testWidgets('edit budget', (tester) async {
      await _open(tester, EditBudgetScreen(budget: _budget(), categoriesLoader: (_) async => []));
      await tester.tap(_inBar(_en.save));
      await tester.tap(_inBar(_en.save));
      await _settle(tester);
      expect(_requests.where((r) => r.method == 'PUT').length, 1);
    });

    testWidgets('the account sheet', (tester) async {
      await _open(tester, null, open: (context) async {
        await AccountEditSheet.show(context);
        return null;
      });
      await tester.enterText(find.byType(TextField).first, 'New');
      await twice(tester, find.widgetWithText(FilledButton, _en.save), 'POST', '/api/accounts');
    });

    testWidgets('a family name', (tester) async {
      final names = <String>[];
      await _open(tester, null,
          open: (context) => showModalBottomSheet<Object?>(
                context: context,
                builder: (_) => FamilyNameSheet(
                  title: 'Rename',
                  label: 'Name',
                  fieldKey: const ValueKey('f'),
                  saveKey: const ValueKey('s'),
                  onSave: (name, _) async {
                    names.add(name);
                    return null;
                  },
                ),
              ));
      await tester.enterText(find.byKey(const ValueKey('f')), 'Aung');
      await tester.pump();
      await tester.tap(find.byKey(const ValueKey('s')));
      await tester.tap(find.byKey(const ValueKey('s')));
      await _settle(tester);
      expect(names, ['Aung']);
      expect(_returned, isTrue);
      expect(find.text('open'), findsOneWidget);
    });

    testWidgets('feedback', (tester) async {
      await _open(tester, FeedbackScreen());
      await tester.tap(find.byIcon(Icons.star_border_rounded).last);
      await tester.enterText(find.byType(TextFormField), 'It works very well');
      await twice(tester, find.widgetWithText(FilledButton, _en.submitFeedback), 'POST', '/api/feedback');
      expect(find.text(_en.feedbackSubmittedSuccess), findsOneWidget);
    });

    for (final (name, screen, save, values) in [
      ('change password', () => ChangePasswordScreen(), _en.changePassword, ['old-pass', 'new-pass', 'new-pass']),
      ('edit profile', () => EditProfileScreen(), _en.saveChanges, ['Aung']),
    ]) {
      testWidgets('$name, which cannot be left while it sends', (tester) async {
        final auth = _Auth();
        await _open(tester, screen(), auth: auth);
        for (final (i, value) in values.indexed) {
          await tester.enterText(find.byType(TextFormField).at(i), value);
          await tester.pump();
        }
        final button = find.widgetWithText(FilledButton, save);
        await tester.ensureVisible(button);
        await tester.pump();
        await tester.tap(button);
        await tester.tap(button);
        await tester.pump();
        expect(auth.calls, 1);
        await tester.binding.handlePopRoute();
        await _settle(tester);
        expect(find.text(_en.discardChanges), findsNothing);
        expect(_returned, isFalse);
        auth.gate.complete();
        await _settle(tester);
        expect(tester.takeException(), isNull);
        expect(_result, isTrue);
        expect(find.text('open'), findsOneWidget);
      });
    }

    testWidgets('delete account: sent after the password, nothing else meanwhile, and Save is back after a refusal',
        (tester) async {
      final auth = _Auth();
      await _open(tester, EditProfileScreen(), auth: auth);
      await tester.enterText(find.byType(TextFormField), 'Aung');
      await tester.pump();
      await tester.tap(find.text(_en.deleteAccount));
      await _settle(tester);
      await tester.enterText(find.descendant(of: find.byType(AlertDialog), matching: find.byType(TextField)), 'secret');
      await tester.tap(find.widgetWithText(FilledButton, _en.deleteAccount));
      await _settle(tester);
      expect(auth.calls, 1);
      await tester.binding.handlePopRoute();
      await _settle(tester);
      expect(find.byType(AlertDialog), findsNothing);
      expect(_returned, isFalse);
      auth.gate.complete();
      await _settle(tester);
      expect(find.widgetWithText(SnackBar, _en.failedToDeleteAccount), findsOneWidget);
      expect(tester.widget<FilledButton>(find.widgetWithText(FilledButton, _en.saveChanges)).enabled, isTrue);
    });

    testWidgets('goal funds: the sheet closes, the goal stays, also when it was swiped meanwhile', (tester) async {
      for (final swiped in [false, true]) {
        _requests.clear();
        _hold('POST', '/api/goals/g1/contribute');
        await _open(tester, GoalDetailScreen(goal: Goal.fromJson(_goalJson)));
        await tester.tap(find.text(_en.manageFunds));
        await _settle(tester);
        await tester.enterText(find.byType(TextField), '50');
        final add = find.widgetWithText(ElevatedButton, _en.add);
        await tester.tap(add);
        await tester.tap(add);
        await tester.pump(const Duration(milliseconds: 100));
        await tester.binding.handlePopRoute();
        await _settle(tester);
        expect(find.byType(TextField), findsOneWidget, reason: 'back does not close it while it sends');
        if (swiped) {
          await tester.fling(find.byType(TextField), const Offset(0, 600), 2000, warnIfMissed: false);
          await _settle(tester);
          expect(find.byType(TextField), findsOneWidget, reason: 'nor does a swipe');
        }
        _gate.complete();
        await _settle(tester);
        expect(_sent('POST', '/api/goals/g1/contribute'), 1);
        expect(find.byType(TextField), findsNothing);
        expect(find.byType(GoalDetailScreen), findsOneWidget);
        expect(tester.takeException(), isNull);
        await tester.pumpWidget(const SizedBox());
      }
    });
  });
}
