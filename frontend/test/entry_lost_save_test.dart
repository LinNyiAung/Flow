import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/models/voice_image_models.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/screens/home/home_screen.dart';
import 'package:frontend/screens/transactions/add_transaction_screen.dart';
import 'package:frontend/screens/transactions/edit_transaction_screen.dart';
import 'package:frontend/screens/transactions/image_input_screen.dart';
import 'package:frontend/screens/transactions/several_entries_screen.dart';
import 'package:frontend/screens/transactions/split_entry_screen.dart';
import 'package:frontend/screens/transactions/transactions_list_screen.dart';
import 'package:frontend/screens/transactions/voice_input_screen.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/widgets/category_sheet.dart';
import 'package:frontend/widgets/entry_rows.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:http/http.dart' as http;
import 'package:provider/provider.dart';

import 'support/entry_rows_support.dart';

/// A save of the new entry form, Several entries or Split that got no answer:
/// it may be stored. Nothing typed is lost over it, nothing is stored twice,
/// and whoever opened the form reads its figures again.

http.Response _alreadySaved() => refusal(409, 'already_saved');

/// The saves of the new entry form itself. The stub server's answer to them
/// says nothing that can be read, so they always may be stored.
List<http.Request> get _formSaves =>
    [for (final r in requests) if (r.method == 'POST' && r.url.path == '/api/transactions') r];

final _dialog = find.byType(AlertDialog);
final _sentBefore = find.text(en.rowSentBefore);

Future<void> _tap(WidgetTester tester, Finder what) async {
  await tester.ensureVisible(what);
  await tester.pumpAndSettle();
  await tester.tap(what);
  await tester.pumpAndSettle();
}

/// The new entry form with [amount] and Lunch in it.
Future<void> _typeEntry(WidgetTester tester, [String amount = '250']) async {
  for (final d in amount.split('')) {
    await _tap(tester, find.byKey(ValueKey('keypad-$d')));
  }
  await _tap(tester, find.widgetWithText(ActionChip, 'Lunch'));
}

/// What was said at the bottom goes away.
Future<void> _wait(WidgetTester tester) async {
  await tester.pump(const Duration(seconds: 6));
  await tester.pumpAndSettle();
}

Future<void> _leave(WidgetTester tester) async {
  await tester.tap(find.byTooltip(en.close).last);
  await tester.pumpAndSettle();
  if (find.text(en.discard).evaluate().isNotEmpty) {
    await tester.tap(find.text(en.discard));
    await tester.pumpAndSettle();
  }
}

/// Closes the message that says that the rows are not saved.
Future<void> _readIt(WidgetTester tester, String text) async {
  expect(_dialog, findsOneWidget);
  expect(find.descendant(of: _dialog, matching: find.text(en.notSavedYet)), findsOneWidget);
  expect(find.descendant(of: _dialog, matching: find.text(text)), findsOneWidget);
  await tester.tap(find.descendant(of: _dialog, matching: find.byType(TextButton)));
  await tester.pumpAndSettle();
}

/// What was asked again since the [from]th request.
Set<String> _readSince(int from) => {
      for (final r in requests.skip(from))
        if (r.method == 'GET') r.url.path
    };
final _figures = containsAll(['/api/transactions', '/api/dashboard/balance', '/api/accounts']);

void main() {
  setUp(() {
    startServer();
    // The recorder and the permissions of the voice and photo pages.
    for (final name in ['com.llfbandit.record/messages', 'flutter.baseflow.com/permissions/methods']) {
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(MethodChannel(name), (call) async => call.method == 'requestPermissions' ? {} : null);
    }
  });
  setUpAll(loadMyanmarFont);

  group('the first try had been stored: what was typed since is not lost', () {
    testWidgets('Several, after a save of the form itself', (tester) async {
      await openScreen(tester, const AddTransactionScreen());
      await _typeEntry(tester);
      await tapSave(tester);
      expect(find.text(en.saveMaybeStored), findsWidgets);
      await _wait(tester);
      await _tap(tester, find.byKey(AddTransactionScreen.severalKey));
      expect(_sentBefore, findsNothing, reason: 'with the same key it is safe');
      await fill(tester, 1, amount: '100', sub: 'Groceries', note: 'one');
      await fill(tester, 2, amount: '200', sub: 'Lunch', note: 'two');
      saveAnswers.add(_alreadySaved);
      final before = requests.length;
      await tapSave(tester);

      expect(keyOf(saves.last), keyOf(_formSaves.single));
      expect(_readSince(before), _figures, reason: 'what was stored is read');
      await _readIt(tester, en.severalStillUnsaved);
      expect(find.byType(SeveralEntriesScreen), findsOneWidget);
      expect([for (var i = 0; i < 3; i++) textIn(tester, amountOf(i))], ['250', '100', '200']);
      expect(textIn(tester, noteOf(2)), 'two');
      // Only the one that was sent before can be the stored one.
      expect(find.descendant(of: find.byKey(const ValueKey('row-sent-0')), matching: _sentBefore), findsOneWidget);
      expect(_sentBefore, findsOneWidget);

      // Without it the others are saved, as a save of their own.
      await _tap(tester, removeOf(0));
      expect(_sentBefore, findsNothing);
      await tapSave(tester);
      expect([for (final e in bodyOf(saves.last)['transactions'] as List) (e as Map)['amount']], [100.0, 200.0]);
      expect(keyOf(saves.last), isNot(keyOf(_formSaves.single)));
      expect(closedWith, isTrue);
    });

    testWidgets('Several, after a try of its own with fewer rows', (tester) async {
      await openScreen(tester, const SeveralEntriesScreen());
      await fill(tester, 0, amount: '100', sub: 'Lunch');
      saveAnswers.addAll([lost, _alreadySaved]);
      await tapSave(tester);
      await _wait(tester);
      await fill(tester, 1, amount: '200', sub: 'Lunch');
      await tapSave(tester);
      expect(keyOf(saves[1]), keyOf(saves[0]));
      await _readIt(tester, en.severalStillUnsaved);
      expect(closedWith, notClosed);
      expect(textIn(tester, amountOf(1)), '200');
      expect(find.byKey(const ValueKey('row-sent-0')), findsOneWidget);
      expect(find.byKey(const ValueKey('row-sent-1')), findsNothing);
      // A next try without an answer keeps the new key.
      saveAnswers.add(lost);
      await tapSave(tester);
      await _wait(tester);
      await tapSave(tester);
      expect(keyOf(saves[2]), isNot(keyOf(saves[1])));
      expect(keyOf(saves[3]), keyOf(saves[2]));
      expect(closedWith, isTrue);
    });

    testWidgets('Split, after a save of the form itself', (tester) async {
      await openScreen(tester, const AddTransactionScreen());
      await _typeEntry(tester);
      await tapSave(tester);
      await _wait(tester);
      await _tap(tester, find.byKey(AddTransactionScreen.splitKey));
      await fill(tester, 0, amount: '150', note: 'mine');
      await fill(tester, 1, amount: '100', sub: 'Groceries');
      saveAnswers.add(_alreadySaved);
      final before = requests.length;
      await tapSave(tester);
      expect(keyOf(saves.last), keyOf(_formSaves.single));
      expect(_readSince(before), _figures);
      await _readIt(tester, en.splitStillUnsaved);
      expect(textIn(tester, noteOf(0)), 'mine');
      expect(textIn(tester, amountOf(1)), '100');
      await tapSave(tester);
      expect(keyOf(saves.last), isNot(keyOf(_formSaves.single)));
      expect(closedWith, isTrue);
    });

    testWidgets('Split of a stored entry: the parts stay, and the edit form closes once they are left',
        (tester) async {
      await openScreen(tester, EditTransactionScreen(transaction: Transaction.fromJson(entryJson('t1'))));
      await _tap(tester, find.byKey(EditTransactionScreen.splitKey));
      await fill(tester, 0, amount: '6000');
      await fill(tester, 1, amount: '4000', sub: 'Groceries');
      saveAnswers.add(_alreadySaved);
      await tapSave(tester);
      await _readIt(tester, en.splitAlreadyDone);
      expect(textIn(tester, amountOf(1)), '4000');
      await _leave(tester);
      expect(closedWith, EditTransactionScreen.changedResult);
    });
  });

  group('left after a try without an answer', () {
    /// Opens the + menu of [screen] and takes [option].
    Future<void> openFrom(WidgetTester tester, Widget screen, String option) async {
      await openScreen(tester, screen);
      await tester.tap(find.byType(FloatingActionButton).last);
      await tester.pumpAndSettle();
      await _tap(tester, find.text(option));
    }

    for (final (name, screen) in [
      ('the entries list', const TransactionsListScreen() as Widget),
      ('Home', const HomeScreen()),
    ]) {
      testWidgets('Several: $name reads its figures again, and says nothing of a save', (tester) async {
        await openFrom(tester, screen, en.severalEntries);
        await fill(tester, 0, amount: '100', sub: 'Lunch');
        saveAnswers.add(lost);
        await tapSave(tester);
        final before = requests.length;
        await _wait(tester);
        await _leave(tester);
        expect(find.byType(SeveralEntriesScreen), findsNothing);
        expect(_readSince(before), _figures);
        expect(find.text(en.transactionAdded), findsNothing);
      });

      testWidgets('the new entry form: $name reads its figures again', (tester) async {
        await openFrom(tester, screen, en.manualEntry);
        await _typeEntry(tester);
        await tapSave(tester);
        final before = requests.length;
        await _wait(tester);
        await _leave(tester);
        expect(find.byType(AddTransactionScreen), findsNothing);
        expect(_readSince(before), _figures);
        expect(find.text(en.transactionAdded), findsNothing);
      });

      testWidgets('without a try nothing is read again: $name', (tester) async {
        await openFrom(tester, screen, en.severalEntries);
        await fill(tester, 0, amount: '100', sub: 'Lunch');
        final before = requests.length;
        await _leave(tester);
        expect(find.byType(SeveralEntriesScreen), findsNothing);
        expect(_readSince(before), isEmpty);
      });
    }

    testWidgets('Home reads each figure once', (tester) async {
      await openFrom(tester, const HomeScreen(), en.severalEntries);
      await fill(tester, 0, amount: '100', sub: 'Lunch');
      saveAnswers.add(lost);
      await tapSave(tester);
      await _wait(tester);
      final before = requests.length;
      await _leave(tester);
      final asked = [for (final r in requests.skip(before)) '${r.method} ${r.url.path}'];
      int times(String what) => asked.where((r) => r == what).length;
      // The recent ones, and the week's for the spending pace.
      expect(times('GET /api/transactions'), 2);
      for (final path in asked.toSet().difference({'GET /api/transactions'})) {
        expect(times(path), 1, reason: path);
      }
      expect(asked, containsAll(['GET /api/dashboard/balance', 'GET /api/accounts']));
    });

    for (final (name, key, page) in [
      ('Several', AddTransactionScreen.severalKey, SeveralEntriesScreen),
      ('Split', AddTransactionScreen.splitKey, SplitEntryScreen),
    ]) {
      testWidgets('$name from the form: the form stays, keeps the key, and passes it on when it is left',
          (tester) async {
        await openFrom(tester, const TransactionsListScreen(), en.manualEntry);
        await _typeEntry(tester);
        await _tap(tester, find.byKey(key));
        if (page == SplitEntryScreen) {
          await fill(tester, 0, amount: '150');
          await fill(tester, 1, amount: '100', sub: 'Groceries');
        }
        saveAnswers.add(lost);
        await tapSave(tester);
        await _wait(tester);
        await _leave(tester);
        expect(find.byType(page), findsNothing);
        expect(find.byType(AddTransactionScreen), findsOneWidget);

        await tapSave(tester);
        expect(keyOf(_formSaves.single), keyOf(saves.single), reason: 'so that it is not stored beside it');
        await _wait(tester);
        final before = requests.length;
        await _leave(tester);
        expect(_readSince(before), _figures);
      });
    }

    // The review pages of what Ko Toe Pwar read. They have no question about
    // changes: they just close.
    final read = ExtractedTransactionData(
      type: TransactionType.outflow,
      mainCategory: 'Food',
      subCategory: 'Lunch',
      categoryId: 'c-lunch',
      date: DateTime(2026, 11, 10),
      amount: 4500,
      currency: Currency.mmk,
      confidence: 0.9,
    );
    for (final (name, page) in [
      ('photo', ImageInputScreen(initialExtraction: read) as Widget),
      (
        'voice',
        // Its microphone never stops moving.
        TickerMode(
          enabled: false,
          child: VoiceInputScreen(
            initialExtraction: MultipleExtractedTransactions(transactions: [read], totalCount: 1, overallConfidence: 0.9),
          ),
        )
      ),
    ]) {
      for (final byArrow in [true, false]) {
        Future<void> close(WidgetTester tester) async {
          if (byArrow) {
            await tester.tap(find.byTooltip(en.goBack));
          } else {
            await tester.binding.handlePopRoute();
          }
          await tester.pumpAndSettle();
        }

        testWidgets('the $name page answers that it may be stored (${byArrow ? 'arrow' : 'phone back'})',
            (tester) async {
          await openScreen(tester, page);
          saveAnswers.add(lost);
          await _tap(tester, find.text(en.saveTransactionButton));
          expect(find.text(en.saveMaybeStored), findsOneWidget);
          await close(tester);
          expect(find.text(en.discardChanges), findsNothing);
          expect(closedWith, maybeStoredResult);
        });

        testWidgets('the $name page left without a try answers nothing (${byArrow ? 'arrow' : 'phone back'})',
            (tester) async {
          await openScreen(tester, page);
          await close(tester);
          expect(closedWith, isNull);
        });
      }
    }

    for (final (name, type, option, icon) in [
      ('voice', VoiceInputScreen, en.voiceInput, Icons.mic_rounded),
      ('photo', ImageInputScreen, en.scanReceipt, Icons.document_scanner_rounded),
    ]) {
      /// Opens the page. The voice page never settles: its microphone moves.
      Future<void> openPage(WidgetTester tester, Finder what) async {
        await tester.ensureVisible(what);
        await tester.pumpAndSettle();
        await tester.tap(what);
        for (var i = 0; i < 20; i++) {
          await tester.pump(const Duration(milliseconds: 50));
        }
      }

      /// The page closes as one that was left after a try without an answer.
      Future<void> leaveUnanswered(WidgetTester tester) async {
        expect(find.byType(type), findsOneWidget);
        Navigator.of(tester.element(find.byType(type))).pop(maybeStoredResult);
        await tester.pumpAndSettle();
        expect(find.byType(type), findsNothing);
      }

      for (final (from, screen) in [
        ('the entries list', const TransactionsListScreen() as Widget),
        ('Home', const HomeScreen()),
      ]) {
        testWidgets('the $name page: $from reads its figures again', (tester) async {
          await openScreen(tester, screen);
          await _tap(tester, find.byType(FloatingActionButton).last);
          await openPage(tester, find.text(option));
          final before = requests.length;
          await leaveUnanswered(tester);
          expect(_readSince(before), _figures);
          expect(find.text(en.transactionAdded), findsNothing);
        });
      }

      testWidgets('the $name page from the new entry form: the form stays and passes it on', (tester) async {
        await openFrom(tester, const TransactionsListScreen(), en.manualEntry);
        await openPage(tester, find.descendant(of: find.byType(AppBar), matching: find.byIcon(icon)).last);
        await leaveUnanswered(tester);
        expect(find.byType(AddTransactionScreen), findsOneWidget);
        final before = requests.length;
        await _leave(tester);
        expect(find.byType(AddTransactionScreen), findsNothing);
        expect(_readSince(before), _figures);
      });
    }

    testWidgets('a page with nothing left in it says so too, and does not ask', (tester) async {
      await openFrom(tester, const TransactionsListScreen(), en.severalEntries);
      await fill(tester, 0, amount: '100', sub: 'Lunch');
      saveAnswers.add(lost);
      await tapSave(tester);
      await _wait(tester);
      await _tap(tester, removeOf(0));
      final before = requests.length;
      await tester.tap(find.byTooltip(en.close).last);
      await tester.pumpAndSettle();
      expect(find.text(en.discardChanges), findsNothing);
      expect(find.byType(SeveralEntriesScreen), findsNothing);
      expect(_readSince(before), _figures);
    });
  });

  // An overflow fails the test by itself.
  for (final (language, text) in [('en', 1.0), ('en', 2.0), ('my', 1.0), ('my', 2.0)]) {
    testWidgets('what is said about it fits: $language, 320 wide, text x$text', (tester) async {
      final l = language == 'my' ? my : en;
      await openScreen(
        tester,
        SeveralEntriesScreen(
          start: EntryStart(
            type: TransactionType.outflow,
            date: DateTime(2026, 11, 10),
            currency: Currency.mmk,
            accountId: 'a1',
            amount: '250',
            category: const CategoryPick(main: 'Food', sub: 'Lunch', id: 'c-lunch'),
            mayBeStored: true,
          ),
        ),
        locale: Locale(language),
        size: const Size(320, 568),
        text: text,
        family: FakeFamily(),
        mode: BookMode.family,
      );
      // As the form, where the account was chosen, has done.
      final context = tester.element(find.byType(SeveralEntriesScreen));
      await Provider.of<AccountProvider>(context, listen: false).load();
      await tester.pumpAndSettle();
      expect(find.text(l.severalFromWallet('Cash')), findsOneWidget);
      saveAnswers.add(_alreadySaved);
      await tapSave(tester);
      expect(find.text(l.severalStillUnsaved), findsOneWidget);
      await tester.tap(find.descendant(of: _dialog, matching: find.byType(TextButton)));
      await tester.pumpAndSettle();
      expect(find.text(l.rowSentBefore), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  }

  group('family book, an own account chosen in the form', () {
    Future<void> open(WidgetTester tester) async {
      await openScreen(tester, const AddTransactionScreen(), family: FakeFamily(), mode: BookMode.family);
      await _typeEntry(tester, '5');
      await _tap(tester, find.byKey(AccountPickerField.fieldKey));
      await _tap(tester, find.byKey(AccountPickerField.choiceKey('a1')));
      await _tap(tester, find.byKey(AddTransactionScreen.severalKey));
    }

    testWidgets('Several says that it can only use the wallet; the form keeps the account', (tester) async {
      await open(tester);
      expect(find.text(en.severalFromWallet('Cash')), findsOneWidget);
      await _leave(tester);
      await tapSave(tester);
      expect(bodyOf(_formSaves.single), containsPair('account_id', 'a1'));
    });

    testWidgets('nothing is said where the wallet was the choice', (tester) async {
      await openScreen(tester, const AddTransactionScreen(), family: FakeFamily(), mode: BookMode.family);
      await _typeEntry(tester, '5');
      await _tap(tester, find.byKey(AddTransactionScreen.severalKey));
      expect(find.byKey(WalletLine.lineKey), findsOneWidget);
      expect(find.byKey(SeveralEntriesScreen.walletNoteKey), findsNothing);
    });
  });
}
