// Categories are chosen, sent and grouped by their permanent id (category ids
// project, task 6). Every new field is optional, so an older server that sends
// no ids still works.
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/budget.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/family_spending.dart';
import 'package:frontend/models/recurring_transaction.dart';
import 'package:frontend/models/report.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/models/voice_image_models.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/budget_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/budgets/edit_budget_screen.dart';
import 'package:frontend/screens/transactions/edit_transaction_screen.dart';
import 'package:frontend/screens/transactions/add_transaction_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/category_icon_directory.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/category_groups.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

Map<String, dynamic> _txJson({bool ids = true}) => {
      'id': 't1',
      'book_id': 'b1',
      'type': 'outflow',
      'main_category': 'Food & Daily Living',
      'sub_category': 'Restaurants',
      if (ids) ...{
        'category_id': 'sub-rest',
        'main_category_id': 'main-food',
        'main_category_my': 'အစားအသောက်',
        'sub_category_my': 'စားသောက်ဆိုင်',
      },
      'date': '2026-11-18T12:00:00',
      'description': null,
      'amount': 12.5,
      'currency': 'usd',
      'created_at': '2026-11-18T05:00:00+00:00',
      'updated_at': '2026-11-18T05:00:00+00:00',
    };

Map<String, dynamic> _lineJson({String? id, String? sub = 'Groceries'}) => {
      if (id != null) 'category_id': id,
      'main_category': 'Food & Daily Living',
      'sub_category': sub,
      if (id != null) 'main_category_my': 'အစားအသောက်',
      if (id != null && sub != null) 'sub_category_my': 'ကုန်စုံ',
      'allocated_amount': 100,
      'spent_amount': 20,
      'percentage_used': 20,
      'is_exceeded': false,
    };

Transaction _tx(String main, {String? mainId, double amount = 10}) {
  final d = DateTime(2026, 11, 10, 12);
  return Transaction(
    id: 'x',
    bookId: 'b',
    type: TransactionType.outflow,
    mainCategory: main,
    subCategory: 'Sub',
    mainCategoryId: mainId,
    date: d,
    amount: amount,
    currency: Currency.usd,
    createdAt: d,
    updatedAt: d,
  );
}

/// Records what New entry hands to the provider instead of calling the API.
class _RecordingTransactions extends TransactionProvider {
  String? main;
  String? sub;
  String? categoryId;
  int calls = 0;

  @override
  Future<bool> createTransaction({
    required TransactionType type,
    required String mainCategory,
    required String subCategory,
    String? categoryId,
    required DateTime date,
    String? description,
    required double amount,
    required Currency currency,
    BuildContext? context,
    TransactionRecurrence? recurrence,
    List<String>? forWhom,
    String? accountId,
    BookMode? bookOverride,
    String? saveKey,
  }) async {
    calls++;
    main = mainCategory;
    sub = subCategory;
    this.categoryId = categoryId;
    return true;
  }
}

/// Records what Edit entry sends to the provider.
class _RecordingUpdates extends TransactionProvider {
  int calls = 0;
  String? main;
  String? sub;
  String? categoryId;
  double? amount;

  @override
  Future<bool> updateTransaction({
    required String transactionId,
    TransactionType? type,
    String? mainCategory,
    String? subCategory,
    String? categoryId,
    DateTime? date,
    String? description,
    double? amount,
    Currency? currency,
    BuildContext? context,
    List<String>? forWhom,
    String? accountId,
    BookMode? bookOverride,
  }) async {
    calls++;
    main = mainCategory;
    sub = subCategory;
    this.categoryId = categoryId;
    this.amount = amount;
    return true;
  }
}

class _RecordingBudgets extends BudgetProvider {
  List<CategoryBudget>? sent;
  double? sentTotal;

  @override
  Future<bool> updateBudget({
    required String budgetId,
    String? name,
    List<CategoryBudget>? categoryBudgets,
    double? totalBudget,
    String? description,
    bool? autoCreateEnabled,
    bool? autoCreateWithAi,
  }) async {
    sent = categoryBudgets;
    sentTotal = totalBudget;
    return true;
  }
}

const _localizations = [
  AppLocalizations.delegate,
  GlobalMaterialLocalizations.delegate,
  GlobalWidgetsLocalizations.delegate,
  GlobalCupertinoLocalizations.delegate,
];

void main() {
  setUp(() => SharedPreferences.setMockInitialValues({'access_token': 'tok'}));

  group('parses category ids and keeps working without them', () {
    test('categories list', () {
      final withIds = Category.fromJson({
        'id': 'main-food',
        'main_category': 'Food & Daily Living',
        'name_my': 'အစားအသောက်',
        'icon': 'restaurant',
        'sub_categories': ['Groceries', 'Restaurants'],
        'subs': [
          {'id': 's1', 'name': 'Groceries', 'name_my': 'ကုန်စုံ'},
          {'id': 's2', 'name': 'Restaurants', 'name_my': null},
        ],
      });
      expect(withIds.id, 'main-food');
      expect(withIds.nameMy, 'အစားအသောက်');
      expect(withIds.icon, 'restaurant');
      expect(withIds.subs.map((s) => s.id), ['s1', 's2']);
      expect(withIds.subs.first.nameMy, 'ကုန်စုံ');
      expect(withIds.subs.last.nameMy, isNull);
      expect(withIds.subIdFor('Restaurants'), 's2');
      expect(withIds.subById('s1')?.name, 'Groceries');

      final old = Category.fromJson({
        'main_category': 'Food & Daily Living',
        'sub_categories': ['Groceries'],
      });
      expect(old.id, isNull);
      expect(old.subs, isEmpty);
      expect(old.subCategories, ['Groceries']);
      expect(old.subChoices, [('Groceries', null)]);
    });

    test('entries', () {
      final t = Transaction.fromJson(_txJson());
      expect(t.categoryId, 'sub-rest');
      expect(t.mainCategoryId, 'main-food');
      expect(t.mainCategoryMy, 'အစားအသောက်');
      expect(t.subCategoryMy, 'စားသောက်ဆိုင်');
      expect(t.toJson()['category_id'], 'sub-rest');
      expect(t.toJson()['main_category'], 'Food & Daily Living');

      final old = Transaction.fromJson(_txJson(ids: false));
      expect(old.categoryId, isNull);
      expect(old.mainCategoryId, isNull);
      expect(old.mainCategory, 'Food & Daily Living');
      expect(old.toJson().containsKey('category_id'), isFalse);
    });

    test('budget lines resend their id with the names', () {
      final line = CategoryBudget.fromJson(_lineJson(id: 'sub-groc'));
      expect(line.categoryId, 'sub-groc');
      expect(line.mainCategoryMy, 'အစားအသောက်');
      expect(line.subCategoryMy, 'ကုန်စုံ');
      final json = line.toJson();
      expect(json['category_id'], 'sub-groc');
      expect(json['main_category'], 'Food & Daily Living');
      expect(json['sub_category'], 'Groceries');

      final old = CategoryBudget.fromJson(_lineJson());
      expect(old.categoryId, isNull);
      expect(old.toJson().containsKey('category_id'), isFalse);
    });

    test('reports, family spending and extractions', () {
      final b = CategoryBreakdown.fromJson({
        'category': 'Food > Lunch',
        'main_category': 'Food',
        'category_id': 's1',
        'main_category_id': 'm1',
        'main_category_my': 'အစား',
        'sub_category_my': 'နေ့လည်',
        'amount': 5,
        'percentage': 50,
        'transaction_count': 2,
      });
      expect(b.categoryId, 's1');
      expect(b.mainCategoryId, 'm1');
      expect(b.subCategoryMy, 'နေ့လည်');
      final oldB = CategoryBreakdown.fromJson(
          {'category': 'Food > Lunch', 'main_category': 'Food', 'amount': 5, 'percentage': 50, 'transaction_count': 2});
      expect(oldB.categoryId, isNull);

      final c = CategorySpending.fromJson({
        'main_category': 'Food',
        'main_category_id': 'm1',
        'amount': 3,
        'sub_categories': [
          {'sub_category': 'Lunch', 'category_id': 's1', 'amount': 3}
        ],
      });
      expect(c.rowKey, 'm1');
      expect(c.subCategories.single.rowKey, 's1');
      final oldC = CategorySpending.fromJson({
        'main_category': 'Food',
        'amount': 3,
        'sub_categories': [
          {'sub_category': 'Lunch', 'amount': 3}
        ],
      });
      expect(oldC.rowKey, 'Food');
      expect(oldC.subCategories.single.rowKey, 'Lunch');

      final e = ExtractedTransactionData.fromJson({
        'type': 'outflow',
        'main_category': 'Food',
        'sub_category': 'Lunch',
        'category_id': 's1',
        'date': '2026-11-18T12:00:00',
        'amount': 4,
        'confidence': 0.9,
      });
      expect(e.categoryId, 's1');
      expect(e.toJson()['category_id'], 's1');
      expect(e.copyWith(subCategory: 'Dinner', categoryId: null).categoryId, isNull);
      expect(e.copyWith(amount: 5).categoryId, 's1');
    });
  });

  group('add entry sends category_id and the names', () {
    late List<http.Request> requests;
    setUp(() {
      requests = [];
      ApiService.httpClientOverride = MockClient((request) async {
        requests.add(request);
        final payload = request.url.path.endsWith('batch-create') ? {'transactions': [_txJson()], 'moves': []} : _txJson();
        return http.Response(jsonEncode(payload), 200, headers: {'content-type': 'application/json'});
      });
      ApiService.timezoneOverride = () async => 'Asia/Yangon';
    });
    tearDown(() {
      ApiService.httpClientOverride = null;
      ApiService.timezoneOverride = null;
    });

    test('create and update requests', () async {
      await ApiService.createTransaction(
        type: TransactionType.outflow,
        mainCategory: 'Food & Daily Living',
        subCategory: 'Restaurants',
        categoryId: 'sub-rest',
        date: DateTime(2026, 11, 18, 12),
        amount: 12.5,
        currency: Currency.usd,
      );
      var body = jsonDecode(requests.last.body) as Map<String, dynamic>;
      expect(body['category_id'], 'sub-rest');
      expect(body['main_category'], 'Food & Daily Living');
      expect(body['sub_category'], 'Restaurants');

      await ApiService.createTransaction(
        type: TransactionType.outflow,
        mainCategory: 'Food & Daily Living',
        subCategory: 'Restaurants',
        date: DateTime(2026, 11, 18, 12),
        amount: 12.5,
        currency: Currency.usd,
      );
      body = jsonDecode(requests.last.body) as Map<String, dynamic>;
      expect(body.containsKey('category_id'), isFalse); // older server's list: the names go alone

      await ApiService.updateTransaction(
          transactionId: 't1', mainCategory: 'Food & Daily Living', subCategory: 'Restaurants', categoryId: 'sub-rest');
      body = jsonDecode(requests.last.body) as Map<String, dynamic>;
      expect(body['category_id'], 'sub-rest');
      expect(body['sub_category'], 'Restaurants');
    });

    test('a voice or receipt batch sends each entry\'s id', () async {
      await ApiService.batchCreateTransactions(transactions: [
        ExtractedTransactionData(
          type: TransactionType.outflow,
          mainCategory: 'Food & Daily Living',
          subCategory: 'Restaurants',
          categoryId: 'sub-rest',
          date: DateTime(2026, 11, 18),
          amount: 3,
          currency: Currency.usd,
          confidence: 1,
        ),
      ]);
      final body = jsonDecode(requests.last.body) as Map;
      expect(body['moves'], isEmpty);
      final list = body['transactions'] as List;
      expect((list.single as Map)['category_id'], 'sub-rest');
      expect((list.single as Map)['sub_category'], 'Restaurants');
    });

    testWidgets('New entry hands the picked id and the names to the provider', (tester) async {
      tester.view.physicalSize = const Size(390 * 3, 1700 * 3);
      tester.view.devicePixelRatio = 3;
      addTearDown(tester.view.reset);
      final provider = _RecordingTransactions();
      await tester.pumpWidget(
        MultiProvider(
          providers: [
            ChangeNotifierProvider(create: (_) => AuthProvider()),
            ChangeNotifierProvider<TransactionProvider>.value(value: provider),
          ],
          child: MaterialApp(
            localizationsDelegates: _localizations,
            supportedLocales: const [Locale('en'), Locale('my')],
            home: AddTransactionScreen(
              categoriesLoader: (_) async => [
                Category(
                  id: 'main-food',
                  mainCategory: 'Food & Daily Living',
                  subCategories: const ['Groceries', 'Restaurants'],
                  subs: const [
                    SubCategory(id: 'sub-groc', name: 'Groceries'),
                    SubCategory(id: 'sub-rest', name: 'Restaurants'),
                  ],
                ),
              ],
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();

      // The quick chip is the first sub of the main; pick the second in the sheet.
      final l = AppLocalizations(const Locale('en'));
      await tester.tap(find.text(l.categoryAndSubCategoryFallback));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Food & Daily Living'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Restaurants'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('5'));
      await tester.pump();
      await tester.tap(find.text(l.save));
      await tester.pumpAndSettle();

      expect(provider.calls, 1);
      expect(provider.categoryId, 'sub-rest');
      expect(provider.main, 'Food & Daily Living');
      expect(provider.sub, 'Restaurants');
    });
  });

  group('editing an entry keeps a category that is no longer in the list', () {
    Future<_RecordingUpdates> openEdit(WidgetTester tester, Transaction tx, List<Map<String, dynamic>> visible,
        {Locale? locale}) async {
      ApiService.httpClientOverride = MockClient((request) async =>
          http.Response(jsonEncode(visible), 200, headers: {'content-type': 'application/json'}));
      addTearDown(() => ApiService.httpClientOverride = null);
      tester.view.physicalSize = const Size(390 * 3, 1700 * 3);
      tester.view.devicePixelRatio = 3;
      addTearDown(tester.view.reset);
      final provider = _RecordingUpdates();
      await tester.pumpWidget(
        MultiProvider(
          providers: [
            ChangeNotifierProvider(create: (_) => AuthProvider()),
            ChangeNotifierProvider<TransactionProvider>.value(value: provider),
          ],
          child: MaterialApp(
            locale: locale,
            localizationsDelegates: _localizations,
            supportedLocales: const [Locale('en'), Locale('my')],
            home: EditTransactionScreen(transaction: tx),
          ),
        ),
      );
      await tester.pumpAndSettle();
      return provider;
    }

    Transaction entry({String? id, String? mainId, String main = 'Old Main', String sub = 'Old Sub', String? mainMy, String? subMy}) {
      final d = DateTime(2026, 11, 10, 12);
      return Transaction(
        id: 't1',
        bookId: 'b',
        type: TransactionType.outflow,
        mainCategory: main,
        subCategory: sub,
        categoryId: id,
        mainCategoryId: mainId,
        mainCategoryMy: mainMy,
        subCategoryMy: subMy,
        date: d,
        amount: 12.5,
        currency: Currency.usd,
        createdAt: d,
        updatedAt: d,
      );
    }

    final en = AppLocalizations(const Locale('en'));
    final visibleList = [
      {
        'id': 'main-bus',
        'main_category': 'Transport',
        'sub_categories': ['Bus'],
        'subs': [
          {'id': 'sub-bus', 'name': 'Bus'}
        ],
      },
    ];

    Future<void> changeAmountAndSave(WidgetTester tester) async {
      await tester.tap(find.text('5').first);
      await tester.pump();
      await tester.tap(find.descendant(of: find.byType(AppBar), matching: find.text(en.save)));
      await tester.pumpAndSettle();
    }

    testWidgets('an entry whose category is not in the list saves an amount-only edit unchanged', (tester) async {
      final provider = await openEdit(tester, entry(id: 'sub-hidden', mainId: 'main-hidden'), visibleList);
      expect(find.text('Old Sub'), findsWidgets); // shown as selected

      await changeAmountAndSave(tester);

      expect(provider.calls, 1);
      expect(provider.categoryId, 'sub-hidden');
      expect(provider.main, 'Old Main');
      expect(provider.sub, 'Old Sub');
    });

    testWidgets('a hidden sub under a listed main shows its Myanmar name in the category card', (tester) async {
      await openEdit(
          tester,
          entry(id: 'sub-gone', mainId: 'main-bus', main: 'Transport', sub: 'Gone', mainMy: 'ခရီးသွား', subMy: 'ပျောက်သွား'),
          visibleList,
          locale: const Locale('my'));

      expect(find.text('ပျောက်သွား'), findsOneWidget);
      expect(find.text('ခရီးသွား'), findsOneWidget);
      expect(find.text('Gone'), findsNothing);
    });

    testWidgets('older server (no ids): the entry\'s names are kept the same way', (tester) async {
      final oldList = [
        {
          'main_category': 'Transport',
          'sub_categories': ['Bus'],
        },
      ];
      final provider = await openEdit(tester, entry(), oldList);

      await changeAmountAndSave(tester);

      expect(provider.calls, 1);
      expect(provider.categoryId, isNull);
      expect(provider.main, 'Old Main');
      expect(provider.sub, 'Old Sub');
    });

    testWidgets('a renamed category is preselected and its id is sent', (tester) async {
      final list = [
        {
          'id': 'main-food',
          'main_category': 'Food and Drink',
          'sub_categories': ['Eating out'],
          'subs': [
            {'id': 'sub-rest', 'name': 'Eating out'}
          ],
        },
      ];
      final provider = await openEdit(tester, entry(id: 'sub-rest', mainId: 'main-food'), list);
      expect(find.text('Eating out'), findsWidgets);

      await changeAmountAndSave(tester);

      expect(provider.calls, 1);
      expect(provider.categoryId, 'sub-rest');
      expect(provider.main, 'Food and Drink');
      expect(provider.sub, 'Eating out');
    });
  });

  group('budget screens match lines by id after a rename', () {
    Budget budget(List<CategoryBudget> lines) {
      final now = DateTime.now();
      return Budget(
        id: 'b1',
        bookId: 'u1',
        name: 'November',
        period: BudgetPeriod.monthly,
        startDate: DateTime(now.year, now.month, 1),
        endDate: DateTime(now.year, now.month + 1, 0),
        categoryBudgets: lines,
        totalBudget: 600,
        totalSpent: 0,
        remainingBudget: 600,
        percentageUsed: 0,
        status: BudgetStatus.active,
        isActive: true,
        createdAt: now,
        updatedAt: now,
        currency: Currency.usd,
      );
    }

    CategoryBudget line(String main, double cap, {String? id, String? sub, String? mainId, String? mainMy, String? subMy}) =>
        CategoryBudget(
          categoryId: id,
          mainCategoryId: mainId,
          mainCategoryMy: mainMy,
          subCategoryMy: subMy,
          mainCategory: main,
          subCategory: sub,
          allocatedAmount: cap,
          spentAmount: 0,
          percentageUsed: 0,
          isExceeded: false,
        );

    // The list now calls the main "Food and Drink" and the sub "Eating out".
    Future<List<Category>> renamed(TransactionType _) async => [
          Category(
            id: 'main-food',
            mainCategory: 'Food and Drink',
            subCategories: const ['Eating out'],
            subs: const [SubCategory(id: 'sub-rest', name: 'Eating out')],
          ),
          Category(
            id: 'main-bus',
            mainCategory: 'Transport',
            subCategories: const ['Bus'],
            subs: const [SubCategory(id: 'sub-bus', name: 'Bus')],
          ),
        ];

    Future<_RecordingBudgets> open(WidgetTester tester, List<CategoryBudget> lines) async {
      tester.view.physicalSize = const Size(390 * 3, 1600 * 3);
      tester.view.devicePixelRatio = 3;
      addTearDown(tester.view.reset);
      final provider = _RecordingBudgets();
      await tester.pumpWidget(
        ChangeNotifierProvider<BudgetProvider>.value(
          value: provider,
          child: MaterialApp(
            localizationsDelegates: _localizations,
            supportedLocales: const [Locale('en'), Locale('my')],
            home: EditBudgetScreen(budget: budget(lines), categoriesLoader: renamed),
          ),
        ),
      );
      await tester.pumpAndSettle();
      return provider;
    }

    Future<void> editLine(WidgetTester tester, String label, String amount) async {
      final row = find.ancestor(of: find.text(label), matching: find.byType(Row)).first;
      await tester.tap(find.descendant(of: row, matching: find.byIcon(Icons.edit_rounded)));
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField).last, amount);
      await tester.tap(find.widgetWithText(FilledButton, 'Save'));
      await tester.pumpAndSettle();
    }

    testWidgets('a main-only line is found under the new name and kept', (tester) async {
      final provider = await open(tester, [
        line('Food & Daily Living', 300, id: 'main-food'),
        line('Transport', 300, id: 'main-bus'),
      ]);
      await editLine(tester, 'Food & Daily Living', '350');

      // The sheet had the line's main selected (by id), so Save went through:
      // no "choose a category" snackbar, and the row shows the current name.
      expect(find.text(AppLocalizations(const Locale('en')).validationMainCategoryRequired), findsNothing);
      expect(find.text('Food and Drink'), findsOneWidget);
      await tester.tap(find.text('Save').first);
      await tester.pumpAndSettle();

      expect(provider.sent, hasLength(2));
      expect(provider.sent!.first.categoryId, 'main-food');
      expect(provider.sent!.first.mainCategory, 'Food and Drink');
      expect(provider.sent!.first.subCategory, isNull);
      expect(provider.sent!.first.allocatedAmount, 350);
    });

    testWidgets('a sub line is found under the new names and kept', (tester) async {
      final provider = await open(tester, [
        line('Food & Daily Living', 300, id: 'sub-rest', sub: 'Restaurants'),
        line('Transport', 300, id: 'main-bus'),
      ]);
      await editLine(tester, 'Food & Daily Living - Restaurants', '320');

      expect(find.text(AppLocalizations(const Locale('en')).validationMainCategoryRequired), findsNothing);
      await tester.tap(find.text('Save').first);
      await tester.pumpAndSettle();

      expect(provider.sent, hasLength(2));
      final kept = provider.sent!.first;
      expect(kept.categoryId, 'sub-rest');
      expect(kept.mainCategory, 'Food and Drink');
      expect(kept.subCategory, 'Eating out');
      expect(kept.allocatedAmount, 320);
    });

    testWidgets('a line whose category is hidden keeps it when only its cap changes', (tester) async {
      final provider = await open(tester, [
        line('Old Main', 300, id: 'main-hidden', mainId: 'main-hidden', mainMy: 'ဟောင်း'),
        line('Transport', 300, id: 'main-bus'),
      ]);
      await editLine(tester, 'Old Main', '350');

      expect(find.text(AppLocalizations(const Locale('en')).validationMainCategoryRequired), findsNothing);
      await tester.tap(find.text('Save').first);
      await tester.pumpAndSettle();

      expect(provider.sent, hasLength(2));
      final kept = provider.sent!.first;
      expect(kept.categoryId, 'main-hidden');
      expect(kept.mainCategory, 'Old Main');
      expect(kept.mainCategoryMy, 'ဟောင်း');
      expect(kept.subCategory, isNull);
      expect(kept.allocatedAmount, 350);
    });

    testWidgets('a hidden sub under a main that is still listed keeps its line too', (tester) async {
      final provider = await open(tester, [
        line('Transport', 300, id: 'sub-gone', sub: 'Gone', mainId: 'main-bus', subMy: 'ပျောက်'),
      ]);
      await editLine(tester, 'Transport - Gone', '320');

      expect(find.text(AppLocalizations(const Locale('en')).validationMainCategoryRequired), findsNothing);
      await tester.tap(find.text('Save').first);
      await tester.pumpAndSettle();

      final kept = provider.sent!.single;
      expect(kept.categoryId, 'sub-gone');
      expect(kept.mainCategoryId, 'main-bus');
      expect(kept.mainCategory, 'Transport');
      expect(kept.subCategory, 'Gone');
      expect(kept.subCategoryMy, 'ပျောက်');
      expect(kept.allocatedAmount, 320);
    });

    testWidgets('picking another category replaces the kept hidden one', (tester) async {
      final provider = await open(tester, [
        line('Old Main', 300, id: 'main-hidden', mainId: 'main-hidden'),
      ]);
      final row = find.ancestor(of: find.text('Old Main'), matching: find.byType(Row)).first;
      await tester.tap(find.descendant(of: row, matching: find.byIcon(Icons.edit_rounded)));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Transport'));
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(FilledButton, 'Save'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Save').first);
      await tester.pumpAndSettle();

      final line0 = provider.sent!.single;
      expect(line0.categoryId, 'main-bus');
      expect(line0.mainCategory, 'Transport');
    });

    testWidgets('a line\'s icon is its main\'s icon key, not a guess from the name', (tester) async {
      // "Food & Daily Living" would guess a restaurant; the main's key (kept through a rename) says bus.
      CategoryIconDirectory.loader = (_) async => [
            Category(id: 'main-food', mainCategory: 'Meals', icon: 'bus', subCategories: const []),
          ];
      addTearDown(CategoryIconDirectory.reset);
      await open(tester, [
        line('Food & Daily Living', 300, id: 'main-food', mainId: 'main-food'),
        line('Housing', 100, id: 'sub-x', sub: 'Rent', mainId: 'main-unlisted'),
      ]);

      expect(find.byIcon(Icons.directions_bus_rounded), findsOneWidget);
      expect(find.byIcon(Icons.restaurant_rounded), findsNothing);
      // A main the list doesn't know keeps the name guess.
      expect(find.byIcon(Icons.home_rounded), findsOneWidget);
    });

    testWidgets('a sub line is paired with its main by id when the total moves', (tester) async {
      // The main line carries the current name, the sub line a stale one: by name they would not pair.
      final provider = await open(tester, [
        line('Food and Drink', 300, id: 'main-food', mainId: 'main-food'),
        line('Food & Daily Living', 100, id: 'sub-rest', sub: 'Restaurants', mainId: 'main-food'),
      ]);
      // The sub's cap is not part of the total while its main has one, so editing it leaves the total at 600.
      await editLine(tester, 'Food & Daily Living - Restaurants', '150');
      await tester.tap(find.text('Save').first);
      await tester.pumpAndSettle();

      expect(provider.sentTotal, 600);
    });

    test('sumOfCaps pairs by id, by name from an older server', () {
      expect(
          sumOfCaps([
            line('A', 10, id: 'm', mainId: 'm'),
            line('Stale A', 5, id: 's', sub: 'X', mainId: 'm'),
            line('B', 7, id: 'sb', sub: 'Y', mainId: 'mb'),
          ]),
          17);
      expect(sumOfCaps([line('A', 10), line('A', 5, sub: 'X'), line('B', 7, sub: 'Y')]), 17);
    });

    test('budget lines parse the main id', () {
      final parsed = CategoryBudget.fromJson({..._lineJson(id: 'sub-x'), 'main_category_id': 'main-x'});
      expect(parsed.mainCategoryId, 'main-x');
      expect(CategoryBudget.fromJson(_lineJson()).mainCategoryId, isNull);
    });

    test('matching helpers: by id, names only from an older server', () async {
      final cats = await renamed(TransactionType.outflow);
      expect(matchBudgetLine(cats, line('Old', 1, id: 'main-bus'))?.main.mainCategory, 'Transport');
      expect(matchBudgetLine(cats, line('Old', 1, id: 'sub-bus', sub: 'Old sub'))?.subName, 'Bus');
      expect(matchBudgetLine(cats, line('Old', 1, id: 'gone')), isNull); // hidden or removed
      expect(matchBudgetLine(cats, line('Transport', 1))?.main.id, 'main-bus'); // older server
      expect(matchBudgetLine(cats, line('Nope', 1)), isNull);

      expect(sameBudgetLine(line('A', 1, id: 'x'), line('B', 1, id: 'x')), isTrue);
      expect(sameBudgetLine(line('A', 1, id: 'x'), line('A', 1, id: 'y')), isFalse);
      expect(sameBudgetLine(line('A', 1), line('A', 1)), isTrue);
      expect(sameBudgetLine(line('A', 1, sub: 'S'), line('A', 1)), isFalse);
    });
  });

  group('the server\'s category refusals read in the app language', () {
    http.Response refusal(String code, String message) => http.Response(
        jsonEncode({'detail': {'code': code, 'message': message}}), 422,
        headers: {'content-type': 'application/json'});
    tearDown(() => ApiService.currentLanguage = 'en');

    test('unknown_category and category_hidden are Myanmar for a Myanmar user and English otherwise', () {
      final my = AppLocalizations(const Locale('my')), en = AppLocalizations(const Locale('en'));
      ApiService.currentLanguage = 'my';
      expect(ApiService.apiError(refusal('category_hidden', "The category 'Old' is hidden"), 'x').message,
          my.errorCategoryHidden);
      expect(ApiService.apiError(refusal('unknown_category', "Unknown category_id 'z' for outflow transactions"), 'x').message,
          my.errorCategoryUnavailable);
      expect(my.errorCategoryHidden, isNot(en.errorCategoryHidden));
      ApiService.currentLanguage = 'en';
      expect(ApiService.apiError(refusal('category_hidden', "The category 'Old' is hidden"), 'x').message,
          en.errorCategoryHidden);
      // The code stays for callers; a batch keeps the entry it is about; other 422s are untouched.
      final batch = ApiService.apiError(refusal('category_hidden', "Transaction #2 (Lunch): The category 'Old' is hidden"), 'x');
      expect(batch.code, 'category_hidden');
      expect(batch.message, 'Transaction #2 (Lunch): ${en.errorCategoryHidden}');
      expect(ApiService.apiError(refusal('something_else', 'Plain words'), 'x').message, 'Plain words');
    });
  });

  group('analytics and family rows group by id', () {
    test('analytics groups two entries with the same id under one category', () {
      // The same main, seen under two names (a rename between two fetches).
      final groups = groupByMainCategory([
        _tx('Food & Daily Living', mainId: 'main-food', amount: 10),
        _tx('Food and Drink', mainId: 'main-food', amount: 5),
        _tx('Transport', mainId: 'main-bus', amount: 7),
      ]);
      expect(groups, hasLength(2));
      expect(groups.first.key, 'main-food');
      expect(groups.first.amount, 15);
      expect(groups.first.count, 2);
      expect(groups.last.amount, 7);
    });

    test('without ids (older server) it groups by name', () {
      final groups = groupByMainCategory([_tx('Food', amount: 1), _tx('Food', amount: 2), _tx('Bus', amount: 3)]);
      expect(groups.map((g) => (g.label, g.amount)), [('Food', 3.0), ('Bus', 3.0)]);
    });

    test('family rows: two with one label keep separate keys', () {
      final a = CategorySpending.fromJson({'main_category': 'Misc', 'main_category_id': 'm1', 'amount': 1});
      final b = CategorySpending.fromJson({'main_category': 'Misc', 'main_category_id': 'm2', 'amount': 2});
      expect(a.rowKey, isNot(b.rowKey));
      final e = SpendingEntry.fromJson({
        'id': 'e1',
        'date': '2026-11-02',
        'main_category': 'Misc',
        'sub_category': 'Other',
        'category_id': 's1',
        'main_category_id': 'm1',
        'main_category_my': 'အခြား',
        'sub_category_my': 'အခြား',
        'amount': 4,
        'share': 2,
        'split_between': 2,
      });
      expect(e.categoryId, 's1');
      expect(e.mainCategoryId, 'm1');
      expect(e.mainCategoryMy, 'အခြား');
    });
  });
}
