import 'dart:async';

import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/family_spending.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/screens/family/family_person_spending_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/money.dart';
import 'package:shared_preferences/shared_preferences.dart';

final _en = AppLocalizations(const Locale('en'));
final _my = AppLocalizations(const Locale('my'));

void main() {
  group('against the month before', () {
    test('as a sentence', () async {
      await GlobalMaterialLocalizations.delegate.load(const Locale('my'));
      final december = DateTime(2026, 12);
      expect(spendingComparison(_en, december, 42000, 30000), '▲ 40% vs Nov');
      expect(spendingComparison(_en, december, 9000, 10000), '▼ 10% vs Nov');
      expect(spendingComparison(_en, december, 5, 5), 'Same as Nov');
      expect(spendingComparison(_en, december, 5, 0), 'Nothing in Nov');
      expect(spendingComparison(_en, december, 0, 0), isNull);
      expect(spendingComparison(_my, december, 5, 0), startsWith('နိုဝင်ဘာလ'));
      expect(spendingComparison(_my, december, 42000, 30000), startsWith('▲ နိုဝင်ဘာလ'));
      expect(spendingComparison(_en, DateTime(2026, 1), 5, 0), 'Nothing in Dec');
    });
  });

  group('the person screen', () {
    FamilyPersonSpending person({String? id = 'mama', String name = 'Ma Ma', double amount = 42000}) => FamilyPersonSpending(
          currency: Currency.mmk,
          month: DateTime(2025, 4),
          memberId: id,
          displayName: name,
          amount: amount,
          previousAmount: 30000,
          categories: const [
            CategorySpending(mainCategory: 'Food & Daily Living', amount: 42000, subCategories: [
              SubCategorySpending(subCategory: 'Groceries', amount: 30000),
              SubCategorySpending(subCategory: 'Restaurants', amount: 12000),
            ]),
            CategorySpending(mainCategory: 'Shopping & Lifestyle', amount: 5000, subCategories: [
              SubCategorySpending(subCategory: 'Clothing', amount: 5000),
            ]),
          ],
          trend: [
            for (var i = 0; i < 6; i++)
              MonthAmount(month: DateTime(2024, 11 + i), amount: i == 5 ? 42000 : (i == 4 ? 30000 : 0)),
          ],
          topEntries: [
            SpendingEntry(
                id: 'e1', date: DateTime(2025, 4, 30), mainCategory: 'Food & Daily Living', subCategory: 'Groceries',
                description: 'Market run', amount: 90000, share: 30000, splitBetween: 3),
            SpendingEntry(
                id: 'e2', date: DateTime(2025, 4, 20), mainCategory: 'Food & Daily Living', subCategory: 'Restaurants',
                description: 'Lunch', amount: 12000, share: 12000, splitBetween: 1),
          ],
          addedBy: const [
            AddedByCount(memberId: 'mum', displayName: 'Mum', count: 6),
            AddedByCount(memberId: 'dad', displayName: 'Dad', count: 2),
          ],
        );

    Future<List<(DateTime, String?, Currency?)>> pumpPerson(WidgetTester tester,
        {FamilyPersonSpending? data,
        Object? failFirst,
        Future<FamilyPersonSpending> Function(DateTime month)? answer,
        bool settle = true,
        String? memberId = 'mama',
        String name = 'Ma Ma',
        DateTime? firstMonth,
        Locale? locale,
        double width = 390}) async {
      final calls = <(DateTime, String?, Currency?)>[];
      var failed = false;
      SharedPreferences.setMockInitialValues({});
      tester.view.physicalSize = Size(width * 3, 2000 * 3);
      tester.view.devicePixelRatio = 3;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(MaterialApp(
        locale: locale,
        localizationsDelegates: const [
          AppLocalizations.delegate,
          GlobalMaterialLocalizations.delegate,
          GlobalWidgetsLocalizations.delegate,
          GlobalCupertinoLocalizations.delegate,
        ],
        supportedLocales: const [Locale('en'), Locale('my')],
        home: FamilyPersonSpendingScreen(
          month: DateTime(2025, 4),
          firstMonth: firstMonth ?? DateTime(2025),
          now: () => DateTime(2025, 4, 18, 10),
          currency: Currency.mmk,
          memberId: memberId,
          displayName: name,
          loader: (month, {memberId, currency}) async {
            calls.add((month, memberId, currency));
            if (failFirst != null && !failed) {
              failed = true;
              throw failFirst;
            }
            if (answer != null) return answer(month);
            return data ?? person();
          },
        ),
      ));
      settle ? await tester.pumpAndSettle() : await tester.pump();
      return calls;
    }

    testWidgets("shows the person's month and change", (tester) async {
      final calls = await pumpPerson(tester);
      expect(calls.single, (DateTime(2025, 4), 'mama', Currency.mmk));
      expect(find.text('Ma Ma'), findsWidgets);
      expect(find.text(formatMoney(42000, Currency.mmk)), findsWidgets);
      expect(find.textContaining('▲ 40%'), findsOneWidget);
    });

    testWidgets('Whole family shows the app string', (tester) async {
      await pumpPerson(tester, data: person(id: null, name: 'Whole family'), memberId: null, name: 'Whole family');
      expect(find.text(_en.wholeFamily), findsWidgets);
    });

    testWidgets('categories largest first, expand to sub-categories', (tester) async {
      await pumpPerson(tester);
      final food = find.text('Food & Daily Living');
      final shopping = find.text('Shopping & Lifestyle');
      expect(tester.getTopLeft(food.first).dy, lessThan(tester.getTopLeft(shopping).dy));
      expect(find.byKey(const Key('family-person-sub-Groceries')), findsNothing);
      await tester.tap(find.byKey(const Key('family-person-category-Food & Daily Living')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('family-person-sub-Groceries')), findsOneWidget);
      expect(find.byKey(const Key('family-person-sub-Restaurants')), findsOneWidget);
    });

    testWidgets('trend shows six bars, the selected month last', (tester) async {
      await pumpPerson(tester);
      final chart = tester.widget<BarChart>(find.byType(BarChart));
      expect(chart.data.barGroups.length, 6);
      expect(chart.data.barGroups.last.barRods.single.toY, 42000);
      expect(chart.data.barGroups[4].barRods.single.toY, 30000);
    });

    testWidgets('Myanmar at 320: the months under the bars never run into each other', (tester) async {
      await pumpPerson(tester, locale: const Locale('my'), width: 320);
      final names = [
        for (var i = 0; i < 6; i++)
          find.descendant(of: find.byType(BarChart), matching: find.text(_my.formatShortMonth(DateTime(2024, 11 + i)))),
      ];
      expect(names.last, findsOneWidget, reason: 'the month on screen is always named');
      final shown = [for (final name in names) if (name.evaluate().isNotEmpty) tester.getRect(name)];
      for (var i = 1; i < shown.length; i++) {
        expect(shown[i].left, greaterThan(shown[i - 1].right));
      }
    });

    testWidgets('biggest entries show the share and the split; they are not tappable', (tester) async {
      await pumpPerson(tester);
      expect(find.text('Market run'), findsOneWidget);
      expect(find.text(_en.familySpendingSharedWith(2)), findsOneWidget);
      expect(find.text(_en.familySpendingSharedWith(0)), findsNothing);
      expect(find.text(formatMoney(30000, Currency.mmk)), findsWidgets);
      expect(find.ancestor(of: find.text('Market run'), matching: find.byType(InkWell)), findsNothing);
    });

    testWidgets('added by line', (tester) async {
      await pumpPerson(tester);
      expect(find.text(_en.familySpendingAddedBy('Mum (6), Dad (2)')), findsOneWidget);
      expect(find.text('Added by Mum (6), Dad (2)'), findsOneWidget);
    });

    testWidgets('added by marks an adder who left as former', (tester) async {
      final p = person();
      await pumpPerson(tester,
          data: FamilyPersonSpending(
            currency: p.currency, month: p.month, memberId: p.memberId, displayName: p.displayName,
            amount: p.amount, previousAmount: p.previousAmount, categories: p.categories, trend: p.trend,
            topEntries: p.topEntries,
            addedBy: const [
              AddedByCount(memberId: 'mum', displayName: 'Mum', count: 6),
              AddedByCount(memberId: 'dad', displayName: 'Dad', count: 2, status: 'former'),
            ],
          ));
      expect(find.text(_en.familySpendingAddedBy('Mum (6), ${_en.familyFormerName('Dad')} (2)')), findsOneWidget);
    });

    testWidgets("an unexpected error shows the app's own message, not its raw text", (tester) async {
      await pumpPerson(tester, failFirst: const FormatException('Unexpected character at offset 3'));
      expect(find.text(_en.genericErrorOccurred), findsOneWidget);
      expect(find.textContaining('Unexpected character'), findsNothing);
      expect(find.byKey(const Key('family-person-retry')), findsOneWidget);
    });

    testWidgets('a load error shows retry, which loads again', (tester) async {
      final calls = await pumpPerson(tester, failFirst: ApiException('Could not load'));
      expect(find.text('Could not load'), findsOneWidget);
      await tester.tap(find.byKey(const Key('family-person-retry')));
      await tester.pumpAndSettle();
      expect(calls.length, 2);
      expect(find.text('Market run'), findsOneWidget);
    });

    group('the month arrows', () {
      final prev = find.byKey(const Key('family-person-prev')), next = find.byKey(const Key('family-person-next'));
      bool on(WidgetTester tester, Finder arrow) => tester.widget<IconButton>(arrow).onPressed != null;

      testWidgets('go back to the first month and forward to this one', (tester) async {
        final calls = await pumpPerson(tester, firstMonth: DateTime(2025, 3));
        expect(find.text('April 2025'), findsOneWidget);
        expect(on(tester, next), isFalse, reason: 'April 2025 is the current month');
        await tester.tap(prev);
        await tester.pumpAndSettle();
        expect(calls.last, (DateTime(2025, 3), 'mama', Currency.mmk));
        expect(find.text('March 2025'), findsOneWidget);
        expect(on(tester, prev), isFalse, reason: 'March 2025 is the first month');
        await tester.tap(next);
        await tester.pumpAndSettle();
        expect(calls.last.$1, DateTime(2025, 4));
      });

      testWidgets("while another month loads, the old month's figures are gone, and only the last answer counts",
          (tester) async {
        final held = <DateTime, Completer<FamilyPersonSpending>>{};
        await pumpPerson(tester, answer: (month) => (held[month] = Completer()).future, settle: false);
        held[DateTime(2025, 4)]!.complete(person());
        await tester.pumpAndSettle();
        expect(find.text('Market run'), findsOneWidget);
        await tester.tap(prev);
        await tester.pump();
        expect(find.text('Market run'), findsNothing, reason: "April's figures must not show under March");
        expect(find.byType(CircularProgressIndicator), findsOneWidget);
        await tester.tap(prev);
        await tester.pump();
        held[DateTime(2025, 2)]!.complete(person(amount: 222));
        await tester.pumpAndSettle();
        held[DateTime(2025, 3)]!.complete(person(amount: 333));
        await tester.pumpAndSettle();
        expect(find.text('February 2025'), findsOneWidget);
        expect(find.text(formatMoney(222, Currency.mmk)), findsOneWidget);
        expect(find.text(formatMoney(333, Currency.mmk)), findsNothing);
      });

      testWidgets('work after a month that failed', (tester) async {
        final calls = await pumpPerson(tester, failFirst: ApiException('Could not load'));
        await tester.tap(prev);
        await tester.pumpAndSettle();
        expect(calls.last.$1, DateTime(2025, 3));
        expect(find.text('Could not load'), findsNothing);
        expect(find.text('Market run'), findsOneWidget);
      });
    });
  });

  test('every new string has a Myanmar text of its own', () {
    final getters = <String Function(AppLocalizations)>[
      (l) => l.familySpendingAgainst(null, DateTime(2025, 3)),
      (l) => l.familySpendingAgainst(0, DateTime(2025, 3)),
      (l) => l.familySpendingAgainst(40, DateTime(2025, 3)),
      (l) => l.familySpendingAgainst(-10, DateTime(2025, 3)),
      (l) => l.familySpendingByCategory,
      (l) => l.familySpendingTrend,
      (l) => l.familySpendingBiggest,
      (l) => l.familySpendingSharedWith(2),
      (l) => l.familySpendingSharedWith(1),
      (l) => l.familySpendingAddedBy('Mum (6)'),
    ];
    for (final get in getters) {
      final english = get(_en);
      final myanmar = get(_my);
      expect(english, isNot(startsWith('familySpending')), reason: english);
      expect(myanmar.trim(), isNotEmpty);
      expect(myanmar, isNot(english), reason: english);
    }
  });

  test('Myanmar "shared with" says 1 for one other and the count otherwise', () {
    expect(_my.familySpendingSharedWith(1), contains('၁'));
    expect(_my.familySpendingSharedWith(1), isNot(_my.familySpendingSharedWith(2)));
    expect(_my.familySpendingSharedWith(3), contains('3'));
  });

  test('added by: each adder carries their status', () {
    final a = AddedByCount.fromJson({'member_id': 'd', 'display_name': 'Dad', 'status': 'former', 'count': 2});
    expect(a.isFormer, isTrue);
    expect(AddedByCount.fromJson({'member_id': 'm', 'display_name': 'Mum', 'count': 1}).isFormer, isFalse);
  });
}
