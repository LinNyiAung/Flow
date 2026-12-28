import 'dart:async';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/budget.dart';
import 'package:frontend/models/goal.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/budget_provider.dart';
import 'package:frontend/providers/goal_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/budgets/ai_budget_suggestion_screen.dart';
import 'package:frontend/screens/goals/goal_detail_screen.dart';
import 'package:frontend/screens/subscription/subscription_screen.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/widgets/convert_currency_dialog.dart';
import 'package:frontend/widgets/error_snack_bar.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// WCAG contrast of [ink] (which may be see-through) on [paper].
double contrast(Color ink, Color paper) {
  final a = Color.alphaBlend(ink, paper).computeLuminance();
  final b = paper.computeLuminance();
  return a > b ? (a + 0.05) / (b + 0.05) : (b + 0.05) / (a + 0.05);
}

final Matcher readable = greaterThanOrEqualTo(4.5);

class _Trial extends AuthProvider {
  @override
  Future<bool> claimFreeTrial() async => true;
}

class _Money extends TransactionProvider {
  @override
  Balance? get balance => Balance(
      currency: Currency.mmk, balance: 9, availableBalance: 9, allocatedToGoals: 0, totalInflow: 0, totalOutflow: 0);
  @override
  Future<void> fetchBalance({Currency? currency}) async {}
}

/// One idea for a budget: Food takes three quarters of it.
class _Idea extends BudgetProvider {
  @override
  Future<AIBudgetSuggestion?> getAISuggestions({
    required BudgetPeriod period,
    required DateTime startDate,
    DateTime? endDate,
    List<String>? includeCategories,
    int analysisMonths = 3,
    String? userContext,
    required Currency currency,
  }) async =>
      AIBudgetSuggestion(
        suggestedName: 'December',
        period: period,
        startDate: startDate,
        endDate: DateTime(2026, 12, 31),
        categoryBudgets: [
          CategoryBudget(
              mainCategory: 'Food', allocatedAmount: 300000, spentAmount: 0, percentageUsed: 0, isExceeded: false),
        ],
        totalBudget: 400000,
        reasoning: 'Food is your biggest spending.',
        dataConfidence: 0.8,
        warnings: const [],
        analysisSummary: const {},
        currency: currency,
      );
}

void main() {
  final l = AppLocalizations(const Locale('en'));
  final themes = <String, ThemeData>{};

  setUpAll(() async {
    GoogleFonts.config.allowRuntimeFetching = false;
    runZonedGuarded(() {
      themes['light'] = AppTheme.light;
      themes['dark'] = AppTheme.dark;
      for (final w in FontWeight.values) {
        AppTheme.money(28, weight: w);
      }
    }, (error, _) {
      if (!'$error'.contains('Manrope')) throw error;
    });
    await Future<void>.delayed(const Duration(milliseconds: 300));
  });

  setUp(() => SharedPreferences.setMockInitialValues({}));

  Future<void> pump(WidgetTester tester, ThemeData theme, Widget home,
      {double width = 390, double scale = 1, String language = 'en'}) async {
    tester.view.physicalSize = Size(width * 3, 1600 * 3);
    tester.platformDispatcher.textScaleFactorTestValue = scale;
    addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
    tester.view.devicePixelRatio = 3;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MultiProvider(
      key: UniqueKey(),
      providers: [
        ChangeNotifierProvider<AuthProvider>(create: (_) => _Trial()),
        ChangeNotifierProvider<PlanProvider>(create: (_) => PlanProvider()),
        ChangeNotifierProvider<GoalProvider>(create: (_) => GoalProvider()),
        ChangeNotifierProvider<BudgetProvider>(create: (_) => _Idea()),
        ChangeNotifierProvider<TransactionProvider>(create: (_) => _Money()),
      ],
      child: MaterialApp(
        theme: theme,
        locale: Locale(language),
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
    await tester.pump();
  }

  Future<void> settle(WidgetTester tester) async {
    for (var i = 0; i < 6; i++) {
      await tester.pump(const Duration(milliseconds: 200));
    }
  }

  Widget opener(void Function(BuildContext context) open) => Scaffold(
        body: Builder(builder: (context) => TextButton(onPressed: () => open(context), child: const Text('open'))),
      );

  /// The colour [text] is painted in.
  Color inkOf(WidgetTester tester, Finder text) => tester.renderObject<RenderParagraph>(text).text.style!.color!;

  /// The nearest filled Material around [of].
  Color paperOf(WidgetTester tester, Finder of) => tester
      .widgetList<Material>(find.ancestor(of: of, matching: find.byType(Material)))
      .firstWhere((m) => m.color != null && m.color!.a > 0)
      .color!;

  for (final name in ['light', 'dark']) {
    group(name, () {
      late ThemeData theme;
      setUp(() => theme = themes[name]!);

      testWidgets('an error snackbar', (tester) async {
        await pump(tester, theme, opener((context) {
          ScaffoldMessenger.of(context).showSnackBar(errorSnackBar(Theme.of(context).colorScheme, 'It failed'));
        }));
        await tester.tap(find.text('open'));
        await settle(tester);
        final text = find.text('It failed');
        expect(paperOf(tester, text), theme.colorScheme.error);
        expect(contrast(inkOf(tester, text), paperOf(tester, text)), readable);
      });

      testWidgets('a button on the error colour ("Discard")', (tester) async {
        await pump(tester, theme, opener(confirmDiscardChanges));
        await tester.tap(find.text('open'));
        await settle(tester);
        final text = find.text(l.discard);
        expect(contrast(inkOf(tester, text), paperOf(tester, text)), readable);
      });

      testWidgets('Convert: what to pick, the currencies on offer and the rate\'s example', (tester) async {
        await pump(tester, theme, opener((context) {
          showConvertCurrencyDialog(context, from: Currency.mmk, amount: 1000);
        }));
        await tester.tap(find.text('open'));
        await settle(tester);
        final box = theme.inputDecorationTheme.fillColor!;
        expect(contrast(inkOf(tester, find.text(l.selectTargetCurrency)), box), readable);
        expect(contrast(inkOf(tester, find.text(l.egExchangeRateHint)), box), readable);

        await tester.tap(find.byType(DropdownButton<Currency>));
        await settle(tester);
        expect(find.byType(DropdownMenuItem<Currency>), findsWidgets);
        expect(contrast(inkOf(tester, find.textContaining(Currency.usd.name).last), theme.canvasColor), readable);
      });

      testWidgets('Manage funds: the selected tab and the other one, and the button', (tester) async {
        final now = DateTime.now();
        await pump(
          tester,
          theme,
          GoalDetailScreen(
            goal: Goal(
              id: 'g1',
              bookId: 'u1',
              name: 'Bike',
              targetAmount: 500,
              currentAmount: 100,
              goalType: GoalType.savings,
              status: GoalStatus.active,
              progressPercentage: 20,
              createdAt: now,
              updatedAt: now,
              currency: Currency.mmk,
            ),
          ),
        );
        await tester.tap(find.text(l.manageFunds));
        await settle(tester);

        void check() {
          for (final label in [l.add, l.withdraw]) {
            final tab = find.text(label).first;
            // Its own box, or (not selected) the track behind both.
            final paper = tester
                .widgetList<Container>(find.ancestor(of: tab, matching: find.byType(Container)))
                .map((c) => c.decoration)
                .whereType<BoxDecoration>()
                .map((d) => d.color)
                .firstWhere((c) => c != null && c.a > 0)!;
            expect(contrast(inkOf(tester, tab), paper), readable, reason: '$label tab');
          }
          final button = find.descendant(of: find.byType(ElevatedButton).last, matching: find.byType(RichText));
          expect(contrast(inkOf(tester, button), paperOf(tester, button)), readable, reason: 'the button');
        }

        check();
        await tester.tap(find.text(l.withdraw).first);
        await settle(tester);
        check();
      });

      for (final language in ['en', 'my']) {
        testWidgets("Budget ideas: a category's amount and its share, on a narrow phone with large text ($language)",
            (tester) async {
          final texts = AppLocalizations(Locale(language));
          await pump(
            tester,
            theme,
            AIBudgetSuggestionScreen(period: BudgetPeriod.monthly, startDate: DateTime(2026, 12), currency: Currency.mmk),
            width: 320,
            scale: 1.3,
            language: language,
          );
          await settle(tester);
          final amount = find.text('Ks300,000');
          await tester.scrollUntilVisible(amount, 200, scrollable: find.byType(Scrollable).first);
          expect(contrast(inkOf(tester, amount), theme.cardTheme.color!), readable);
          expect(find.text(texts.shareOfTotalBudget('75.0%')), findsOneWidget);
          expect(tester.takeException(), isNull);
        });
      }

      testWidgets('"Let\'s go!" after claiming the trial', (tester) async {
        await pump(tester, theme, SubscriptionScreen());
        await settle(tester);
        final claim = find.byIcon(Icons.card_giftcard_rounded);
        await tester.ensureVisible(claim);
        await tester.tap(claim);
        await settle(tester);
        final text = find.text(l.letsGo);
        expect(contrast(inkOf(tester, text), paperOf(tester, text)), readable);
      });
    });
  }

  test("a money figure's share of the budget is in both languages", () {
    expect(l.shareOfTotalBudget('75.0%'), '75.0% of total budget');
    final my = AppLocalizations(const Locale('my')).shareOfTotalBudget('75.0%');
    expect(my, contains('75.0%'));
    expect(my, isNot(contains('budget')));
  });

  test('every money figure names its colour (without one it is the ink of light mode)', () {
    final found = <String>[];
    for (final file in Directory('lib').listSync(recursive: true).whereType<File>()) {
      if (!file.path.endsWith('.dart')) continue;
      final source = file.readAsStringSync();
      for (final use in 'AppTheme.money('.allMatches(source)) {
        var end = use.end, depth = 1;
        while (depth > 0) {
          if (source[end] == '(') depth++;
          if (source[end] == ')') depth--;
          end++;
        }
        if (!source.substring(use.end, end).contains('color:')) {
          found.add('${file.path}:${'\n'.allMatches(source.substring(0, use.start)).length + 1}');
        }
      }
    }
    expect(found, isEmpty);
  });

  test('nothing puts its own text colour on the error colour', () {
    final own = {'error_snack_bar.dart', 'app_theme.dart'};
    final found = <String>[];
    for (final file in Directory('lib').listSync(recursive: true).whereType<File>()) {
      if (!file.path.endsWith('.dart') || own.contains(file.uri.pathSegments.last)) continue;
      final lines = file.readAsLinesSync();
      for (var i = 0; i < lines.length; i++) {
        if (RegExp(r'backgroundColor:.*\berror\b').hasMatch(lines[i])) found.add('${file.path}:${i + 1}');
      }
    }
    expect(found, isEmpty, reason: 'use errorSnackBar or AppTheme.errorButton');
  });
}
