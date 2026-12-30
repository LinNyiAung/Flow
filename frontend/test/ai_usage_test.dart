import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/plan_status.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/screens/subscription/subscription_screen.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/widgets/plan_usage_line.dart';
import 'package:frontend/widgets/progress_meter.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

FeatureAllowance _counted(int remaining, int limit, String period, DateTime resetsAt) => FeatureAllowance(
      mode: 'counted',
      limit: limit,
      period: period,
      used: limit - remaining,
      remaining: remaining,
      resetsAt: resetsAt,
    );

const _locked = FeatureAllowance(mode: 'locked');
const _included = FeatureAllowance(mode: 'included');

/// Free: chat and entries counted, budget ideas used up, translation without a count.
final _free = <String, FeatureAllowance>{
  PlanFeature.chat: _counted(3, 5, 'week', DateTime(2027, 1, 4)),
  PlanFeature.chatAdvanced: _locked,
  PlanFeature.insightTranslation: _included,
  PlanFeature.insightCustom: _locked,
  PlanFeature.entry: _counted(12, 20, 'month', DateTime(2027, 1, 1)),
  PlanFeature.budgetSuggestion: _counted(0, 1, 'month', DateTime(2027, 1, 1)),
  PlanFeature.reports: _locked,
};

Future<void> _open(
  WidgetTester tester, {
  Map<String, FeatureAllowance>? features,
  String language = 'en',
  Size size = const Size(390, 844),
  double textScale = 1,
  bool fromLine = false,
  bool tappable = true,
}) async {
  tester.view.physicalSize = size * 3;
  tester.view.devicePixelRatio = 3;
  tester.platformDispatcher.textScaleFactorTestValue = textScale;
  addTearDown(tester.view.reset);
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  final plans = PlanProvider(loader: () async => PlanStatus(plan: Plan.free, features: features ?? _free));
  await plans.refresh();
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider(create: (_) => AuthProvider()),
      ChangeNotifierProvider<PlanProvider>.value(value: plans),
    ],
    child: MaterialApp(
      locale: Locale(language),
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      supportedLocales: const [Locale('en'), Locale('my')],
      routes: {'/subscription': (_) => SubscriptionScreen()},
      home: fromLine
          ? Scaffold(body: Center(child: PlanUsageLine(feature: PlanFeature.chat, tappable: tappable)))
          : SubscriptionScreen(),
    ),
  ));
  await tester.pumpAndSettle();
}

Finder _row(String feature) => find.byKey(Key('ai-usage-$feature'));
Finder _inRow(String feature, Finder what) => find.descendant(of: _row(feature), matching: what);

void main() {
  setUp(() => SharedPreferences.setMockInitialValues({'access_token': 'tok'}));

  testWidgets('every counted feature says what is left and when it starts again', (tester) async {
    await _open(tester);
    expect(find.text('Your AI usage'), findsOneWidget);
    expect(_inRow('chat', find.text('3 of 5 left this week')), findsOneWidget);
    expect(_inRow('chat', find.text('Starts again Monday, 4 January')), findsOneWidget);
    expect(_inRow('entry', find.text('12 of 20 left this month')), findsOneWidget);
    expect(_inRow('entry', find.text('Starts again Friday, 1 January')), findsOneWidget);
    // The bar fills as the feature is used.
    double bar(String f) => tester.widget<ProgressMeter>(_inRow(f, find.byType(ProgressMeter))).value;
    expect(bar('chat'), closeTo(0.4, 0.001));
    expect(bar('entry'), closeTo(0.4, 0.001));
  });

  testWidgets('a used-up feature is a full bar in the error colour', (tester) async {
    await _open(tester);
    final scheme = Theme.of(tester.element(_row('budget_suggestion'))).colorScheme;
    final bar = tester.widget<ProgressMeter>(_inRow('budget_suggestion', find.byType(ProgressMeter)));
    expect((bar.value, bar.overrideColor), (1.0, scheme.error));
    final text = tester.widget<Text>(_inRow('budget_suggestion', find.text('0 of 1 left this month')));
    expect(text.style!.color, scheme.error);
  });

  testWidgets('no count: "Included" without a bar; not in the plan: one line; reports are not AI', (tester) async {
    await _open(tester);
    expect(_inRow('insight_translation', find.text('Included')), findsOneWidget);
    expect(_inRow('insight_translation', find.byType(ProgressMeter)), findsNothing);
    expect(_row('chat_advanced'), findsNothing);
    expect(tester.widget<Text>(find.byKey(const Key('ai-usage-locked'))).data,
        'Not included in your plan: Advanced chat, Custom insights');
  });

  testWidgets('nothing is shown when the server names no AI feature', (tester) async {
    await _open(tester, features: const {PlanFeature.reports: _locked});
    expect(find.text('Your AI usage'), findsNothing);
  });

  testWidgets('a row is read as one', (tester) async {
    final semantics = tester.ensureSemantics();
    await _open(tester);
    expect(find.bySemanticsLabel(RegExp(r'^Ko Toe Pwar chat\n3 of 5 left this week\nStarts again Monday, 4 January$')),
        findsOneWidget);
    semantics.dispose();
  });

  testWidgets('the small line on an AI screen opens the usage of all features, and back returns', (tester) async {
    await _open(tester, fromLine: true, size: const Size(360, 640));
    await tester.tap(find.byKey(const Key('plan-usage-chat')));
    await tester.pumpAndSettle();
    expect(find.byType(SubscriptionScreen), findsOneWidget);
    // In view at once, though the free month offer comes before it.
    expect(find.text('Your AI usage').hitTestable(), findsOneWidget);
    expect(_row('chat').hitTestable(), findsOneWidget);
    await tester.pageBack();
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('plan-usage-chat')), findsOneWidget);
  });

  testWidgets('the small line can be held still', (tester) async {
    await _open(tester, fromLine: true, tappable: false);
    expect(find.byIcon(Icons.chevron_right_rounded), findsNothing);
    await tester.tap(find.byKey(const Key('plan-usage-chat')));
    await tester.pumpAndSettle();
    expect(find.byType(SubscriptionScreen), findsNothing);
  });

  for (final language in ['en', 'my']) {
    for (final scale in [1.0, 2.0]) {
      testWidgets('fits a narrow phone ($language, text x$scale)', (tester) async {
        await _open(tester, language: language, size: const Size(320, 640), textScale: scale);
        expect(tester.takeException(), isNull);
        final l = AppLocalizations(Locale(language));
        expect(find.text(l.aiUsageTitle), findsOneWidget);
      });
    }
  }
}
