import 'dart:async';
import 'dart:ui' show SemanticsFlag;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/models/voice_image_models.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/transactions/add_transaction_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/widgets/entry_form.dart';
import 'package:frontend/widgets/for_whom_picker.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';

import 'support/entry_rows_support.dart';

/// The new entry screen: its tiles, what it says in the page, the line above
/// the keypad, its keys and its buttons. How it is laid out is in
/// add_transaction_layout_test, several at once in several_entries_test.

Category _group(String name, List<String> subs) => Category(
      mainCategory: name,
      subCategories: subs,
      subs: [for (final s in subs) SubCategory(id: s.toLowerCase(), name: s)],
    );

final _spent = [
  _group('Food & Daily Living', ['Groceries', 'Restaurants', 'Coffee & Snacks']),
  _group('Housing & Utilities', ['Rent', 'Electricity', 'Mobile Phone']),
  _group('Transportation', ['Fuel', 'Taxi']),
  _group('Health', ['Pharmacy', 'Doctor']),
];
final _earned = [
  _group('Employment Income', ['Salary', 'Bonus']),
];

Future<List<Category>> _load(TransactionType type) async => type == TransactionType.inflow ? _earned : _spent;

Widget _screen({
  Future<List<Category>> Function(TransactionType)? load,
  ExtractedTransactionData? draft,
  bool forReview = false,
}) =>
    AddTransactionScreen(categoriesLoader: load ?? _load, draft: draft, forReview: forReview);

ExtractedTransactionData _read({double amount = 12500, Currency currency = Currency.mmk}) => ExtractedTransactionData(
      type: TransactionType.outflow,
      mainCategory: 'Health',
      subCategory: 'Pharmacy',
      categoryId: 'pharmacy',
      date: DateTime.now(),
      amount: amount,
      currency: currency,
      confidence: 0.9,
    );

/// Home has read entries: [sub] of [main], so many of each.
class _Entries extends TransactionProvider {
  _Entries(this.used);
  final Map<(String, String), int> used;
  @override
  List<Transaction> get transactions => [
        for (final MapEntry(key: (main, sub), value: times) in used.entries)
          for (var i = 0; i < times; i++)
            Transaction.fromJson(entryJson('$sub$i', with_: {
              'main_category': main,
              'sub_category': sub,
              'category_id': sub.toLowerCase(),
            })),
      ];
}

/// [_screen] with what Home has read.
Widget _after(Map<(String, String), int> used) => ChangeNotifierProvider<TransactionProvider>(
      create: (_) => _Entries(used),
      child: _screen(),
    );

/// The tiles, without More.
List<String> _tiles(WidgetTester tester) => [
      for (final tile in find
          .byWidgetPredicate(
              (w) => w.key is ValueKey<String> && (w.key! as ValueKey<String>).value.startsWith('category-tile-'))
          .evaluate())
        // As it is read out: a long name is broken in two lines.
        (find.descendant(of: find.byWidget(tile.widget), matching: find.byType(Semantics)).evaluate().first.widget
                as Semantics)
            .properties
            .label!,
    ];

Finder _tile(String sub) => find.byKey(ValueKey('category-tile-${sub.toLowerCase()}'));

bool _isChosen(WidgetTester tester, String sub) =>
    tester.getSemantics(_tile(sub)).hasFlag(SemanticsFlag.isSelected);

EntryFormPage _page(WidgetTester tester) => tester.widget<EntryFormPage>(find.byType(EntryFormPage));

EntryCell _cell(WidgetTester tester, String label) => tester.widget<EntryCell>(find.widgetWithText(EntryCell, label));

final _notice = find.byWidgetPredicate((w) => w is EntryFormPage && w.notice != null);

List<http.Request> get _posts => [for (final r in requests) if (r.method == 'POST') r];

const _likely = ['Groceries', 'Restaurants', 'Taxi', 'Mobile Phone', 'Coffee & Snacks', 'Electricity', 'Fuel'];

/// The next save of one entry gets this answer.
Future<void> _saveFails(WidgetTester tester) async {
  // The server of the support file answers {} to a single save, which no
  // entry can be read from: a save whose answer is not known.
  await tapSave(tester);
}

void main() {
  setUp(startServer);

  group('the tiles', () {
    testWidgets('are the likely ones, and one tap picks', (tester) async {
      await openScreen(tester, _screen());
      expect(_tiles(tester), _likely);
      await tapOn(tester, _tile('Taxi'));
      expect(_isChosen(tester, 'Taxi'), isTrue);
      expect(_isChosen(tester, 'Fuel'), isFalse);
    });

    testWidgets('are what the person uses most, as Home has read it', (tester) async {
      await openScreen(tester, _after({('Health', 'Doctor'): 2, ('Housing & Utilities', 'Rent'): 3}));
      expect(_tiles(tester), ['Rent', 'Doctor', ..._likely.take(5)]);
    });

    testWidgets('of the other book are not those of this one', (tester) async {
      await openScreen(tester, _after({('Health', 'Doctor'): 2}), family: FakeFamily());
      expect(_tiles(tester).first, 'Doctor');
      await tapOn(tester, find.byKey(AddTransactionScreen.bookChipKey));
      expect(_tiles(tester), _likely.take(3), reason: 'the family has one row');
      await tapOn(tester, find.byKey(AddTransactionScreen.bookChipKey));
      expect(_tiles(tester).first, 'Doctor');
    });

    testWidgets('one picked from More takes the last place', (tester) async {
      await openScreen(tester, _screen());
      await chooseCategory(tester, 'Pharmacy');
      expect(_tiles(tester), [..._likely.take(6), 'Pharmacy']);
      expect(_isChosen(tester, 'Pharmacy'), isTrue);
      await tapOn(tester, _tile('Taxi'));
      expect(_tiles(tester), _likely);
    });

    testWidgets('are grey while they are read; More shows that it loads', (tester) async {
      final answer = Completer<List<Category>>();
      await openScreen(tester, _screen(load: (_) => answer.future));
      expect(_tiles(tester), isEmpty);
      expect(_page(tester).loadingCategories, isTrue);
      await tester.tap(find.byKey(EntryFormPage.moreKey));
      await tester.pump(const Duration(milliseconds: 400));
      expect(inPanel(find.byType(CircularProgressIndicator)), findsOneWidget);
      answer.complete(_spent);
      await tester.pumpAndSettle();
      await tapOn(tester, inPanel(find.text('Doctor')));
      expect(_isChosen(tester, 'Doctor'), isTrue);
      expect(_page(tester).loadingCategories, isFalse);
    });

    testWidgets('are read again by More when they could not be', (tester) async {
      var fails = true;
      await openScreen(tester, _screen(load: (type) async => fails ? throw Exception('down') : _load(type)));
      expect(_tiles(tester), isEmpty);
      fails = false;
      await chooseCategory(tester, 'Taxi');
      expect(_tiles(tester), _likely);
      expect(_isChosen(tester, 'Taxi'), isTrue);
    });

    testWidgets('are those of the type; the other type drops the choice', (tester) async {
      await openScreen(tester, _screen());
      await tapOn(tester, _tile('Taxi'));
      await tapOn(tester, find.text(en.inflow));
      expect(_tiles(tester), ['Salary', 'Bonus']);
      expect(_page(tester).chosen, isNull);
      await tapOn(tester, find.text(en.outflow));
      expect(_tiles(tester), _likely);
      expect(_page(tester).chosen, isNull);
    });

    testWidgets('a type that could not be read shows nothing of the other one', (tester) async {
      await openScreen(
        tester,
        _screen(load: (type) async => type == TransactionType.inflow ? throw Exception('down') : _spent),
      );
      await tapOn(tester, find.text(en.inflow));
      expect(_tiles(tester), isEmpty);
      await tapOn(tester, find.text(en.outflow));
      expect(_tiles(tester), _likely);
    });
  });

  group('what is missing', () {
    testWidgets('is said in the page, and goes when it is filled in', (tester) async {
      await openScreen(tester, _screen());
      expect(_page(tester).saveReady, isFalse);
      await tapSave(tester);
      expect(find.text(en.validationAmountRequired), findsOneWidget);
      expect(find.text(en.chooseCategoryFallback), findsOneWidget);
      expect(find.byType(SnackBar), findsNothing);
      await press(tester, '5');
      expect(find.text(en.validationAmountRequired), findsNothing);
      expect(find.text(en.chooseCategoryFallback), findsOneWidget);
      expect(_page(tester).saveReady, isFalse);
      await tapOn(tester, _tile('Taxi'));
      expect(find.text(en.chooseCategoryFallback), findsNothing);
      expect(_page(tester).saveReady, isTrue);
      expect(_posts, isEmpty);
    });

    testWidgets('an amount of zero', (tester) async {
      await openScreen(tester, _screen());
      await press(tester, '0');
      await tapOn(tester, _tile('Taxi'));
      await tapSave(tester);
      expect(find.text(en.validationAmountPositive), findsOneWidget);
      expect(_posts, isEmpty);
    });

    testWidgets('is not said of the other type', (tester) async {
      await openScreen(tester, _screen());
      await tapSave(tester);
      await tapOn(tester, find.text(en.inflow));
      expect(find.text(en.validationAmountRequired), findsNothing);
      expect(find.text(en.chooseCategoryFallback), findsNothing);
    });

    testWidgets('a family that takes no new entries is a message as before', (tester) async {
      await openScreen(tester, _screen(), family: FakeFamily(readOnly: true), mode: BookMode.family);
      expect(_page(tester).notice?.kind, EntryNoticeKind.warning);
      expect(find.text(en.repeatLabel), findsNothing);
      expect(find.byKey(AddTransactionScreen.addKey), findsNothing);
      await press(tester, '5');
      await tapOn(tester, _tile('Taxi'));
      expect(_page(tester).saveReady, isFalse);
      await tapSave(tester);
      expect(find.widgetWithText(SnackBar, en.familyReadOnlyBanner), findsOneWidget);
      expect(_posts, isEmpty);
    });
  });

  testWidgets('added entries alone are not sent to a family that takes no new ones', (tester) async {
    final family = FakeFamily();
    await openScreen(tester, _screen(), family: family, mode: BookMode.family);
    await press(tester, '500');
    await tapOn(tester, _tile('Taxi'));
    await tapOn(tester, find.byKey(AddTransactionScreen.addKey));
    expect(_page(tester).saveReady, isTrue);
    // The owner's plan ends meanwhile.
    family.become(readOnly: true);
    await tester.pumpAndSettle();
    expect(_page(tester).notice?.text, en.familyReadOnlyBanner);
    expect(_page(tester).saveReady, isFalse);
    await tapSave(tester);
    expect(_posts, isEmpty);
    expect(find.widgetWithText(SnackBar, en.familyReadOnlyBanner), findsOneWidget);
    family.become(readOnly: false);
    await tester.pumpAndSettle();
    expect(_page(tester).saveReady, isTrue);
  });

  group('the line above the keypad', () {
    testWidgets('a failed save stays until the entry changes, and Try Again saves', (tester) async {
      await openScreen(tester, _screen());
      expect(_notice, findsNothing);
      await press(tester, '45');
      await tapOn(tester, _tile('Taxi'));
      await _saveFails(tester);
      expect(_page(tester).notice?.kind, EntryNoticeKind.error);
      expect(find.byType(SnackBar), findsNothing, reason: 'it is said once');
      await tester.pump(const Duration(seconds: 30));
      expect(find.text(en.tryAgain), findsOneWidget);
      await tapOn(tester, find.text(en.tryAgain));
      expect(_posts, hasLength(2));
      expect(keyOf(_posts[0]), keyOf(_posts[1]));
      await press(tester, '6');
      expect(find.text(en.tryAgain), findsNothing);
      expect(amountShown(tester), '456');
    });

    testWidgets('a key that changes nothing leaves it', (tester) async {
      await openScreen(tester, _screen());
      await press(tester, '123456789012');
      await tapOn(tester, _tile('Taxi'));
      await _saveFails(tester);
      await press(tester, '5');
      expect(find.text(en.tryAgain), findsOneWidget);
    });

    testWidgets('a failed save comes before the read-only family and the added ones', (tester) async {
      await openScreen(tester, _screen());
      await press(tester, '45');
      await tapOn(tester, _tile('Taxi'));
      await addToList(tester);
      expect(_page(tester).notice?.key, AddTransactionScreen.addedKey);
      expect(_page(tester).notice?.value, '-Ks45');
      await press(tester, '6');
      await tapOn(tester, _tile('Taxi'));
      saveAnswers.add(() => refusal(422, 'x'));
      await tapSave(tester);
      expect(_page(tester).notice?.text, 'server says x');
      expect(find.byKey(AddTransactionScreen.addedKey), findsNothing);
      await press(tester, '7');
      expect(_page(tester).notice?.key, AddTransactionScreen.addedKey);
    });
  });

  group('a keyboard', () {
    testWidgets('types the amount and Enter saves', (tester) async {
      await openScreen(tester, _screen());
      for (final key in [
        LogicalKeyboardKey.digit4,
        LogicalKeyboardKey.numpad5,
        LogicalKeyboardKey.digit6,
        LogicalKeyboardKey.backspace,
      ]) {
        await tester.sendKeyEvent(key);
      }
      await tester.pumpAndSettle();
      expect(amountShown(tester), '45');
      await tester.sendKeyEvent(LogicalKeyboardKey.enter);
      await tester.pumpAndSettle();
      expect(find.text(en.chooseCategoryFallback), findsOneWidget);
      expect(_posts, isEmpty);
      await tapOn(tester, _tile('Taxi'));
      await tester.sendKeyEvent(LogicalKeyboardKey.enter);
      await tester.pumpAndSettle();
      expect(_posts, hasLength(1));
      expect(bodyOf(_posts.single)['amount'], 45);
    });

    testWidgets('goes on after a save that failed, also one that took a while', (tester) async {
      await openScreen(tester, _screen());
      await press(tester, '45');
      await tapOn(tester, _tile('Taxi'));
      final answer = Completer<void>();
      final serve = ApiService.httpClientOverride!;
      ApiService.httpClientOverride = MockClient((request) async {
        if (request.method != 'POST') return http.Response.fromStream(await serve.send(http.Request('GET', request.url)));
        await answer.future;
        return refusal(422, 'x');
      });
      await tester.tap(saveButton);
      for (var i = 0; i < 10; i++) {
        await tester.pump(const Duration(milliseconds: 200));
      }
      await tester.sendKeyEvent(LogicalKeyboardKey.digit9);
      answer.complete();
      await tester.pumpAndSettle();
      expect(_page(tester).notice?.text, 'server says x');
      expect(amountShown(tester), '45', reason: 'nothing is typed meanwhile');
      await tester.sendKeyEvent(LogicalKeyboardKey.digit6);
      await tester.sendKeyEvent(LogicalKeyboardKey.digit7);
      await tester.sendKeyEvent(LogicalKeyboardKey.backspace);
      await tester.pumpAndSettle();
      expect(amountShown(tester), '456');
      ApiService.httpClientOverride = serve;
      requests.clear();
      await tester.sendKeyEvent(LogicalKeyboardKey.enter);
      await tester.pumpAndSettle();
      expect(bodyOf(_posts.single)['amount'], 456);
    });

    testWidgets('types nothing into the form while a panel is open', (tester) async {
      await openScreen(tester, _screen());
      await tapOn(tester, find.text(en.noteLabel));
      await tester.sendKeyEvent(LogicalKeyboardKey.digit4);
      await tester.pumpAndSettle();
      expect(amountShown(tester), '0');
    });
  });

  group('Save says', () {
    testWidgets('how many it saves, with the one in the form once it is used', (tester) async {
      await openScreen(tester, _screen());
      String says() => _page(tester).saveLabel;
      expect(says(), en.save);
      for (var i = 1; i <= 2; i++) {
        await press(tester, '45');
        await tapOn(tester, _tile('Taxi'));
        await addToList(tester);
      }
      expect(says(), en.saveTickedButton(2));
      expect(_page(tester).saveReady, isTrue);
      await press(tester, '4');
      expect(says(), en.saveTickedButton(3));
      expect(_page(tester).saveReady, isFalse);
    });

    testWidgets('one entry: Save', (tester) async {
      await openScreen(tester, _screen());
      await press(tester, '45');
      await tapOn(tester, _tile('Taxi'));
      await addToList(tester);
      expect(_page(tester).saveLabel, en.save);
    });

    testWidgets('Update for a draft, which has no account, repeat, voice or scan', (tester) async {
      await openScreen(tester, _screen(draft: _read()), family: FakeFamily());
      expect(find.text(en.editDetailsButton), findsOneWidget);
      expect(_page(tester).saveLabel, en.updateReadEntry);
      expect(amountShown(tester), '12,500');
      expect(_isChosen(tester, 'Pharmacy'), isTrue);
      expect(find.byKey(AccountPickerField.fieldKey), findsNothing);
      expect(find.text(en.repeatLabel), findsNothing);
      expect(find.byKey(AddTransactionScreen.addKey), findsNothing);
      expect(find.byTooltip(en.speakItTooltip), findsNothing);
      expect(find.byTooltip(en.scanReceipt), findsNothing);
      expect(find.byIcon(Icons.swap_horiz_rounded), findsNothing, reason: 'its book is the review screen\'s');
      await press(tester, '0');
      await tapSave(tester);
      expect((closedWith! as ExtractedTransactionData).amount, 125000);
      expect((closedWith! as ExtractedTransactionData).categoryId, 'pharmacy');
      expect(_posts, isEmpty);
    });

    testWidgets('Add to list for one that joins a list', (tester) async {
      await openScreen(tester, _screen(forReview: true));
      expect(find.text(en.addTransactionTitle), findsOneWidget);
      expect(_page(tester).saveLabel, en.addToReadEntries);
    });
  });

  group('the clear button', () {
    testWidgets('is there once entries were added, in place of voice and scan', (tester) async {
      await openScreen(tester, _screen());
      final clear = find.byKey(AddTransactionScreen.clearKey);
      expect(clear, findsNothing);
      expect(find.byTooltip(en.speakItTooltip), findsOneWidget);
      await press(tester, '45');
      await tapOn(tester, _tile('Taxi'));
      await addToList(tester);
      expect(find.byTooltip(en.speakItTooltip), findsNothing);
      expect(tester.widget<IconButton>(clear).onPressed, isNull, reason: 'nothing to clear');
      expect(tester.widget<IconButton>(clear).tooltip, en.clearEntry);
      await press(tester, '6');
      await tapSave(tester);
      expect(find.text(en.chooseCategoryFallback), findsOneWidget);
      await tapOn(tester, clear);
      expect(amountShown(tester), '0');
      expect(find.text(en.chooseCategoryFallback), findsNothing);
      expect(_page(tester).notice?.key, AddTransactionScreen.addedKey);
    });
  });

  group('the details', () {
    testWidgets('of an own entry: account, day, note and repeat', (tester) async {
      await openScreen(tester, _screen(), family: FakeFamily());
      expect(_cell(tester, en.dateLabel).value, en.todayLabel);
      expect(_cell(tester, en.noteLabel).value, en.addNoteHint);
      expect(_cell(tester, en.repeatLabel).value, en.offLabel);
      expect(find.byKey(ForWhomPicker.rowKey), findsNothing);
      await tapOn(tester, find.text(en.dateLabel));
      await tapOn(tester, find.text(en.yesterdayLabel));
      expect(_cell(tester, en.dateLabel).value, en.yesterdayLabel);
      await typeNote(tester, 'Mohinga');
      expect(_cell(tester, en.noteLabel).value, 'Mohinga');
      await tapOn(tester, find.text(en.repeatLabel));
      await tapOn(tester, inPanel(find.text(en.monthly)));
      await tapOn(tester, find.text(en.doneLabel));
      expect(_cell(tester, en.repeatLabel).value, en.monthly);
      expect(find.byKey(AddTransactionScreen.addKey), findsNothing);
      await press(tester, '45');
      await tapOn(tester, _tile('Taxi'));
      await tapSave(tester);
      final sent = bodyOf(_posts.lastWhere((r) => r.url.path == '/api/transactions'));
      expect(sent['description'], 'Mohinga');
      expect((sent['recurrence'] as Map)['enabled'], isTrue);
    });

    testWidgets('of a family entry: who it is for too', (tester) async {
      await openScreen(tester, _screen(), family: FakeFamily(), mode: BookMode.family);
      expect(_cell(tester, en.forWhomLabel).value, en.wholeFamily);
      await tapOn(tester, find.byKey(ForWhomPicker.rowKey));
      await tapOn(tester, find.byKey(ForWhomPicker.memberKey('m2')));
      await tapOn(tester, find.byKey(ForWhomPicker.doneKey));
      expect(_cell(tester, en.forWhomLabel).value, 'Mum');
      // Closed without Done: nothing changes.
      await tapOn(tester, find.byKey(ForWhomPicker.rowKey));
      await tapOn(tester, find.byKey(ForWhomPicker.wholeFamilyKey));
      await tapOn(tester, inPanel(find.byIcon(Icons.close_rounded)));
      expect(_cell(tester, en.forWhomLabel).value, 'Mum');
    });
  });

  testWidgets('several of the family say the wallet before the accounts are read', (tester) async {
    startSaveOnceServer();
    accountsFail = true;
    await openScreen(tester, _screen(), family: FakeFamily(), mode: BookMode.family);
    expect(_cell(tester, en.accountPaidFrom).value, isEmpty, reason: 'one may be paid from an own account');
    await press(tester, '45');
    await tapOn(tester, _tile('Taxi'));
    await addToList(tester);
    expect(_cell(tester, en.accountPaidFrom).value, en.accountFamilyWallet);
  });

  group('the currency', () {
    testWidgets('is chosen in a panel; what the new one has no decimals for goes', (tester) async {
      await openScreen(tester, _screen(), currency: Currency.usd);
      await press(tester, '15.75');
      await tapOn(tester, find.byKey(EntryFormPage.currencyKey));
      final semantics = tester.getSemantics(find.byKey(AddTransactionScreen.currencyKey(Currency.usd)));
      expect(semantics.hasFlag(SemanticsFlag.isSelected), isTrue);
      expect(find.text('Ks MMK'), findsOneWidget);
      await tapOn(tester, find.byKey(AddTransactionScreen.currencyKey(Currency.mmk)));
      expect(_page(tester).currency, Currency.mmk);
      expect(amountShown(tester), '15');
      expect(find.byKey(const ValueKey('keypad-000')), findsOneWidget);
    });

    testWidgets('to convert there must be an amount', (tester) async {
      await openScreen(tester, _screen());
      await tapOn(tester, find.byKey(EntryFormPage.currencyKey));
      await tapOn(tester, find.byKey(AddTransactionScreen.convertKey));
      expect(find.widgetWithText(SnackBar, en.enterAmountBeforeConverting), findsOneWidget);
      // Over the keypad, not on Save.
      final said = tester.getRect(find.byType(SnackBar));
      expect(said.bottom, lessThanOrEqualTo(tester.getRect(find.byKey(const ValueKey('keypad-1'))).top));
      expect(saveButton.hitTestable(), findsOneWidget);
    });
  });
}
