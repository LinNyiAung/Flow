// Category names show in the app language, and list icons come from the
// category's icon key (category ids project, task 9). Display only: grouping
// and matching stay by id.
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/report.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/transactions/add_transaction_screen.dart';
import 'package:frontend/screens/transactions/transactions_list_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/category_icon_directory.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/category_icons.dart';
import 'package:frontend/utils/category_names.dart';
import 'package:frontend/widgets/entry_form.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _FakeNotifications extends NotificationProvider {
  @override
  Future<void> fetchUnreadCount() async {}
}

const _delegates = [
  AppLocalizations.delegate,
  GlobalMaterialLocalizations.delegate,
  GlobalWidgetsLocalizations.delegate,
  GlobalCupertinoLocalizations.delegate,
];

const _mainMy = 'အစားအသောက်နှင့် နေ့စဉ်လိုအပ်ချက်များ အပြည့်အစုံ';
const _subMy = 'စားသောက်ဆိုင်နှင့် စားသောက်ကုန်ပစ္စည်းများ';

List<Category> _categories() => [
      Category(
        id: 'main-food',
        mainCategory: 'Food & Daily Living',
        nameMy: _mainMy,
        icon: 'bus', // disagrees with the name guess (restaurant): proves the key is used
        subCategories: const ['Restaurants'],
        subs: const [SubCategory(id: 'sub-rest', name: 'Restaurants', nameMy: _subMy)],
      ),
      Category(
        id: 'main-misc',
        mainCategory: 'Other',
        subCategories: const ['Other'],
        subs: const [SubCategory(id: 'sub-other', name: 'Other')],
      ),
    ];

void main() {
  setUp(() => SharedPreferences.setMockInitialValues({'access_token': 'tok'}));

  test('Myanmar name shown in my, English in en, English when no Myanmar name', () {
    expect(categoryName('Food', 'အစားအသောက်', 'my'), 'အစားအသောက်');
    expect(categoryName('Food', 'အစားအသောက်', 'en'), 'Food');
    expect(categoryName('Food', null, 'my'), 'Food');
    expect(categoryName('Food', '', 'my'), 'Food');
    expect(categoryName('Food', '  ', 'my'), 'Food');
  });

  test('icon from key, fallback by name for an unknown or missing key', () {
    expect(iconForCategory('bus', 'Food'), Icons.directions_bus_rounded);
    expect(iconForCategory('account_balance', 'Food'), Icons.account_balance_rounded);
    expect(iconForCategory('replay', 'Food'), Icons.replay_rounded);
    expect(iconForCategory('family', 'Food'), Icons.family_restroom_rounded);
    expect(iconForCategory('category', 'Food'), Icons.category_rounded);
    // Unknown or missing key: guessed from the English name, as before.
    expect(iconForCategory('no_such_icon', 'Food & Daily Living'), Icons.restaurant_rounded);
    expect(iconForCategory(null, 'Housing'), Icons.home_rounded);
    expect(iconForCategory(null, 'Zzz'), Icons.category_rounded);
  });

  testWidgets('a report row reads "Main > Sub" in Myanmar too, and in English', (tester) async {
    final row = CategoryBreakdown(
      category: 'Transportation > Bus',
      mainCategory: 'Transportation',
      mainCategoryMy: 'ခရီးသွားလာရေး',
      subCategoryMy: 'ဘတ်စ်ကား',
      amount: 5,
      percentage: 10,
      transactionCount: 1,
    );
    final noMy = CategoryBreakdown(
        category: 'Transportation > Bus', mainCategory: 'Transportation', amount: 5, percentage: 10, transactionCount: 1);
    final text = <String>[];
    var current = <String>[];
    for (final lang in ['my', 'en']) {
      await tester.pumpWidget(MaterialApp(
        key: ValueKey(lang),
        locale: Locale(lang),
        localizationsDelegates: _delegates,
        supportedLocales: const [Locale('en'), Locale('my')],
        home: Builder(builder: (context) {
          current = [reportCategoryLabel(context, row), reportCategoryLabel(context, noMy)];
          return const SizedBox();
        }),
      ));
      await tester.pumpAndSettle(); // the delegates load before the first build
      text.addAll(current);
    }
    expect(text, [
      'ခရီးသွားလာရေး > ဘတ်စ်ကား',
      'Transportation > Bus',
      'Transportation > Bus',
      'Transportation > Bus',
    ]);
  });

  group('picker and entry list', () {
    Future<void> setView(WidgetTester tester) async {
      tester.view.physicalSize = const Size(360 * 3, 780 * 3);
      tester.view.devicePixelRatio = 3;
      addTearDown(tester.view.reset);
    }

    testWidgets('picker and entry list show Myanmar names at 360 px without overflow', (tester) async {
      await setView(tester);
      // Picker.
      await tester.pumpWidget(
        MultiProvider(
          providers: [
            ChangeNotifierProvider(create: (_) => AuthProvider()),
            ChangeNotifierProvider(create: (_) => TransactionProvider()),
          ],
          child: MaterialApp(
            locale: const Locale('my'),
            localizationsDelegates: _delegates,
            supportedLocales: const [Locale('en'), Locale('my')],
            home: AddTransactionScreen(categoriesLoader: (_) async => _categories()),
          ),
        ),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(EntryFormPage.moreKey));
      await tester.pumpAndSettle();
      expect(find.text(_mainMy), findsOneWidget);
      expect(find.text('Food & Daily Living'), findsNothing);
      // A main without a Myanmar name keeps its English name; its icon comes from the key.
      expect(find.text('Other'), findsNWidgets(3)); // the group, its category, and the tile
      expect(find.byIcon(Icons.directions_bus_rounded), findsWidgets);
      expect(find.byIcon(Icons.restaurant_rounded), findsNothing);
      // In the sheet, and on the tile behind it, which breaks it in two lines
      // and reads it as a whole.
      expect(find.text(_subMy), findsOneWidget);
      Finder tile({bool? selected}) => find.byWidgetPredicate((w) =>
          w is Semantics &&
          w.properties.label == _subMy &&
          (selected == null || w.properties.selected == selected));
      expect(tile(), findsOneWidget);
      expect(find.text('Restaurants'), findsNothing);
      expect(tester.takeException(), isNull);
      await tester.tap(find.text(_subMy).last);
      await tester.pumpAndSettle();
      // The chosen category reads in Myanmar on the form too.
      expect(tile(selected: true), findsOneWidget);
      expect(tester.takeException(), isNull);
      // The chosen tile shows the main's icon (its key says bus, the name says restaurant).
      expect(find.byIcon(Icons.directions_bus_rounded), findsOneWidget);
      expect(find.byIcon(Icons.restaurant_rounded), findsNothing);

      // Entry list: the icon comes from the main's current icon key, found by the entry's main id.
      CategoryIconDirectory.loader = (_) async => _categories();
      addTearDown(CategoryIconDirectory.reset);
      ApiService.httpClientOverride = MockClient((request) async => http.Response(
          jsonEncode([
            {
              'id': 't1',
              'book_id': 'b1',
              'type': 'outflow',
              'main_category': 'Food & Daily Living',
              'sub_category': 'Restaurants',
              'category_id': 'sub-rest',
              'main_category_id': 'main-food',
              'main_category_my': _mainMy,
              'sub_category_my': _subMy,
              'date': '2026-11-10T12:00:00',
              'description': null,
              'amount': 12.5,
              'currency': 'mmk',
              'created_at': '2026-11-10T05:00:00+00:00',
              'updated_at': '2026-11-10T05:00:00+00:00',
            },
          ]),
          200,
          headers: {'content-type': 'application/json'}));
      addTearDown(() => ApiService.httpClientOverride = null);
      await tester.pumpWidget(MultiProvider(
        providers: [
          ChangeNotifierProvider<NotificationProvider>(create: (_) => _FakeNotifications()),
          ChangeNotifierProvider<PlanProvider>(create: (_) => PlanProvider()),
        ],
        child: MaterialApp(
          locale: const Locale('my'),
          localizationsDelegates: _delegates,
          supportedLocales: const [Locale('en'), Locale('my')],
          home: TransactionsListScreen(
            initialStartDate: DateTime(2026, 11, 10),
            initialEndDate: DateTime(2026, 11, 10),
            initialCurrency: Currency.mmk,
          ),
        ),
      ));
      await tester.pumpAndSettle();
      expect(find.text(_subMy), findsOneWidget);
      expect(find.textContaining(_mainMy), findsOneWidget);
      expect(find.textContaining('Restaurants'), findsNothing);
      expect(tester.takeException(), isNull);
      expect(find.byIcon(Icons.directions_bus_rounded), findsOneWidget);
      expect(find.byIcon(Icons.restaurant_rounded), findsNothing);
    });
  });
}
