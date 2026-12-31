// The full list of categories: one step, with a search.
import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/widgets/category_sheet.dart';
import 'package:frontend/widgets/entry_sheet.dart';

import 'support/panel_support.dart';

final _en = AppLocalizations(const Locale('en'));

const _food = 'အစားအသောက်';
const _taxi = 'တက္ကစီ';

List<Category> _categories() => [
      Category(
        id: 'main-food',
        mainCategory: 'Food & Daily Living',
        nameMy: _food,
        icon: 'restaurant',
        subCategories: const ['Groceries', 'Restaurants'],
        subs: const [SubCategory(id: 'sub-groc', name: 'Groceries'), SubCategory(id: 'sub-rest', name: 'Restaurants')],
      ),
      Category(
        id: 'main-move',
        mainCategory: 'Transportation',
        icon: 'bus',
        subCategories: const ['Taxi', 'Fuel'],
        subs: const [SubCategory(id: 'sub-taxi', name: 'Taxi', nameMy: _taxi), SubCategory(id: 'sub-fuel', name: 'Fuel')],
      ),
    ];

/// A server without ids: names only.
final _old = [Category(mainCategory: 'Bills', subCategories: const ['Water', 'Gas'])];

Future<List<CategoryPick?>> _open(
  WidgetTester tester, {
  List<Category>? categories,
  Future<List<Category>>? loading,
  CategoryPick? chosen,
  String lang = 'en',
  bool settle = true,
}) =>
    openPanel<CategoryPick>(
      tester,
      (context) => showCategorySheet(context, categories: categories ?? _categories(), loading: loading, chosen: chosen),
      lang: lang,
      settle: settle,
    );

Finder _chip(String label) => find.widgetWithText(SheetChip, label);

List<String> _chips(WidgetTester tester) => [for (final c in tester.widgetList<SheetChip>(find.byType(SheetChip))) c.label];

Future<void> _search(WidgetTester tester, String text) async {
  await tester.enterText(find.byType(TextField), text);
  await tester.pump();
}

void main() {
  testWidgets('every group and its categories are there at once, each with the group\'s icon', (tester) async {
    await _open(tester);
    expect(find.text(_en.pickCategoryTitle), findsOneWidget);
    expect(find.text('Food & Daily Living'), findsOneWidget);
    expect(find.text('Transportation'), findsOneWidget);
    expect(_chips(tester), ['Groceries', 'Restaurants', 'Taxi', 'Fuel']);
    expect(find.descendant(of: _chip('Groceries'), matching: find.byIcon(Icons.restaurant_rounded)), findsOneWidget);
    expect(find.descendant(of: _chip('Fuel'), matching: find.byIcon(Icons.directions_bus_rounded)), findsOneWidget);
    for (final label in _chips(tester)) {
      expect(tester.getSize(_chip(label)).height, greaterThanOrEqualTo(44));
    }
    // No keyboard over the list until the search is tapped.
    expect(tester.widget<EditableText>(find.byType(EditableText)).focusNode.hasFocus, isFalse);
    expect(find.text(_en.searchCategories), findsOneWidget);
  });

  testWidgets('a tap answers with everything the forms use', (tester) async {
    final answers = await _open(tester);
    await tester.tap(_chip('Taxi'));
    await tester.pumpAndSettle();
    final pick = answers.single!;
    expect(
      (pick.main, pick.sub, pick.id, pick.mainMy, pick.subMy, pick.icon),
      ('Transportation', 'Taxi', 'sub-taxi', null, _taxi, 'bus'),
    );
    expect(find.byType(SheetChip), findsNothing);
  });

  testWidgets('a server without ids: the names alone', (tester) async {
    final answers = await _open(tester, categories: _old);
    await tester.tap(_chip('Gas'));
    await tester.pumpAndSettle();
    expect((answers.single!.main, answers.single!.sub, answers.single!.id), ('Bills', 'Gas', null));
  });

  testWidgets('closed without a pick answers nothing', (tester) async {
    final answers = await _open(tester);
    await tester.tap(find.byTooltip(_en.close));
    await tester.pumpAndSettle();
    expect(answers.single, isNull);
  });

  testWidgets('the chosen one is solid and announced as selected', (tester) async {
    final semantics = tester.ensureSemantics();
    await _open(tester, chosen: const CategoryPick(main: 'x', sub: 'y', id: 'sub-fuel'));
    expect([for (final c in tester.widgetList<SheetChip>(find.byType(SheetChip))) c.selected], [false, false, false, true]);
    expect(tester.getSemantics(_chip('Fuel')), containsSemantics(isSelected: true, isButton: true, label: 'Fuel'));
    expect(tester.getSemantics(_chip('Taxi')), containsSemantics(isSelected: false, isButton: true, label: 'Taxi'));
    semantics.dispose();
  });

  testWidgets('a chosen one far down is brought into sight', (tester) async {
    final many = [
      for (var i = 0; i < 20; i++) Category(mainCategory: 'Group $i', subCategories: ['Sub $i']),
    ];
    await _open(tester, categories: many, chosen: const CategoryPick(main: 'Group 19', sub: 'Sub 19'));
    expect(_chip('Sub 19').hitTestable(), findsOneWidget);
  });

  testWidgets('the search takes a category\'s names and its group\'s, whatever the case and blanks', (tester) async {
    await _open(tester);
    await _search(tester, '  RESTAU ');
    expect(_chips(tester), ['Restaurants']);
    expect(find.text('Transportation'), findsNothing);
    // The group's name brings all of it.
    await _search(tester, 'transport');
    expect(_chips(tester), ['Taxi', 'Fuel']);
    // Myanmar names count in English too.
    await _search(tester, _taxi);
    expect(_chips(tester), ['Taxi']);
    await _search(tester, _food);
    expect(_chips(tester), ['Groceries', 'Restaurants']);
    await _search(tester, ' ');
    expect(_chips(tester), hasLength(4));
    await _search(tester, ' gold ');
    expect(find.byType(SheetChip), findsNothing);
    expect(find.text(_en.categoryNoMatch('gold')), findsOneWidget);
  });

  testWidgets('the search field keeps its name once something is typed', (tester) async {
    final semantics = tester.ensureSemantics();
    await _open(tester);
    String name() {
      final node = tester.getSemantics(find.byType(EditableText)).getSemanticsData();
      return '${node.label} ${node.hint}';
    }

    expect(name(), contains(_en.searchCategories));
    await _search(tester, 'wat');
    expect(name(), contains(_en.searchCategories));
    semantics.dispose();
  });

  testWidgets('English names count in Myanmar', (tester) async {
    await _open(tester, lang: 'my');
    await _search(tester, 'taxi');
    expect(_chips(tester), [_taxi]);
  });

  testWidgets('a spinner while the list is read, then the list', (tester) async {
    final read = Completer<List<Category>>();
    await _open(tester, categories: const [], loading: read.future, settle: false);
    expect(find.byType(CircularProgressIndicator), findsOneWidget);
    read.complete(_categories());
    await tester.pumpAndSettle();
    expect(find.byType(CircularProgressIndicator), findsNothing);
    expect(_chips(tester), hasLength(4));
  });

  testWidgets('no categories says so', (tester) async {
    await _open(tester, categories: const []);
    expect(find.text(_en.noCategoriesLabel), findsOneWidget);
  });

  for (final lang in ['en', 'my']) {
    testWidgets('$lang: 320 x 568, large text and a keyboard: the search and a result are usable', (tester) async {
      smallPhone(tester, keyboard: 280);
      final answers = await _open(tester, lang: lang);
      expect(tester.takeException(), isNull);
      await _search(tester, 'fuel');
      final fuel = find.byType(SheetChip);
      await tester.ensureVisible(fuel);
      await tester.pumpAndSettle();
      expect(tester.getRect(fuel).bottom, lessThanOrEqualTo(568 - 280));
      await tester.tap(fuel);
      await tester.pumpAndSettle();
      expect(answers.single!.sub, 'Fuel');
      expect(tester.takeException(), isNull);
    });
  }
}
