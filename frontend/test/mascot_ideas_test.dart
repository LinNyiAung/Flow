import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/budget.dart';
import 'package:frontend/models/custom_insight.dart';
import 'package:frontend/models/goal.dart';
import 'package:frontend/models/insight.dart';
import 'package:frontend/models/plan_status.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/platform/platform_info.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/budget_provider.dart';
import 'package:frontend/providers/custom_insight_provider.dart';
import 'package:frontend/providers/goal_provider.dart';
import 'package:frontend/providers/insight_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/budgets/ai_budget_suggestion_screen.dart';
import 'package:frontend/screens/budgets/create_budget_screen.dart';
import 'package:frontend/screens/goals/goal_detail_screen.dart';
import 'package:frontend/screens/insights/custom_insight_report_screen.dart';
import 'package:frontend/screens/insights/insights_screen.dart';
import 'package:frontend/screens/welcome/welcome_guide_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/widgets/mascot.dart';
import 'package:frontend/widgets/plan_limit_sheet.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lottie/lottie.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Ko Toe Pwar in motion on the budget ideas, the insights and reports, the
/// limit sheet, the welcome guide and a reached goal: when he comes, and that
/// he doesn't say more than is true.

final _en = AppLocalizations(const Locale('en'));

class _Paid extends AuthProvider {
  @override
  bool get isPaid => true;
  @override
  bool get isPro => true;
}

/// Answers when [gate] is completed (null: a failure, with [error]).
class _Budgets extends BudgetProvider {
  Completer<AIBudgetSuggestion?> gate = Completer();
  @override
  String? error;
  @override
  Future<AIBudgetSuggestion?> getAISuggestions({
    required BudgetPeriod period,
    required DateTime startDate,
    DateTime? endDate,
    List<String>? includeCategories,
    int analysisMonths = 3,
    String? userContext,
    required Currency currency,
  }) =>
      gate.future;
}

AIBudgetSuggestion _idea({required bool usedAi}) => AIBudgetSuggestion.fromJson({
      'suggested_name': 'January',
      'period': 'monthly',
      'start_date': '2027-01-01',
      'end_date': '2027-01-31',
      'category_budgets': [
        for (var i = 0; i < 12; i++)
          {'main_category': 'Category $i', 'sub_category': null, 'allocated_amount': 300000.0,
           'spent_amount': 0.0, 'percentage_used': 0.0, 'is_exceeded': false},
      ],
      'total_budget': 3600000.0,
      'reasoning': 'Food is your biggest spending.',
      'data_confidence': 0.8,
      'warnings': <String>[],
      'analysis_summary': <String, dynamic>{},
      'currency': 'mmk',
      'used_ai': usedAi,
    });

class _Reports implements CustomInsightClient {
  _Reports(this.report);
  CustomInsight report;
  Object? error;

  /// While set, reading the report waits for it.
  Completer<void>? gate;

  @override
  Future<CustomInsightPage> list({String? before}) async => CustomInsightPage(reports: [report], nextBefore: null);
  @override
  Future<CustomInsight> get(String id) async {
    await gate?.future;
    if (error != null) throw error!;
    return report;
  }

  @override
  Future<CustomInsightCreateResult> create(CustomInsightRequest request) => throw UnimplementedError();
  @override
  Future<CustomInsight> translate(String id) => throw UnimplementedError();
  @override
  Future<void> delete(String id) async {}
}

CustomInsight _report(String status) => CustomInsight.fromJson({
      'id': 'r1',
      'start_date': '2026-10-01',
      'end_date': '2026-11-30',
      'preset': null,
      'instruction': 'Where did my food money go?',
      'status': status,
      'created_at': '2026-12-02T08:15:00+00:00',
      'completed_at': null,
      'has_myanmar': false,
      'content': status == 'ready' ? '## Mostly eating out\nMore than half of it.' : null,
      'content_mm': null,
      'figures': null,
    });

Insight _insight(String id, {DateTime? at, bool welcome = false, String? contentMm}) => Insight(
      id: id,
      bookId: 'u1',
      content: welcome
          ? '## 👋 Welcome to Toe Pwar!\n### 🎯 Get Started with Your Financial Journey\n\nAdd something.'
          : '## Summary\nAll good.\n## Spending\nFood.',
      contentMm: contentMm,
      // By default: just now, for the request that is being answered.
      generatedAt: at ?? DateTime.now().add(const Duration(milliseconds: 20)),
      isPlaceholder: welcome,
      periodStart: welcome ? null : DateTime(2026, 12, 21),
      periodEnd: welcome ? null : DateTime(2026, 12, 27),
    );

Goal _goal(GoalStatus status) => Goal(
      id: 'g1',
      bookId: 'u1',
      name: 'Trip to Bagan',
      targetAmount: 600000,
      currentAmount: 600000,
      goalType: GoalType.savings,
      status: status,
      progressPercentage: 100,
      createdAt: DateTime(2026),
      updatedAt: DateTime(2026),
      achievedAt: DateTime(2026, 12, 30),
      currency: Currency.mmk,
    );

PlanLimitException _limit(String code) => PlanLimitException.tryParse(
    code == PlanLimitException.codeLocked ? 403 : 429,
    jsonEncode({
      'detail': {
        'code': code,
        'feature': code == PlanLimitException.codeCostCap ? null : 'chat',
        'resets_at': '2027-01-01T00:00:00Z',
        'upgrade_available': true,
        'message': 'No more',
      }
    }))!;

Finder _plays(MascotMotion motion, {bool loop = false}) => find.byWidgetPredicate(
    (w) => w is Mascot && w.motion == motion && w.loop == loop,
    description: 'Mascot playing ${motion.name}, loop: $loop');

Finder _pose(MascotPose pose) => find.byWidgetPredicate((w) => w is Mascot && w.pose == pose);

double _progress(WidgetTester tester) => tester.widget<Lottie>(find.byType(Lottie)).controller!.value;

typedef _Look = ({String language, bool dark, double text, Size phone, bool off});

const _Look _usual = (language: 'en', dark: false, text: 1, phone: Size(390, 844), off: false);

Future<void> _pump(
  WidgetTester tester,
  Widget home, {
  _Look look = _usual,
  BudgetProvider? budgets,
  InsightProvider? insights,
  CustomInsightProvider? reports,
}) async {
  tester.view.physicalSize = look.phone * 3;
  tester.view.devicePixelRatio = 3;
  tester.platformDispatcher.textScaleFactorTestValue = look.text;
  addTearDown(tester.view.reset);
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  final plan = PlanProvider(
    loader: () async => PlanStatus(plan: Plan.pro, features: {
      for (final f in [PlanFeature.insightWeekly, PlanFeature.insightMonthly, PlanFeature.insightTranslation])
        f: const FeatureAllowance(mode: 'included'),
    }),
  );
  await plan.refresh();
  addTearDown(plan.dispose);
  await tester.pumpWidget(MultiProvider(
    key: UniqueKey(),
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => _Paid()),
      ChangeNotifierProvider<PlanProvider>.value(value: plan),
      ChangeNotifierProvider<AccountProvider>(create: (_) => AccountProvider()),
      ChangeNotifierProvider<BudgetProvider>(create: (_) => budgets ?? BudgetProvider()),
      ChangeNotifierProvider<GoalProvider>(create: (_) => GoalProvider()),
      ChangeNotifierProvider<TransactionProvider>(create: (_) => TransactionProvider()),
      ChangeNotifierProvider<NotificationProvider>(create: (_) => NotificationProvider()),
      ChangeNotifierProvider<InsightProvider>(create: (_) => insights ?? InsightProvider()),
      if (reports != null) ChangeNotifierProvider<CustomInsightProvider>.value(value: reports),
    ],
    child: MaterialApp(
      theme: ThemeData(colorScheme: look.dark ? AppTheme.darkScheme : AppTheme.lightScheme),
      locale: Locale(look.language),
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      supportedLocales: const [Locale('en'), Locale('my')],
      builder: (context, page) => MediaQuery(
        data: MediaQuery.of(context).copyWith(disableAnimations: look.off),
        child: page!,
      ),
      home: home,
    ),
  ));
  await _wait(tester);
}

/// Long enough for him to come up; a wait never settles.
Future<void> _wait(WidgetTester tester) async {
  for (var i = 0; i < 6; i++) {
    await tester.pump(const Duration(milliseconds: 120));
  }
}

/// Everything on the page can be scrolled to and nothing runs over.
Future<void> _fits(WidgetTester tester, String reason) async {
  expect(tester.takeException(), isNull, reason: reason);
  final list = find.byType(Scrollable);
  if (list.evaluate().isNotEmpty) {
    await tester.drag(list.first, const Offset(0, -2000), warnIfMissed: false);
    await _wait(tester);
  }
  expect(tester.takeException(), isNull, reason: '$reason, further down');
}

final _small = <_Look>[
  for (final language in ['en', 'my'])
    for (final dark in [false, true]) (language: language, dark: dark, text: 1.3, phone: const Size(360, 640), off: false),
];

AIBudgetSuggestionScreen _budgetScreen() =>
    AIBudgetSuggestionScreen(period: BudgetPeriod.monthly, startDate: DateTime(2027), currency: Currency.mmk);

void main() {
  setUp(() {
    PlatformInfo.isWeb = true; // no permission to ask for
    SharedPreferences.setMockInitialValues({'access_token': 't'});
    ApiService.httpClientOverride = MockClient((request) async {
      final body = switch (request.url.path) {
        '/api/budgets' || '/api/goals' || '/api/transactions' => <Object>[],
        '/api/accounts' => {'accounts': <Object>[]},
        '/api/notifications/preferences' => {
            'user_id': 'u1',
            'preferences': <String, dynamic>{},
            'updated_at': '2026-12-20T12:00:00Z',
            'daily_reminder_time': '20:00',
          },
        _ => <String, dynamic>{},
      };
      return http.Response(jsonEncode(body), 200, headers: {'content-type': 'application/json; charset=utf-8'});
    });
  });
  tearDown(() {
    PlatformInfo.isWeb = kIsWeb;
    ApiService.httpClientOverride = null;
  });

  group('budget ideas', () {
    testWidgets('working: he works it out, in place of the bar', (tester) async {
      final budgets = _Budgets();
      await _pump(tester, _budgetScreen(), budgets: budgets);
      expect(_plays(MascotMotion.calculate, loop: true), findsOneWidget);
      expect(find.byType(Mascot), findsOneWidget);
      expect(find.text(_en.mascotBudgetWorking), findsOneWidget);
      expect(find.text(_en.mascotBudgetLooking(Currency.mmk.nameFor('en'), 3)), findsOneWidget);
      expect(find.byType(LinearProgressIndicator), findsNothing);
      // Left while he moves.
      await tester.pumpWidget(const SizedBox());
      budgets.gate.complete(null);
      await tester.pump(const Duration(seconds: 1));
      expect(tester.takeException(), isNull);
    });

    testWidgets('an answer that comes at once: he and the error page are not seen before it', (tester) async {
      final budgets = _Budgets()..gate.complete(_idea(usedAi: true));
      tester.view.physicalSize = const Size(390, 844) * 3;
      tester.view.devicePixelRatio = 3;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(ChangeNotifierProvider<BudgetProvider>.value(
        value: budgets,
        child: MaterialApp(
          localizationsDelegates: const [AppLocalizations.delegate],
          supportedLocales: const [Locale('en')],
          home: _budgetScreen(),
        ),
      ));
      await tester.pump();
      expect(find.text(_en.mascotBudgetFailed), findsNothing);
      await tester.pump();
      expect(find.text(_en.useThisBudget, skipOffstage: false), findsNothing, reason: 'further down the list');
      expect(find.text(_en.mascotBudgetIdea), findsOneWidget);
    });

    testWidgets('ready: his idea first, once, also when he is scrolled back to', (tester) async {
      await _pump(tester, _budgetScreen(), budgets: _Budgets()..gate.complete(_idea(usedAi: true)));
      await tester.pumpAndSettle();
      expect(_plays(MascotMotion.idea), findsOneWidget);
      expect(_pose(MascotPose.ideaHappy), findsOneWidget);
      expect(tester.getBottomLeft(find.byType(Mascot)).dy, lessThan(tester.getTopLeft(find.text(_en.dataConfidence)).dy));
      expect(_progress(tester), MascotMotion.idea.restAt);

      await tester.drag(find.byType(Scrollable).first, const Offset(0, -3000));
      await tester.pumpAndSettle();
      expect(find.text(_en.useThisBudget), findsOneWidget);
      await tester.drag(find.byType(Scrollable).first, const Offset(0, 3000));
      await tester.pump();
      await tester.pump();
      expect(_progress(tester), MascotMotion.idea.restAt, reason: 'he started again');
      await tester.pumpAndSettle();
    });

    testWidgets('from the rules: not his idea, he is not there', (tester) async {
      await _pump(tester, _budgetScreen(), budgets: _Budgets()..gate.complete(_idea(usedAi: false)));
      await tester.pumpAndSettle();
      expect(find.text(_en.dataConfidence), findsOneWidget);
      expect(find.byType(Mascot), findsNothing);
      expect(find.text(_en.mascotBudgetIdea), findsNothing);
    });

    testWidgets('failed, then tried again', (tester) async {
      final budgets = _Budgets()
        ..error = _en.errorNetworkUnreachable
        ..gate.complete(null);
      await _pump(tester, _budgetScreen(), budgets: budgets);
      await tester.pumpAndSettle();
      expect(_plays(MascotMotion.shrug), findsOneWidget);
      expect(_pose(MascotPose.offlineSad), findsOneWidget);
      expect(find.text(_en.mascotOffline), findsOneWidget);
      expect(find.text(_en.errorNetworkUnreachable), findsOneWidget);

      budgets
        ..error = 'Failed (500)'
        ..gate = Completer();
      await tester.tap(find.text(_en.tryAgain));
      await _wait(tester);
      expect(_plays(MascotMotion.calculate, loop: true), findsOneWidget);
      budgets.gate.complete(null);
      await tester.pumpAndSettle();
      expect(_plays(MascotMotion.oops), findsOneWidget);
      expect(_pose(MascotPose.oopsSad), findsOneWidget);
      expect(find.text(_en.mascotOffline), findsNothing);
      final title = find.text(_en.mascotBudgetFailed);
      expect(title, findsOneWidget);
      expect(tester.widget<Text>(title).style?.color, isNull, reason: 'not in red');
      expect(find.text('Failed (500)'), findsOneWidget);
    });

    testWidgets('Create Budget: his face on the "ask" card', (tester) async {
      await _pump(tester, CreateBudgetScreen());
      await tester.pumpAndSettle();
      expect(_pose(MascotPose.face), findsOneWidget);
      expect(tester.getCenter(find.byType(Mascot)).dy,
          closeTo(tester.getCenter(find.text(_en.getAiPoweredBudgetSuggestions)).dy, 1));
    });
  });

  group('insights', () {
    testWidgets('working: his chart, about the week or the month; the switch stays', (tester) async {
      final gates = {'weekly': Completer<Insight>(), 'monthly': Completer<Insight>()};
      await _pump(tester, InsightsScreen(),
          insights: InsightProvider(fetcher: ({required language, required insightType}) => gates[insightType]!.future));
      expect(_plays(MascotMotion.chart, loop: true), findsOneWidget);
      expect(find.byType(Mascot), findsOneWidget);
      expect(find.byType(CircularProgressIndicator), findsNothing);
      expect(find.text(_en.mascotWeekWorking), findsOneWidget);
      expect(find.text(_en.thisMayTakeFewSeconds), findsOneWidget);

      await tester.tap(find.byKey(const ValueKey('insight-type-monthly')));
      await _wait(tester);
      expect(find.text(_en.mascotMonthWorking), findsOneWidget);
      expect(find.text(_en.mascotWeekWorking), findsNothing);

      // The month's comes; the week's, late, changes nothing.
      gates['monthly']!.complete(_insight('m'));
      await tester.pumpAndSettle();
      expect(find.text(_en.mascotInsightsReady), findsOneWidget);
      gates['weekly']!.complete(_insight('w'));
      await tester.pumpAndSettle();
      expect(find.text(_en.mascotInsightsReady), findsOneWidget);
    });

    testWidgets('just written: he says so above them, once', (tester) async {
      await _pump(tester, InsightsScreen(),
          insights:
              InsightProvider(fetcher: ({required language, required insightType}) async => _insight('new')));
      await tester.pumpAndSettle();
      expect(_plays(MascotMotion.celebrate), findsOneWidget);
      expect(tester.getBottomLeft(find.byType(Mascot)).dy,
          lessThan(tester.getTopLeft(find.byKey(const Key('insight-covers'))).dy));

      // The same ones again.
      await tester.drag(find.text(_en.mascotInsightsReady), const Offset(0, 400));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('insight-covers')), findsOneWidget);
      expect(find.byType(Mascot), findsNothing);
    });

    testWidgets('pulled down: he shows the wait, not the arrow too', (tester) async {
      var gate = Completer<Insight>()..complete(_insight('old', at: DateTime(2026)));
      await _pump(tester, InsightsScreen(),
          insights: InsightProvider(fetcher: ({required language, required insightType}) => gate.future));
      await tester.pumpAndSettle();
      gate = Completer();
      await tester.drag(find.byKey(const Key('insight-covers')), const Offset(0, 400));
      await _wait(tester);
      await _wait(tester);
      expect(_plays(MascotMotion.chart, loop: true), findsOneWidget);
      expect(find.byType(RefreshProgressIndicator), findsNothing);
      gate.complete(_insight('new'));
      await tester.pumpAndSettle();
      expect(find.text(_en.mascotInsightsReady), findsOneWidget, reason: 'written while the screen was open');
    });

    for (final (what, at) in [
      ('stored ones', () => DateTime.now().subtract(const Duration(minutes: 1))),
      ('a time after now (the clock of the phone is wrong)', () => DateTime.now().add(const Duration(minutes: 3))),
    ]) {
      testWidgets('$what: they open without him', (tester) async {
        await _pump(tester, InsightsScreen(),
            insights: InsightProvider(
                fetcher: ({required language, required insightType}) async => _insight('old', at: at())));
        await tester.pumpAndSettle();
        expect(find.byKey(const Key('insight-covers')), findsOneWidget);
        expect(find.byType(Mascot), findsNothing);
      });
    }

    testWidgets('nothing to report on yet: he says it himself; the switch stays', (tester) async {
      await _pump(tester, InsightsScreen(),
          insights: InsightProvider(
              fetcher: ({required language, required insightType}) async => _insight('p', welcome: true)));
      await tester.pumpAndSettle();
      expect(_plays(MascotMotion.idea), findsOneWidget);
      expect(find.text(_en.mascotNoInsightsTitle), findsOneWidget);
      expect(find.text(_en.mascotNoInsightsBody), findsOneWidget);
      expect(find.text(_en.mascotInsightsReady), findsNothing);
      expect(find.textContaining('Get Started'), findsNothing);
      for (final type in ['weekly', 'monthly', 'custom']) {
        expect(find.byKey(ValueKey('insight-type-$type')), findsOneWidget);
      }
    });

    testWidgets('failed: no connection, or otherwise', (tester) async {
      Object error = ApiException(_en.errorNetworkUnreachable);
      await _pump(tester, InsightsScreen(),
          insights: InsightProvider(fetcher: ({required language, required insightType}) async => throw error));
      await tester.pumpAndSettle();
      expect(_plays(MascotMotion.shrug), findsOneWidget);
      expect(find.text(_en.mascotOffline), findsOneWidget);
      expect(find.text(_en.errorNetworkUnreachable), findsOneWidget);

      error = ApiException('Server error', statusCode: 500);
      await tester.tap(find.text(_en.tryAgain));
      await tester.pumpAndSettle();
      expect(_plays(MascotMotion.oops), findsOneWidget);
      expect(find.text(_en.failedToLoadInsights), findsOneWidget);
      expect(find.text(_en.insightsServerError), findsOneWidget);
    });
  });

  group('custom report', () {
    late _Reports client;
    Future<CustomInsightProvider> open(WidgetTester tester, String status, {_Look look = _usual, Object? error}) async {
      client = _Reports(_report(status))..error = error;
      final provider =
          CustomInsightProvider(client: client, pollInterval: const Duration(hours: 1), onUsageChanged: () {});
      addTearDown(provider.dispose);
      await provider.load();
      await _pump(tester, const CustomInsightReportScreen(reportId: 'r1'), reports: provider, look: look);
      return provider;
    }

    testWidgets('being written, then ready: he says so', (tester) async {
      final provider = await open(tester, 'pending');
      expect(_plays(MascotMotion.laptop, loop: true), findsOneWidget);
      expect(find.text(_en.mascotReportWriting), findsOneWidget);
      expect(find.text(_en.mascotReportLeave), findsOneWidget);
      expect(find.byType(CircularProgressIndicator), findsNothing);

      // It is finished: he goes on until the text is here, with no spinner in between.
      client
        ..report = _report('ready')
        ..gate = Completer();
      await provider.load();
      await _wait(tester);
      expect(_plays(MascotMotion.laptop, loop: true), findsOneWidget);
      expect(find.byType(CircularProgressIndicator), findsNothing);

      client.gate!.complete();
      await tester.pumpAndSettle();
      expect(_plays(MascotMotion.celebrate), findsOneWidget);
      expect(find.text(_en.mascotReportReady), findsOneWidget);
      final him = tester.getRect(find.byType(Mascot));
      expect(him.top, greaterThan(tester.getRect(find.byKey(const Key('custom-report-header'))).bottom - 1));
      expect(him.bottom, lessThan(tester.getRect(find.byKey(const Key('custom-report-body'))).top));
    });

    testWidgets('ready when it is opened: he is not there', (tester) async {
      await open(tester, 'ready');
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('custom-report-body')), findsOneWidget);
      expect(find.byType(Mascot), findsNothing);
    });

    testWidgets('it could not be written; or was refused, which is not a mishap', (tester) async {
      final provider = await open(tester, 'pending');
      client.report = _report('failed');
      await provider.load();
      await tester.pumpAndSettle();
      expect(_plays(MascotMotion.oops), findsOneWidget);
      expect(find.text(_en.customStatusFailed), findsOneWidget);

      await open(tester, 'refused');
      await tester.pumpAndSettle();
      expect(find.text(_en.customStatusRefused), findsOneWidget);
      expect(find.byType(Mascot), findsNothing);
    });

    testWidgets('could not be opened: no connection, or otherwise in its own words', (tester) async {
      await open(tester, 'ready', error: ApiException(_en.errorRequestTimedOut));
      await tester.pumpAndSettle();
      expect(_plays(MascotMotion.shrug), findsOneWidget);
      expect(find.text(_en.mascotOffline), findsOneWidget);
      expect(find.text(_en.errorRequestTimedOut), findsOneWidget);

      client.error = ApiException('Server error', statusCode: 500);
      await tester.tap(find.byKey(const Key('custom-report-retry')));
      await tester.pumpAndSettle();
      expect(_plays(MascotMotion.oops), findsOneWidget);
      expect(find.text(_en.mascotOffline), findsNothing);
      expect(find.text('Server error'), findsOneWidget);
    });

    testWidgets('it fits', (tester) async {
      for (final look in _small) {
        for (final status in ['pending', 'failed']) {
          final reports = await open(tester, status, look: look);
          await _fits(tester, '$status $look');
          reports.reset(); // stops looking for the finished one
        }
      }
    });
  });

  group('limit sheet', () {
    Future<void> open(WidgetTester tester, String code, {_Look look = _usual}) async {
      await _pump(
        tester,
        Scaffold(
          body: Builder(
            builder: (context) =>
                TextButton(onPressed: () => showPlanLimitSheet(context, _limit(code)), child: const Text('open')),
          ),
        ),
        look: look,
      );
      await tester.tap(find.text('open'));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('plan-limit-title')), findsOneWidget);
    }

    testWidgets('used up: he is tired, in the middle', (tester) async {
      await open(tester, PlanLimitException.codeLimitReached);
      expect(_plays(MascotMotion.sleepy), findsOneWidget);
      expect(tester.getCenter(find.byType(Mascot)).dx, closeTo(195, 1));
      expect(find.byIcon(Icons.hourglass_bottom_rounded), findsNothing);
    });

    for (final (code, icon) in [
      (PlanLimitException.codeLocked, Icons.lock_rounded),
      (PlanLimitException.codeCostCap, Icons.bolt_rounded),
    ]) {
      testWidgets('$code keeps its icon: a rest would not help', (tester) async {
        await open(tester, code);
        expect(find.byIcon(icon), findsOneWidget);
        expect(find.byType(Mascot), findsNothing);
      });
    }

    testWidgets('it fits', (tester) async {
      for (final look in _small) {
        await open(tester, PlanLimitException.codeLimitReached, look: look);
        expect(tester.takeException(), isNull, reason: '$look');
        expect(tester.getRect(find.byKey(const Key('plan-limit-dismiss'))).bottom, lessThanOrEqualTo(640));
      }
    });
  });

  group('welcome guide', () {
    final next = find.byKey(WelcomeGuideScreen.nextKey);
    Future<void> goOn(WidgetTester tester) async {
      await tester.tap(next);
      await tester.pumpAndSettle();
    }

    testWidgets('page by page: hello, the reminder and ready move once', (tester) async {
      await _pump(tester, const WelcomeGuideScreen());
      await tester.pumpAndSettle();
      expect(_plays(MascotMotion.mingalaba), findsOneWidget);
      expect(_pose(MascotPose.aibuddyHappy), findsOneWidget);
      expect(tester.getSize(find.byType(Mascot)).height, 260);
      for (final title in [_en.welcomeCurrencyTitle, _en.welcomeAccountsTitle]) {
        await goOn(tester);
        expect(find.text(title), findsOneWidget);
        expect(find.byType(Mascot), findsNothing);
      }
      await goOn(tester);
      expect(_plays(MascotMotion.reminder), findsOneWidget);
      expect(_pose(MascotPose.mailHappy), findsOneWidget);
      expect(tester.getSize(find.byType(Mascot)).height, 160);
      await goOn(tester);
      expect(_plays(MascotMotion.quickadd), findsOneWidget);
      expect(_pose(MascotPose.quickaddJoy), findsOneWidget);
      expect(tester.getSize(find.byType(Mascot)).height, 260);
    });

    testWidgets('it fits, and Next stays on the screen', (tester) async {
      for (final look in _small) {
        final l = AppLocalizations(Locale(look.language));
        await _pump(tester, const WelcomeGuideScreen(), look: look);
        await tester.pumpAndSettle();
        for (final title in [
          l.welcomeHelloTitle,
          l.welcomeCurrencyTitle,
          l.welcomeAccountsTitle,
          l.welcomeReminderTitle,
        ]) {
          expect(find.text(title), findsOneWidget);
          expect(tester.getRect(next).bottom, lessThanOrEqualTo(640), reason: '$title $look');
          await _fits(tester, '$title $look');
          await goOn(tester);
        }
        expect(find.text(l.welcomeReadyTitle), findsOneWidget);
        await _fits(tester, 'ready $look');
        expect(find.text(l.welcomeGoHome).hitTestable(), findsOneWidget);
      }
    });
  });

  group('goal', () {
    testWidgets('reached: the trophy, once, and "You did it!" under him', (tester) async {
      await _pump(tester, GoalDetailScreen(goal: _goal(GoalStatus.achieved)));
      await tester.pumpAndSettle();
      expect(_plays(MascotMotion.trophy), findsOneWidget);
      expect(_progress(tester), MascotMotion.trophy.restAt);
      expect(tester.getSize(find.byType(Mascot)).height, 160);
      expect(tester.getTopLeft(find.text(_en.mascotGoalDone)).dy,
          greaterThanOrEqualTo(tester.getBottomLeft(find.byType(Mascot)).dy));
    });

    testWidgets('not reached: neither', (tester) async {
      await _pump(tester, GoalDetailScreen(goal: _goal(GoalStatus.active)));
      await tester.pumpAndSettle();
      expect(find.byType(Mascot), findsNothing);
      expect(find.text(_en.mascotGoalDone), findsNothing);
    });
  });

  testWidgets('the other pages fit on a small phone with larger text', (tester) async {
    for (final look in _small) {
      final waiting = _Budgets();
      await _pump(tester, _budgetScreen(), look: look, budgets: waiting);
      expect(_plays(MascotMotion.calculate, loop: true), findsOneWidget);
      await _fits(tester, 'budget, working $look');
      waiting.gate.complete(_idea(usedAi: true));
      await tester.pumpAndSettle();
      expect(_plays(MascotMotion.idea), findsOneWidget);
      await _fits(tester, 'budget, ready $look');
      await _pump(tester, _budgetScreen(), look: look, budgets: _Budgets()..gate.complete(null));
      await tester.pumpAndSettle();
      expect(_plays(MascotMotion.oops), findsOneWidget);
      await _fits(tester, 'budget, failed $look');
      if (look.language == 'en') {
        // Not in Myanmar: the button in its title bar is too wide there, with or without him.
        await _pump(tester, CreateBudgetScreen(), look: look);
        await _fits(tester, 'create budget $look');
      }

      final gate = Completer<Insight>();
      await _pump(tester, InsightsScreen(),
          look: look, insights: InsightProvider(fetcher: ({required language, required insightType}) => gate.future));
      expect(_plays(MascotMotion.chart, loop: true), findsOneWidget);
      await _fits(tester, 'insights, working $look');
      gate.complete(_insight('new'));
      await tester.pumpAndSettle();
      expect(_plays(MascotMotion.celebrate), findsOneWidget);
      await _fits(tester, 'insights, ready $look');
      await _pump(tester, InsightsScreen(),
          look: look,
          insights: InsightProvider(
              fetcher: ({required language, required insightType}) async => _insight('p', welcome: true)));
      await tester.pumpAndSettle();
      expect(_plays(MascotMotion.idea), findsOneWidget);
      await _fits(tester, 'insights, none yet $look');
      await _pump(tester, InsightsScreen(),
          look: look,
          insights: InsightProvider(
              fetcher: ({required language, required insightType}) async => throw ApiException(_en.errorRequestTimedOut)));
      await tester.pumpAndSettle();
      expect(_plays(MascotMotion.shrug), findsOneWidget);
      await _fits(tester, 'insights, failed $look');

      await _pump(tester, GoalDetailScreen(goal: _goal(GoalStatus.achieved)), look: look);
      await tester.pumpAndSettle();
      await _fits(tester, 'goal $look');
    }
  });

  testWidgets('animations off: he stands still and the words are there', (tester) async {
    const _Look off = (language: 'en', dark: false, text: 1, phone: Size(390, 844), off: true);
    await _pump(tester, _budgetScreen(), look: off, budgets: _Budgets());
    await tester.pumpAndSettle();
    expect(_progress(tester), MascotMotion.calculate.restAt);
    expect(find.text(_en.mascotBudgetWorking), findsOneWidget);

    await _pump(tester, InsightsScreen(),
        look: off,
        insights: InsightProvider(fetcher: ({required language, required insightType}) => Completer<Insight>().future));
    await tester.pumpAndSettle();
    expect(_progress(tester), MascotMotion.chart.restAt);
    expect(find.text(_en.mascotWeekWorking), findsOneWidget);

    final reports = CustomInsightProvider(
        client: _Reports(_report('pending')), pollInterval: const Duration(hours: 1), onUsageChanged: () {});
    addTearDown(reports.dispose);
    await _pump(tester, const CustomInsightReportScreen(reportId: 'r1'), look: off, reports: reports);
    await tester.pumpAndSettle();
    expect(_progress(tester), MascotMotion.laptop.restAt);
    expect(find.text(_en.mascotReportWriting), findsOneWidget);

    await _pump(tester, GoalDetailScreen(goal: _goal(GoalStatus.achieved)), look: off);
    await tester.pumpAndSettle();
    expect(_progress(tester), MascotMotion.trophy.restAt);
    expect(find.text(_en.mascotGoalDone), findsOneWidget);
  });
}
