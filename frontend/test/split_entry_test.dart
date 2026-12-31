import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/screens/transactions/add_transaction_screen.dart';
import 'package:frontend/screens/transactions/edit_transaction_screen.dart';
import 'package:frontend/screens/transactions/split_entry_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/amount_typing.dart';
import 'package:frontend/widgets/entry_form.dart';
import 'package:frontend/utils/text_limits.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'support/entry_rows_support.dart';

/// An entry that is there, divided over several categories.

List<Map<String, dynamic>> _parts(int save) =>
    [for (final p in bodyOf(saves[save])['parts'] as List) Map<String, dynamic>.from(p as Map)];

final _splitRow = find.byKey(EditTransactionScreen.splitKey);

Future<void> _tap(WidgetTester tester, Finder what) async {
  await tester.ensureVisible(what);
  await tester.pumpAndSettle();
  await tester.tap(what);
  await tester.pumpAndSettle();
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

  testWidgets('the edit screen offers it, the new entry form does not', (tester) async {
    final offers = [_splitRow, find.text(en.split), find.byIcon(Icons.call_split_rounded)];
    await openScreen(tester, EditTransactionScreen(transaction: _entry()));
    for (final one in offers) {
      expect(one, findsOneWidget);
    }

    for (final (mode, family) in [(BookMode.personal, null), (BookMode.family, FakeFamily())]) {
      await openScreen(tester, const AddTransactionScreen(), mode: mode, family: family);
      await typeEntry(tester, '10000');
      expect(find.byType(EntryFormPage), findsOneWidget);
      expect(find.byKey(const ValueKey('category-tile-c-lunch')), findsOneWidget, reason: 'where it was offered before');
      for (final one in offers) {
        expect(one, findsNothing);
      }
    }
  });

  group('the parts', () {
    testWidgets('what is left shows live, Save is pale until nothing is, the chosen part takes the rest',
        (tester) async {
      await _splitStored(tester);
      expect(find.text('Ks10,000'), findsOneWidget);
      expect(find.text(en.splitLeft('Ks10,000')), findsOneWidget);
      expect(find.descendant(of: categoryOf(0), matching: find.text('Lunch')), findsOneWidget);
      expect(find.text(en.splitTakeRest('Ks10,000')), findsOneWidget);
      expect(saveIsOn(tester), isFalse);

      await fill(tester, 0, amount: '6,000');
      expect(find.text(en.splitLeft('Ks4,000')), findsOneWidget);
      expect(saveIsOn(tester), isFalse);
      await fill(tester, 1, amount: '5000', sub: 'Groceries');
      expect(find.text(en.splitOver('Ks1,000')), findsOneWidget);
      expect(saveIsOn(tester), isFalse);
      await tapSave(tester);
      expect(saves, isEmpty, reason: 'too much');

      expect(find.text(en.splitTakeRest('Ks4,000')), findsOneWidget);
      await _tap(tester, _takeRest);
      expect(textIn(tester, amountOf(1)), 'Ks4,000');
      expect(find.text(en.splitDone), findsOneWidget);
      expect(_takeRest, findsNothing);
      expect(saveIsOn(tester), isTrue);
    });

    testWidgets('cents: 0.10 and 0.20 are 0.30', (tester) async {
      await _splitStored(tester, with_: {'amount': 0.3, 'currency': 'usd'});
      await fill(tester, 0, amount: '0.1');
      await fill(tester, 1, amount: '0.2', sub: 'Groceries');
      expect(find.text(en.splitDone), findsOneWidget);
      await tapSave(tester);
      expect([for (final p in _parts(0)) p['amount']], [0.1, 0.2]);
    });

    testWidgets('from 2 to 10, no fewer and no more', (tester) async {
      await _splitStored(tester);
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
      await _splitStored(tester);
      await fill(tester, 0, amount: '10000');
      await tapSave(tester);
      expect(find.text(en.splitNeedsTwo), findsOneWidget);
      expect(saves, isEmpty);

      await _tap(tester, find.byKey(SplitEntryScreen.addPartKey));
      await fill(tester, 0, amount: '4000');
      await fill(tester, 2, amount: '6000', sub: 'Groceries');
      await tapSave(tester);
      expect([for (final p in _parts(0)) p['amount']], [4000.0, 6000.0]);
      expect([for (final p in _parts(0)) p['description']], [null, null]);
    });

    testWidgets('a part without a category is pointed out, nothing is saved', (tester) async {
      await _splitStored(tester);
      await fill(tester, 0, amount: '6000');
      await fill(tester, 1, amount: '4000');
      expect(saveIsOn(tester), isFalse);
      await tapSave(tester);
      expect(saves, isEmpty);
      expect(find.text(en.rowsToFix), findsOneWidget);
      final said = tester.widget<Text>(find.text(en.chooseCategoryFallback));
      expect(said.style!.color, AppTheme.lightScheme.error);

      await pick(tester, 1, 'Food', 'Groceries');
      expect(find.text(en.rowsToFix), findsNothing);
      expect(saveIsOn(tester), isTrue);
    });

    testWidgets('Save too early says what is missing at each part, until it is filled in', (tester) async {
      await _splitStored(tester);
      await tapSave(tester);
      expect(saves, isEmpty);
      expect(find.text(en.rowsToFix), findsOneWidget);
      expect(find.text(en.validationAmountRequired), findsNWidgets(2));
      await fill(tester, 0, amount: '4000');
      expect(find.text(en.validationAmountRequired), findsOneWidget);
      await fill(tester, 1, amount: '1000', sub: 'Groceries');
      expect(find.text(en.validationAmountRequired), findsNothing);
      expect(find.text(en.rowsToFix), findsNothing);
      expect(find.text(en.splitLeft('Ks5,000')), findsNWidgets(2), reason: 'above, and why Save did nothing');
    });

    testWidgets('a mark that was filled in does not come back while typing', (tester) async {
      await _splitStored(tester);
      await tapSave(tester);
      expect(find.text(en.rowsToFix), findsOneWidget);
      await fill(tester, 0, amount: '4000');
      await fill(tester, 1, amount: '6000', sub: 'Groceries');
      expect(find.text(en.rowsToFix), findsNothing);
      await fill(tester, 1, amount: '');
      expect(find.text(en.validationAmountRequired), findsNothing);
      expect(find.text(en.rowsToFix), findsNothing);
      expect(find.text(en.splitLeft('Ks6,000')), findsOneWidget, reason: 'above only');
    });

    testWidgets('an empty extra part is left out, so Save is solid', (tester) async {
      await _splitStored(tester);
      await fill(tester, 0, amount: '4000');
      await fill(tester, 1, amount: '6000', sub: 'Groceries');
      await _tap(tester, find.byKey(SplitEntryScreen.addPartKey));
      expect(saveIsOn(tester), isTrue);
      await tapSave(tester);
      expect(_parts(0), hasLength(2));
    });

    testWidgets('a mark on an empty extra part goes once Save is solid', (tester) async {
      await _splitStored(tester);
      await _tap(tester, find.byKey(SplitEntryScreen.addPartKey));
      await tapSave(tester);
      expect(find.text(en.validationAmountRequired), findsNWidgets(3));
      await fill(tester, 0, amount: '4000');
      await fill(tester, 1, amount: '6000', sub: 'Groceries');
      expect(saveIsOn(tester), isTrue);
      expect(find.text(en.validationAmountRequired), findsNothing);
    });

    testWidgets('a computer keyboard types on after a save that failed late', (tester) async {
      await _splitStored(tester);
      await fill(tester, 0, amount: '6000');
      await fill(tester, 1, amount: '4000', sub: 'Groceries');
      final answer = Completer<void>();
      final server = ApiService.httpClientOverride!;
      ApiService.httpClientOverride = MockClient((request) async {
        if (request.method == 'POST' && request.url.path.endsWith('/split')) {
          await answer.future;
          return refusal(422, 'split_total');
        }
        return http.Response.fromStream(await server.send(http.Request(request.method, request.url)));
      });
      await tester.tap(saveButton);
      await tester.pump(const Duration(milliseconds: 100));
      expect(find.byType(CircularProgressIndicator), findsOneWidget);
      answer.complete();
      await tester.pumpAndSettle();
      expect(find.text('server says split_total'), findsOneWidget);
      await tester.sendKeyEvent(LogicalKeyboardKey.backspace);
      await tester.pumpAndSettle();
      expect(textIn(tester, amountOf(1)), 'Ks400');
    });

    for (final language in ['en', 'my']) {
      testWidgets('the keypad stays on a small phone with a little larger text: $language', (tester) async {
        await openScreen(tester, EditTransactionScreen(transaction: _entry()),
            locale: Locale(language), size: const Size(390, 844), text: 1.3);
        await _tap(tester, _splitRow);
        tester.view.physicalSize = const Size(320, 568) * 3;
        tester.view.padding = const FakeViewPadding(top: 72, bottom: 48);
        addTearDown(tester.view.resetPadding);
        await tester.pumpAndSettle();
        tester.takeException();
        expect(find.byKey(SplitEntryScreen.pinnedKey), findsNothing);
        expect(find.ancestor(of: find.byType(EntryDock), matching: find.byType(SingleChildScrollView)), findsNothing);
      });
    }

    testWidgets('the pinned amount stands where the parts show theirs', (tester) async {
      await openScreen(tester, EditTransactionScreen(transaction: _entry()));
      await _tap(tester, _splitRow);
      tester.view.physicalSize = const Size(800, 360) * 3;
      await tester.pumpAndSettle();
      for (var parts = 2; parts <= 3; parts++) {
        final pinned = find.descendant(of: find.byKey(SplitEntryScreen.pinnedKey), matching: find.text('Ks0'));
        final inPart = find.descendant(of: amountOf(0), matching: find.text('Ks0'));
        expect(tester.getRect(pinned).right, closeTo(tester.getRect(inPart).right, 1), reason: '$parts parts');
        await _tap(tester, find.byKey(SplitEntryScreen.addPartKey));
      }
    });

    testWidgets('a part is taken away with a button of at least 44', (tester) async {
      await _splitStored(tester);
      await _tap(tester, find.byKey(SplitEntryScreen.addPartKey));
      final size = tester.getSize(removeOf(0));
      expect(size.width, greaterThanOrEqualTo(44));
      expect(size.height, greaterThanOrEqualTo(44));
    });

    testWidgets('a zero is no amount', (tester) async {
      await _splitStored(tester);
      await fill(tester, 0, amount: '0');
      await fill(tester, 1, amount: '10000', sub: 'Groceries');
      await tapSave(tester);
      expect(saves, isEmpty);
      expect(find.text(en.validationAmountPositive), findsOneWidget);
    });

    testWidgets('the keypad types into the chosen part: a new one is chosen, and another when it goes',
        (tester) async {
      final semantics = tester.ensureSemantics();
      await _splitStored(tester);
      void chosen(int row) {
        for (var i = 0; amountOf(i).evaluate().isNotEmpty; i++) {
          expect(
              tester.getSemantics(amountOf(i)),
              containsSemantics(
                  isButton: true, isSelected: i == row, label: en.amountLabel, value: textIn(tester, amountOf(i))),
              reason: 'part $i');
        }
      }

      chosen(0);
      await press(tester, '7');
      expect(textIn(tester, amountOf(0)), 'Ks7');
      await _tap(tester, amountOf(1));
      chosen(1);
      await press(tester, '8');
      expect(textIn(tester, amountOf(1)), 'Ks8');
      await _tap(tester, find.byKey(SplitEntryScreen.addPartKey));
      chosen(2);
      await press(tester, '9');
      expect(textIn(tester, amountOf(2)), 'Ks9');
      await _tap(tester, removeOf(2));
      chosen(1);
      await press(tester, '1');
      expect(textIn(tester, amountOf(1)), 'Ks81');
      semantics.dispose();
    });

    testWidgets('kyat has 000 and no dot; dollars have the dot', (tester) async {
      await _splitStored(tester);
      expect(find.byKey(const ValueKey('keypad-.')), findsNothing);
      await fill(tester, 0, amount: '5');
      await _tap(tester, find.byKey(const ValueKey('keypad-000')));
      expect(textIn(tester, amountOf(0)), 'Ks5,000');

      await _splitStored(tester, with_: {'amount': 20, 'currency': 'usd'});
      expect(find.byKey(const ValueKey('keypad-000')), findsNothing);
      await fill(tester, 0, amount: '12.50');
      expect(textIn(tester, amountOf(0)), r'$12.50');
      expect(find.text(en.splitLeft(r'$7.50')), findsOneWidget);
    });

    testWidgets('a computer keyboard types too, Myanmar digits as well, and Enter saves', (tester) async {
      await _splitStored(tester, with_: {'amount': 2750});
      Future<void> type(String keys) async {
        for (final key in keys.split('')) {
          await tester.sendKeyEvent(LogicalKeyboardKey.digit1, character: key);
        }
        await tester.pumpAndSettle();
      }

      await type('1၅၀0');
      expect(textIn(tester, amountOf(0)), 'Ks1,500');
      await _tap(tester, amountOf(1));
      await type('၁၂၅၀');
      expect(find.text(en.splitDone), findsOneWidget);
      await pick(tester, 1, 'Food', 'Groceries');
      await tester.sendKeyEvent(LogicalKeyboardKey.enter);
      await tester.pumpAndSettle();
      expect([for (final p in _parts(0)) p['amount']], [1500.0, 1250.0]);
    });

    testWidgets('categories that can not be read: said above the keypad, and tried again', (tester) async {
      categoriesFail = true;
      await _splitStored(tester);
      await _tap(tester, categoryOf(1));
      expect(find.text(en.genericErrorOccurred), findsOneWidget);
      categoriesFail = false;
      await pick(tester, 1, 'Food', 'Groceries');
      expect(find.text(en.genericErrorOccurred), findsNothing);
      expect(find.descendant(of: categoryOf(1), matching: find.text('Groceries')), findsOneWidget);
    });

    testWidgets('a note has the limit that notes have', (tester) async {
      await _splitStored(tester);
      await _tap(tester, noteOf(1));
      expect(tester.widget<TextField>(find.byType(TextField)).maxLength, noteMaxLength);
    });
  });

  testWidgets('what is left to divide can be read on the dark page', (tester) async {
    await openScreen(tester, EditTransactionScreen(transaction: _entry()),
        theme: ThemeData(colorScheme: AppTheme.darkScheme));
    await _tap(tester, _splitRow);
    final ink = tester.widget<Text>(find.text(en.splitLeft('Ks10,000'))).style!.color!.computeLuminance();
    final paper = AppTheme.darkScheme.surface.computeLuminance();
    expect((ink + 0.05) / (paper + 0.05), greaterThanOrEqualTo(4.5));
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

    testWidgets('one of the family goes to the family book', (tester) async {
      final entry = _entry({
        'added_by': {'member_id': 'm1', 'display_name': 'Dad'}
      });
      await openScreen(tester, EditTransactionScreen(transaction: entry), family: FakeFamily(), mode: BookMode.family);
      await _tap(tester, _splitRow);
      await fill(tester, 0, amount: '6000');
      await fill(tester, 1, amount: '4000', sub: 'Groceries');
      await tapSave(tester);
      expect(saves.single.url.path, '/api/transactions/t1/split');
      expect(saves.single.headers['X-Book'], 'family');
      expect(closedWith, isTrue);
    });

    testWidgets('a lost answer and another try send the same key', (tester) async {
      saveAnswers.addAll([lost, lost]);
      await _splitStored(tester);
      await fill(tester, 0, amount: '6000');
      await fill(tester, 1, amount: '4000', sub: 'Groceries');
      await tapSave(tester);
      expect(find.text(en.saveMaybeStored), findsOneWidget);
      expect(find.byType(SnackBar), findsNothing, reason: 'said once, above the keypad');
      expect(textIn(tester, amountOf(0)), 'Ks6,000');
      await _tap(tester, find.text(en.tryAgain));
      expect(keyOf(saves[1]), isNotEmpty);
      expect(keyOf(saves[1]), keyOf(saves[0]));
      expect(saves[1].body, saves[0].body);
    });

    testWidgets('an older kyat entry with cents can still be divided', (tester) async {
      await _splitStored(tester, with_: {'amount': 1000.5});
      expect(find.text('Ks1,000.50'), findsOneWidget);
      expect(find.byKey(const ValueKey('keypad-.')), findsOneWidget, reason: 'it has cents');
      await fill(tester, 0, amount: '500');
      await _tap(tester, amountOf(1));
      await _tap(tester, _takeRest);
      expect(textIn(tester, amountOf(1)), 'Ks500.5');
      expect(find.text(en.splitDone), findsOneWidget);
    });

    testWidgets('a note of two lines keeps them when it is changed', (tester) async {
      await _splitStored(tester, with_: {'description': 'rice\nfish'});
      await setNote(tester, 0, 'rice\nfish and');
      expect(textIn(tester, noteOf(0)), 'rice fish and', reason: 'on one line here');
      await fill(tester, 0, amount: '6000');
      await fill(tester, 1, amount: '4000', sub: 'Groceries');
      await tapSave(tester);
      expect(_parts(0).first['description'], 'rice\nfish and');
    });

    for (final status in [404, 405]) {
      testWidgets('a server that can not split yet ($status): said in plain words, nothing is lost', (tester) async {
        saveAnswers.add(() => jsonAnswer({'detail': status == 404 ? 'Not Found' : 'Method Not Allowed'}, status));
        await _splitStored(tester);
        await fill(tester, 0, amount: '6000');
        await fill(tester, 1, amount: '4000', sub: 'Groceries');
        await tapSave(tester);
        expect(find.text(en.splitNotYet), findsOneWidget);
        expect(textIn(tester, amountOf(1)), 'Ks4,000');
        await fill(tester, 1, amount: '3999');
        expect(find.text(en.splitNotYet), findsNothing, reason: 'until something is changed');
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
      await fill(tester, 0, amount: '6000', note: 'mine');
      await fill(tester, 1, amount: '4000', sub: 'Groceries');
      await tapSave(tester);
      expect(find.text('server says split_total'), findsOneWidget);
      expect(textIn(tester, amountOf(0)), 'Ks6,000');
      expect(textIn(tester, noteOf(0)), 'mine');
      expect(textIn(tester, amountOf(1)), 'Ks4,000');
      expect(closedWith, notClosed);
    });

    testWidgets('left after a try without an answer: the edit form closes too, as it may be split', (tester) async {
      saveAnswers.add(lost);
      await _splitStored(tester);
      await fill(tester, 0, amount: '6000');
      await fill(tester, 1, amount: '4000', sub: 'Groceries');
      await tapSave(tester);
      expect(find.text(en.saveMaybeStored), findsOneWidget);
      await tester.tap(find.byTooltip(en.goBack).last);
      await tester.pumpAndSettle();
      await tester.tap(find.text(en.discard));
      await tester.pumpAndSettle();
      expect(closedWith, EditTransactionScreen.changedResult);
    });

    testWidgets('left without a try, the edit form stays open; leaving asks first when something was typed',
        (tester) async {
      await _splitStored(tester);
      await tester.tap(find.byTooltip(en.goBack).last);
      await tester.pumpAndSettle();
      expect(find.byType(SplitEntryScreen), findsNothing, reason: 'nothing typed');
      expect(find.byType(EditTransactionScreen), findsOneWidget);
      expect(find.text('10,000'), findsOneWidget);
      expect(closedWith, notClosed);

      await _tap(tester, _splitRow);
      await fill(tester, 1, amount: '1');
      await tester.tap(find.byTooltip(en.goBack).last);
      await tester.pumpAndSettle();
      expect(find.text(en.discardChanges), findsOneWidget);
      expect(find.byType(SplitEntryScreen), findsOneWidget);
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
    for (final size in const [Size(320, 568), Size(360, 640), Size(360, 740), Size(390, 844)])
      for (final language in ['en', 'my'])
        for (final text in [1.0, 1.3, 2.0]) (language, size, text),
    ('en', const Size(800, 360), 1.0),
    ('my', const Size(800, 360), 2.0),
    ('my', const Size(320, 300), 2.0),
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
      await fill(tester, 0, amount: '123456789013');
      expect(find.text(l.splitOver('Ks1')), findsOneWidget);
      await fill(tester, 0, amount: '6000');
      await _tap(tester, amountOf(1));
      await _tap(tester, _takeRest);
      await tapSave(tester);
      expect(find.text(l.rowsToFix), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  }

  group('in sight', () {
    /// The Split page of an entry of 10,000, opened on an ordinary phone and
    /// then made [size], with a status and a home bar.
    Future<void> open(WidgetTester tester, String language, Size size, double text) async {
      await openScreen(tester, EditTransactionScreen(transaction: _entry()),
          locale: Locale(language), size: const Size(390, 844), text: text);
      await _tap(tester, _splitRow);
      tester.view.physicalSize = size * 3;
      tester.view.padding = const FakeViewPadding(top: 72, bottom: 48);
      addTearDown(tester.view.resetPadding);
      await tester.pumpAndSettle();
      tester.takeException(); // the edit form under it is not under test here
    }

    /// Whether all of [what] is on the screen, under the title bar, and nothing
    /// lies over it.
    bool inSight(WidgetTester tester, Finder what) {
      if (what.hitTestable().evaluate().isEmpty) return false;
      final at = tester.getRect(what);
      final screen = tester.view.physicalSize / 3;
      return at.top >= tester.getRect(find.byType(AppBar).last).bottom - 0.5 && at.bottom <= screen.height + 0.5;
    }

    /// The amount of [row] as it can be read: in the part, or pinned above.
    void sees(WidgetTester tester, int row, String amount, String reason) {
      final inPart = find.descendant(of: amountOf(row), matching: find.text(amount));
      final pinned = find.descendant(of: find.byKey(SplitEntryScreen.pinnedKey), matching: find.text(amount));
      expect((inPart.evaluate().isNotEmpty && inSight(tester, inPart)) || (pinned.evaluate().isNotEmpty && inSight(tester, pinned)),
          isTrue,
          reason: reason);
    }

    for (final size in const [Size(320, 568), Size(360, 640), Size(390, 844), Size(800, 360)]) {
      for (final language in ['en', 'my']) {
        for (final text in [1.0, 1.3, 2.0]) {
          testWidgets('typing and what Save says: $language ${size.width}x${size.height}, text x$text',
              (tester) async {
            final l = language == 'my' ? my : en;
            await open(tester, language, size, text);
            // What the server's silence is called, as in the app.
            ApiService.currentLanguage = language;
            addTearDown(() => ApiService.currentLanguage = 'en');

            /// Taps [keys] for [row], looking at its amount after each.
            Future<void> type(int row, String keys) async {
              await _tap(tester, amountOf(row));
              var typed = '';
              for (final key in keys.split(' ')) {
                await _tap(tester, find.byKey(ValueKey('keypad-$key')));
                typed = typeAmount(typed, key, decimals: 0);
                sees(tester, row, 'Ks${shownAmount(typed)}', 'after $key');
              }
            }

            /// The message and what can be done are there to be seen.
            void said(String message) {
              final text = find.descendant(of: find.byType(EntryDock), matching: find.text(message));
              expect(text, findsOneWidget);
              final line = find.ancestor(of: text, matching: find.byType(Material)).first;
              expect(inSight(tester, line), isTrue, reason: message);
              // Cut, its bar shows without a touch.
              final cut = find.descendant(of: line, matching: find.byType(Scrollbar));
              for (final bar in tester.widgetList<Scrollbar>(cut)) {
                expect(bar.thumbVisibility, isTrue);
              }
            }

            await type(0, '6 000');
            if (language == 'my') {
              await pick(tester, 1, 'အစားအသောက်', 'ဟင်းသီးဟင်းရွက်နှင့် အိမ်သုံးကုန်');
            } else {
              await pick(tester, 1, 'Food', 'Groceries');
            }
            // A part without a category, too.
            await type(1, '1 0 0 0');
            await _tap(tester, find.byKey(EntryFormPage.saveKey));
            said(l.splitLeft('Ks3,000'));

            await _tap(tester, amountOf(1));
            await _tap(tester, _takeRest);
            saveAnswers.add(lost);
            await _tap(tester, find.byKey(EntryFormPage.saveKey));
            said(l.saveMaybeStored);
            final again = find.text(l.tryAgain);
            expect(inSight(tester, again), isTrue);
            await tester.tap(again);
            await tester.pumpAndSettle();
            expect(saves, hasLength(2));
            expect(tester.takeException(), isNull);
          });
        }
      }
    }

    testWidgets('a part without a category, on a low page with large text', (tester) async {
      await open(tester, 'en', const Size(320, 568), 2.0);
      await _tap(tester, amountOf(1));
      for (final key in ['4', '0']) {
        await _tap(tester, find.byKey(ValueKey('keypad-$key')));
      }
      sees(tester, 1, 'Ks40', 'typed');
    });
  });
}
