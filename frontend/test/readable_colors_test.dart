import 'dart:async';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/goal.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/goal_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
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

  Future<void> pump(WidgetTester tester, ThemeData theme, Widget home) async {
    tester.view.physicalSize = const Size(390 * 3, 1600 * 3);
    tester.view.devicePixelRatio = 3;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MultiProvider(
      key: UniqueKey(),
      providers: [
        ChangeNotifierProvider<AuthProvider>(create: (_) => _Trial()),
        ChangeNotifierProvider<PlanProvider>(create: (_) => PlanProvider()),
        ChangeNotifierProvider<GoalProvider>(create: (_) => GoalProvider()),
        ChangeNotifierProvider<TransactionProvider>(create: (_) => _Money()),
      ],
      child: MaterialApp(
        theme: theme,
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
