import 'dart:async';
import 'dart:convert';

import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/family_spending.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/screens/budgets/create_budget_screen.dart';
import 'package:frontend/screens/family/family_invite_screen.dart';
import 'package:frontend/screens/family/family_person_spending_screen.dart';
import 'package:frontend/screens/home/home_screen.dart';
import 'package:frontend/screens/report/reports_screen.dart';
import 'package:frontend/screens/settings/terms_and_conditions_screen.dart';
import 'package:frontend/screens/transactions/add_transaction_screen.dart';
import 'package:frontend/screens/transactions/move_detail_view.dart';
import 'package:frontend/screens/transactions/transactions_list_screen.dart';
import 'package:frontend/screens/update/force_update_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/widgets/recurrence_settings.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'screen_reader_labels_test.dart' show answer, pumpScreen, screens;
import 'theme_contrast_test.dart' show contrast;

/// Dark's `primary` is a button fill: white goes on it, and as a text, icon,
/// spinner or line colour it is only 2 to 3:1 on the dark surfaces. Nothing is
/// drawn in it here, and nothing white is drawn on the accent.

late ThemeData _light, _dark;

const _at = '2026-12-10T12:00:00Z';

const _entry = {
  'id': 't1',
  'book_id': 'u1',
  'type': 'inflow',
  'main_category': 'Salary',
  'sub_category': 'Pay',
  'description': 'December',
  'date': _at,
  'amount': 5000,
  'currency': 'mmk',
  'created_at': _at,
  'updated_at': _at,
  'repeat_id': 'r1',
};

const _figures = {
  'currency': 'mmk',
  'balance': 3000,
  'available_balance': 3000,
  'allocated_to_goals': 0,
  'total_inflow': 5000,
  'total_outflow': 2000,
  'net_balance': 3000,
  'inflow_by_category': [
    {'category': 'Pay', 'main_category': 'Salary', 'amount': 5000, 'percentage': 100, 'transaction_count': 1},
  ],
  'outflow_by_category': [
    {'category': 'Lunch', 'main_category': 'Food', 'amount': 2000, 'percentage': 100, 'transaction_count': 1},
  ],
  'goals': <Object>[],
  'total_allocated_to_goals': 0,
  'total_transactions': 2,
  'inflow_count': 1,
  'outflow_count': 1,
  'average_daily_inflow': 500,
  'average_daily_outflow': 200,
  'period': 'month',
  'start_date': '2026-12-01T00:00:00',
  'end_date': '2026-12-31T23:59:59',
  'generated_at': _at,
};

Object? _more(String path) => switch (path) {
      // Money in beside the money out of the shared answers.
      '/api/transactions' => [_entry, ...answer(path)! as List],
      '/api/dashboard/balance' => _figures,
      '/api/reports/generate' => _figures,
      '/api/reports/generate-multi-currency' => {
          ..._figures,
          'currency_reports': [_figures],
        },
      '/api/notifications' => [
          for (final type in ['goal_progress', 'budget_started', 'weekly_insights_generated', 'family_invite'])
            {
              'id': type,
              'user_id': 'u1',
              'type': type,
              'title': type,
              'message': 'Done',
              'created_at': _at,
              'is_read': false,
            },
        ],
      _ => answer(path),
    };

bool _isFill(Color? color) => color != null && color.withValues(alpha: 1) == AppTheme.darkPrimary;

/// The solid colour behind [object], or null when it has only the page.
Color? _paper(RenderObject object) {
  for (var up = object.parent; up != null; up = up.parent) {
    final color = switch (up) {
      RenderDecoratedBox(decoration: BoxDecoration(:final color)) => color,
      RenderDecoratedBox(decoration: ShapeDecoration(:final color)) => color,
      RenderPhysicalModel(:final color) => color,
      RenderPhysicalShape(:final color) => color,
      _ => null,
    };
    if (color != null && color.a == 1) return color;
  }
  return null;
}

/// What is drawn wrongly on the screen now, in words.
Set<String> _wrong(WidgetTester tester) {
  final found = <String>{};

  // Every text and icon (an icon is a text too), in the colour it is drawn in.
  void look(RenderObject object) {
    if (object is RenderParagraph) {
      void span(InlineSpan at, TextStyle around) {
        final style = around.merge(at.style);
        if (at is! TextSpan) return;
        final text = at.text;
        if (text != null && text.trim().isNotEmpty) {
          final font = style.fontFamily == 'MaterialIcons' ? 'icon ${text.runes.first.toRadixString(16)}' : '"$text"';
          if (_isFill(style.color)) found.add('$font in the button fill');
          if (style.color == Colors.white && _paper(object) == AppTheme.darkAccent) {
            found.add('$font in white on the accent');
          }
        }
        for (final child in at.children ?? const <InlineSpan>[]) {
          span(child, style);
        }
      }

      span(object.text, const TextStyle());
    }
    if (object is RenderDecoratedBox) {
      final decoration = object.decoration;
      if (decoration is BoxDecoration && decoration.border is Border) {
        final side = (decoration.border! as Border).top;
        if (side.style != BorderStyle.none && _isFill(side.color) && !_isFill(decoration.color)) {
          found.add('a border of ${object.size} in the button fill');
        }
      }
    }
    object.visitChildren(look);
  }

  look(tester.binding.renderViews.single);

  for (final element in find.byWidgetPredicate((w) => w is ProgressIndicator).evaluate()) {
    final widget = element.widget as ProgressIndicator;
    final theme = Theme.of(element);
    final color = widget.valueColor?.value ?? widget.color ?? theme.progressIndicatorTheme.color;
    if (_isFill(color)) found.add('a ${widget.runtimeType} in the button fill');
  }
  for (final element in find.byType(RefreshIndicator).evaluate()) {
    final color = (element.widget as RefreshIndicator).color ?? Theme.of(element).colorScheme.primary;
    if (_isFill(color)) found.add('a pull-to-refresh spinner in the button fill');
  }
  for (final chart in tester.widgetList<BarChart>(find.byType(BarChart))) {
    if (chart.data.barGroups.any((g) => g.barRods.any((r) => _isFill(r.color)))) {
      found.add('bars of a chart in the button fill');
    }
  }
  return found;
}

Future<void> _settle(WidgetTester tester) async {
  for (var i = 0; i < 6; i++) {
    await tester.pump(const Duration(milliseconds: 200));
  }
}

final Map<String, Widget Function()> _others = {
  'family invite': () => const FamilyInviteScreen(),
  "a person's month": () => FamilyPersonSpendingScreen(
        month: DateTime(2026, 12),
        currency: Currency.mmk,
        memberId: 'm1',
        displayName: 'Ma Ma',
        loader: (month, {memberId, currency}) async => FamilyPersonSpending(
          currency: Currency.mmk,
          month: month,
          memberId: memberId,
          displayName: 'Ma Ma',
          amount: 42000,
          previousAmount: 30000,
          categories: const [],
          trend: [for (var m = 7; m <= 12; m++) MonthAmount(month: DateTime(2026, m), amount: m * 1000)],
          topEntries: const [],
          addedBy: const [],
        ),
      ),
  'a move': () => MoveDetailView(
        transaction: Transaction.fromJson({..._entry, 'repeat_id': null, 'move_id': 'mv1'}),
      ),
  'terms': () => TermsAndConditionsScreen(),
  'update needed': () => const ForceUpdateScreen(),
  'a schedule': () => Scaffold(
        body: SingleChildScrollView(
          child: RecurrenceSettings(transactionDate: DateTime(2026, 12, 5), onRecurrenceChanged: (_) {}),
        ),
      ),
};

void main() {
  final l = AppLocalizations(const Locale('en'));

  setUpAll(() async {
    GoogleFonts.config.allowRuntimeFetching = false;
    runZonedGuarded(() {
      _light = AppTheme.light;
      _dark = AppTheme.dark;
      for (final weight in FontWeight.values) {
        AppTheme.money(28, weight: weight);
      }
    }, (error, _) {
      if (!'$error'.contains('Manrope')) throw error;
    });
    await Future<void>.delayed(const Duration(milliseconds: 300));
  });

  setUp(() {
    SharedPreferences.setMockInitialValues({});
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger.setMockMethodCallHandler(
        const MethodChannel('flutter.baseflow.com/permissions/methods'), (_) async => 1);
    ApiService.httpClientOverride = MockClient((request) async {
      final body = _more(request.url.path);
      return http.Response(jsonEncode(body ?? {'detail': 'nothing here'}), body == null ? 404 : 200,
          headers: {'content-type': 'application/json; charset=utf-8'});
    });
  });
  tearDown(() => ApiService.httpClientOverride = null);

  Future<void> open(WidgetTester tester, Widget screen) => pumpScreen(tester, screen, 'en', theme: _dark);

  for (final MapEntry(key: name, value: build) in {...screens, ..._others}.entries) {
    testWidgets('$name in dark: nothing is written or drawn in the button fill', (tester) async {
      await open(tester, build());
      expect(_wrong(tester), isEmpty);
    });
  }

  testWidgets('the entries and the reports have money in to look at', (tester) async {
    await open(tester, TransactionsListScreen());
    expect(find.text('+Ks5,000'), findsWidgets);
    await open(tester, ReportsScreen());
    expect(find.text('Ks5,000'), findsWidgets);
  });

  testWidgets('the side menu, a category sheet and the currency sheet in dark', (tester) async {
    await open(tester, const HomeScreen());
    await tester.tap(find.byTooltip(l.openMenu));
    await _settle(tester);
    expect(find.byType(Drawer), findsOneWidget);
    expect(_wrong(tester), isEmpty);

    await open(tester, const AddTransactionScreen(categoriesLoader: _categories));
    await tester.tap(find.byIcon(Icons.category_rounded).first);
    await _settle(tester);
    expect(find.text('Food'), findsWidgets);
    expect(_wrong(tester), isEmpty);
    await tester.tap(find.text('Food').last);
    await _settle(tester);
    expect(_wrong(tester), isEmpty);

    await open(tester, ReportsScreen());
    await tester.tap(find.byIcon(Icons.expand_more_rounded).first);
    await _settle(tester);
    expect(find.byIcon(Icons.check_circle_rounded), findsWidgets);
    expect(_wrong(tester), isEmpty);
    // Every currency at once: a card for each, its categories opened.
    await tester.tap(find.widgetWithText(ListTile, l.allCurrencies));
    await _settle(tester);
    await tester.tap(find.text(l.viewCategories));
    await _settle(tester);
    expect(_wrong(tester), isEmpty);
  });

  testWidgets('what the theme itself draws: field, date, choice, opened section, chosen row', (tester) async {
    final field = FocusNode();
    addTearDown(field.dispose);
    await open(
      tester,
      Scaffold(
        body: Column(children: [
          TextField(focusNode: field, decoration: const InputDecoration(labelText: 'Name')),
          CalendarDatePicker(
            initialDate: DateTime(2026, 12, 5),
            firstDate: DateTime(2026, 12),
            lastDate: DateTime(2026, 12, 31),
            currentDate: DateTime(2026, 12, 27),
            onDateChanged: (_) {},
          ),
          const ExpansionTile(initiallyExpanded: true, title: Text('Section'), children: [Text('Inside')]),
          const ListTile(selected: true, leading: Icon(Icons.star), title: Text('Chosen')),
          RadioListTile<int>(value: 1, groupValue: 1, onChanged: (_) {}, title: const Text('One')),
        ]),
      ),
    );
    field.requestFocus();
    await _settle(tester);
    expect(_wrong(tester), isEmpty);
    expect(tester.state<EditableTextState>(find.byType(EditableText)).widget.cursorColor, AppTheme.darkAccent);
    expect(_dark.inputDecorationTheme.focusedBorder!.borderSide.color, AppTheme.darkAccent);
    expect(_dark.radioTheme.fillColor?.resolve({WidgetState.selected}), AppTheme.darkAccent);
    // The chosen day keeps white on the button fill.
    expect(_dark.datePickerTheme.todayForegroundColor?.resolve({WidgetState.selected}), Colors.white);
  });

  testWidgets("a new budget's date picker is dark too", (tester) async {
    await open(tester, CreateBudgetScreen());
    await tester.tap(find.text(l.startDate));
    await _settle(tester);
    final picker = tester.element(find.byType(DatePickerDialog));
    expect(Theme.of(picker).colorScheme, AppTheme.darkScheme);
    expect(_wrong(tester), isEmpty);
  });

  for (final dark in [false, true]) {
    testWidgets('a chosen chip is readable on its fill, ${dark ? 'dark' : 'light'}', (tester) async {
      final theme = dark ? _dark : _light;
      await pumpScreen(
        tester,
        Scaffold(
          body: Column(children: [
            for (final chosen in [true, false])
              ChoiceChip(label: Text('$chosen'), selected: chosen, onSelected: (_) {}),
          ]),
        ),
        'en',
        theme: theme,
      );
      Color ink(String text) => tester.renderObject<RenderParagraph>(find.text(text)).text.style!.color!;
      expect(contrast(ink('true'), theme.chipTheme.selectedColor!), greaterThanOrEqualTo(4.5));
      expect(contrast(ink('false'), theme.chipTheme.backgroundColor!), greaterThanOrEqualTo(4.5));
    });
  }

  test('light keeps its jade', () {
    expect(AppTheme.lightScheme.primary, AppTheme.jade);
  });
}

Future<List<Category>> _categories(TransactionType _) async => [
      Category(mainCategory: 'Food', subCategories: ['Lunch']),
    ];
