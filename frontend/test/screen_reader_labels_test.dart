import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/semantics.dart';
import 'package:flutter/services.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/budget.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/family_spending.dart';
import 'package:frontend/models/goal.dart';
import 'package:frontend/models/repeat.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/models/voice_image_models.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/budget_provider.dart';
import 'package:frontend/providers/chat_provider.dart';
import 'package:frontend/providers/custom_insight_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/feedback_provider.dart';
import 'package:frontend/providers/goal_provider.dart';
import 'package:frontend/providers/insight_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/providers/repeat_provider.dart';
import 'package:frontend/providers/theme_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/accounts/accounts_screen.dart';
import 'package:frontend/screens/accounts/move_money_screen.dart';
import 'package:frontend/screens/ai/ai_chat_screen.dart';
import 'package:frontend/screens/auth/forgot_password_screen.dart';
import 'package:frontend/screens/auth/login_screen.dart';
import 'package:frontend/screens/auth/register_screen.dart';
import 'package:frontend/screens/auth/verify_email_screen.dart';
import 'package:frontend/screens/budgets/ai_budget_suggestion_screen.dart';
import 'package:frontend/screens/budgets/budget_detail_screen.dart';
import 'package:frontend/screens/budgets/budgets_screen.dart';
import 'package:frontend/screens/budgets/create_budget_screen.dart';
import 'package:frontend/screens/budgets/edit_budget_screen.dart';
import 'package:frontend/screens/charts/inflow_analytics_screen.dart';
import 'package:frontend/screens/charts/outflow_analytics_screen.dart';
import 'package:frontend/screens/family/family_screen.dart';
import 'package:frontend/screens/family/family_spending_screen.dart';
import 'package:frontend/screens/goals/add_goal_screen.dart';
import 'package:frontend/screens/goals/goal_detail_screen.dart';
import 'package:frontend/screens/goals/goal_history_screen.dart';
import 'package:frontend/screens/goals/goals_screen.dart';
import 'package:frontend/screens/home/home_screen.dart';
import 'package:frontend/screens/insights/insights_screen.dart';
import 'package:frontend/screens/notifications/notifications_screen.dart';
import 'package:frontend/screens/repeats/repeat_screen.dart';
import 'package:frontend/screens/repeats/repeats_screen.dart';
import 'package:frontend/screens/report/reports_screen.dart';
import 'package:frontend/screens/settings/change_password_screen.dart';
import 'package:frontend/screens/settings/currency_settings_screen.dart';
import 'package:frontend/screens/settings/edit_profile_screen.dart';
import 'package:frontend/screens/settings/feedback_screen.dart';
import 'package:frontend/screens/settings/language_settings_screen.dart';
import 'package:frontend/screens/settings/notification_settings_screen.dart';
import 'package:frontend/screens/settings/settings_screen.dart';
import 'package:frontend/screens/settings/theme_settings_screen.dart';
import 'package:frontend/screens/subscription/subscription_screen.dart';
import 'package:frontend/screens/transactions/add_transaction_screen.dart';
import 'package:frontend/screens/transactions/edit_transaction_screen.dart';
import 'package:frontend/screens/transactions/image_input_screen.dart';
import 'package:frontend/screens/transactions/split_entry_screen.dart';
import 'package:frontend/screens/transactions/transactions_list_screen.dart';
import 'package:frontend/screens/transactions/voice_input_screen.dart';
import 'package:frontend/screens/welcome/welcome_guide_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/widgets/added_entries.dart';
import 'package:frontend/widgets/entries_save.dart';
import 'package:frontend/widgets/entry_form.dart';
import 'package:frontend/widgets/entry_rows.dart';
import 'package:frontend/widgets/notification_bell.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _Auth extends AuthProvider {
  @override
  User get user => User(
        id: 'u1',
        name: 'Aye',
        email: 'a@example.com',
        createdAt: DateTime(2025),
        plan: Plan.plus,
        subscriptionExpiresAt: DateTime.now().add(const Duration(days: 20)),
        defaultCurrency: Currency.mmk,
      );
  @override
  bool get isPaid => true;
  @override
  Plan get plan => Plan.plus;
  @override
  Currency get defaultCurrency => Currency.mmk;
}

class _Bell extends NotificationProvider {
  _Bell([this.unread = 12]);
  final int unread;
  @override
  int get unreadCount => unread;
  @override
  Future<void> fetchUnreadCount() async {}
}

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

const _at = '2026-11-10T12:00:00Z';

const _entry = {
  'id': 't1',
  'book_id': 'u1',
  'type': 'outflow',
  'main_category': 'Food',
  'sub_category': 'Lunch',
  'description': 'Mohinga',
  'date': _at,
  'amount': 1200,
  'currency': 'mmk',
  'created_at': _at,
  'updated_at': _at,
};

const _goal = {
  'id': 'g1',
  'book_id': 'u1',
  'name': 'Bike',
  'target_amount': 500000,
  'current_amount': 100000,
  'goal_type': 'savings',
  'status': 'active',
  'progress_percentage': 20,
  'created_at': _at,
  'updated_at': _at,
  'currency': 'mmk',
};

const _budget = {
  'id': 'b1',
  'book_id': 'u1',
  'name': 'Home',
  'period': 'monthly',
  'start_date': '2026-12-01',
  'end_date': '2026-12-31',
  'category_budgets': [
    {'main_category': 'Food', 'allocated_amount': 1000, 'spent_amount': 10, 'percentage_used': 1, 'is_exceeded': false},
  ],
  'total_budget': 1000,
  'total_spent': 10,
  'remaining_budget': 990,
  'percentage_used': 1,
  'status': 'active',
  'is_active': true,
  'created_at': _at,
  'updated_at': _at,
  'currency': 'mmk',
};

const _repeat = {
  'id': 'r1',
  'book_id': 'u1',
  'type': 'outflow',
  'main_category': 'Food',
  'sub_category': 'Lunch',
  'amount': 1200,
  'currency': 'mmk',
  'schedule': {'frequency': 'monthly', 'day_of_month': 5, 'end_date': '2027-05-05'},
  'starts_at': '2026-11-10T12:00:00',
  'status': 'active',
  'next_date': '2027-01-05',
  'can_change': true,
  'can_stop': true,
};

Object? answer(String path) {
  if (path == '/api/accounts') {
    return {
      'accounts': [
        for (final (i, name) in ['Cash', 'KBZPay'].indexed)
          {'id': 'a$i', 'name': name, 'kind': 'cash', 'currency': 'mmk', 'balance': 1000, 'position': i, 'archived': false},
      ],
    };
  }
  if (path == '/api/budgets') return [_budget];
  if (path == '/api/goals') return [_goal];
  if (path == '/api/transactions') return [_entry];
  if (path == '/api/repeats') return {'items': [_repeat], 'repeats': [_repeat]};
  if (path == '/api/notifications/preferences') {
    return {'user_id': 'u1', 'preferences': <String, dynamic>{}, 'updated_at': _at, 'daily_reminder_time': '20:00'};
  }
  if (path == '/api/notifications') {
    return [
      {
        'id': 'n1',
        'user_id': 'u1',
        'type': 'goal_achieved',
        'title': 'Bike',
        'message': 'Done',
        'created_at': _at,
        'is_read': false,
      }
    ];
  }
  if (path.startsWith('/api/categories/')) {
    return [
      {'main_category': 'Food', 'sub_categories': ['Lunch']},
    ];
  }
  return null;
}

ExtractedTransactionData _heard({String kind = 'entry'}) => ExtractedTransactionData.fromJson({
      'type': 'outflow',
      'main_category': 'Food',
      'sub_category': 'Lunch',
      'date': '2026-12-01T12:00:00',
      'amount': 1200,
      'currency': 'mmk',
      'confidence': 0.9,
      'kind': kind,
    });

const _startOfSplit = EntryStart(type: TransactionType.outflow, currency: Currency.mmk, note: 'Mohinga');

Future<List<Category>> _categories(TransactionType _) async => [
      Category(mainCategory: 'Food', subCategories: ['Lunch']),
    ];

/// The app's screens, each with something in it; dark_accent_test.dart opens
/// them too, with [answer] and [pumpScreen].
final Map<String, Widget Function()> screens = {
  'login': () => const LoginScreen(),
  'register': () => RegisterScreen(),
  'forgot password': () => const ForgotPasswordScreen(),
  'email code': () => const VerifyEmailScreen(email: 'aye@example.com', password: 'secret123', isNew: true),
  'home': () => const HomeScreen(),
  'entries': () => TransactionsListScreen(),
  'entries of a day': () => TransactionsListScreen(
        initialStartDate: DateTime(2026, 12, 1),
        initialEndDate: DateTime(2026, 12, 2),
      ),
  'new entry': () => const AddTransactionScreen(categoriesLoader: _categories),
  'edit entry': () => EditTransactionScreen(transaction: Transaction.fromJson(_entry)),
  'added entries': () => Scaffold(
        body: AddedEntriesSheet(
          entries: [HeldEntry(_heard()), HeldEntry(_heard())],
          total: () => '-Ks2,400',
          accountOf: (_) => 'Cash',
          isMarked: (_) => true,
          onCorrect: (_) => null,
          onRemove: (_) {},
        ),
      ),
  'split': () => const SplitEntryScreen(
        transactionId: 't1',
        start: _startOfSplit,
        total: 500000,
        book: BookMode.personal,
      ),
  'move money': () => const MoveMoneyScreen(),
  'budgets': () => BudgetsScreen(),
  'budget': () => BudgetDetailScreen(budget: Budget.fromJson(_budget)),
  'new budget': () => CreateBudgetScreen(),
  'edit budget': () => EditBudgetScreen(budget: Budget.fromJson(_budget), categoriesLoader: _categories),
  'budget ideas': () => AIBudgetSuggestionScreen(period: BudgetPeriod.monthly, startDate: DateTime(2026, 12), currency: Currency.mmk),
  'goals': () => GoalsScreen(),
  'goal': () => GoalDetailScreen(goal: Goal.fromJson(_goal)),
  'goal history': () => GoalHistoryScreen(goal: Goal.fromJson(_goal)),
  'new goal': () => AddGoalScreen(),
  'money in': () => InflowAnalyticsScreen(),
  'money out': () => OutflowAnalyticsScreen(),
  'insights': () => InsightsScreen(),
  'reports': () => ReportsScreen(),
  'chat': () => AiChatScreen(),
  'voice': () => VoiceInputScreen(
        initialExtraction: MultipleExtractedTransactions(
          transactions: [_heard(), _heard(kind: 'move')],
          totalCount: 2,
          overallConfidence: 0.9,
        ),
      ),
  'receipt': () => ImageInputScreen(initialExtraction: _heard()),
  'repeats': () => const RepeatsScreen(),
  'repeat': () => RepeatScreen(repeat: Repeat.fromJson(_repeat)),
  'accounts': () => const AccountsScreen(),
  'family': () => const FamilyScreen(),
  'family spending': () => FamilySpendingScreen(
        now: () => DateTime(2026, 12, 20),
        loader: (month, {currency}) async => FamilySpendingOverview(
          currency: Currency.mmk,
          month: month,
          total: 1000,
          previousTotal: 0,
          rows: const [
            FamilySpendingRow(
                memberId: null, displayName: 'Whole family', status: 'active', amount: 1000, previousAmount: 0),
          ],
          currencies: const [Currency.mmk, Currency.usd],
          firstMonth: DateTime(2026, 2),
        ),
      ),
  'notifications': () => NotificationsScreen(),
  'settings': () => SettingsScreen(),
  'profile': () => EditProfileScreen(),
  'change password': () => ChangePasswordScreen(),
  'feedback': () => FeedbackScreen(),
  'notification settings': () => NotificationSettingsScreen(),
  'language': () => LanguageSettingsScreen(onLanguageChanged: (_) {}),
  'currency': () => CurrencySettingsScreen(),
  'theme': () => ThemeSettingsScreen(),
  'plans': () => SubscriptionScreen(),
  'welcome guide': () => const WelcomeGuideScreen(),
};

/// What shows that these came with something in them (not an error page).
const _shows = {
  'home': 'Lunch',
  'entries': 'Lunch',
  'budgets': 'Home',
  'goals': 'Bike',
  'repeats': 'Lunch',
  'accounts': 'KBZPay',
  'notifications': 'Done',
};

/// The nodes that can be tapped and have nothing for a screen reader to say:
/// where they are, and everything that has a name around them.
List<String> _unnamed(WidgetTester tester) {
  final found = <String>[];
  void walk(SemanticsNode node, Matrix4 toScreen) {
    final transform = node.transform == null ? toScreen : toScreen.multiplied(node.transform!);
    final data = node.getSemanticsData();
    if (!node.isInvisible && !node.isMergedIntoParent && data.hasAction(SemanticsAction.tap)) {
      if ('${data.label}${data.tooltip}${data.value}${data.hint}'.trim().isEmpty) {
        found.add('${MatrixUtils.transformRect(transform, node.rect)}');
      }
    }
    node.visitChildren((child) {
      walk(child, transform);
      return true;
    });
  }

  final ratio = tester.view.devicePixelRatio;
  walk(tester.binding.renderViews.single.owner!.semanticsOwner!.rootSemanticsNode!,
      Matrix4.diagonal3Values(1 / ratio, 1 / ratio, 1));
  return found;
}

Future<void> pumpScreen(WidgetTester tester, Widget screen, String lang, {int unread = 12, ThemeData? theme}) async {
  // High enough for every screen to be built whole.
  tester.view.physicalSize = const Size(800, 4000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final report = FlutterError.onError;
  // Only names are looked at here; other tests look at the layout.
  FlutterError.onError = (_) {};
  try {
    await tester.pumpWidget(MultiProvider(
      key: UniqueKey(),
      providers: [
        ChangeNotifierProvider<AuthProvider>(create: (_) => _Auth()),
        ChangeNotifierProvider<FamilyProvider>(create: (_) => _Family()),
        ChangeNotifierProvider<BookModeProvider>(create: (_) => BookModeProvider()),
        ChangeNotifierProvider<ThemeProvider>(create: (_) => ThemeProvider()),
        ChangeNotifierProvider<NotificationProvider>(create: (_) => _Bell(unread)),
        ChangeNotifierProvider<AccountProvider>(create: (_) => AccountProvider()),
        ChangeNotifierProvider<TransactionProvider>(create: (_) => TransactionProvider()),
        ChangeNotifierProvider<BudgetProvider>(create: (_) => BudgetProvider()),
        ChangeNotifierProvider<GoalProvider>(create: (_) => GoalProvider()),
        ChangeNotifierProvider<ChatProvider>(create: (_) => ChatProvider()),
        ChangeNotifierProvider<InsightProvider>(create: (_) => InsightProvider()),
        ChangeNotifierProvider<CustomInsightProvider>(create: (_) => CustomInsightProvider()),
        ChangeNotifierProvider<FeedbackProvider>(create: (_) => FeedbackProvider()),
        ChangeNotifierProvider<PlanProvider>(create: (_) => PlanProvider()),
        ChangeNotifierProvider<RepeatProvider>(create: (_) => RepeatProvider()),
      ],
      child: MaterialApp(
        locale: Locale(lang),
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
    for (var i = 0; i < 8; i++) {
      await tester.pump(const Duration(milliseconds: 200));
    }
  } finally {
    FlutterError.onError = report;
  }
}

void main() {
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    // Notifications allowed on the phone.
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger.setMockMethodCallHandler(
        const MethodChannel('flutter.baseflow.com/permissions/methods'), (_) async => 1);
    ApiService.httpClientOverride = MockClient((request) async {
      final body = answer(request.url.path);
      return http.Response(jsonEncode(body ?? {'detail': 'nothing here'}), body == null ? 404 : 200,
          headers: {'content-type': 'application/json; charset=utf-8'});
    });
  });
  tearDown(() => ApiService.httpClientOverride = null);

  for (final lang in ['en', 'my']) {
    for (final MapEntry(key: name, value: build) in screens.entries) {
      testWidgets('$name ($lang): everything that can be tapped has a name', (tester) async {
        final handle = tester.ensureSemantics();
        await pumpScreen(tester, build(), lang);
        expect(find.byType(Scaffold), findsWidgets);
        if (_shows[name] case final text?) expect(find.textContaining(text), findsWidgets);
        if (name == 'notification settings') expect(find.byType(Switch), findsAtLeastNWidgets(5));
        expect(_unnamed(tester), isEmpty);
        handle.dispose();
      });
    }

    testWidgets('the side menu, and the panels of a new entry ($lang)', (tester) async {
      final l = AppLocalizations(Locale(lang));
      final handle = tester.ensureSemantics();
      Future<void> settle() async {
        for (var i = 0; i < 6; i++) {
          await tester.pump(const Duration(milliseconds: 200));
        }
      }

      await pumpScreen(tester, const HomeScreen(), lang);
      await tester.tap(find.byTooltip(l.openMenu));
      await settle();
      expect(find.byType(Drawer), findsOneWidget);
      expect(_unnamed(tester), isEmpty);

      await pumpScreen(tester, const AddTransactionScreen(categoriesLoader: _categories), lang);
      expect(find.bySemanticsLabel(l.deleteLastDigit), findsOneWidget);
      for (final label in [l.speakItTooltip, l.scanReceipt]) {
        final node = tester.getSemantics(find.bySemanticsLabel(label));
        expect(node.hasFlag(SemanticsFlag.isButton), isTrue, reason: label);
        expect(node.rect.size, const Size(44, 44), reason: label);
      }
      for (final opens in [
        find.byKey(EntryFormPage.moreKey),
        find.byKey(EntryFormPage.currencyKey),
        find.text(l.dateLabel),
        find.text(l.repeatLabel),
        find.text(l.noteLabel),
      ]) {
        await tester.tap(opens);
        await settle();
        expect(find.byType(BottomSheet), findsOneWidget);
        expect(_unnamed(tester), isEmpty, reason: '$opens');
        await tester.binding.handlePopRoute();
        await settle();
      }
      handle.dispose();
    });

    testWidgets('the welcome guide, every page ($lang)', (tester) async {
      final l = AppLocalizations(Locale(lang));
      final usual = ApiService.httpClientOverride!;
      // A person with no accounts is asked for them.
      ApiService.httpClientOverride = MockClient((request) async => request.url.path == '/api/accounts'
          ? http.Response('{"accounts": []}', 200)
          : http.Response.fromStream(await usual.send(http.Request(request.method, request.url))));
      final handle = tester.ensureSemantics();
      await pumpScreen(tester, const WelcomeGuideScreen(), lang);
      for (var page = 1; page <= 5; page++) {
        expect(find.bySemanticsLabel(l.welcomePage(page, 5)), findsOneWidget);
        expect(_unnamed(tester), isEmpty, reason: 'page $page');
        if (page == 3) {
          for (final name in [l.accountKindName('cash'), l.accountKindName('bank'), 'KBZPay', 'WavePay']) {
            expect(find.bySemanticsLabel(RegExp('^${RegExp.escape('$name: ${l.welcomeAmountNow}')}')), findsOneWidget);
          }
          for (final (kind, boxes) in [('cash', 1), ('bank', 1), ('mobile_wallet', 2)]) {
            expect(find.bySemanticsLabel(RegExp('^${RegExp.escape('${l.accountKindName(kind)}: ${l.accountName}')}')),
                findsNWidgets(boxes));
          }
        }
        if (page == 5) break;
        await tester.tap(find.byKey(WelcomeGuideScreen.nextKey));
        for (var i = 0; i < 6; i++) {
          await tester.pump(const Duration(milliseconds: 200));
        }
      }
      handle.dispose();
    });

    testWidgets('the bell says how many are unread ($lang)', (tester) async {
      final l = AppLocalizations(Locale(lang));
      final handle = tester.ensureSemantics();
      Future<String> bell(int unread) async {
        await pumpScreen(tester, Scaffold(key: UniqueKey(), appBar: AppBar(actions: const [NotificationBell()])), lang,
            unread: unread);
        final data = tester.getSemantics(find.byType(IconButton)).getSemanticsData();
        return '${data.label}${data.tooltip}';
      }

      expect(await bell(12), l.notificationsUnread(12));
      expect(await bell(0), l.notifications);
      handle.dispose();
    });
  }
}
