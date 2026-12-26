import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/budget_provider.dart';
import 'package:frontend/providers/chat_provider.dart';
import 'package:frontend/providers/custom_insight_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/goal_provider.dart';
import 'package:frontend/providers/insight_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/providers/repeat_provider.dart';
import 'package:frontend/providers/theme_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/ai/ai_chat_screen.dart';
import 'package:frontend/screens/budgets/budgets_screen.dart';
import 'package:frontend/screens/charts/inflow_analytics_screen.dart';
import 'package:frontend/screens/charts/outflow_analytics_screen.dart';
import 'package:frontend/screens/goals/goals_screen.dart';
import 'package:frontend/screens/insights/insights_screen.dart';
import 'package:frontend/screens/repeats/repeats_screen.dart';
import 'package:frontend/screens/report/reports_screen.dart';
import 'package:frontend/screens/transactions/transactions_list_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/line_breaks.dart';
import 'package:frontend/widgets/app_bar_title.dart';
import 'package:frontend/widgets/book_chip.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _Family extends FamilyProvider {
  @override
  Family? get family => const Family(id: 'f1', name: 'Aung family');
  @override
  bool get inFamily => true;
  @override
  bool get loaded => true;
  @override
  Future<void> refresh() async {}
}

class _Auth extends AuthProvider {
  @override
  User get user => User(
        id: 'u1',
        name: 'Aye',
        email: 'a@example.com',
        createdAt: DateTime(2025),
        defaultCurrency: Currency.mmk,
      );
  @override
  Currency get defaultCurrency => Currency.mmk;
}

class _Bell extends NotificationProvider {
  @override
  int get unreadCount => 12;
  @override
  Future<void> fetchUnreadCount() async {}
}

/// Every screen that shows the book chip in its bar, with its title.
Map<String, (Widget Function(), String Function(AppLocalizations l))> get _screens => {
      'budgets': (() => BudgetsScreen(), (l) => l.budgets),
      'money in': (() => InflowAnalyticsScreen(), (l) => l.inflowAnalytics),
      'money out': (() => OutflowAnalyticsScreen(), (l) => l.outflowAnalytics),
      'goals': (() => GoalsScreen(), (l) => l.financialGoals),
      'insights': (() => InsightsScreen(), (l) => l.aiInsights),
      'repeats': (() => const RepeatsScreen(), (l) => l.repeatsTitle),
      'reports': (() => ReportsScreen(), (l) => l.financialReports),
      'transactions': (() => TransactionsListScreen(), (l) => l.allTransactionsTitle),
      'chat': (() => AiChatScreen(), (l) => l.aiAssistant),
    };

void main() {
  final my = AppLocalizations(const Locale('my'));
  late ThemeData theme;

  setUpAll(() async {
    GoogleFonts.config.allowRuntimeFetching = false;
    await (FontLoader('NotoSansMyanmar')
          ..addFont(rootBundle.load('assets/fonts/NotoSansMyanmar-Regular.ttf'))
          ..addFont(rootBundle.load('assets/fonts/NotoSansMyanmar-Bold.ttf')))
        .load();
    runZonedGuarded(() {
      theme = AppTheme.light;
      for (final w in FontWeight.values) {
        AppTheme.money(28, weight: w);
      }
    }, (error, _) {
      if (!'$error'.contains('Manrope')) throw error;
    });
    await Future<void>.delayed(const Duration(milliseconds: 300));
  });

  setUp(() {
    SharedPreferences.setMockInitialValues({});
    ApiService.httpClientOverride = MockClient((request) async => http.Response(
        jsonEncode({'detail': 'nothing here'}), 404,
        headers: {'content-type': 'application/json; charset=utf-8'}));
  });
  tearDown(() => ApiService.httpClientOverride = null);

  Future<void> pump(WidgetTester tester, Widget screen, double width, double scale) async {
    tester.view.physicalSize = Size(width * 3, 700 * 3);
    tester.view.devicePixelRatio = 3;
    addTearDown(tester.view.reset);
    tester.platformDispatcher.textScaleFactorTestValue = scale;
    addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
    await tester.pumpWidget(MultiProvider(
      providers: [
        ChangeNotifierProvider<AuthProvider>(create: (_) => _Auth()),
        ChangeNotifierProvider<FamilyProvider>(create: (_) => _Family()),
        ChangeNotifierProvider<BookModeProvider>(create: (_) => BookModeProvider()),
        ChangeNotifierProvider<ThemeProvider>(create: (_) => ThemeProvider()),
        ChangeNotifierProvider<NotificationProvider>(create: (_) => _Bell()),
        ChangeNotifierProvider<AccountProvider>(create: (_) => AccountProvider()),
        ChangeNotifierProvider<TransactionProvider>(create: (_) => TransactionProvider()),
        ChangeNotifierProvider<BudgetProvider>(create: (_) => BudgetProvider()),
        ChangeNotifierProvider<GoalProvider>(create: (_) => GoalProvider()),
        ChangeNotifierProvider<ChatProvider>(create: (_) => ChatProvider()),
        ChangeNotifierProvider<InsightProvider>(create: (_) => InsightProvider()),
        ChangeNotifierProvider<CustomInsightProvider>(create: (_) => CustomInsightProvider()),
        ChangeNotifierProvider<PlanProvider>(create: (_) => PlanProvider()),
        ChangeNotifierProvider<RepeatProvider>(create: (_) => RepeatProvider()),
      ],
      child: MaterialApp(
        locale: const Locale('my'),
        theme: theme,
        localizationsDelegates: const [
          AppLocalizations.delegate,
          GlobalMaterialLocalizations.delegate,
          GlobalWidgetsLocalizations.delegate,
          GlobalCupertinoLocalizations.delegate,
        ],
        supportedLocales: const [Locale('en'), Locale('my')],
        home: screen,
      ),
    ));
    for (var i = 0; i < 5; i++) {
      await tester.pump(const Duration(milliseconds: 200));
    }
  }

  for (final MapEntry(key: name, value: (build, titleOf)) in _screens.entries) {
    for (final width in [320.0, 360.0]) {
      for (final scale in [1.0, 1.3]) {
        testWidgets('$name, Myanmar, $width dp, text x$scale: the whole title beside the book chip', (tester) async {
          await pump(tester, build(), width, scale);
          expect(tester.takeException(), isNull);

          final title = titleOf(my);
          String letters(String s) => s.replaceAll(RegExp(r'\s'), '');
          final paragraph = tester
              .renderObjectList<RenderParagraph>(
                  find.descendant(of: find.byType(AppBar).first, matching: find.byType(RichText)))
              .singleWhere((p) => letters(p.text.toPlainText()) == letters(title));
          expect(paragraph.didExceedMaxLines, isFalse);

          // One or two lines, each starting a word or a syllable, and none
          // broken again by the text engine (which cuts through syllables).
          final shown = paragraph.text.toPlainText();
          final lines = shown.split('\n');
          expect(lines.length, lessThanOrEqualTo(2), reason: shown);
          expect(paragraph.getMaxIntrinsicWidth(double.infinity), lessThanOrEqualTo(paragraph.size.width + 0.5),
              reason: 'broken by the engine: $shown');
          if (lines.length == 2) {
            final breaks = LineBreaks(title);
            expect([...breaks.spaces, ...breaks.syllables], contains(title.length - lines.last.length), reason: shown);
          }

          // Inside the bar and clear of the chip, and big enough to read.
          final toScreen = paragraph.getTransformTo(null);
          final drawn = MatrixUtils.transformRect(
              toScreen, Offset.zero & Size(paragraph.getMaxIntrinsicWidth(double.infinity), paragraph.size.height));
          final bar = tester.getRect(find.byType(AppBar).first);
          final chip = tester.getRect(find.byKey(BookChip.chipKey));
          expect(drawn.top, greaterThanOrEqualTo(bar.top));
          expect(drawn.bottom, lessThanOrEqualTo(bar.bottom));
          expect(drawn.right, lessThanOrEqualTo(chip.left));
          final size = paragraph.text.style!.fontSize! * toScreen.getMaxScaleOnAxis() * scale;
          expect(size, greaterThanOrEqualTo(14), reason: 'drawn $size high');
        });
      }
    }
  }

  test('Myanmar syllables: a line never starts with a vowel sign or a final consonant', () {
    List<String> parts(String s) {
      final at = [0, ...LineBreaks(s).syllables, s.length];
      return [for (var i = 1; i < at.length; i++) s.substring(at[i - 1], at[i])];
    }

    expect(parts('ခွဲခြမ်းစိတ်ဖြာမှု'), ['ခွဲ', 'ခြမ်း', 'စိတ်', 'ဖြာ', 'မှု']);
    expect(parts('ကိုတိုးပွား၏'), ['ကို', 'တိုး', 'ပွား၏']);
    expect(parts('ဝန်ထမ်းခန့်'), ['ဝန်', 'ထမ်း', 'ခန့်'], reason: 'the dot before the asat');
    expect(parts('ဘဏ္ဍာ'), ['ဘဏ္ဍာ'], reason: 'stacked consonants');
    expect(LineBreaks('Outflow Analytics').syllables, isEmpty);
    expect(LineBreaks('Outflow Analytics').spaces, [8]);
  });
}
