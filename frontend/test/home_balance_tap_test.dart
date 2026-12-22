import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/budget.dart';
import 'package:frontend/models/goal.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/budget_provider.dart';
import 'package:frontend/providers/chat_provider.dart';
import 'package:frontend/providers/goal_provider.dart';
import 'package:frontend/providers/insight_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/home/home_screen.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/widgets/hero_card.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _FakeTransactions extends TransactionProvider {
  _FakeTransactions(this.fixed);
  final List<Transaction> fixed;
  int balanceFetches = 0;
  @override
  List<Transaction> get transactions => fixed;
  @override
  List<Transaction> get weekOutflows => const [];
  @override
  Balance? get balance => Balance(
    currency: Currency.mmk,
    balance: 2500000,
    availableBalance: 2000000,
    allocatedToGoals: 500000,
    totalInflow: 3000000,
    totalOutflow: 500000,
  );
  @override
  bool get isLoading => false;
  @override
  Future<void> fetchTransactions({
    int? limit,
    int? skip,
    TransactionType? type,
    DateTime? startDate,
    DateTime? endDate,
    Currency? currency,
  }) async {}
  @override
  Future<void> fetchWeekSpending({DateTime? today}) async {}
  @override
  Future<void> fetchBalance({Currency? currency}) async {
    balanceFetches++;
  }
}

class _FakeBudgets extends BudgetProvider {
  _FakeBudgets(this.fixed);
  final List<Budget> fixed;
  @override
  List<Budget> get budgets => fixed;
  @override
  List<Budget> get activeBudgets => fixed;
  @override
  bool get isLoading => false;
  @override
  Future<void> fetchBudgets({
    bool activeOnly = false,
    BudgetPeriod? period,
    Currency? currency,
  }) async {}
  @override
  Future<void> fetchMultiCurrencySummary() async {}
}

class _FakeGoals extends GoalProvider {
  _FakeGoals(this.fixed);
  final List<Goal> fixed;
  @override
  List<Goal> get goals => fixed;
  @override
  List<Goal> get activeGoals => fixed;
  @override
  bool get isLoading => false;
  @override
  Future<void> fetchGoals({
    GoalStatus? statusFilter,
    Currency? currency,
  }) async {}
  @override
  Future<void> fetchSummary({Currency? currency}) async {}
  @override
  Future<void> fetchMultiCurrencySummary() async {}
}

class _FakeChat extends ChatProvider {
  @override
  Future<void> loadChatHistory() async {}
}

class _FakeNotifications extends NotificationProvider {
  @override
  Future<void> fetchUnreadCount() async {}
}

Budget _budget() {
  final now = DateTime.now();
  return Budget(
    id: 'b1',
    bookId: 'u1',
    name: 'Monthly essentials',
    period: BudgetPeriod.monthly,
    startDate: DateTime(now.year, now.month, 1),
    endDate: DateTime(now.year, now.month, now.day + 19, 23, 59),
    categoryBudgets: [],
    totalBudget: 1500,
    totalSpent: 188.5,
    remainingBudget: 1311.5,
    percentageUsed: 12.6,
    status: BudgetStatus.active,
    isActive: true,
    createdAt: now,
    updatedAt: now,
    currency: Currency.usd,
  );
}

Goal _goal() {
  final now = DateTime.now();
  return Goal(
    id: 'g1',
    bookId: 'u1',
    name: 'New laptop',
    targetAmount: 5800,
    currentAmount: 1200,
    goalType: GoalType.large_purchase,
    status: GoalStatus.active,
    progressPercentage: 20.7,
    createdAt: now,
    updatedAt: now,
    currency: Currency.usd,
  );
}

Transaction _salary() {
  final now = DateTime.now();
  return Transaction(
    id: 't1',
    bookId: 'u1',
    type: TransactionType.inflow,
    mainCategory: 'Employment Income',
    subCategory: 'Salary',
    date: now,
    amount: 1800000,
    currency: Currency.mmk,
    createdAt: now,
    updatedAt: now,
  );
}

class _FamilyBook extends BookModeProvider {
  @override
  bool get isFamily => true;
}

Future<_FakeTransactions> _pumpHome(
  WidgetTester tester, {
  bool family = false,
}) async {
  tester.view.physicalSize = const Size(390 * 3, 2600 * 3);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  final tx = _FakeTransactions([_salary()]);
  await tester.pumpWidget(
    MultiProvider(
      providers: [
        ChangeNotifierProvider<AuthProvider>(create: (_) => AuthProvider()),
        ChangeNotifierProvider<TransactionProvider>.value(value: tx),
        ChangeNotifierProvider<BudgetProvider>(
          create: (_) => _FakeBudgets([_budget()]),
        ),
        ChangeNotifierProvider<GoalProvider>(
          create: (_) => _FakeGoals([_goal()]),
        ),
        ChangeNotifierProvider<ChatProvider>(create: (_) => _FakeChat()),
        ChangeNotifierProvider<InsightProvider>(
          create: (_) => InsightProvider(),
        ),
        ChangeNotifierProvider<NotificationProvider>(
          create: (_) => _FakeNotifications(),
        ),
        ChangeNotifierProvider<PlanProvider>(create: (_) => PlanProvider()),
        if (family)
          ChangeNotifierProvider<BookModeProvider>(
            create: (_) => _FamilyBook(),
          ),
      ],
      child: MaterialApp(
        localizationsDelegates: const [
          AppLocalizations.delegate,
          GlobalMaterialLocalizations.delegate,
          GlobalWidgetsLocalizations.delegate,
          GlobalCupertinoLocalizations.delegate,
        ],
        supportedLocales: const [Locale('en'), Locale('my')],
        routes: {
          '/accounts': (context) => Scaffold(
            appBar: AppBar(title: const Text('Accounts page')),
            body: TextButton(
              onPressed: () => Navigator.pop(context),
              child: const Text('back'),
            ),
          ),
        },
        home: const HomeScreen(),
      ),
    ),
  );
  await tester.pumpAndSettle();
  return tx;
}

void main() {
  setUp(() => SharedPreferences.setMockInitialValues({}));

  testWidgets(
    'Personal: the balance is a button that opens /accounts and Home refreshes on return',
    (tester) async {
      final semantics = tester.ensureSemantics();
      final tx = await _pumpHome(tester);
      try {
        final hero = find.bySemanticsLabel(RegExp('Accounts'));
        expect(hero, findsOneWidget);
        expect(
          find.ancestor(
            of: find.textContaining('2,500,000').first,
            matching: find.byType(InkWell),
          ),
          findsWidgets,
        );
        // The press ink is drawn above the card's fill: the InkWell's Material is the card itself.
        final ink = find
            .descendant(
              of: find.byType(HeroCard),
              matching: find.byType(InkWell),
            )
            .first;
        final material = tester.widget<Material>(
          find.ancestor(of: ink, matching: find.byType(Material)).first,
        );
        expect(
          material.color,
          Theme.of(tester.element(hero)).colorScheme.primaryContainer,
        );
        expect(material.borderRadius, BorderRadius.circular(24));
        expect(
          tester.widget<InkWell>(ink).borderRadius,
          BorderRadius.circular(24),
        );
        // The currency chip inside the card keeps its own tap.
        await tester.tap(
          find.descendant(
            of: find.byType(HeroCard),
            matching: find.byIcon(Icons.expand_more_rounded),
          ),
        );
        await tester.pumpAndSettle();
        expect(find.text('Accounts page'), findsNothing);
        final before = tx.balanceFetches;
        await tester.tap(hero);
        await tester.pumpAndSettle();
        expect(find.text('Accounts page'), findsOneWidget);
        await tester.tap(find.text('back'));
        await tester.pumpAndSettle();
        expect(find.text('Accounts page'), findsNothing);
        expect(
          tx.balanceFetches,
          greaterThan(before),
          reason: 'balances are fetched again after returning',
        );
      } finally {
        semantics.dispose();
      }
    },
  );

  testWidgets('Family: the balance does nothing', (tester) async {
    final semantics = tester.ensureSemantics();
    try {
      await _pumpHome(tester, family: true);
      expect(find.bySemanticsLabel(RegExp('Accounts')), findsNothing);
      await tester.tap(find.textContaining('2,500,000').first);
      await tester.pumpAndSettle();
      expect(find.text('Accounts page'), findsNothing);
    } finally {
      semantics.dispose();
    }
  });
}
