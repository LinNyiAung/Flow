import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/screens/transactions/add_transaction_screen.dart';
import 'package:frontend/screens/transactions/transactions_list_screen.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/widgets/added_entries.dart';
import 'package:frontend/widgets/app_bar_save_button.dart';
import 'package:frontend/widgets/entries_save.dart';
import 'package:frontend/widgets/entry_form_parts.dart';
import 'package:frontend/widgets/for_whom_picker.dart';
import 'package:http/http.dart' as http;

import 'support/entry_rows_support.dart';

/// Several entries at once on the new entry form: "Add another entry" keeps
/// the one in the form, and Save stores them all together.

const _screen = AddTransactionScreen();

/// The saves of one entry by itself.
List<http.Request> get _singles => [
      for (final r in requests)
        if (r.method == 'POST' && r.url.path == '/api/transactions') r
    ];

List<Map<String, dynamic>> _sent([int save = 0]) =>
    [for (final t in bodyOf(saves[save])['transactions'] as List) Map<String, dynamic>.from(t as Map)];

final _add = find.byKey(AddedEntriesBar.addKey);
final _summary = find.byKey(AddedEntriesBar.openKey);
Finder _inSummary(String text) => find.descendant(of: _summary, matching: find.text(text));

Finder _entry(int index) => find.byKey(AddedEntriesSheet.entryKey(index));
Finder _inEntry(int index, String text) => find.descendant(of: _entry(index), matching: find.textContaining(text));

Future<void> _addEntry(WidgetTester tester, String amount, {String sub = 'Lunch', String? note}) async {
  await typeEntry(tester, amount, sub: sub, note: note);
  await addToList(tester);
}

/// A slot of the form that shows [text].
Finder _shows(String text) => find.text(text);

Future<void> _closeSheet(WidgetTester tester) async {
  await tester.tapAt(const Offset(10, 10));
  await tester.pumpAndSettle();
}

void main() {
  setUp(() {
    startServer();
    startSaveOnceServer();
  });
  setUpAll(loadMyanmarFont);

  group('adding', () {
    testWidgets('the entry goes to the list, the form is empty for the next; count and total go along',
        (tester) async {
      await openScreen(tester, _screen);
      expect(_add, findsOneWidget);
      expect(_summary, findsNothing);

      await _addEntry(tester, '1500', note: 'Mohinga');
      expect(amountShown(tester), '0');
      expect(_shows(en.chooseCategoryFallback), findsOneWidget);
      expect(_shows('Mohinga'), findsNothing);
      expect(_inSummary(en.entriesCount(1)), findsOneWidget);
      expect(_inSummary('-Ks1,500'), findsOneWidget);

      await _addEntry(tester, '300');
      expect(_inSummary(en.entriesCount(2)), findsOneWidget);
      expect(_inSummary('-Ks1,800'), findsOneWidget);
      expect(requests.where((r) => r.method == 'POST'), isEmpty, reason: 'nothing is saved yet');
    });

    testWidgets('type, date, currency and account stay for the next one', (tester) async {
      await openScreen(tester, _screen);
      await tapOn(tester, find.text(en.inflow));
      await tapOn(tester, find.byType(CurrencyPill).at(1));
      await press(tester, '5');
      await chooseCategory(tester, 'Salary', 'Work');
      await tapOn(tester, find.byIcon(Icons.event_rounded));
      await tapOn(tester, find.text(DateTime.now().day == 12 ? '13' : '12').last);
      await tapOn(tester, find.text('OK'));
      final dateRow = find.ancestor(of: find.byIcon(Icons.event_rounded), matching: find.byType(Row)).first;
      String day() => tester.widget<Text>(find.descendant(of: dateRow, matching: find.byType(Text))).data!;
      final picked = day();
      expect(picked, isNot(contains(en.todayLabel)));
      await addToList(tester);
      expect(tester.widget<EntryTypeToggle>(find.byType(EntryTypeToggle)).selected, TransactionType.inflow);
      expect(tester.widgetList<CurrencyPill>(find.byType(CurrencyPill)).elementAt(1).selected, isTrue);
      expect(find.textContaining('Dollars'), findsOneWidget);
      expect(day(), picked);
    });

    for (final (name, fill, message) in [
      ('nothing', (WidgetTester _) async {}, en.validationAmountRequired),
      ('no category', (WidgetTester t) => press(t, '5'), en.validationMainCategoryRequired),
      ('no amount', (WidgetTester t) => chooseCategory(t), en.validationAmountRequired),
      (
        'zero',
        (WidgetTester t) async {
          await press(t, '0');
          await chooseCategory(t);
        },
        en.validationAmountPositive
      ),
    ]) {
      testWidgets('what is not complete is not added, and says what is missing as Save does: $name', (tester) async {
        await openScreen(tester, _screen);
        await fill(tester);
        await addToList(tester);
        expect(find.text(message), findsOneWidget);
        expect(_summary, findsNothing);
        await waitForQuiet(tester);
        await tapSave(tester);
        expect(find.text(message), findsOneWidget);
        expect(requests.where((r) => r.method == 'POST'), isEmpty);
      });
    }

    testWidgets('no more than 50, the one in the form too', (tester) async {
      await openScreen(tester, _screen);
      for (var i = 0; i < 49; i++) {
        await tester.tap(find.byKey(const ValueKey('keypad-1')));
        await tester.tap(find.widgetWithText(ActionChip, 'Lunch'));
        await tester.pump();
        await tester.tap(_add);
        await tester.pump();
      }
      expect(_inSummary(en.entriesCount(49)), findsOneWidget);
      await typeEntry(tester, '7');
      await addToList(tester);
      expect(find.text(en.severalFull(50)), findsOneWidget);
      expect(amountShown(tester), '7', reason: 'it stays in the form');
      await tapSave(tester);
      expect(_sent(), hasLength(50));
      expect(find.text(en.savedTransactions(50)), findsOneWidget);
    });

    testWidgets('cents add up exactly', (tester) async {
      await openScreen(tester, _screen, currency: Currency.usd);
      await _addEntry(tester, '0.1');
      await _addEntry(tester, '0.2');
      expect(_inSummary('-\$0.30'), findsOneWidget);
      await tapSave(tester);
      expect(saves.single.body, contains('"amount":0.1,'));
      expect(saves.single.body, contains('"amount":0.2,'));
    });

    testWidgets('not with a repeat switched on, nor when correcting what was read', (tester) async {
      await openScreen(tester, _screen);
      await tapOn(tester, find.byType(Switch));
      final inSheet = find.descendant(of: find.byType(BottomSheet), matching: find.byType(Switch));
      if (inSheet.evaluate().isNotEmpty) await tapOn(tester, inSheet.first);
      await tapOn(tester, find.text(en.doneLabel));
      expect(_add, findsNothing);
      await tapOn(tester, find.byType(Switch));
      expect(_add, findsOneWidget);

      await openScreen(tester, const AddTransactionScreen(forReview: true));
      expect(_add, findsNothing);
      expect(find.byKey(AddTransactionScreen.splitKey), findsNothing);
    });

    testWidgets('with entries in the list: no repeat, no Split, no microphone and no photo', (tester) async {
      await openScreen(tester, _screen);
      final gone = [
        find.text(en.repeatLabel),
        find.byKey(AddTransactionScreen.splitKey),
        find.byTooltip(en.speakItTooltip),
        find.byTooltip(en.scanReceipt),
      ];
      for (final one in gone) {
        expect(one, findsOneWidget);
      }
      await _addEntry(tester, '5');
      for (final one in gone) {
        expect(one, findsNothing);
      }
      await openList(tester);
      await tapOn(tester, find.byKey(AddedEntriesSheet.removeKey(0)));
      for (final one in gone) {
        expect(one, findsOneWidget);
      }
    });

    testWidgets('a late list of categories does not take away what was chosen, nor offers those of the other type',
        (tester) async {
      Category category(String main, String sub) => Category(mainCategory: main, subCategories: [sub]);
      var delay = Duration.zero;
      await openScreen(
        tester,
        AddTransactionScreen(
          categoriesLoader: (type) async {
            await Future<void>.delayed(delay);
            return type == TransactionType.inflow ? [category('Work', 'Salary')] : [category('Food', 'Lunch')];
          },
        ),
      );
      await _addEntry(tester, '5');
      delay = const Duration(seconds: 2);
      await tester.tap(find.text(en.inflow));
      await tester.pump();
      expect(tester.widget<ActionChip>(find.widgetWithText(ActionChip, 'Lunch')).onPressed, isNull);
      // Back to what was spent, by correcting the first one meanwhile.
      await tester.tap(_summary);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 500));
      await tester.tap(_entry(0));
      await tester.pumpAndSettle(const Duration(seconds: 1));
      expect(tester.widget<ActionChip>(find.widgetWithText(ActionChip, 'Lunch')).onPressed, isNotNull);
      await tapSave(tester);
      expect(bodyOf(_singles.single), allOf(containsPair('type', 'outflow'), containsPair('sub_category', 'Lunch')));
    });
  });

  group('the list', () {
    testWidgets('shows what each one is; a removed one is gone, and with the last the sheet closes', (tester) async {
      await openScreen(tester, _screen);
      await _addEntry(tester, '100', note: 'rice');
      await _addEntry(tester, '200', sub: 'Groceries');
      await openList(tester);
      expect(find.text('${en.total}: -Ks300'), findsOneWidget);
      for (final text in ['Lunch', 'Ks100', 'Cash', 'rice']) {
        expect(_inEntry(0, text), findsOneWidget, reason: text);
      }
      expect(_inEntry(1, 'Groceries'), findsOneWidget);

      await tester.tap(find.byTooltip(en.removeNamed('Lunch Ks100')));
      await tester.pumpAndSettle();
      expect(_entry(1), findsNothing);
      expect(_inEntry(0, 'Groceries'), findsOneWidget);
      expect(find.text('${en.total}: -Ks200'), findsOneWidget);
      await tester.tap(find.byKey(AddedEntriesSheet.removeKey(0)));
      await tester.pumpAndSettle();
      expect(find.byType(AddedEntriesSheet), findsNothing);
      expect(_summary, findsNothing);
    });

    testWidgets('a tapped one comes back into the empty form, with all that it had', (tester) async {
      await openScreen(tester, _screen);
      await chooseAccount(tester, 'a2');
      await _addEntry(tester, '100', note: 'rice');
      // What the next one is like is another matter.
      await tapOn(tester, find.text(en.inflow));
      await tapOn(tester, find.byType(CurrencyPill).at(1));
      await openList(tester);
      await tester.tap(_entry(0));
      await tester.pumpAndSettle();
      expect(find.byType(AddedEntriesSheet), findsNothing);
      expect(_summary, findsNothing);
      expect(amountShown(tester), '100');
      expect(find.text('rice'), findsOneWidget);
      expect(find.textContaining('KBZPay'), findsOneWidget);
      await press(tester, '0');
      await tapSave(tester);
      expect(
          bodyOf(_singles.single),
          allOf([
            containsPair('type', 'outflow'),
            containsPair('currency', 'mmk'),
            containsPair('amount', 1000.0),
            containsPair('category_id', 'c-lunch'),
            containsPair('description', 'rice'),
            containsPair('account_id', 'a2'),
          ]));
    });

    testWidgets('with a complete entry in the form, that one takes its place', (tester) async {
      await openScreen(tester, _screen);
      await _addEntry(tester, '100');
      await _addEntry(tester, '200');
      await typeEntry(tester, '300', sub: 'Groceries');
      await openList(tester);
      await tester.tap(_entry(0));
      await tester.pumpAndSettle();
      expect(amountShown(tester), '100');
      expect(_inSummary(en.entriesCount(2)), findsOneWidget);
      await openList(tester);
      expect(_inEntry(0, 'Ks300'), findsOneWidget);
      expect(_inEntry(1, 'Ks200'), findsOneWidget);
      await _closeSheet(tester);
      await tapSave(tester);
      expect([for (final e in _sent()) e['amount']], unorderedEquals([100.0, 200.0, 300.0]));
    });

    testWidgets('with an incomplete one it says what is missing, and nothing is lost', (tester) async {
      await openScreen(tester, _screen);
      await _addEntry(tester, '100');
      await press(tester, '25');
      await openList(tester);
      await tester.tap(_entry(0));
      await tester.pumpAndSettle();
      expect(find.byType(AddedEntriesSheet), findsOneWidget);
      expect(find.text(en.finishEntryFirst(en.validationMainCategoryRequired)), findsOneWidget);
      await _closeSheet(tester);
      expect(amountShown(tester), '25');
      expect(_inSummary(en.entriesCount(1)), findsOneWidget);
      // Cleared, the other one can come.
      await tapOn(tester, find.byKey(AddTransactionScreen.clearKey));
      expect(amountShown(tester), '0');
      await openList(tester);
      await tester.tap(_entry(0));
      await tester.pumpAndSettle();
      expect(amountShown(tester), '100');
    });

    testWidgets('a corrected one goes back changed', (tester) async {
      await openScreen(tester, _screen);
      await _addEntry(tester, '100');
      await openList(tester);
      await tester.tap(_entry(0));
      await tester.pumpAndSettle();
      await press(tester, '5');
      await chooseCategory(tester, 'Groceries');
      await addToList(tester);
      await openList(tester);
      expect(_inEntry(0, 'Ks1,005'), findsOneWidget);
      expect(_inEntry(0, 'Groceries'), findsOneWidget);
    });

    for (final (how, leave) in [
      ('put back', addToList),
      (
        'cleared',
        (WidgetTester tester) async {
          await tapOn(tester, find.byKey(AddTransactionScreen.clearKey));
          await tapOn(tester, find.text(en.discard));
        }
      ),
    ]) {
      testWidgets('once it is $how, the next new one is again like those before it, not like the corrected one',
          (tester) async {
        await openScreen(tester, _screen);
        await _addEntry(tester, '100');
        await _addEntry(tester, '150');
        await tapOn(tester, find.text(en.inflow));
        await tapOn(tester, find.byType(CurrencyPill).at(1));
        await tapOn(tester, find.byIcon(Icons.event_rounded));
        await tapOn(tester, find.text(DateTime.now().day == 12 ? '13' : '12').last);
        await tapOn(tester, find.text('OK'));
        await press(tester, '5');
        await chooseCategory(tester, 'Salary', 'Work');
        await addToList(tester);

        // Two are corrected, one after the other.
        for (final amount in ['100', '150']) {
          await openList(tester);
          await tester.tap(_entry(0));
          await tester.pumpAndSettle();
          expect(amountShown(tester), amount);
        }
        await leave(tester);
        await press(tester, '7');
        await chooseCategory(tester, 'Salary', 'Work');
        await tapSave(tester);
        final sent = _sent();
        final last = sent.singleWhere((e) => e['amount'] == 7.0);
        final before = sent.singleWhere((e) => e['amount'] == 5.0);
        expect(sent.singleWhere((e) => e['amount'] == 100.0)['type'], 'outflow');
        expect(before['date'], isNot(sent.first['date']));
        for (final kept in ['type', 'currency', 'date', 'account_id']) {
          expect(last[kept], before[kept], reason: kept);
        }
        expect(last, containsPair('type', 'inflow'));
        expect(last, containsPair('currency', 'usd'));
      });
    }

    testWidgets('the account and for whom are again what they were', (tester) async {
      await openScreen(tester, _screen);
      await chooseAccount(tester, 'a2');
      await _addEntry(tester, '100');
      await chooseAccount(tester, 'a1');
      await openList(tester);
      await tester.tap(_entry(0));
      await tester.pumpAndSettle();
      await addToList(tester);
      await typeEntry(tester, '200');
      await tapSave(tester);
      expect([for (final e in _sent()) e['account_id']], ['a2', 'a1']);

      requests.clear();
      await openScreen(tester, _screen, family: FakeFamily(), mode: BookMode.family);
      await _addEntry(tester, '100');
      await tapOn(tester, find.byKey(ForWhomPicker.rowKey));
      await tapOn(tester, find.byKey(ForWhomPicker.memberKey('m2')));
      await tapOn(tester, find.byKey(ForWhomPicker.doneKey));
      await openList(tester);
      await tester.tap(_entry(0));
      await tester.pumpAndSettle();
      await addToList(tester);
      await typeEntry(tester, '200');
      await tapSave(tester);
      expect([for (final e in _sent()) e['for_whom']], [
        [],
        ['m2']
      ]);
    });

    testWidgets('one that was in the list is cleared only after a question, a new one at once', (tester) async {
      await openScreen(tester, _screen);
      await _addEntry(tester, '100');
      await _addEntry(tester, '200');
      await press(tester, '7');
      await tapOn(tester, find.byKey(AddTransactionScreen.clearKey));
      expect(amountShown(tester), '0');

      await openList(tester);
      await tester.tap(_entry(0));
      await tester.pumpAndSettle();
      await tapOn(tester, find.byKey(AddTransactionScreen.clearKey));
      expect(find.text(en.clearAddedAlert), findsOneWidget);
      await tapOn(tester, find.text(en.keepEditing));
      expect(amountShown(tester), '100');
      await tapOn(tester, find.byKey(AddTransactionScreen.clearKey));
      await tapOn(tester, find.text(en.discard));
      expect(amountShown(tester), '0');
      await tapSave(tester);
      expect(bodyOf(_singles.single), containsPair('amount', 200.0));
    });
  });

  group('saving', () {
    testWidgets('accounts that can not be read are tried once, not once for each entry', (tester) async {
      accountsFail = true;
      await openScreen(tester, _screen);
      for (final amount in ['100', '200', '300']) {
        await _addEntry(tester, amount);
      }
      requests.clear();
      await tapSave(tester);
      expect(_sent(), hasLength(3));
      final before = requests.takeWhile((r) => r.method != 'POST');
      expect([for (final r in before) if (r.url.path == '/api/accounts') r], hasLength(1));
    });

    testWidgets('the list and the form go in one request, each with its own type, day, currency and account',
        (tester) async {
      await openScreen(tester, _screen);
      await chooseAccount(tester, 'a2');
      await _addEntry(tester, '1500', note: '  Mohinga ');
      await tapOn(tester, find.byType(CurrencyPill).at(1));
      await _addEntry(tester, '12.5', sub: 'Groceries');
      await tapOn(tester, find.byType(CurrencyPill).first);
      await tapOn(tester, find.text(en.inflow));
      await press(tester, '500');
      await chooseCategory(tester, 'Salary', 'Work');
      await tapSave(tester);

      expect(saves, hasLength(1));
      expect(_singles, isEmpty);
      final sent = _sent();
      expect(sent, hasLength(3));
      expect(
          sent[0],
          allOf([
            containsPair('type', 'outflow'),
            containsPair('amount', 1500.0),
            containsPair('currency', 'mmk'),
            containsPair('category_id', 'c-lunch'),
            containsPair('sub_category', 'Lunch'),
            containsPair('description', 'Mohinga'),
            containsPair('account_id', 'a2'),
          ]));
      expect(
          sent[1],
          allOf([
            containsPair('amount', 12.5),
            containsPair('currency', 'usd'),
            containsPair('category_id', 'c-groc'),
            containsPair('description', null),
            containsPair('account_id', 'a3'),
          ]));
      expect(sent[2], allOf(containsPair('type', 'inflow'), containsPair('category_id', 'c-sal')));
      for (final one in sent) {
        expect(one.containsKey('for_whom'), isFalse);
      }
      expect(keyOf(saves.single), isNotEmpty);
      expect(closedWith, isTrue);
      expect(entries.transactions, hasLength(3), reason: "Home's list has them");
      expect(find.text('Successfully saved 3 transactions'), findsOneWidget);
    });

    testWidgets('an empty form with a list saves the list', (tester) async {
      await openScreen(tester, _screen);
      await _addEntry(tester, '100');
      await _addEntry(tester, '200');
      await tapSave(tester);
      expect([for (final e in _sent()) e['amount']], [100.0, 200.0]);
      expect(closedWith, isTrue);
    });

    testWidgets('a half-filled form is not left out: it says what is missing, and nothing is saved', (tester) async {
      await openScreen(tester, _screen);
      await _addEntry(tester, '100');
      await press(tester, '5');
      await tapSave(tester);
      expect(find.text(en.validationMainCategoryRequired), findsOneWidget);
      await waitForQuiet(tester);
      await tapOn(tester, find.byKey(AddTransactionScreen.clearKey));
      await typeNote(tester, 'only a note');
      await tapSave(tester);
      expect(find.text(en.validationAmountRequired), findsOneWidget);
      expect(saves, isEmpty);
      expect(_singles, isEmpty);
    });

    testWidgets('one in all is saved as one entry, also from the list', (tester) async {
      await openScreen(tester, _screen);
      await _addEntry(tester, '100');
      await tapSave(tester);
      expect(saves, isEmpty);
      expect(bodyOf(_singles.single), containsPair('amount', 100.0));
      expect(closedWith, isTrue);
    });

    testWidgets('a refused save keeps everything', (tester) async {
      startServer();
      saveAnswers.add(() => refusal(422, 'account_archived'));
      await openScreen(tester, _screen);
      await _addEntry(tester, '100', note: 'one');
      await typeEntry(tester, '200', sub: 'Groceries');
      await tapSave(tester);
      expect(closedWith, notClosed);
      expect(find.text('server says account_archived'), findsWidgets);
      expect(amountShown(tester), '200');
      expect(_inSummary(en.entriesCount(1)), findsOneWidget);
      await tapSave(tester);
      expect([for (final e in _sent(1)) e['amount']], [100.0, 200.0]);
      expect(closedWith, isTrue);
    });

    testWidgets('a save whose answer was lost and tried again sends the same, and is stored once', (tester) async {
      losesAnswers = 1;
      await openScreen(tester, _screen);
      await _addEntry(tester, '100');
      await _addEntry(tester, '200');
      await tapSave(tester);
      expect(find.text(en.saveMaybeStored), findsWidgets);
      expect(closedWith, notClosed);
      await waitForQuiet(tester);
      await tapSave(tester);
      expect(keyOf(saves[1]), keyOf(saves[0]));
      expect(saves[1].body, saves[0].body);
      expect(closedWith, isTrue);
      expect(stored, [100, 200]);
    });

    testWidgets('a second tap while it is saved sends nothing more', (tester) async {
      await openScreen(tester, _screen);
      await _addEntry(tester, '100');
      await _addEntry(tester, '200');
      await tester.tap(find.byType(AppBarSaveButton));
      await tester.tap(find.byType(AppBarSaveButton), warnIfMissed: false);
      await tester.tap(_add, warnIfMissed: false);
      await tester.pumpAndSettle();
      expect(saves, hasLength(1));
    });

    testWidgets('categories that could not be read are read again when one is chosen', (tester) async {
      categoriesFail = true;
      await openScreen(tester, _screen);
      categoriesFail = false;
      await chooseCategory(tester);
      expect(find.text('Lunch'), findsWidgets);
    });

    for (final failedBefore in [false, true]) {
      testWidgets(
          'the category sheet opens while they are read, and fills${failedBefore ? '; also after a try that failed' : ''}',
          (tester) async {
        var fails = failedBefore;
        final answer = Completer<List<Category>>();
        await openScreen(
          tester,
          AddTransactionScreen(categoriesLoader: (_) => fails ? Future.error('down') : answer.future),
        );
        fails = false;
        await tester.ensureVisible(find.byIcon(Icons.unfold_more_rounded));
        await tester.pump();
        await tester.tap(find.byIcon(Icons.unfold_more_rounded));
        await tester.pump();
        final sheet = find.byType(BottomSheet);
        expect(sheet, findsOneWidget, reason: 'at once: there is nothing to tap twice');
        await tester.pump(const Duration(milliseconds: 500));
        expect(find.descendant(of: sheet, matching: find.byType(CircularProgressIndicator)), findsOneWidget);
        answer.complete([
          Category(mainCategory: 'Food', subCategories: ['Lunch'])
        ]);
        await tester.pumpAndSettle();
        expect(sheet, findsOneWidget);
        await tapOn(tester, find.widgetWithText(ListTile, 'Food'));
        await tapOn(tester, find.widgetWithText(ListTile, 'Lunch'));
        expect(sheet, findsNothing);
        expect(find.byIcon(Icons.unfold_more_rounded), findsOneWidget);
        expect(find.text(en.chooseCategoryFallback), findsNothing);
      });
    }
  });

  group('leaving', () {
    testWidgets('asks first with entries in the list, also when the form is empty', (tester) async {
      await openScreen(tester, _screen);
      await tester.tap(find.byTooltip(en.close));
      await tester.pumpAndSettle();
      expect(closedWith, isNull);

      await openScreen(tester, _screen);
      await _addEntry(tester, '100');
      await tester.tap(find.byTooltip(en.close));
      await tester.pumpAndSettle();
      expect(find.text(en.discardChanges), findsOneWidget);
      await tester.tap(find.text(en.keepEditing));
      await tester.pumpAndSettle();
      expect(_inSummary(en.entriesCount(1)), findsOneWidget);
      await tester.tap(find.byTooltip(en.close));
      await tester.pumpAndSettle();
      await tester.tap(find.text(en.discard));
      await tester.pumpAndSettle();
      expect(closedWith, isNull);
      expect(requests.where((r) => r.method == 'POST'), isEmpty);
    });
  });

  group('family book', () {
    Future<void> openFamily(WidgetTester tester, {bool readOnly = false}) =>
        openScreen(tester, _screen, family: FakeFamily(readOnly: readOnly), mode: BookMode.family);

    testWidgets('several go to the family, from its wallet, each for whom was picked', (tester) async {
      await openFamily(tester);
      await tapOn(tester, find.byKey(ForWhomPicker.rowKey));
      await tapOn(tester, find.byKey(ForWhomPicker.memberKey('m2')));
      await tapOn(tester, find.byKey(ForWhomPicker.doneKey));
      await _addEntry(tester, '100');
      expect(find.byKey(AccountPickerField.fieldKey), findsNothing);
      expect(find.byKey(WalletLine.lineKey), findsOneWidget);
      expect(find.byKey(WalletOnlyNote.noteKey), findsNothing, reason: 'the wallet was the choice');
      await tapOn(tester, find.byKey(ForWhomPicker.rowKey));
      await tapOn(tester, find.byKey(ForWhomPicker.memberKey('m2')));
      await tapOn(tester, find.byKey(ForWhomPicker.doneKey));
      await typeEntry(tester, '200');
      await tapSave(tester);
      expect(saves.single.headers['X-Book'], 'family');
      expect([for (final e in _sent()) e['for_whom']], [
        ['m2'],
        []
      ]);
      for (final one in _sent()) {
        expect(one, containsPair('account_id', familyWalletId));
      }
    });

    testWidgets('an own account that was picked is not changed silently', (tester) async {
      await openFamily(tester);
      await chooseAccount(tester, 'a1');
      await _addEntry(tester, '100');
      expect(find.text(en.severalFromWallet('Cash')), findsOneWidget);
      await typeEntry(tester, '200');
      await tapSave(tester);
      expect([for (final e in _sent()) e['account_id']], [familyWalletId, familyWalletId]);
    });

    testWidgets('it is still said while the one with that account is in the form', (tester) async {
      await openFamily(tester);
      await chooseAccount(tester, 'a1');
      await _addEntry(tester, '100');
      await _addEntry(tester, '200');
      await openList(tester);
      await tester.tap(_entry(0));
      await tester.pumpAndSettle();
      expect(amountShown(tester), '100');
      expect(find.text(en.severalFromWallet('Cash')), findsOneWidget);
    });

    testWidgets('one alone in the list can be paid from the own account that was picked', (tester) async {
      await openFamily(tester);
      await chooseAccount(tester, 'a1');
      await _addEntry(tester, '100');
      await openList(tester);
      expect(_inEntry(0, 'Cash'), findsOneWidget);
      await _closeSheet(tester);
      await tapSave(tester);
      expect(bodyOf(_singles.single), containsPair('account_id', 'a1'));
    });

    testWidgets('all go to one book: with entries in the list it can not be switched', (tester) async {
      await openFamily(tester);
      await tapOn(tester, find.byKey(AddTransactionScreen.bookChipKey));
      expect(find.text(en.addingToBook(en.bookPersonal)), findsOneWidget);
      await _addEntry(tester, '100');
      await tester.tap(find.byKey(AddTransactionScreen.bookChipKey), warnIfMissed: false);
      await tester.pumpAndSettle();
      expect(find.text(en.addingToBook(en.bookPersonal)), findsOneWidget);
      await _addEntry(tester, '200');
      await tapSave(tester);
      expect(saves.single.headers.containsKey('X-Book'), isFalse);
      for (final one in _sent()) {
        expect(one, containsPair('account_id', 'a1'));
        expect(one.containsKey('for_whom'), isFalse);
      }
      expect(entries.transactions, isEmpty, reason: "the list shows the family's");
    });

    testWidgets('not offered to a read-only family', (tester) async {
      await openFamily(tester, readOnly: true);
      expect(_add, findsNothing);
      // For the personal book it is.
      await tapOn(tester, find.byKey(AddTransactionScreen.bookChipKey));
      expect(_add, findsOneWidget);
    });
  });

  testWidgets("from the entries list: it says once how many were saved, and reads its list again", (tester) async {
    await openScreen(tester, const TransactionsListScreen());
    await tester.tap(find.byType(FloatingActionButton));
    await tester.pumpAndSettle();
    await tapOn(tester, find.text(en.manualEntry));
    await _addEntry(tester, '100');
    await typeEntry(tester, '200');
    final before = requests.length;
    await tapSave(tester);
    expect(find.byType(AddTransactionScreen), findsNothing);
    expect(find.text(en.savedTransactions(2)), findsOneWidget);
    expect(find.text(en.transactionAdded), findsNothing);
    expect(requests.skip(before).where((r) => r.method == 'GET' && r.url.path == '/api/transactions'), isNotEmpty);
    await waitForQuiet(tester);
    expect(find.text(en.transactionAdded), findsNothing);
  });

  testWidgets('a screen reader has a name for the count and for every button in the list', (tester) async {
    final semantics = tester.ensureSemantics();
    await openScreen(tester, _screen);
    await _addEntry(tester, '100');
    expect(tester.getSemantics(_summary),
        containsSemantics(label: '${en.entriesCount(1)}\n-Ks100', isButton: true, hasTapAction: true, isLiveRegion: true));
    await openList(tester);
    expect(find.byTooltip(en.removeNamed('Lunch Ks100')), findsOneWidget);
    expect(tester.getSemantics(_entry(0)), containsSemantics(hasTapAction: true));
    semantics.dispose();
  });

  testWidgets('the amount stays in sight while it is typed, on 360x640 with every field and the bar', (tester) async {
    await openScreen(tester, _screen, size: const Size(360, 640), family: FakeFamily(), mode: BookMode.family);
    for (var i = 0; i < 2; i++) {
      await press(tester, '1');
      for (final digit in ['0', '5', '9']) {
        await tapOn(tester, find.byKey(ValueKey('keypad-$digit')));
        final shown = tester.getRect(find.byKey(const ValueKey('amount-display')));
        final key = tester.getRect(find.byKey(ValueKey('keypad-$digit')));
        final bar = tester.getRect(find.byType(AddedEntriesBar));
        expect(shown.top, greaterThanOrEqualTo(tester.getRect(find.byType(AppBar)).bottom), reason: digit);
        expect(shown.bottom, lessThanOrEqualTo(key.top), reason: digit);
        expect(key.bottom, lessThanOrEqualTo(bar.top), reason: digit);
      }
      expect(amountShown(tester), '1,059');
      if (i == 0) {
        await chooseCategory(tester);
        await addToList(tester);
      }
    }
  });

  testWidgets('the category comes back in sight for the next entry, and when it is what is missing', (tester) async {
    await openScreen(tester, _screen, size: const Size(412, 860), family: FakeFamily());
    final category = find.text(en.chooseCategoryFallback);
    final amount = find.byKey(const ValueKey('amount-display'));
    void inSight() => expect(tester.getRect(category).top, greaterThanOrEqualTo(tester.getRect(amount).bottom));
    Future<void> typeFarDown(String digit) async {
      await tester.ensureVisible(find.byKey(const ValueKey('keypad-0')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(ValueKey('keypad-$digit')));
      await tester.pumpAndSettle();
    }

    await chooseCategory(tester);
    await typeFarDown('5');
    await addToList(tester);
    inSight();

    await typeFarDown('7');
    expect(tester.getRect(category).top, lessThan(tester.getRect(amount).bottom), reason: 'the case this is about');
    await addToList(tester);
    expect(find.text(en.validationMainCategoryRequired), findsOneWidget);
    inSight();
  });

  // An overflow fails the test by itself.
  for (final (language, size, text, dark) in [
    ('en', const Size(320, 568), 1.0, false),
    ('my', const Size(320, 568), 1.0, true),
    ('en', const Size(320, 568), 2.0, true),
    ('my', const Size(320, 568), 2.0, false),
    ('my', const Size(360, 640), 1.0, false),
    ('en', const Size(360, 640), 2.0, false),
    ('my', const Size(360, 640), 2.0, true),
  ]) {
    testWidgets('fits: $language ${size.width}x${size.height}, text x$text${dark ? ', dark' : ''}', (tester) async {
      final AppLocalizations l = language == 'my' ? my : en;
      final (main, sub) = language == 'my' ? ('အစားအသောက်', 'ဟင်းသီးဟင်းရွက်နှင့် အိမ်သုံးကုန်') : ('Food', 'Groceries');
      await openScreen(tester, _screen,
          locale: Locale(language),
          size: size,
          text: text,
          family: FakeFamily(),
          mode: BookMode.family,
          theme: dark ? ThemeData.dark() : null);
      await chooseAccount(tester, 'a1');
      for (var i = 0; i < 2; i++) {
        await press(tester, '123456789012');
        await chooseCategory(tester, sub, main);
        await addToList(tester);
      }
      expect(find.text(l.severalFromWallet('Cash')), findsOneWidget);
      await press(tester, '5');
      await openList(tester);
      await tapOn(tester, _entry(1));
      expect(find.text(l.finishEntryFirst(l.validationMainCategoryRequired)), findsOneWidget);
      expect(tester.takeException(), isNull);
      await tapOn(tester, find.byKey(AddedEntriesSheet.removeKey(0)));
      await tapOn(tester, find.byKey(AddedEntriesSheet.removeKey(0)));
      expect(find.byType(AddedEntriesSheet), findsNothing);
      expect(tester.takeException(), isNull);
    });
  }
}
