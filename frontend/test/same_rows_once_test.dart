import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/models/voice_image_models.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/screens/transactions/add_transaction_screen.dart';
import 'package:frontend/screens/transactions/image_input_screen.dart';
import 'package:frontend/screens/transactions/several_entries_screen.dart';
import 'package:frontend/screens/transactions/voice_input_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/utils/date_picker_bounds.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/widgets/category_sheet.dart';
import 'package:frontend/widgets/entry_form_parts.dart';
import 'package:frontend/widgets/entry_rows.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';

import 'support/entry_rows_support.dart';

/// A save without an answer, tried again with nothing changed: it is stored
/// once, also when the app knows something at the second try (the accounts)
/// that it did not know at the first. What is sent is what the page shows. The
/// server here stores by the real rule.

final _dialog = find.byType(AlertDialog);

Future<void> _tap(WidgetTester tester, Finder what) async {
  await tester.ensureVisible(what);
  await tester.pumpAndSettle();
  await tester.tap(what);
  await tester.pumpAndSettle();
}

/// What was said at the bottom goes away.
Future<void> _wait(WidgetTester tester) async {
  await tester.pump(const Duration(seconds: 6));
  await tester.pumpAndSettle();
}

Future<void> _discard(WidgetTester tester) async {
  await tester.tap(find.byTooltip(en.close).last);
  await tester.pumpAndSettle();
  await _tap(tester, find.text(en.discard));
}

/// The app reads the accounts again, as other screens make it do.
Future<void> _readAccounts(WidgetTester tester) async {
  final context = tester.element(find.byType(Navigator));
  await Provider.of<AccountProvider>(context, listen: false).load();
  await tester.pumpAndSettle();
}

Future<void> _pickAccount(WidgetTester tester, String id) async {
  await _tap(tester, find.byKey(AccountPickerField.fieldKey));
  await _tap(tester, find.byKey(AccountPickerField.choiceKey(id)));
}

/// The new entry form with [amount] and Lunch in it.
Future<void> _typeEntry(WidgetTester tester, String amount) async {
  for (final d in amount.split('')) {
    await _tap(tester, find.byKey(ValueKey('keypad-$d')));
  }
  await _tap(tester, find.widgetWithText(ActionChip, 'Lunch'));
}

List<http.Request> get _posts => [
      for (final r in requests)
        if (r.method == 'POST' && r.url.path.startsWith('/api/transactions')) r
    ];

/// The account that each save named.
List<Object?> get _accountsSent => [
      for (final r in _posts)
        if (r.url.path.endsWith('/batch-create'))
          ((bodyOf(r)['transactions'] as List).first as Map)['account_id']
        else
          bodyOf(r)['account_id'],
    ];

/// The next save does not arrive.
void _saveNotArriving() {
  final server = ApiService.httpClientOverride!;
  ApiService.httpClientOverride = MockClient((request) async {
    if (request.method == 'POST' && request.url.path.startsWith('/api/transactions')) {
      requests.add(request);
      ApiService.httpClientOverride = server;
      return lost();
    }
    return http.Response.fromStream(await server.send(http.Request(request.method, request.url)
      ..headers.addAll(request.headers)
      ..bodyBytes = request.bodyBytes));
  });
}

/// The last two saves were the very same request.
void _sentTheSame() {
  final [first, second] = _posts.sublist(_posts.length - 2);
  expect(second.body, first.body);
  expect(second.url, first.url);
  expect(keyOf(second), keyOf(first));
}

void main() {
  setUp(() {
    startServer();
    startSaveOnceServer();
    // The recorder and the permissions of the voice and photo pages.
    for (final name in ['com.llfbandit.record/messages', 'flutter.baseflow.com/permissions/methods']) {
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(MethodChannel(name), (call) async => call.method == 'requestPermissions' ? {} : null);
    }
  });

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

  /// Opens a page and fills it; what it then stores, and what saves it.
  final pages = <String, (Future<void> Function(WidgetTester), List<double>, Future<void> Function(WidgetTester))>{
    'Several': (
      (tester) async {
        await openScreen(tester, const SeveralEntriesScreen());
        await fill(tester, 0, amount: '100', sub: 'Lunch');
        await fill(tester, 1, amount: '200', sub: 'Groceries');
      },
      [100, 200],
      tapSave,
    ),
    'Split of a new entry': (
      (tester) async {
        await openScreen(tester, const AddTransactionScreen());
        await _typeEntry(tester, '250');
        await _tap(tester, find.byKey(AddTransactionScreen.splitKey));
        await fill(tester, 0, amount: '150');
        await fill(tester, 1, amount: '100', sub: 'Groceries');
      },
      [150, 100],
      tapSave,
    ),
    'the new entry form': (
      (tester) async {
        await openScreen(tester, const AddTransactionScreen());
        await _typeEntry(tester, '250');
      },
      [250],
      tapSave,
    ),
    'the photo page': (
      (tester) => openScreen(tester, ImageInputScreen(initialExtraction: read)),
      [4500],
      (tester) => _tap(tester, find.text(en.saveTransactionButton)),
    ),
    'the voice page': (
      (tester) => openScreen(
            tester,
            // Its microphone never stops moving.
            TickerMode(
              enabled: false,
              child: VoiceInputScreen(
                initialExtraction:
                    MultipleExtractedTransactions(transactions: [read, read], totalCount: 2, overallConfidence: 0.9),
              ),
            ),
          ),
      [4500, 4500],
      (tester) => _tap(tester, find.text(en.saveTransactionButton)),
    ),
  };

  for (final MapEntry(key: name, value: (open, amounts, save)) in pages.entries) {
    testWidgets('$name: the accounts could not be read at the first try', (tester) async {
      accountsFail = true;
      await open(tester);
      losesAnswers = 1;
      await save(tester);
      expect(stored, amounts);
      expect(find.text(en.saveMaybeStored), findsWidgets);
      await _wait(tester);

      accountsFail = false;
      await save(tester);
      // By now the page names an account, and so does the save.
      expect(_accountsSent, [null, 'a1']);
      expect(keyOf(_posts.last), keyOf(_posts.first));
      expect(_dialog, findsNothing);
      expect(find.text(en.saveAlreadyStored), findsOneWidget);
      expect(closedWith, isTrue);
      expect(stored, amounts);
    });

    testWidgets('$name: the same, and the first try never arrived', (tester) async {
      accountsFail = true;
      await open(tester);
      _saveNotArriving();
      await save(tester);
      expect(stored, isEmpty);
      await _wait(tester);
      accountsFail = false;
      await save(tester);
      expect(_accountsSent, [null, 'a1'], reason: 'the one that the page shows');
      expect(closedWith, isTrue);
      expect(stored, amounts);
    });

    testWidgets('$name: another account is the default at the second try', (tester) async {
      await open(tester);
      losesAnswers = 1;
      await save(tester);
      await _wait(tester);
      // As when the accounts are read again and another one was used last.
      accounts = [for (final (i, a) in accounts.reversed.indexed) {...a, 'position': i}];
      await _readAccounts(tester);
      await save(tester);
      _sentTheSame();
      expect(closedWith, isTrue);
      expect(stored, amounts);
    });
  }

  for (final (name, page) in [
    ('photo', (ExtractedTransactionData item) => ImageInputScreen(initialExtraction: item) as Widget),
    (
      'voice',
      (item) => TickerMode(
            enabled: false,
            child: VoiceInputScreen(
              initialExtraction:
                  MultipleExtractedTransactions(transactions: [item], totalCount: 1, overallConfidence: 0.9),
            ),
          ),
    ),
  ]) {
    testWidgets('the $name page: the account that was read is sent, also while the accounts can not be read',
        (tester) async {
      accountsFail = true;
      await openScreen(tester, page(read.copyWith(accountId: 'a2')));
      _saveNotArriving();
      await _tap(tester, find.text(en.saveTransactionButton));
      await _wait(tester);
      accountsFail = false;
      await _readAccounts(tester);
      expect(find.textContaining('KBZPay'), findsWidgets);
      expect(find.textContaining('Cash'), findsNothing);
      await _tap(tester, find.text(en.saveTransactionButton));
      expect(_accountsSent, ['a2', 'a2']);
      expect(closedWith, isTrue);
    });

    testWidgets('the $name page: not one in the currency that was read, once that is corrected', (tester) async {
      accountsFail = true;
      await openScreen(tester, page(read.copyWith(accountId: 'a2')));
      await _tap(tester, name == 'photo' ? find.byIcon(Icons.edit_note_rounded) : find.byKey(VoiceInputScreen.itemKey(0)));
      await _tap(tester, find.byType(CurrencyPill).at(1));
      await tapSave(tester);
      await _tap(tester, find.text(en.saveTransactionButton));
      expect(_accountsSent, [null]);
    });
  }

  testWidgets('family: only the wallet, also while the accounts can not be read', (tester) async {
    accountsFail = true;
    await openScreen(tester, const SeveralEntriesScreen(), family: FakeFamily(), mode: BookMode.family);
    await fill(tester, 0, amount: '100', sub: 'Lunch');
    losesAnswers = 1;
    await tapSave(tester);
    await _wait(tester);
    accountsFail = false;
    await tapSave(tester);
    expect(_accountsSent, [familyWalletId, familyWalletId]);
    _sentTheSame();
    expect(closedWith, isTrue);
    expect(stored, [100]);
  });

  group('the date', () {
    Future<void> pickDay(WidgetTester tester, Finder field, [String? day]) async {
      await _tap(tester, field);
      if (day != null) await _tap(tester, find.text(day));
      await _tap(tester, find.text('OK'));
    }

    testWidgets('Several: the same day picked again is no change', (tester) async {
      await openScreen(tester, const SeveralEntriesScreen());
      await fill(tester, 0, amount: '100', sub: 'Lunch');
      losesAnswers = 1;
      await tapSave(tester);
      await _wait(tester);
      await pickDay(tester, find.byKey(SeveralEntriesScreen.dateKey));
      await tapSave(tester);
      _sentTheSame();
      expect(_dialog, findsNothing);
      expect(closedWith, isTrue);
      expect(stored, [100]);
    });

    testWidgets('Several: another day and back is no change either', (tester) async {
      final start = EntryStart(
        type: TransactionType.outflow,
        date: DateTime(2026, 11, 10, 14, 33),
        currency: Currency.mmk,
        amount: '100',
        category: const CategoryPick(main: 'Food', sub: 'Lunch', id: 'c-lunch'),
      );
      await openScreen(tester, SeveralEntriesScreen(start: start));
      losesAnswers = 1;
      await tapSave(tester);
      await _wait(tester);
      await pickDay(tester, find.byKey(SeveralEntriesScreen.dateKey), '12');
      await pickDay(tester, find.byKey(SeveralEntriesScreen.dateKey), '10');
      await tapSave(tester);
      expect(_dialog, findsNothing);
      expect(closedWith, isTrue);
      expect(stored, [100]);
    });

    testWidgets('the new entry form: the same day picked again is no change', (tester) async {
      await openScreen(tester, const AddTransactionScreen());
      await _typeEntry(tester, '5');
      losesAnswers = 1;
      await tapSave(tester);
      await _wait(tester);
      await pickDay(tester, find.byIcon(Icons.event_rounded).first);
      await tapSave(tester);
      _sentTheSame();
      expect(find.text(en.saveAlreadyStored), findsNothing);
      expect(closedWith, isTrue);
    });

    test('the day that is there already keeps its time', () {
      final held = DateTime(2026, 11, 10, 14, 33);
      expect(pickedDay(DateTime(2026, 11, 10), held), held);
      expect(pickedDay(DateTime(2026, 11, 12), held), DateTime(2026, 11, 12));
    });
  });

  testWidgets('two tries without an answer, then one with', (tester) async {
    accountsFail = true;
    await openScreen(tester, const SeveralEntriesScreen());
    await fill(tester, 0, amount: '100', sub: 'Lunch');
    losesAnswers = 2;
    for (var i = 0; i < 3; i++) {
      accountsFail = i < 2;
      await tapSave(tester);
      await _wait(tester);
    }
    expect(_accountsSent, [null, null, 'a1']);
    expect({for (final r in _posts) keyOf(r)}, hasLength(1));
    expect(stored, [100]);
    expect(closedWith, isTrue);
  });

  testWidgets('left and typed again from the same form: the same rows are stored once', (tester) async {
    accountsFail = true;
    await openScreen(tester, const AddTransactionScreen());
    await _typeEntry(tester, '5');
    for (var i = 0; i < 2; i++) {
      await _tap(tester, find.byKey(AddTransactionScreen.severalKey));
      await fill(tester, 1, amount: '200', sub: 'Groceries');
      if (i == 0) losesAnswers = 1;
      await tapSave(tester);
      await _wait(tester);
      if (i == 0) await _discard(tester);
      accountsFail = false;
    }
    expect(_dialog, findsNothing);
    expect(closedWith, isTrue);
    expect(stored, [5, 200]);
  });

  group('the server says already saved', () {
    // A server that finds the request another one although nothing was changed
    // here (or what was stored is gone since).
    http.Response refused() => refusal(409, 'already_saved');

    testWidgets('and nothing was changed since: it is saved, and nothing is sent anew', (tester) async {
      startServer();
      await openScreen(tester, const SeveralEntriesScreen());
      await fill(tester, 0, amount: '100', sub: 'Lunch');
      saveAnswers.addAll([lost, refused]);
      await tapSave(tester);
      await _wait(tester);
      await tapSave(tester);
      expect(_dialog, findsNothing);
      expect(find.text(en.saveAlreadyStored), findsOneWidget);
      expect(closedWith, isTrue);
      expect(saves, hasLength(2));
    });

    testWidgets('Split, the same', (tester) async {
      startServer();
      await openScreen(tester, const AddTransactionScreen());
      await _typeEntry(tester, '250');
      await _tap(tester, find.byKey(AddTransactionScreen.splitKey));
      await fill(tester, 0, amount: '150');
      await fill(tester, 1, amount: '100', sub: 'Groceries');
      saveAnswers.addAll([lost, refused]);
      await tapSave(tester);
      await _wait(tester);
      await tapSave(tester);
      expect(_dialog, findsNothing);
      expect(closedWith, isTrue);
      expect(saves, hasLength(2));
    });

    testWidgets('and only the account was picked since: the rows are not stored in both', (tester) async {
      await openScreen(tester, const SeveralEntriesScreen());
      await fill(tester, 0, amount: '100', sub: 'Lunch');
      losesAnswers = 1;
      await tapSave(tester);
      await _wait(tester);
      await _pickAccount(tester, 'a2');
      await tapSave(tester);
      expect(find.text(en.saveAlreadyStored), findsOneWidget);
      expect(closedWith, isTrue);
      expect(stored, [100]);
    });

    testWidgets('and another of two tries is the stored one: this one stays, and can be saved', (tester) async {
      await openScreen(tester, const SeveralEntriesScreen());
      await fill(tester, 0, amount: '100', sub: 'Lunch');
      losesAnswers = 1;
      await tapSave(tester);
      await _wait(tester);
      // The second one's refusal is lost as well.
      await fill(tester, 0, amount: '300');
      final serve = ApiService.httpClientOverride;
      startServer();
      saveAnswers.add(lost);
      await tapSave(tester);
      await _wait(tester);
      ApiService.httpClientOverride = serve;
      await tapSave(tester);
      expect(_dialog, findsOneWidget);
      expect(closedWith, notClosed);
      expect(textIn(tester, amountOf(0)), '300');
      expect(stored, [100]);
    });
  });

  group('what is said when another try was stored', () {
    Future<void> toSeveral(WidgetTester tester) async {
      await openScreen(tester, const AddTransactionScreen());
      await _typeEntry(tester, '5');
      await _tap(tester, find.byKey(AddTransactionScreen.severalKey));
    }

    Finder said(String text) => find.descendant(of: _dialog, matching: find.text(text));

    testWidgets('Several, after rows of another visit that are not marked here: to look in the list', (tester) async {
      await toSeveral(tester);
      await fill(tester, 1, amount: '200', sub: 'Groceries');
      losesAnswers = 1;
      await tapSave(tester);
      await _wait(tester);
      await _discard(tester);
      await _tap(tester, find.byKey(AddTransactionScreen.severalKey));
      await fill(tester, 1, amount: '200', sub: 'Groceries');
      await fill(tester, 2, amount: '300', sub: 'Groceries');
      await tapSave(tester);
      expect(said(en.severalLookFirst), findsOneWidget);
      expect(stored, [5, 200]);
    });

    testWidgets('Several, after a row that was sent was removed and typed again: the same', (tester) async {
      await openScreen(tester, const SeveralEntriesScreen());
      await fill(tester, 0, amount: '100', sub: 'Lunch');
      await fill(tester, 1, amount: '200', sub: 'Groceries');
      losesAnswers = 1;
      await tapSave(tester);
      await _wait(tester);
      await _tap(tester, removeOf(1));
      await fill(tester, 1, amount: '200', sub: 'Lunch');
      await tapSave(tester);
      expect(said(en.severalLookFirst), findsOneWidget);
    });

    testWidgets('Several, after rows that were sent under the key of another visit: the same', (tester) async {
      await openScreen(tester, const AddTransactionScreen());
      await _typeEntry(tester, '5');
      losesAnswers = 1;
      await tapSave(tester);
      await _wait(tester);
      await _tap(tester, find.byKey(AddTransactionScreen.severalKey));
      await fill(tester, 1, amount: '200', sub: 'Groceries');
      await tapSave(tester);
      expect(said(en.severalStillUnsaved), findsOneWidget);
      await _tap(tester, find.descendant(of: _dialog, matching: find.byType(TextButton)));
      // The rest has a new key, and its answer is lost too.
      await _tap(tester, removeOf(0));
      losesAnswers = 1;
      await tapSave(tester);
      await _wait(tester);
      expect(stored, [5, 200]);
      await _discard(tester);

      await _tap(tester, find.byKey(AddTransactionScreen.severalKey));
      await fill(tester, 1, amount: '200', sub: 'Groceries');
      await tapSave(tester);
      expect(said(en.severalLookFirst), findsOneWidget);
      expect(stored, [5, 200]);
    });

    testWidgets('Several, with every row marked that was sent: to remove those', (tester) async {
      await openScreen(tester, const SeveralEntriesScreen());
      await fill(tester, 0, amount: '100', sub: 'Lunch');
      losesAnswers = 1;
      await tapSave(tester);
      await _wait(tester);
      await fill(tester, 1, amount: '200', sub: 'Groceries');
      await tapSave(tester);
      expect(said(en.severalStillUnsaved), findsOneWidget);
    });

    testWidgets('Split, after a try of its own: the saved parts are in the list, not one entry to divide',
        (tester) async {
      await openScreen(tester, const AddTransactionScreen());
      await _typeEntry(tester, '250');
      await _tap(tester, find.byKey(AddTransactionScreen.splitKey));
      await fill(tester, 0, amount: '150');
      await fill(tester, 1, amount: '100', sub: 'Groceries');
      losesAnswers = 1;
      await tapSave(tester);
      await _wait(tester);
      await typeIn(tester, noteOf(1), 'rice');
      await tapSave(tester);
      expect(said(en.splitLookFirst), findsOneWidget);
      expect(stored, [150, 100]);
    });

    testWidgets('Split, after a save of the form alone: how to divide what is stored', (tester) async {
      await openScreen(tester, const AddTransactionScreen());
      await _typeEntry(tester, '250');
      losesAnswers = 1;
      await tapSave(tester);
      await _wait(tester);
      await _tap(tester, find.byKey(AddTransactionScreen.splitKey));
      await fill(tester, 0, amount: '150');
      await fill(tester, 1, amount: '100', sub: 'Groceries');
      await tapSave(tester);
      expect(said(en.splitStillUnsaved), findsOneWidget);
    });

    // An overflow fails the test by itself.
    for (final (language, text) in [('en', 2.0), ('my', 1.0), ('my', 2.0)]) {
      testWidgets('it fits: $language, 320 wide, text x$text', (tester) async {
        await loadMyanmarFont();
        final l = language == 'my' ? my : en;
        await openScreen(tester, const SeveralEntriesScreen(),
            locale: Locale(language), size: const Size(320, 568), text: text);
        final context = tester.element(find.byType(SeveralEntriesScreen));
        for (final message in [l.severalLookFirst, l.splitLookFirst]) {
          tester.state<SaveGuard>(find.byType(SeveralEntriesScreen)).stayUnsaved(message);
          await tester.pumpAndSettle();
          expect(said(message), findsOneWidget);
          Navigator.of(context, rootNavigator: true).pop();
          await tester.pumpAndSettle();
        }
      });
    }
  });

  testWidgets('the account is gone at the second try: the one that the page shows is sent', (tester) async {
    await openScreen(tester, const SeveralEntriesScreen());
    await fill(tester, 0, amount: '100', sub: 'Lunch');
    _saveNotArriving();
    await tapSave(tester);
    await _wait(tester);
    accounts.removeAt(0);
    await _readAccounts(tester);
    await tapSave(tester);
    expect(_accountsSent, ['a1', 'a2']);
    expect(closedWith, isTrue);
    expect(stored, [100]);
  });
}
