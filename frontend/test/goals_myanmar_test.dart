import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/goal.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/goal_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/goals/goal_detail_screen.dart';
import 'package:frontend/screens/goals/goals_screen.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _FakeGoals extends GoalProvider {
  _FakeGoals(this.fixed);
  final List<Goal> fixed;
  @override
  List<Goal> get goals => fixed;
  @override
  bool get isLoading => false;
  @override
  MultiCurrencyGoalsSummary? get multiCurrencySummary => MultiCurrencyGoalsSummary(
        totalGoals: 2,
        activeGoals: 2,
        achievedGoals: 0,
        currencySummaries: [
          CurrencySummary(
            currency: Currency.usd,
            activeGoals: 2,
            achievedGoals: 0,
            totalAllocated: 1500,
            totalTarget: 5800,
            overallProgress: 25.9,
          ),
        ],
      );
  @override
  Future<void> fetchGoals({GoalStatus? statusFilter, Currency? currency}) async {}
  @override
  Future<void> fetchSummary({Currency? currency}) async {}
  @override
  Future<void> fetchMultiCurrencySummary() async {}
}

class _FakeTransactions extends TransactionProvider {
  @override
  Future<void> fetchBalance({Currency? currency}) async {}
}

class _FakeNotifications extends NotificationProvider {
  @override
  Future<void> fetchUnreadCount() async {}
}

final _now = DateTime.now();
final _overdueDate = DateTime(_now.year, _now.month, _now.day - 4);

Goal _goal(String id, String name, {DateTime? targetDate}) => Goal(
      id: id,
      bookId: 'u1',
      name: name,
      targetAmount: 2900,
      currentAmount: 750,
      targetDate: targetDate,
      goalType: GoalType.large_purchase,
      status: GoalStatus.active,
      progressPercentage: 25.9,
      createdAt: _now,
      updatedAt: _now,
      currency: Currency.usd,
    );

/// A person whose default currency is dollars.
class _DollarPerson extends AuthProvider {
  @override
  Currency get defaultCurrency => Currency.usd;
}

Future<void> _pump(WidgetTester tester, Locale locale, {Widget? home}) async {
  tester.view.physicalSize = const Size(360 * 3, 1400 * 3);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => _DollarPerson()),
      ChangeNotifierProvider<GoalProvider>(
        create: (_) => _FakeGoals([
          _goal('g1', 'Laptop', targetDate: _overdueDate),
          _goal('g2', 'Motorbike'),
        ]),
      ),
      ChangeNotifierProvider<TransactionProvider>(create: (_) => _FakeTransactions()),
      ChangeNotifierProvider<NotificationProvider>(create: (_) => _FakeNotifications()),
    ],
    child: MaterialApp(
      locale: locale,
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      supportedLocales: const [Locale('en'), Locale('my')],
      home: home ?? GoalsScreen(),
    ),
  ));
  await tester.pumpAndSettle();
}

void main() {
  setUp(() => SharedPreferences.setMockInitialValues({}));
  final my = AppLocalizations(const Locale('my'));

  testWidgets('English: goal type and hero read as before', (tester) async {
    await _pump(tester, const Locale('en'));
    expect(find.text('LARGE PURCHASE'), findsOneWidget);
    expect(find.text(r'of $5,800.00 · 2 Goals'), findsOneWidget);
    // The hero amount is one run, like the other heroes: "$1,500.00".
    expect(find.text(r'$1,500.00'), findsOneWidget);
    expect(find.text('Overdue · was due ${AppDates.compactDayIn(_overdueDate)}'), findsOneWidget);
  });

  testWidgets('Myanmar 360: goal type, due date and hero are in Myanmar', (tester) async {
    await _pump(tester, const Locale('my'));
    expect(tester.takeException(), isNull);

    expect(find.text('LARGE PURCHASE'), findsNothing);
    expect(find.text(my.goalTypeLabel(GoalType.large_purchase)), findsOneWidget);
    expect(find.textContaining(RegExp(r'^of ')), findsNothing);
    expect(find.text('${my.ofAmount(r'$5,800.00')} · ${my.goalCount(2)}'), findsOneWidget);

    final overdue = find.text(my.goalOverdueWasDue(AppDates.compactDayIn(_overdueDate, locale: 'my')));
    expect(overdue, findsOneWidget);
    expect(find.textContaining(RegExp(r'Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec')), findsNothing);
    // The overdue line wraps rather than ending in "…".
    expect(tester.renderObject<RenderParagraph>(overdue).didExceedMaxLines, isFalse);
  });

  test('one goal is "1 Goal"', () {
    expect(AppLocalizations(const Locale('en')).goalCount(1), '1 Goal');
    expect(AppLocalizations(const Locale('en')).goalCount(2), '2 Goals');
    expect(AppLocalizations(const Locale('en')).goalCount(0), '0 Goals');
  });

  testWidgets('Myanmar 360: every filter chip is on screen', (tester) async {
    await _pump(tester, const Locale('my'));
    for (final label in [my.filterChipAll, my.active, my.achieved]) {
      final rect = tester.getRect(find.widgetWithText(ChoiceChip, label));
      expect(rect.left, greaterThanOrEqualTo(0), reason: label);
      expect(rect.right, lessThanOrEqualTo(360), reason: label);
    }
  });

  testWidgets('Myanmar 360: goal detail hero and type label are in Myanmar', (tester) async {
    await _pump(tester, const Locale('my'), home: GoalDetailScreen(goal: _goal('g1', 'Laptop', targetDate: _overdueDate)));
    expect(tester.takeException(), isNull);
    expect(find.textContaining(RegExp(r'^of ')), findsNothing);
    expect(find.text(my.ofAmount(r'$2,900.00')), findsOneWidget);
    expect(find.textContaining('LARGE PURCHASE'), findsNothing);
    expect(find.textContaining(my.goalTypeLabel(GoalType.large_purchase)), findsOneWidget);
    expect(find.textContaining(' to go'), findsNothing);
    expect(find.text(my.amountToGo(r'$2,150.00')), findsOneWidget);
  });
}
