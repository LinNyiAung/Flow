import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/goal.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/goal_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/goals/add_goal_screen.dart';
import 'package:frontend/screens/goals/goal_detail_screen.dart';
import 'package:frontend/screens/goals/goals_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/widgets/amount_placeholder.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

final _en = AppLocalizations(const Locale('en'));

/// A balance that comes, or fails, when the test says so.
class _Money extends TransactionProvider {
  Balance? _shown;
  bool _failed = false;

  void comes(double available, [Currency currency = Currency.mmk]) {
    _shown = Balance(
      currency: currency,
      balance: available,
      availableBalance: available,
      allocatedToGoals: 0,
      totalInflow: 0,
      totalOutflow: 0,
    );
    notifyListeners();
  }

  void fails() {
    _failed = true;
    notifyListeners();
  }

  @override
  Balance? get balance => _shown;
  @override
  bool balanceFailedIn(Currency currency) => _failed && balanceIn(currency) == null;
  @override
  Future<void> fetchBalance({Currency? currency}) async {}
}

class _Goals extends GoalProvider {
  final List<double?> sent = [];

  @override
  MultiCurrencyGoalsSummary? get multiCurrencySummary => MultiCurrencyGoalsSummary(
        totalGoals: 1,
        activeGoals: 1,
        achievedGoals: 0,
        currencySummaries: [
          CurrencySummary(
            currency: Currency.usd,
            activeGoals: 1,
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
  Future<void> fetchMultiCurrencySummary() async {}
  @override
  Future<bool> createGoal({
    required String name,
    required double targetAmount,
    DateTime? targetDate,
    required GoalType goalType,
    double initialContribution = 0.0,
    required Currency currency,
    String? saveKey,
  }) async {
    sent.add(initialContribution);
    return true;
  }
}

class _UsdAccount extends AuthProvider {
  @override
  Currency get defaultCurrency => Currency.usd;
}

class _NoNotifications extends NotificationProvider {
  @override
  Future<void> fetchUnreadCount() async {}
}

Goal _goal({double held = 150000, Currency currency = Currency.mmk}) {
  final now = DateTime.now();
  return Goal(
    id: 'g1',
    bookId: 'u1',
    name: 'Bike',
    targetAmount: 500000,
    currentAmount: held,
    goalType: GoalType.savings,
    status: GoalStatus.active,
    progressPercentage: 30,
    createdAt: now,
    updatedAt: now,
    currency: currency,
  );
}

Future<void> _pump(WidgetTester tester, Widget screen,
    {required _Money money, _Goals? goals, AuthProvider? auth}) async {
  tester.view.physicalSize = const Size(390 * 3, 1600 * 3);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => auth ?? AuthProvider()),
      ChangeNotifierProvider<GoalProvider>.value(value: goals ?? _Goals()),
      ChangeNotifierProvider<TransactionProvider>.value(value: money),
      ChangeNotifierProvider<NotificationProvider>(create: (_) => _NoNotifications()),
    ],
    child: MaterialApp(
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
      ],
      supportedLocales: const [Locale('en'), Locale('my')],
      home: screen,
    ),
  ));
}

Future<void> _settle(WidgetTester tester) async {
  await tester.pump();
  await tester.pump(const Duration(seconds: 1));
}

Future<void> _openFunds(WidgetTester tester, _Money money, {Goal? goal}) async {
  await _pump(tester, GoalDetailScreen(goal: goal ?? _goal()), money: money);
  await _settle(tester);
  await tester.tap(find.text(_en.manageFunds));
  await _settle(tester);
}

final _sheet = find.byType(BottomSheet);
Finder _inSheet(Finder f) => find.descendant(of: _sheet, matching: f);
String _available(double amount, [Currency currency = Currency.mmk]) =>
    '${_en.available}: ${formatMoney(amount, currency)}';

void main() {
  setUp(() => SharedPreferences.setMockInitialValues({}));

  group('Manage funds', () {
    testWidgets('Withdraw shows what is in the goal, Add what is available to spend', (tester) async {
      final money = _Money()..comes(1673189);
      await _openFunds(tester, money);
      expect(_inSheet(find.text(_available(1673189))), findsOneWidget);

      await tester.tap(_inSheet(find.text(_en.withdraw)).first);
      await tester.pump();
      expect(_inSheet(find.text(_available(150000))), findsOneWidget);
      expect(_inSheet(find.text(_available(1673189))), findsNothing);

      await tester.tap(_inSheet(find.text(_en.add)).first);
      await tester.pump();
      expect(_inSheet(find.text(_available(1673189))), findsOneWidget);
    });

    testWidgets('a balance that is still loading is not shown as 0, and the shares can be used', (tester) async {
      final money = _Money();
      await _openFunds(tester, money);
      expect(_inSheet(find.byType(AmountPlaceholder)), findsOneWidget);
      expect(_inSheet(find.text(_available(0))), findsNothing);

      // 25% of what the goal still needs: not cut to a balance nobody knows.
      await tester.tap(find.widgetWithText(OutlinedButton, '25%'));
      await tester.pump();
      expect(tester.widget<TextField>(_inSheet(find.byType(TextField))).controller!.text, '87500');

      money.comes(50000);
      await tester.pump();
      expect(_inSheet(find.byType(AmountPlaceholder)), findsNothing);
      expect(_inSheet(find.text(_available(50000))), findsOneWidget);
      await tester.tap(find.widgetWithText(OutlinedButton, '25%'));
      await tester.pump();
      expect(tester.widget<TextField>(_inSheet(find.byType(TextField))).controller!.text, '50000');
    });

    testWidgets('a balance that could not be loaded is a dash; another currency\'s says nothing', (tester) async {
      final money = _Money()..comes(200, Currency.usd);
      await _openFunds(tester, money);
      expect(_inSheet(find.byType(AmountPlaceholder)), findsOneWidget);

      money.fails();
      await tester.pump();
      expect(_inSheet(find.byType(AmountPlaceholder)), findsNothing);
      expect(_inSheet(find.text('${_en.available}: $unknownAmount')), findsOneWidget);

      // What is in the goal is known all the same.
      await tester.tap(_inSheet(find.text(_en.withdraw)).first);
      await tester.pump();
      expect(_inSheet(find.text(_available(150000))), findsOneWidget);
    });
  });

  group('a new goal', () {
    Future<void> fill(WidgetTester tester, String initial) async {
      final fields = find.byType(TextFormField);
      await tester.enterText(fields.at(0), 'Bike');
      await tester.enterText(fields.at(1), '500000');
      await tester.enterText(fields.at(2), initial);
      await tester.pump();
    }

    testWidgets('while the balance is unknown it is not 0 and not too little', (tester) async {
      final money = _Money();
      final goals = _Goals();
      await _pump(tester, AddGoalScreen(), money: money, goals: goals);
      await _settle(tester);
      expect(find.byType(AmountPlaceholder), findsOneWidget);
      expect(find.text(formatMoney(0, Currency.mmk)), findsNothing);

      await fill(tester, '1000');
      // Nothing is said about what would be left of it.
      expect(find.text(_en.leftAfterThisGoal(formatMoney(-1000, Currency.mmk))), findsNothing);

      money.fails();
      await tester.pump();
      expect(find.byType(AmountPlaceholder), findsNothing);
      expect(find.text(unknownAmount), findsOneWidget);

      await tester.tap(find.text(_en.createGoal));
      await _settle(tester);
      expect(find.text(_en.insufficientBalance), findsNothing);
      expect(goals.sent, [1000]); // the server checks it
    });

    testWidgets('a known balance that is too small is still said', (tester) async {
      final money = _Money()..comes(500);
      final goals = _Goals();
      await _pump(tester, AddGoalScreen(), money: money, goals: goals);
      await _settle(tester);
      await fill(tester, '1000');
      await tester.tap(find.text(_en.createGoal));
      await _settle(tester);
      expect(find.text(_en.insufficientBalance), findsOneWidget);
      expect(goals.sent, isEmpty);
    });
  });

  testWidgets('the goals list starts in the book\'s currency, not with 0 kyat', (tester) async {
    await _pump(tester, GoalsScreen(), money: _Money(), auth: _UsdAccount());
    await tester.pump(); // the texts are loaded: the screen's very first frame
    expect(find.text(formatMoney(1500, Currency.usd)), findsOneWidget);
    expect(find.text(formatMoney(0, Currency.mmk)), findsNothing);
    await _settle(tester);
  });

  test('a balance in one currency is not one in another, and neither is its failure', () async {
    SharedPreferences.setMockInitialValues({'access_token': 'tok'});
    addTearDown(() => ApiService.httpClientOverride = null);
    ApiService.httpClientOverride = MockClient((request) async => request.url.queryParameters['currency'] == 'usd'
        ? http.Response(
            '{"currency":"usd","balance":200,"available_balance":200,"allocated_to_goals":0,'
            '"total_inflow":200,"total_outflow":0}',
            200,
            headers: {'content-type': 'application/json'})
        : http.Response('{}', 500));
    final money = TransactionProvider();
    await money.fetchBalance(currency: Currency.usd);
    expect(money.balanceIn(Currency.usd)!.availableBalance, 200);
    expect(money.balanceIn(Currency.mmk), isNull);
    expect(money.balanceFailedIn(Currency.mmk), isFalse);

    await money.fetchBalance(currency: Currency.mmk);
    expect(money.balanceFailedIn(Currency.mmk), isTrue);
    expect(money.balanceFailedIn(Currency.usd), isFalse); // that one is known
  });
}
