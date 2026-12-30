import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/budget.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/budget_provider.dart';
import 'package:frontend/providers/goal_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/accounts/account_edit_sheet.dart';
import 'package:frontend/screens/accounts/move_money_screen.dart';
import 'package:frontend/screens/budgets/budgets_screen.dart';
import 'package:frontend/screens/goals/add_goal_screen.dart';
import 'package:frontend/screens/settings/currency_settings_screen.dart';
import 'package:frontend/screens/transactions/edit_transaction_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/currency_directory.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:frontend/widgets/entry_form.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

late ThemeData _light;

final _en = AppLocalizations(const Locale('en'));

Currency _c(String code, String symbol, String name, String? nameMy, int decimals, int position,
        {bool active = true}) =>
    Currency(
        code: code, symbol: symbol, name: name, nameMy: nameMy, decimals: decimals, position: position, active: active);

List<Currency> _list({bool mmkActive = true, bool withSgd = false}) => [
      _c('mmk', 'Ks', 'Myanmar Kyat', 'မြန်မာကျပ်', 0, 1, active: mmkActive),
      _c('usd', '\$', 'US Dollar', 'အမေရိကန်ဒေါ်လာ', 2, 2),
      _c('thb', '฿', 'Thai Baht', 'ထိုင်းဘတ်', 2, 3),
      _c('xts', 'X', 'Test Coin', null, 3, 4, active: false),
      if (withSgd) _c('sgd', 'S\$', 'Singapore Dollar', null, 2, 5),
    ];

http.Response _json(Object? body, [int status = 200]) =>
    http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json; charset=utf-8'});

Map<String, dynamic> _acct(String id, String name, String currency) => {
      'id': id,
      'name': name,
      'kind': 'cash',
      'currency': currency,
      'opening_balance': 0,
      'balance': 100,
      'position': 0,
      'archived': false,
      'last_used_at': null,
    };

class _NoBalanceFetch extends TransactionProvider {
  @override
  Future<void> fetchBalance({Currency? currency}) async {}
}

class _NoBudgets extends BudgetProvider {
  @override
  List<Budget> get budgets => const [];
  @override
  bool get isLoading => false;
  @override
  Future<void> fetchBudgets({bool activeOnly = false, BudgetPeriod? period, Currency? currency}) async {}
  @override
  Future<void> fetchMultiCurrencySummary() async {}
}

class _FakeNotifications extends NotificationProvider {
  @override
  Future<void> fetchUnreadCount() async {}
}

Future<void> _useList(List<Currency> list) async {
  CurrencyDirectory.loader = () async => list;
  await CurrencyDirectory.refresh();
}

Future<void> _pump(WidgetTester tester, Widget home, {Locale locale = const Locale('en')}) async {
  tester.view.physicalSize = const Size(390 * 3, 1400 * 3);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => AuthProvider()),
      ChangeNotifierProvider<TransactionProvider>(create: (_) => _NoBalanceFetch()),
      ChangeNotifierProvider<GoalProvider>(create: (_) => GoalProvider()),
      ChangeNotifierProvider<BudgetProvider>(create: (_) => _NoBudgets()),
      ChangeNotifierProvider<NotificationProvider>(create: (_) => _FakeNotifications()),
      ChangeNotifierProvider<PlanProvider>(create: (_) => PlanProvider()),
      ChangeNotifierProvider<AccountProvider>(create: (_) => AccountProvider()),
      ChangeNotifierProvider<BookModeProvider>(create: (_) => BookModeProvider()),
    ],
    child: MaterialApp(
      theme: _light,
      locale: locale,
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      supportedLocales: const [Locale('en'), Locale('my')],
      home: home,
    ),
  ));
  await tester.pumpAndSettle();
}

Future<void> _tap(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.pumpAndSettle();
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

/// The round badge around the first [symbol] text, and that text.
(Finder, Finder) _badge(String symbol) {
  final circle = find.byWidgetPredicate((w) {
    final decoration = w is Container ? w.decoration : null;
    return decoration is BoxDecoration && decoration.shape == BoxShape.circle;
  });
  final text = find.descendant(of: circle, matching: find.text(symbol));
  return (find.ancestor(of: text, matching: circle), text);
}

/// [symbol] is on one line and inside its round badge, clear of its edge.
void _expectInBadge(WidgetTester tester, String symbol) {
  final (badge, text) = _badge(symbol);
  final paragraph = tester.renderObject<RenderParagraph>(find.descendant(of: text, matching: find.byType(RichText)));
  final rows = {
    for (final b in paragraph.getBoxesForSelection(TextSelection(baseOffset: 0, extentOffset: symbol.length))) b.top
  };
  expect(rows, hasLength(1), reason: 'on one line');
  final circle = tester.getRect(badge);
  final sign = tester.getRect(text); // as drawn, scaling included
  expect(sign.left, greaterThan(circle.left + 1));
  expect(sign.right, lessThan(circle.right - 1));
  expect(sign.top, greaterThan(circle.top + 1));
  expect(sign.bottom, lessThan(circle.bottom - 1));
  expect((sign.center - circle.center).distance, lessThan(0.01), reason: 'centred');
}

/// [symbol] is drawn at [size], in the middle of its round badge of [badgeSize].
void _expectOwnSize(WidgetTester tester, String symbol, {required double badgeSize, required Size size}) {
  final (badge, text) = _badge(symbol);
  final sign = tester.getRect(text);
  expect(tester.getSize(badge), Size.square(badgeSize));
  expect(sign.width, moreOrLessEquals(size.width, epsilon: 0.05));
  expect(sign.height, moreOrLessEquals(size.height, epsilon: 0.05));
  expect((sign.center - tester.getCenter(badge)).distance, lessThan(0.01), reason: 'centred');
}

/// The codes of the add-goal currency chips, in order.
List<String> _goalChips(WidgetTester tester) => tester
    .widgetList<ChoiceChip>(find.byType(ChoiceChip))
    .map((c) => ((c.label as Text).data ?? '').split(' ').last)
    .toList();

Transaction _entry(String currency) {
  final d = DateTime(2026, 11, 10, 12);
  return Transaction(
    id: 't1',
    bookId: 'u1',
    type: TransactionType.outflow,
    mainCategory: 'Food & Daily Living',
    subCategory: 'Restaurants',
    date: d,
    amount: 12,
    currency: Currency.fromString(currency),
    createdAt: d,
    updatedAt: d,
  );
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
    CurrencyDirectory.reset();
    ApiService.bookMode = BookMode.personal;
    ApiService.httpClientOverride = MockClient((request) async {
      final path = request.url.path;
      if (path == '/api/accounts') {
        return _json({
          'accounts': [
            _acct('a', 'Cash', 'mmk'),
            _acct('d', 'Dollar jar', 'usd'),
            _acct('x', 'Test purse', 'xts'),
            _acct('b', 'Bank', 'mmk'),
            _acct('e', 'Dollar safe', 'usd'),
          ],
          'last_used': {},
          'family_wallet': null,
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
      if (path == '/api/transactions') return _json([]);
      return _json({});
    });
  });

  tearDown(() {
    CurrencyDirectory.reset();
    ApiService.httpClientOverride = null;
    ApiService.bookMode = BookMode.personal;
  });

  group('Settings currency screen', () {
    testWidgets('lists the active currencies in order, never a switched-off one', (tester) async {
      await _useList(_list());
      await _pump(tester, CurrencySettingsScreen());
      final texts = tester.widgetList<Text>(find.textContaining(' (')).map((t) => t.data).toList();
      expect(texts, ['Myanmar Kyat (MMK)', 'US Dollar (USD)', 'Thai Baht (THB)']);
      expect(find.textContaining('XTS'), findsNothing);
    });

    testWidgets('a default currency that is switched off is still listed first and selected', (tester) async {
      // No signed-in user: the default is mmk.
      await _useList([
        _c('usd', '\$', 'US Dollar', 'အမေရိကန်ဒေါ်လာ', 2, 1),
        _c('mmk', 'Ks', 'Myanmar Kyat', 'မြန်မာကျပ်', 0, 2, active: false),
        _c('thb', '฿', 'Thai Baht', 'ထိုင်းဘတ်', 2, 3),
      ]);
      await _pump(tester, CurrencySettingsScreen());
      final texts = tester.widgetList<Text>(find.textContaining(' (')).map((t) => t.data).toList();
      expect(texts, ['Myanmar Kyat (MMK)', 'US Dollar (USD)', 'Thai Baht (THB)']);
      expect(find.byIcon(Icons.check_circle_rounded), findsOneWidget);
      final row = find.ancestor(of: find.text('Myanmar Kyat (MMK)'), matching: find.byType(Row)).first;
      expect(find.descendant(of: row, matching: find.byIcon(Icons.check_circle_rounded)), findsOneWidget);
    });

    testWidgets('Myanmar shows the Myanmar name with the code', (tester) async {
      await _useList(_list());
      await _pump(tester, CurrencySettingsScreen(), locale: const Locale('my'));
      expect(find.text('မြန်မာကျပ် (MMK)'), findsOneWidget);
      expect(find.text('အမေရိကန်ဒေါ်လာ (USD)'), findsOneWidget);
    });

    for (final scale in [2.0, 3.12]) {
      testWidgets('at text scale $scale the sign "Ks" stays on one line, inside its round badge', (tester) async {
        tester.platformDispatcher.textScaleFactorTestValue = scale;
        addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
        await _useList(_list());
        await _pump(tester, CurrencySettingsScreen());
        _expectInBadge(tester, 'Ks');
      });
    }

    testWidgets('at normal text size the sign is drawn at its own size, centred, and is still read out', (tester) async {
      final semantics = tester.ensureSemantics();
      await _useList(_list());
      await _pump(tester, CurrencySettingsScreen());
      // In the test font a letter is as wide as the font size (17), plus the theme's spacing.
      _expectOwnSize(tester, 'Ks', badgeSize: 40, size: const Size(34.5, 24));
      expect(tester.getSemantics(_badge('Ks').$2).label, 'Ks\nMyanmar Kyat (MMK)\nKs');
      semantics.dispose();
    });
  });

  group('Add goal', () {
    testWidgets('the currency chips are the active currencies', (tester) async {
      await _useList(_list());
      await _pump(tester, AddGoalScreen());
      expect(_goalChips(tester), ['MMK', 'USD', 'THB']);
    });

    testWidgets('the chips follow the list when it changes', (tester) async {
      await _useList(_list());
      await _pump(tester, AddGoalScreen());
      expect(_goalChips(tester), isNot(contains('SGD')));
      await _useList(_list(withSgd: true));
      await tester.pumpAndSettle();
      expect(_goalChips(tester), ['MMK', 'USD', 'THB', 'SGD']);
    });
  });

  group('Filters', () {
    testWidgets('the budgets currency filter offers a switched-off currency too', (tester) async {
      await _useList(_list());
      await _pump(tester, BudgetsScreen());
      await _tap(tester, find.text(_en.allCurrencies).first);
      expect(find.textContaining('XTS · Test Coin (XTS)'), findsOneWidget);
      expect(find.textContaining('MMK · Myanmar Kyat (MMK)'), findsOneWidget);
    });
  });

  group('Edit entry', () {
    testWidgets('an entry in a switched-off currency shows it, and the convert picker offers it with the active ones',
        (tester) async {
      await _useList(_list());
      await _pump(tester, EditTransactionScreen(transaction: _entry('xts')));
      expect(tester.widget<CurrencyButton>(find.byKey(EntryFormPage.currencyKey)).currency.displayCode, 'XTS');

      await _tap(tester, find.byKey(EntryFormPage.currencyKey));
      expect(find.textContaining('X Test Coin (XTS)'), findsOneWidget, reason: 'the current currency');
      await _tap(tester, find.byType(DropdownButtonFormField<Currency>));
      for (final label in ['Ks - Myanmar Kyat (MMK)', '\$ - US Dollar (USD)', '฿ - Thai Baht (THB)']) {
        expect(find.text(label), findsWidgets, reason: label);
      }
    });

    testWidgets('the picker of an entry in an active currency does not offer a switched-off one', (tester) async {
      await _useList(_list());
      await _pump(tester, EditTransactionScreen(transaction: _entry('mmk')));
      await _tap(tester, find.byKey(EntryFormPage.currencyKey));
      await _tap(tester, find.byType(DropdownButtonFormField<Currency>));
      expect(find.textContaining('XTS'), findsNothing);
    });
  });

  group('Account sheet', () {
    testWidgets('with kyat switched off it opens on an active currency, no assert', (tester) async {
      await _useList(_list(mmkActive: false));
      await _pump(
        tester,
        Builder(
          builder: (context) => Scaffold(
            body: TextButton(onPressed: () => AccountEditSheet.show(context), child: const Text('open')),
          ),
        ),
      );
      await _tap(tester, find.text('open'));
      expect(tester.takeException(), isNull);
      expect(find.byType(AccountEditSheet), findsOneWidget);
      expect(tester.widget<DropdownButton<Currency>>(find.byType(DropdownButton<Currency>)).value, Currency.usd);
    });
  });

  group('Amount decimals follow the currency', () {
    Future<void> openMove(WidgetTester tester) async {
      await _pump(tester, const MoveMoneyScreen());
      await tester.pumpAndSettle();
    }

    Future<String> typeInto(WidgetTester tester, String from, String text) async {
      await _tap(tester, find.byKey(MoveMoneyScreen.fromKey));
      await _tap(tester, find.byKey(AccountPickerField.choiceKey(from)));
      await tester.enterText(find.byKey(MoveMoneyScreen.amountKey), text);
      await tester.pump();
      return tester.widget<TextField>(find.byKey(MoveMoneyScreen.amountKey)).controller!.text;
    }

    /// The amount is marked at its field when the move is sent.
    Future<void> expectMarked(WidgetTester tester, String from, String to, String text, String problem) async {
      await typeInto(tester, from, text);
      await _tap(tester, find.byKey(MoveMoneyScreen.toKey));
      await _tap(tester, find.byKey(AccountPickerField.choiceKey(to)));
      expect(find.text(text), findsOneWidget, reason: 'nothing of it is dropped');
      await _tap(tester, find.byKey(MoveMoneyScreen.submitKey));
      expect(find.text(problem), findsOneWidget);
    }

    testWidgets('kyat takes no decimal point', (tester) async {
      await _useList(_list());
      await openMove(tester);
      await expectMarked(tester, 'a', 'b', '1.5', _en.amountTooManyDecimals('MMK'));
    });

    testWidgets('dollars take 2 decimals and no more', (tester) async {
      await _useList(_list());
      await openMove(tester);
      await expectMarked(tester, 'd', 'e', '1.555', _en.pleaseEnterAValidAmount);
    });

    testWidgets('a 3-decimal currency takes 3', (tester) async {
      await _useList(_list());
      await openMove(tester);
      expect(await typeInto(tester, 'x', '1.555'), '1.555');
    });
  });
}
