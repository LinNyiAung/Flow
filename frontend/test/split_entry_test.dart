import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/screens/transactions/add_transaction_screen.dart';
import 'package:frontend/screens/transactions/edit_transaction_screen.dart';
import 'package:frontend/screens/transactions/split_entry_screen.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/widgets/account_picker_field.dart';

import 'support/entry_rows_support.dart';

/// One entry divided over several categories, from the new entry form and
/// from an entry that is there.

List<Map<String, dynamic>> _parts(int save, String under) =>
    [for (final p in bodyOf(saves[save])[under] as List) Map<String, dynamic>.from(p as Map)];

final _splitChip = find.byKey(AddTransactionScreen.splitKey);
final _splitRow = find.byKey(EditTransactionScreen.splitKey);

Future<void> _tap(WidgetTester tester, Finder what) async {
  await tester.ensureVisible(what);
  await tester.pumpAndSettle();
  await tester.tap(what);
  await tester.pumpAndSettle();
}

Future<void> _press(WidgetTester tester, String keys) async {
  for (final k in keys.split('')) {
    await tester.ensureVisible(find.byKey(ValueKey('keypad-$k')));
    await tester.tap(find.byKey(ValueKey('keypad-$k')));
    await tester.pump();
  }
  await tester.pumpAndSettle();
}

/// The new entry form with [amount] and Lunch in it, then its Split page.
Future<void> _splitNew(
  WidgetTester tester, {
  String amount = '10000',
  Currency currency = Currency.mmk,
  FakeFamily? family,
  BookMode mode = BookMode.personal,
}) async {
  await openScreen(tester, const AddTransactionScreen(), currency: currency, family: family, mode: mode);
  await _press(tester, amount);
  await _tap(tester, find.widgetWithText(ActionChip, 'Lunch'));
  await _tap(tester, _splitChip);
}

Transaction _entry([Map<String, dynamic> with_ = const {}]) => Transaction.fromJson(entryJson('t1', with_: with_));

/// The edit form of [entry], then its Split page.
Future<void> _splitStored(WidgetTester tester, {Map<String, dynamic> with_ = const {}}) async {
  await openScreen(tester, EditTransactionScreen(transaction: _entry(with_)));
  await _tap(tester, _splitRow);
}

Finder get _takeRest => find.byKey(SplitEntryScreen.takeRestKey);

void main() {
  setUp(startServer);
  setUpAll(loadMyanmarFont);

  group('the parts', () {
    testWidgets('what is left shows live, Save is off until nothing is, the last part takes the rest', (tester) async {
      await _splitNew(tester);
      expect(find.text(en.splitTotal('Ks10,000')), findsOneWidget);
      expect(find.text(en.splitLeft('Ks10,000')), findsOneWidget);
      expect(find.descendant(of: categoryOf(0), matching: find.text('Lunch')), findsOneWidget);
      expect(saveIsOn(tester), isFalse);

      await fill(tester, 0, amount: '6,000');
      expect(find.text(en.splitLeft('Ks4,000')), findsOneWidget);
      expect(saveIsOn(tester), isFalse);
      await fill(tester, 1, amount: '5000', sub: 'Groceries');
      expect(find.text(en.splitOver('Ks1,000')), findsOneWidget);
      expect(saveIsOn(tester), isFalse);

      expect(find.text(en.splitTakeRest('Ks4,000')), findsOneWidget);
      await _tap(tester, _takeRest);
      expect(textIn(tester, amountOf(1)), '4000');
      expect(find.text(en.splitDone), findsOneWidget);
      expect(_takeRest, findsNothing);
      expect(saveIsOn(tester), isTrue);
    });

    testWidgets('cents: 0.10 and 0.20 are 0.30', (tester) async {
      await _splitNew(tester, amount: '0.30', currency: Currency.usd);
      await fill(tester, 0, amount: '0.1');
      await fill(tester, 1, amount: '0.2', sub: 'Groceries');
      expect(find.text(en.splitDone), findsOneWidget);
      await tapSave(tester);
      expect([for (final p in _parts(0, 'transactions')) p['amount']], [0.1, 0.2]);
    });

    testWidgets('from 2 to 10, no fewer and no more', (tester) async {
      await _splitNew(tester);
      expect(removeOf(0), findsNothing);
      expect(removeOf(1), findsNothing);
      for (var i = 2; i < 10; i++) {
        await _tap(tester, find.byKey(SplitEntryScreen.addPartKey));
        expect(amountOf(i), findsOneWidget);
      }
      expect(find.byKey(SplitEntryScreen.addPartKey), findsNothing);
      await _tap(tester, removeOf(9));
      expect(amountOf(9), findsNothing);
      expect(find.byKey(SplitEntryScreen.addPartKey), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('one part with all of it is no split; an empty part is ignored', (tester) async {
      await _splitNew(tester);
      await fill(tester, 0, amount: '10000');
      await tapSave(tester);
      expect(find.text(en.splitNeedsTwo), findsOneWidget);
      expect(saves, isEmpty);

      await _tap(tester, find.byKey(SplitEntryScreen.addPartKey));
      await fill(tester, 0, amount: '4000');
      await fill(tester, 2, amount: '6000', sub: 'Groceries');
      await tapSave(tester);
      expect(_parts(0, 'transactions'), hasLength(2));
    });

    testWidgets('a part without a category is pointed out, nothing is saved', (tester) async {
      await _splitNew(tester);
      await fill(tester, 0, amount: '6000');
      await fill(tester, 1, amount: '4000');
      await tapSave(tester);
      expect(saves, isEmpty);
      expect(find.text(en.rowsToFix), findsOneWidget);
      expect(find.text(en.chooseCategoryFallback), findsNWidgets(2));
    });

    testWidgets('an amount that is wrong says why Save stays off', (tester) async {
      await _splitNew(tester);
      await fill(tester, 0, amount: '5000.50');
      await fill(tester, 1, amount: '4999.50', sub: 'Groceries');
      expect(find.text(en.amountTooManyDecimals('MMK')), findsNWidgets(2));
      expect(saveIsOn(tester), isFalse);
    });

    for (final (typed, message) in [
      ('1,5000', en.amountAmbiguousFormat),
      ('0', en.validationAmountPositive),
      ('1.2.3', en.validationAmountInvalid),
      ('12.50', en.amountTooManyDecimals('MMK')),
      ('1234567890123', en.validationAmountInvalid),
      // What is no amount is not made one.
      ('-500', en.validationAmountInvalid),
      ('5oo', en.validationAmountInvalid),
      ('1 500', en.validationAmountInvalid),
    ]) {
      testWidgets('an amount that is not one, or that kyat does not have, is pointed out: $typed', (tester) async {
        await _splitNew(tester);
        await fill(tester, 0, amount: typed);
        // Leaves the field.
        await fill(tester, 1, amount: '100', sub: 'Groceries');
        expect(textIn(tester, amountOf(0)), typed);
        expect(find.text(message), findsOneWidget);
        expect(find.text(en.splitLeft('Ks9,900')), findsOneWidget, reason: 'it does not count');
        expect(saveIsOn(tester), isFalse);
      });
    }

    testWidgets('Myanmar digits are digits', (tester) async {
      await _splitNew(tester, amount: '2750');
      await fill(tester, 0, amount: '1၅၀0');
      expect(textIn(tester, amountOf(0)), '1500');
      await fill(tester, 1, amount: '၁,၂၅၀', sub: 'Groceries');
      expect(find.text(en.splitDone), findsOneWidget);
      await tapSave(tester);
      expect([for (final p in _parts(0, 'transactions')) p['amount']], [1500.0, 1250.0]);
    });

    testWidgets('Next on the keyboard goes from the amount to the note', (tester) async {
      await _splitNew(tester);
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
  });

  testWidgets('what is left to divide can be read on the dark page', (tester) async {
    await openScreen(tester, const AddTransactionScreen(), theme: ThemeData(colorScheme: AppTheme.darkScheme));
    await _press(tester, '10000');
    await _tap(tester, find.widgetWithText(ActionChip, 'Lunch'));
    await _tap(tester, _splitChip);
    final ink = tester.widget<Text>(find.text(en.splitLeft('Ks10,000'))).style!.color!.computeLuminance();
    final paper = AppTheme.darkScheme.surface.computeLuminance();
    expect((ink + 0.05) / (paper + 0.05), greaterThanOrEqualTo(4.5));
  });

  group('a new entry', () {
    testWidgets('the parts go in one batch with what the form holds; both pages close', (tester) async {
      await openScreen(tester, const AddTransactionScreen());
      await _press(tester, '10000');
      await tester.tap(find.byKey(AccountPickerField.fieldKey));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(AccountPickerField.choiceKey('a2')));
      await tester.pumpAndSettle();
      await _tap(tester, find.widgetWithText(ActionChip, 'Lunch'));
      await _tap(tester, _splitChip);
      await fill(tester, 0, amount: '6000', note: 'for me');
      await pick(tester, 1, 'Food', 'Groceries');
      await _tap(tester, _takeRest);
      await tapSave(tester);

      expect(saves.single.url.path, '/api/transactions/batch-create');
      final parts = _parts(0, 'transactions');
      expect([for (final p in parts) p['amount']], [6000.0, 4000.0]);
      expect([for (final p in parts) p['category_id']], ['c-lunch', 'c-groc']);
      expect([for (final p in parts) p['description']], ['for me', null]);
      expect({for (final p in parts) '${p['date']} ${p['account_id']} ${p['type']} ${p['currency']}'}, hasLength(1));
      expect(parts.first['account_id'], 'a2');
      expect(closedWith, isTrue);
      expect(requests.where((r) => r.method == 'POST' && r.url.path == '/api/transactions'), isEmpty,
          reason: 'the whole is not saved as well');
      // Whoever opened the form says that it was added: two messages would follow each other.
      expect(find.byType(SnackBar), findsNothing);
    });

    testWidgets('needs an amount first', (tester) async {
      await openScreen(tester, const AddTransactionScreen());
      await _tap(tester, _splitChip);
      expect(find.byType(SplitEntryScreen), findsNothing);
      expect(find.text(en.splitAmountFirst), findsOneWidget);
    });

    testWidgets('a lost answer and another try send the same key, also from the form it came from', (tester) async {
      saveAnswers.addAll([lost, lost]);
      await _splitNew(tester);
      await fill(tester, 0, amount: '6000');
      await fill(tester, 1, amount: '4000', sub: 'Groceries');
      await tapSave(tester);
      expect(find.text(en.saveMaybeStored), findsOneWidget);
      expect(textIn(tester, amountOf(0)), '6000');
      await tapSave(tester);
      expect(keyOf(saves[1]), isNotEmpty);
      expect(keyOf(saves[1]), keyOf(saves[0]));

      await tester.tap(find.byTooltip(en.close).last);
      await tester.pumpAndSettle();
      await tester.tap(find.text(en.discard));
      await tester.pump(const Duration(seconds: 6)); // what was said about it goes
      await tester.pumpAndSettle();
      expect(find.byType(AddTransactionScreen), findsOneWidget);
      await tapSave(tester);
      final form = requests.lastWhere((r) => r.method == 'POST' && r.url.path == '/api/transactions');
      expect(keyOf(form), keyOf(saves[0]));
    });

    testWidgets('a refused save keeps everything that was typed', (tester) async {
      saveAnswers.add(() => refusal(422, 'account_archived'));
      await _splitNew(tester);
      await fill(tester, 0, amount: '6000', note: 'mine');
      await fill(tester, 1, amount: '4000', sub: 'Groceries');
      await tapSave(tester);
      expect(find.text('server says account_archived'), findsOneWidget);
      expect(textIn(tester, amountOf(0)), '6000');
      expect(textIn(tester, noteOf(0)), 'mine');
      expect(textIn(tester, amountOf(1)), '4000');
      expect(closedWith, notClosed);
    });

    testWidgets('leaving asks first when something was typed, and the form is as it was', (tester) async {
      await _splitNew(tester);
      await tester.tap(find.byTooltip(en.close).last);
      await tester.pumpAndSettle();
      expect(find.byType(SplitEntryScreen), findsNothing, reason: 'nothing typed');
      expect(find.text('10,000'), findsOneWidget);
      await _tap(tester, _splitChip);
      await fill(tester, 1, amount: '1');
      await tester.tap(find.byTooltip(en.close).last);
      await tester.pumpAndSettle();
      expect(find.text(en.discardChanges), findsOneWidget);
    });

    testWidgets('not offered while it repeats', (tester) async {
      await openScreen(tester, const AddTransactionScreen());
      expect(_splitChip, findsOneWidget);
      await _tap(tester, find.byType(Switch));
      final inSheet = find.descendant(of: find.byType(BottomSheet), matching: find.byType(Switch));
      if (inSheet.evaluate().isNotEmpty) await _tap(tester, inSheet.first);
      await _tap(tester, find.text(en.doneLabel));
      expect(tester.widget<Switch>(find.byType(Switch)).value, isTrue);
      expect(_splitChip, findsNothing);
    });

    testWidgets('family book: from the wallet, for whom goes along; not when an own account pays', (tester) async {
      await _splitNew(tester, family: FakeFamily(), mode: BookMode.family);
      await fill(tester, 0, amount: '6000');
      await fill(tester, 1, amount: '4000', sub: 'Groceries');
      await tapSave(tester);
      expect(saves.single.headers['X-Book'], 'family');
      for (final p in _parts(0, 'transactions')) {
        expect(p, containsPair('account_id', 'family_wallet'));
        expect(p, containsPair('for_whom', <String>[]));
      }

      await openScreen(tester, const AddTransactionScreen(), family: FakeFamily(), mode: BookMode.family);
      expect(_splitChip, findsOneWidget);
      await tester.tap(find.byKey(AccountPickerField.fieldKey));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(AccountPickerField.choiceKey('a1')));
      await tester.pumpAndSettle();
      expect(_splitChip, findsNothing);

      await openScreen(tester, const AddTransactionScreen(), family: FakeFamily(readOnly: true), mode: BookMode.family);
      expect(_splitChip, findsNothing);
    });
  });

  group('an entry that is there', () {
    testWidgets('goes to its split route in the order shown; both pages close', (tester) async {
      await _splitStored(tester, with_: {'description': 'market'});
      expect(textIn(tester, noteOf(0)), 'market');
      await fill(tester, 0, amount: '2500');
      await fill(tester, 1, sub: 'Groceries', note: 'rice');
      await _tap(tester, _takeRest);
      await tapSave(tester);
      expect(saves.single.url.path, '/api/transactions/t1/split');
      expect(bodyOf(saves.single), {
        'parts': [
          {'amount': 2500.0, 'category_id': 'c-lunch', 'description': 'market'},
          {'amount': 7500.0, 'category_id': 'c-groc', 'description': 'rice'},
        ],
      });
      expect(keyOf(saves.single), isNotEmpty);
      expect(closedWith, isTrue);
    });

    testWidgets('an older kyat entry with cents can still be divided', (tester) async {
      await _splitStored(tester, with_: {'amount': 1000.5});
      expect(find.text(en.splitTotal('Ks1,000.50')), findsOneWidget);
      await fill(tester, 0, amount: '500');
      await _tap(tester, _takeRest);
      expect(textIn(tester, amountOf(1)), '500.5');
      expect(find.text(en.splitDone), findsOneWidget);
    });

    testWidgets('a note of two lines keeps them when it is changed', (tester) async {
      await _splitStored(tester, with_: {'description': 'rice\nfish'});
      await typeIn(tester, noteOf(0), 'rice\nfish and');
      expect(textIn(tester, noteOf(0)), 'rice\nfish and');
      expect(tester.takeException(), isNull);
    });

    for (final status in [404, 405]) {
      testWidgets('a server that can not split yet ($status): said in plain words, nothing is lost', (tester) async {
        saveAnswers.add(() => jsonAnswer({'detail': status == 404 ? 'Not Found' : 'Method Not Allowed'}, status));
        await _splitStored(tester);
        await fill(tester, 0, amount: '6000');
        await fill(tester, 1, amount: '4000', sub: 'Groceries');
        await tapSave(tester);
        expect(find.text(en.splitNotYet), findsOneWidget);
        expect(textIn(tester, amountOf(1)), '4000');
      });
    }

    testWidgets('an entry that is gone is another thing: what the server says shows', (tester) async {
      saveAnswers.add(() => jsonAnswer({'detail': 'Transaction not found'}, 404));
      await _splitStored(tester);
      await fill(tester, 0, amount: '6000');
      await fill(tester, 1, amount: '4000', sub: 'Groceries');
      await tapSave(tester);
      expect(find.text('Transaction not found'), findsOneWidget);
    });

    testWidgets('changes that are not saved come first', (tester) async {
      await openScreen(tester, EditTransactionScreen(transaction: _entry()));
      await _tap(tester, find.text(en.inflow));
      await _tap(tester, _splitRow);
      expect(find.byType(SplitEntryScreen), findsNothing);
      expect(find.text(en.splitSaveFirst), findsOneWidget);
    });

    testWidgets('changed meanwhile: says so and closes both pages, so that the list is read again', (tester) async {
      saveAnswers.add(() => refusal(409, 'entry_changed'));
      await _splitStored(tester);
      await fill(tester, 0, amount: '6000');
      await fill(tester, 1, amount: '4000', sub: 'Groceries');
      await tapSave(tester);
      expect(find.text('server says entry_changed'), findsOneWidget);
      expect(closedWith, EditTransactionScreen.changedResult);
    });

    testWidgets('refused by the server: its reason shows and everything stays', (tester) async {
      saveAnswers.add(() => refusal(422, 'split_total'));
      await _splitStored(tester);
      await fill(tester, 0, amount: '6000');
      await fill(tester, 1, amount: '4000', sub: 'Groceries');
      await tapSave(tester);
      expect(find.text('server says split_total'), findsOneWidget);
      expect(textIn(tester, amountOf(1)), '4000');
    });

    testWidgets('left after a try without an answer: the edit form closes too, as it may be split', (tester) async {
      saveAnswers.add(lost);
      await _splitStored(tester);
      await fill(tester, 0, amount: '6000');
      await fill(tester, 1, amount: '4000', sub: 'Groceries');
      await tapSave(tester);
      expect(find.text(en.saveMaybeStored), findsOneWidget);
      await tester.tap(find.byTooltip(en.close).last);
      await tester.pumpAndSettle();
      await tester.tap(find.text(en.discard));
      await tester.pumpAndSettle();
      expect(closedWith, EditTransactionScreen.changedResult);
    });

    testWidgets('left without a try, the edit form stays open', (tester) async {
      await _splitStored(tester);
      await tester.tap(find.byTooltip(en.close).last);
      await tester.pumpAndSettle();
      expect(find.byType(EditTransactionScreen), findsOneWidget);
      expect(closedWith, notClosed);
    });

    testWidgets('hidden where the server would refuse it', (tester) async {
      Future<void> open(Map<String, dynamic> with_, {bool readOnly = false}) =>
          openScreen(tester, EditTransactionScreen(transaction: _entry(with_)),
              family: FakeFamily(readOnly: readOnly), mode: BookMode.family);
      const byMe = {'member_id': 'm1', 'display_name': 'Dad'};
      const byMum = {'member_id': 'm2', 'display_name': 'Mum'};

      await open({'added_by': byMe});
      expect(_splitRow, findsOneWidget);
      await open({'added_by': byMum});
      expect(_splitRow, findsNothing, reason: "another member's");
      await open({'added_by': byMe}, readOnly: true);
      expect(_splitRow, findsNothing, reason: 'read-only');
      await open({'added_by': byMe, 'paid_by_move_id': 'mv', 'paid_from_account_id': 'a1'});
      expect(_splitRow, findsNothing, reason: 'paid from an own account');
      await openScreen(
          tester, EditTransactionScreen(transaction: _entry({'move_id': 'mv', 'move_kind': 'own_accounts'})));
      expect(_splitRow, findsNothing, reason: 'a move');
    });
  });

  testWidgets('a screen reader hears what is left, and has a name for every part', (tester) async {
    final semantics = tester.ensureSemantics();
    await _splitStored(tester);
    await _tap(tester, find.byKey(SplitEntryScreen.addPartKey));
    expect(tester.getSemantics(find.text(en.splitLeft('Ks10,000'))), containsSemantics(isLiveRegion: true));
    for (var i = 1; i <= 3; i++) {
      expect(find.bySemanticsLabel(en.splitPart(i)), findsOneWidget);
      expect(find.byTooltip(en.removeNamed(en.splitPart(i))), findsOneWidget);
    }
    semantics.dispose();
  });

  for (final (language, size, text) in [
    ('en', const Size(320, 568), 1.0),
    ('my', const Size(320, 568), 1.0),
    ('en', const Size(320, 568), 2.0),
    ('my', const Size(320, 568), 2.0),
    ('my', const Size(320, 300), 2.0), // the keyboard is open
  ]) {
    testWidgets('fits: $language ${size.width}x${size.height}, text x$text', (tester) async {
      final l = language == 'my' ? my : en;
      final entry = _entry({'amount': 123456789012});
      await openScreen(tester, EditTransactionScreen(transaction: entry),
          locale: Locale(language), size: const Size(320, 568), text: text);
      tester.takeException(); // the edit form itself is not under test here
      await _tap(tester, _splitRow);
      tester.view.physicalSize = size * 3;
      await tester.pumpAndSettle();
      await typeIn(tester, amountOf(0), '123,456,789,013');
      expect(find.text(l.splitOver('Ks1')), findsOneWidget);
      await typeIn(tester, amountOf(0), '6000');
      await _tap(tester, _takeRest);
      await tapSave(tester);
      expect(find.text(l.rowsToFix), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  }
}
