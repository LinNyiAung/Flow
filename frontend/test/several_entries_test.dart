import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/screens/home/home_screen.dart';
import 'package:frontend/screens/transactions/add_transaction_screen.dart';
import 'package:frontend/screens/transactions/several_entries_screen.dart';
import 'package:frontend/screens/transactions/transactions_list_screen.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/widgets/app_bar_save_button.dart';
import 'package:frontend/widgets/category_sheet.dart';
import 'package:frontend/widgets/entry_rows.dart';
import 'package:frontend/widgets/for_whom_picker.dart';

import 'support/entry_rows_support.dart';

/// Several entries typed in one list and saved together.

List<Map<String, dynamic>> _sent([int save = 0]) =>
    [for (final t in bodyOf(saves[save])['transactions'] as List) Map<String, dynamic>.from(t as Map)];

const _screen = SeveralEntriesScreen();

void main() {
  setUp(startServer);
  setUpAll(loadMyanmarFont);

  group('typing', () {
    testWidgets('a new empty row comes as soon as the last one is used; count and total go along', (tester) async {
      await openScreen(tester, _screen);
      expect(amountOf(0), findsOneWidget);
      expect(amountOf(1), findsNothing);
      expect(find.text(en.entriesCount(0)), findsOneWidget);

      await typeIn(tester, amountOf(0), '1,500');
      expect(amountOf(1), findsOneWidget);
      expect(amountOf(2), findsNothing);
      expect(find.text(en.entriesCount(1)), findsOneWidget);
      expect(find.text('Total: Ks1,500'), findsOneWidget);

      await typeIn(tester, noteOf(1), 'bus');
      expect(amountOf(2), findsOneWidget);
      expect(find.text(en.entriesCount(2)), findsOneWidget);
      await typeIn(tester, amountOf(1), '300');
      expect(find.text('Total: Ks1,800'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('a row can be removed, the last empty one not', (tester) async {
      await openScreen(tester, _screen);
      expect(removeOf(0), findsNothing);
      await fill(tester, 0, amount: '100');
      await fill(tester, 1, amount: '200');
      await tester.tap(removeOf(0));
      await tester.pumpAndSettle();
      expect(textIn(tester, amountOf(0)), '200');
      expect(find.text(en.entriesCount(1)), findsOneWidget);
      expect(removeOf(1), findsNothing);
      await tester.tap(removeOf(0));
      await tester.pumpAndSettle();
      expect(amountOf(0), findsOneWidget, reason: 'there is always one to type in');
      expect(textIn(tester, amountOf(0)), isEmpty);
      expect(tester.takeException(), isNull);
    });

    testWidgets('no more than 50', (tester) async {
      await openScreen(tester, _screen);
      for (var i = 0; i < 50; i++) {
        tester.widget<TextField>(amountOf(i)).controller!.text = '1';
        tester.widget<TextField>(amountOf(i)).onChanged!('1');
        await tester.pump();
      }
      expect(amountOf(49), findsOneWidget);
      expect(amountOf(50), findsNothing);
      expect(find.text(en.severalFull(50)), findsOneWidget);
      expect(find.text(en.entriesCount(50)), findsOneWidget);
    });

    testWidgets('cents add up exactly', (tester) async {
      await openScreen(tester, _screen, currency: Currency.usd);
      await fill(tester, 0, amount: '0.1', sub: 'Lunch');
      await fill(tester, 1, amount: '0,20', sub: 'Lunch');
      expect(find.text('Total: \$0.30'), findsOneWidget);
      await tapSave(tester);
      expect(saves.single.body, contains('"amount":0.1,'));
      expect(saves.single.body, contains('"amount":0.2,'));
    });
  });

  group('saving', () {
    testWidgets('the used rows go in one request, with what they share; an empty row is ignored', (tester) async {
      await openScreen(tester, _screen);
      await fill(tester, 0, amount: '1,500', sub: 'Lunch', note: '  Mohinga ');
      await fill(tester, 1, amount: '25000', sub: 'Groceries');
      await tester.tap(find.byKey(AccountPickerField.fieldKey).first, warnIfMissed: false);
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(AccountPickerField.choiceKey('a2')));
      await tester.pumpAndSettle();
      await tapSave(tester);

      expect(saves, hasLength(1));
      final sent = _sent();
      expect(sent, hasLength(2));
      expect(sent[0], containsPair('amount', 1500.0));
      expect(sent[0], containsPair('category_id', 'c-lunch'));
      expect(sent[0], containsPair('sub_category', 'Lunch'));
      expect(sent[0], containsPair('description', 'Mohinga'));
      expect(sent[1], containsPair('category_id', 'c-groc'));
      expect(sent[1], containsPair('description', null));
      for (final one in sent) {
        expect(one, containsPair('type', 'outflow'));
        expect(one, containsPair('currency', 'mmk'));
        expect(one, containsPair('account_id', 'a2'));
        expect(one['date'], sent[0]['date']);
        expect(one.containsKey('for_whom'), isFalse);
      }
      expect(keyOf(saves.single), isNotEmpty);
      expect(closedWith, isTrue);
      expect(entries.transactions.map((t) => t.id), unorderedEquals(['new0', 'new1']), reason: "Home's list has them");
      expect(find.text('Successfully saved 2 transactions'), findsOneWidget);
    });

    for (final (locale, said) in [
      (const Locale('en'), 'Successfully saved 1 transaction'),
      (const Locale('my'), 'ငွေစာရင်း 1 ခုကို အောင်မြင်စွာ သိမ်းဆည်းပြီးပါပြီ'),
    ]) {
      testWidgets('one alone is one: ${locale.languageCode}', (tester) async {
        await openScreen(
          tester,
          SeveralEntriesScreen(
            start: EntryStart(
              type: TransactionType.outflow,
              date: DateTime(2026, 11, 10),
              currency: Currency.mmk,
              amount: '100',
              category: const CategoryPick(main: 'Food', sub: 'Lunch', id: 'c-lunch'),
            ),
          ),
          locale: locale,
        );
        await tapSave(tester);
        expect(find.text(said), findsOneWidget);
      });
    }

    testWidgets('nothing typed: says so and sends nothing', (tester) async {
      await openScreen(tester, _screen);
      await tapSave(tester);
      expect(find.text(en.severalNone), findsOneWidget);
      expect(saves, isEmpty);
    });

    testWidgets('a row with something missing is pointed out and scrolled to; nothing is saved', (tester) async {
      await openScreen(tester, _screen, size: const Size(390, 600));
      await fill(tester, 0, note: 'no amount', sub: 'Lunch');
      for (var i = 1; i < 6; i++) {
        await fill(tester, i, amount: '100', sub: 'Lunch');
      }
      await fill(tester, 6, amount: '100');
      await tapSave(tester);
      expect(saves, isEmpty);
      expect(find.text(en.rowsToFix), findsOneWidget);
      expect(find.text(en.validationAmountRequired), findsOneWidget);
      expect(tester.getRect(amountOf(0)).top, inInclusiveRange(0, 600));
      // The category that is missing says so in red under it.
      expect(find.descendant(of: find.byType(EntryRowCard).at(6), matching: find.text(en.chooseCategoryFallback)),
          findsNWidgets(2));

      await fill(tester, 0, amount: '100');
      await fill(tester, 6, sub: 'Groceries');
      expect(find.text(en.validationAmountRequired), findsNothing);
      await tapSave(tester);
      expect(_sent(), hasLength(7));
    });

    for (final (typed, message) in [
      ('1,5000', en.amountAmbiguousFormat),
      ('0', en.validationAmountPositive),
      ('1.2.3', en.validationAmountInvalid),
      ('12.50', en.amountTooManyDecimals('MMK')),
      ('1234567890123', en.validationAmountInvalid),
    ]) {
      testWidgets('an amount that is not one, or that kyat does not have, is pointed out: $typed', (tester) async {
        await openScreen(tester, _screen);
        await fill(tester, 0, amount: typed, sub: 'Lunch');
        expect(find.text(message), findsOneWidget, reason: 'as soon as the field is left');
        expect(find.text('Total: Ks0'), findsOneWidget);
        await tapSave(tester);
        expect(saves, isEmpty);
      });
    }

    testWidgets('Myanmar digits are digits', (tester) async {
      await openScreen(tester, _screen);
      await fill(tester, 0, amount: '1၅၀0', sub: 'Lunch');
      expect(textIn(tester, amountOf(0)), '1500');
      await fill(tester, 1, amount: '၁,၂၅၀', sub: 'Lunch');
      expect(find.text('Total: Ks2,750'), findsOneWidget);
      await tapSave(tester);
      expect([for (final e in _sent()) e['amount']], [1500.0, 1250.0]);
    });

    for (final typed in ['-500', '5oo', '1 500']) {
      testWidgets('what is no amount is not made one: $typed', (tester) async {
        await openScreen(tester, _screen);
        await fill(tester, 0, amount: typed, sub: 'Lunch');
        expect(textIn(tester, amountOf(0)), typed);
        expect(find.text('Total: Ks0'), findsOneWidget);
        await tapSave(tester);
        expect(find.text(en.validationAmountInvalid), findsOneWidget);
        expect(saves, isEmpty);
      });
    }

    testWidgets('Next on the keyboard goes from the amount to the note', (tester) async {
      await openScreen(tester, _screen);
      await tester.showKeyboard(amountOf(0));
      await tester.enterText(amountOf(0), '100');
      await tester.testTextInput.receiveAction(TextInputAction.next);
      await tester.pumpAndSettle();
      expect(tester.testTextInput.isVisible, isTrue);
      tester.testTextInput.enterText('bus');
      await tester.pumpAndSettle();
      expect(textIn(tester, noteOf(0)), 'bus');
      expect(textIn(tester, amountOf(0)), '100');
    });

    testWidgets('another currency has its own decimals and its own account', (tester) async {
      await openScreen(tester, _screen);
      await fill(tester, 0, amount: '12.50', sub: 'Lunch');
      await tester.ensureVisible(find.text('\$ USD'));
      await tester.tap(find.text('\$ USD'));
      await tester.pumpAndSettle();
      expect(find.text(en.amountTooManyDecimals('MMK')), findsNothing);
      expect(find.text('Total: \$12.50'), findsOneWidget);
      await tapSave(tester);
      expect(_sent().single, containsPair('account_id', 'a3'));
      expect(_sent().single, containsPair('currency', 'usd'));
    });

    testWidgets('money received has its own categories: they are chosen again, what was typed stays', (tester) async {
      await openScreen(tester, _screen);
      await fill(tester, 0, amount: '500', sub: 'Lunch', note: 'June');
      await tester.ensureVisible(find.text(en.inflow));
      await tester.tap(find.text(en.inflow));
      await tester.pumpAndSettle();
      expect(textIn(tester, amountOf(0)), '500');
      expect(textIn(tester, noteOf(0)), 'June');
      expect(find.text('Lunch'), findsNothing);
      await pick(tester, 0, 'Work', 'Salary');
      await tapSave(tester);
      expect(_sent().single, containsPair('type', 'inflow'));
      expect(_sent().single, containsPair('category_id', 'c-sal'));
    });

    testWidgets('a refused save keeps everything that was typed', (tester) async {
      saveAnswers.add(() => refusal(422, 'account_archived'));
      await openScreen(tester, _screen);
      await fill(tester, 0, amount: '100', sub: 'Lunch', note: 'one');
      await fill(tester, 1, amount: '200', sub: 'Groceries');
      await tapSave(tester);
      expect(closedWith, notClosed);
      expect(find.text('server says account_archived'), findsOneWidget);
      expect(textIn(tester, amountOf(0)), '100');
      expect(textIn(tester, noteOf(0)), 'one');
      expect(find.text('Groceries'), findsOneWidget);
      await tapSave(tester);
      expect(closedWith, isTrue);
    });

    testWidgets('a save whose answer was lost and tried again sends the same key', (tester) async {
      saveAnswers.add(lost); // the server answers the same request with what it stored
      await openScreen(tester, _screen);
      await fill(tester, 0, amount: '100', sub: 'Lunch');
      await tapSave(tester);
      expect(find.text(en.saveMaybeStored), findsOneWidget);
      expect(closedWith, notClosed);
      await tapSave(tester);
      expect(saves, hasLength(2));
      expect(keyOf(saves[1]), keyOf(saves[0]));
      expect(saves[1].body, saves[0].body);
      expect(closedWith, isTrue);
    });

    testWidgets('a second tap while it is saved sends nothing more', (tester) async {
      await openScreen(tester, _screen);
      await fill(tester, 0, amount: '100', sub: 'Lunch');
      await tester.tap(find.byType(AppBarSaveButton));
      await tester.tap(find.byType(AppBarSaveButton), warnIfMissed: false);
      await tester.pumpAndSettle();
      expect(saves, hasLength(1));
    });

    testWidgets('categories that could not be read are read again when one is chosen', (tester) async {
      categoriesFail = true;
      await openScreen(tester, _screen);
      await tester.tap(categoryOf(0));
      await tester.pumpAndSettle();
      expect(find.text(en.genericErrorOccurred), findsOneWidget);
      categoriesFail = false;
      await pick(tester, 0, 'Food', 'Lunch');
      expect(find.text('Lunch'), findsOneWidget);
    });
  });

  group('leaving', () {
    testWidgets('asks first when something was typed, not when nothing was', (tester) async {
      await openScreen(tester, _screen);
      await tester.tap(find.byTooltip(en.close));
      await tester.pumpAndSettle();
      expect(closedWith, isNull);

      await openScreen(tester, _screen);
      await fill(tester, 0, note: 'x');
      await tester.tap(find.byTooltip(en.close));
      await tester.pumpAndSettle();
      expect(find.text(en.discardChanges), findsOneWidget);
      await tester.tap(find.text(en.keepEditing));
      await tester.pumpAndSettle();
      expect(textIn(tester, noteOf(0)), 'x');
      await tester.tap(find.byTooltip(en.close));
      await tester.pumpAndSettle();
      await tester.tap(find.text(en.discard));
      await tester.pumpAndSettle();
      expect(closedWith, isNull);
      expect(saves, isEmpty);
    });
  });

  group('family book', () {
    testWidgets('goes to the family, from its wallet, for whom was picked', (tester) async {
      await openScreen(tester, _screen, family: FakeFamily(), mode: BookMode.family);
      expect(find.text(en.addingToBook('Aung family')), findsOneWidget);
      expect(find.byKey(AccountPickerField.fieldKey), findsNothing);
      expect(find.byKey(WalletLine.lineKey), findsOneWidget);
      await tester.tap(find.byKey(ForWhomPicker.rowKey));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(ForWhomPicker.memberKey('m2')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(ForWhomPicker.doneKey));
      await tester.pumpAndSettle();
      await fill(tester, 0, amount: '100', sub: 'Lunch');
      await tapSave(tester);
      expect(saves.single.headers['X-Book'], 'family');
      expect(_sent().single, containsPair('for_whom', ['m2']));
      expect(_sent().single, containsPair('account_id', 'family_wallet'));
    });

    testWidgets('a read-only family: said on the page, and Save is off', (tester) async {
      await openScreen(tester, _screen, family: FakeFamily(readOnly: true), mode: BookMode.family);
      expect(find.text(en.familyReadOnlyBanner), findsOneWidget);
      expect(saveIsOn(tester), isFalse);
    });

    testWidgets('opened for the personal book while the app shows the family: stays personal', (tester) async {
      await openScreen(tester, const SeveralEntriesScreen(book: BookMode.personal),
          family: FakeFamily(), mode: BookMode.family);
      await fill(tester, 0, amount: '100', sub: 'Lunch');
      await tapSave(tester);
      expect(saves.single.headers.containsKey('X-Book'), isFalse);
      expect(_sent().single, containsPair('account_id', 'a1'));
      expect(_sent().single.containsKey('for_whom'), isFalse);
      expect(entries.transactions, isEmpty, reason: "the list shows the family's");
    });
  });

  group('from where', () {
    testWidgets("the entries list's + menu", (tester) async {
      await openScreen(tester, const TransactionsListScreen());
      await tester.tap(find.byType(FloatingActionButton));
      await tester.pumpAndSettle();
      await tester.tap(find.text(en.severalEntries));
      await tester.pumpAndSettle();
      expect(find.byType(SeveralEntriesScreen), findsOneWidget);
      final before = requests.where((r) => r.url.path == '/api/transactions').length;
      await fill(tester, 0, amount: '100', sub: 'Lunch');
      await tapSave(tester);
      expect(find.byType(SeveralEntriesScreen), findsNothing);
      expect(requests.where((r) => r.url.path == '/api/transactions' && r.url.queryParameters['limit'] == '50').length,
          greaterThan(before),
          reason: 'the list is read again');
    });

    for (final (language, text) in [('en', 1.0), ('my', 2.0)]) {
      testWidgets("Home's + menu; both menus fit: $language, text x$text", (tester) async {
        final l = language == 'my' ? my : en;
        for (final screen in const [HomeScreen(), TransactionsListScreen()]) {
          await openScreen(tester, screen, locale: Locale(language), size: const Size(320, 568), text: text);
          tester.takeException(); // the page under the menu is not under test
          await tester.tap(find.byType(FloatingActionButton).last);
          await tester.pumpAndSettle();
          expect(tester.takeException(), isNull);
          await tester.ensureVisible(find.text(l.severalEntries));
          await tester.pumpAndSettle();
          await tester.tap(find.text(l.severalEntries));
          await tester.pumpAndSettle();
          expect(find.byType(SeveralEntriesScreen), findsOneWidget);
          expect(tester.takeException(), isNull);
        }
      });
    }

    Future<void> toSeveral(WidgetTester tester) async {
      await tester.ensureVisible(find.byKey(AddTransactionScreen.severalKey));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(AddTransactionScreen.severalKey));
      await tester.pumpAndSettle();
    }

    Future<void> press(WidgetTester tester, String digits) async {
      for (final d in digits.split('')) {
        await tester.ensureVisible(find.byKey(ValueKey('keypad-$d')));
        await tester.tap(find.byKey(ValueKey('keypad-$d')));
        await tester.pump();
      }
      await tester.pumpAndSettle();
    }

    testWidgets('the new entry form: what is in it is the first row, and both close after the save', (tester) async {
      await openScreen(tester, const AddTransactionScreen());
      await press(tester, '250');
      await tester.ensureVisible(find.widgetWithText(ActionChip, 'Lunch'));
      await tester.tap(find.widgetWithText(ActionChip, 'Lunch'));
      await tester.pumpAndSettle();
      await toSeveral(tester);
      expect(textIn(tester, amountOf(0)), '250');
      expect(find.text('Lunch'), findsOneWidget);
      expect(amountOf(1), findsOneWidget);
      await tapSave(tester);
      expect(_sent().single, containsPair('amount', 250.0));
      expect(closedWith, isTrue);
    });

    testWidgets('back from there with nothing changed asks nothing, and the form is as it was', (tester) async {
      await openScreen(tester, const AddTransactionScreen());
      await press(tester, '250');
      await toSeveral(tester);
      await tester.tap(find.byTooltip(en.close).last);
      await tester.pumpAndSettle();
      expect(find.text(en.discardChanges), findsNothing);
      expect(find.byType(SeveralEntriesScreen), findsNothing);
      expect(find.text('250'), findsOneWidget);
    });

    testWidgets('it goes on with the save key of the form', (tester) async {
      saveAnswers.add(lost);
      await openScreen(tester, const AddTransactionScreen());
      await press(tester, '250');
      await toSeveral(tester);
      await fill(tester, 0, sub: 'Lunch');
      await tapSave(tester);
      await tester.tap(find.byTooltip(en.close).last);
      await tester.pumpAndSettle();
      await tester.tap(find.text(en.discard));
      await tester.pump(const Duration(seconds: 5)); // what was said about it goes
      await tester.pumpAndSettle();
      await toSeveral(tester);
      await fill(tester, 0, sub: 'Lunch');
      await tapSave(tester);
      expect(keyOf(saves[1]), keyOf(saves[0]));
      expect(closedWith, isTrue);
    });

    testWidgets('not offered to a read-only family', (tester) async {
      await openScreen(tester, const AddTransactionScreen(), family: FakeFamily(readOnly: true), mode: BookMode.family);
      expect(find.byKey(AddTransactionScreen.severalKey), findsNothing);
      // For the personal book it is.
      await tester.tap(find.byKey(AddTransactionScreen.bookChipKey));
      await tester.pumpAndSettle();
      expect(find.byKey(AddTransactionScreen.severalKey), findsOneWidget);
    });
  });

  testWidgets('a screen reader has a name for every row and every button in it', (tester) async {
    final semantics = tester.ensureSemantics();
    await openScreen(tester, _screen);
    await fill(tester, 0, amount: '100', sub: 'Lunch');
    expect(find.bySemanticsLabel(en.entryNumbered(1)), findsOneWidget);
    expect(find.bySemanticsLabel(en.entryNumbered(2)), findsOneWidget);
    expect(find.byTooltip(en.removeNamed(en.entryNumbered(1))), findsOneWidget);
    expect(tester.getSemantics(categoryOf(0)), containsSemantics(label: 'Lunch', isButton: true, hasTapAction: true));
    expect(
        tester.getSemantics(categoryOf(1)), containsSemantics(label: en.chooseCategoryFallback, isButton: true));
    expect(tester.getSemantics(find.descendant(of: amountOf(0), matching: find.byType(EditableText))),
        containsSemantics(isTextField: true, value: '100'));
    expect(find.bySemanticsLabel(RegExp(en.amountLabel)), findsNWidgets(2));
    semantics.dispose();
  });

  for (final (language, size, text) in [
    ('en', const Size(320, 568), 1.0),
    ('my', const Size(320, 568), 1.0),
    ('en', const Size(320, 568), 2.0),
    ('my', const Size(320, 568), 2.0),
    ('my', const Size(360, 640), 1.0),
    ('my', const Size(320, 300), 2.0), // the keyboard is open
  ]) {
    testWidgets('fits: $language ${size.width}x${size.height}, text x$text', (tester) async {
      final l = language == 'my' ? my : en;
      await openScreen(tester, _screen,
          locale: Locale(language), size: size, text: text, family: FakeFamily(), mode: BookMode.family);
      await typeIn(tester, amountOf(0), '123,456,789,012');
      if (size.height > 400) {
        await pick(tester, 0, language == 'my' ? 'အစားအသောက်' : 'Food',
            language == 'my' ? 'ဟင်းသီးဟင်းရွက်နှင့် အိမ်သုံးကုန်' : 'Groceries');
      }
      await typeIn(tester, amountOf(1), '1.5');
      await tapSave(tester);
      expect(find.text(l.rowsToFix), findsOneWidget);
      expect(find.text(l.amountTooManyDecimals('MMK')), findsOneWidget);
      expect(tester.takeException(), isNull);
      await openScreen(tester, _screen, locale: Locale(language), size: size, text: text);
      expect(tester.takeException(), isNull);
    });
  }
}
