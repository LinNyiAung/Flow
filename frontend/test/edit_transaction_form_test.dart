import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/screens/transactions/edit_transaction_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/widgets/entry_form.dart';
import 'package:frontend/widgets/for_whom_picker.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'support/entry_rows_support.dart';

/// Changing a stored entry in the new form: what is sent, what is said, and
/// what it looks like for someone who can't change it.

/// The answers to the next saves and deletes; then they are done.
final List<http.Response Function()> _answers = [];

/// The saves and deletes that were sent.
final List<http.Request> _writes = [];

void _serve() {
  final server = ApiService.httpClientOverride!;
  _answers.clear();
  _writes.clear();
  ApiService.httpClientOverride = MockClient((request) async {
    if (request.url.path == '/api/transactions/t1') {
      _writes.add(request);
      return _answers.isEmpty ? jsonAnswer(entryJson('t1')) : _answers.removeAt(0)();
    }
    return http.Response.fromStream(await server.send(http.Request(request.method, request.url)
      ..headers.addAll(request.headers)
      ..bodyBytes = request.bodyBytes));
  });
}

Transaction _entry([Map<String, dynamic> with_ = const {}]) => Transaction.fromJson(entryJson('t1', with_: with_));

EntryFormPage _page(WidgetTester tester) => tester.widget<EntryFormPage>(find.byType(EntryFormPage));
EntryCell _cell(WidgetTester tester, String label) =>
    tester.widget<EntryCell>(find.widgetWithText(EntryCell, label));
Finder get _delete => find.byTooltip(en.deleteTransactionTitle);

Future<void> _open(WidgetTester tester, [Map<String, dynamic> with_ = const {}]) =>
    openScreen(tester, EditTransactionScreen(transaction: _entry(with_)));

void main() {
  setUp(() {
    startServer();
    _serve();
  });

  testWidgets('opens filled in, and an unchanged entry can be saved', (tester) async {
    await _open(tester, {'description': 'Mohinga'});
    expect(amountShown(tester), '10,000');
    expect(_page(tester).chosen!.id, 'c-lunch');
    expect(find.byKey(const ValueKey('category-tile-c-lunch')), findsOneWidget);
    expect(_cell(tester, en.noteLabel).value, 'Mohinga');
    expect(_page(tester).saveReady, isTrue);

    await tapSave(tester);
    final sent = bodyOf(_writes.single);
    expect(_writes.single.method, 'PUT');
    expect(sent['category_id'], 'c-lunch');
    expect(sent['description'], 'Mohinga');
    expect(sent.containsKey('amount'), isFalse, reason: 'only when it changed');
    expect(DateTime.parse(sent['date'] as String), _entry().date);
    expect(closedWith, isTrue);
  });

  testWidgets('Save is solid exactly when a tap would save; what is missing is said in the page', (tester) async {
    await _open(tester);
    await tapOn(tester, find.text(en.inflow));
    expect(_page(tester).chosen, isNull, reason: 'a category of the other type');
    expect(_page(tester).saveReady, isFalse);
    for (var i = 0; i < 5; i++) {
      await tapOn(tester, find.byKey(const ValueKey('keypad-⌫')));
    }
    await tapSave(tester);
    expect(find.text(en.validationAmountRequired), findsOneWidget);
    expect(find.text(en.chooseCategoryFallback), findsOneWidget);
    expect(find.byType(SnackBar), findsNothing);
    expect(_writes, isEmpty);

    await press(tester, '0');
    await tapSave(tester);
    expect(find.text(en.validationAmountPositive), findsOneWidget);
    await press(tester, '7');
    expect(find.text(en.validationAmountPositive), findsNothing);
    expect(_page(tester).saveReady, isFalse);
    await chooseCategory(tester, 'Salary');
    expect(find.text(en.chooseCategoryFallback), findsNothing);
    expect(_page(tester).saveReady, isTrue);
    await tapSave(tester);
    final sent = bodyOf(_writes.single);
    expect((sent['type'], sent['amount'], sent['category_id']), ('inflow', 7, 'c-sal'));
  });

  testWidgets('a failed save is said above the keypad; Try Again sends it, a change takes the message away',
      (tester) async {
    _answers.addAll([() => refusal(422, 'x'), () => refusal(422, 'y')]);
    await _open(tester, {'repeat_id': 'r1'});
    expect(find.byKey(EditTransactionScreen.repeatKey), findsOneWidget);
    await press(tester, '5');
    await tapSave(tester);
    expect(find.text('server says x'), findsOneWidget);
    expect(find.byKey(EditTransactionScreen.repeatKey), findsNothing);
    expect(closedWith, notClosed);

    await tapOn(tester, find.text(en.tryAgain));
    expect(find.text('server says y'), findsOneWidget);
    expect(find.text('server says x'), findsNothing);
    await press(tester, '6');
    expect(find.text('server says y'), findsNothing);
    expect(find.byKey(EditTransactionScreen.repeatKey), findsOneWidget);
    await tapSave(tester);
    expect([for (final one in _writes) bodyOf(one)['amount']], [100005, 100005, 1000056]);
    expect(closedWith, isTrue);
  });

  testWidgets('changed meanwhile: says so and closes', (tester) async {
    _answers.add(() => refusal(409, 'entry_changed'));
    await _open(tester);
    await tapSave(tester);
    expect(find.text('server says entry_changed'), findsOneWidget);
    expect(closedWith, EditTransactionScreen.changedResult);
  });

  testWidgets('a delete that failed says so, and trying again asks again', (tester) async {
    _answers.add(() => refusal(500, 'x'));
    await _open(tester);
    await tapOn(tester, _delete);
    await tapOn(tester, inPanel(find.text(en.keepItButton)));
    expect(_writes, isEmpty);

    await tapOn(tester, _delete);
    await tapOn(tester, inPanel(find.text(en.delete)));
    expect(find.byType(BottomSheet), findsNothing);
    expect(find.text(en.tryAgain), findsOneWidget);
    expect(closedWith, notClosed);

    await tapOn(tester, find.text(en.tryAgain));
    expect(_writes, hasLength(1), reason: 'it asks first');
    expect(inPanel(find.text(en.deleteConfirmMessage)), findsOneWidget);
    await tapOn(tester, inPanel(find.text(en.delete)));
    expect([for (final one in _writes) one.method], ['DELETE', 'DELETE']);
    expect(closedWith, 'deleted');
  });

  for (final date in ['1998-03-04T08:15:00Z', '2031-05-06T08:15:00Z']) {
    testWidgets('a date far off ($date) stays, and opens in the calendar', (tester) async {
      await _open(tester, {'date': date});
      final stored = _entry({'date': date}).date;
      expect(_cell(tester, en.dateLabel).value, contains('${stored.year}'));
      await tapOn(tester, find.text(en.dateLabel));
      await tapOn(tester, find.text(en.pickDateLabel));
      expect(find.byType(DatePickerDialog), findsOneWidget);
      await tapOn(tester, find.text('OK'));
      await tapSave(tester);
      expect(DateTime.parse(bodyOf(_writes.single)['date'] as String), stored);
    });
  }

  testWidgets('another day keeps the time of day', (tester) async {
    await _open(tester, {'date': '2026-11-10T12:34:00Z'});
    final stored = _entry({'date': '2026-11-10T12:34:00Z'}).date;
    await tapOn(tester, find.text(en.dateLabel));
    await tapOn(tester, find.text(en.yesterdayLabel));
    expect(_cell(tester, en.dateLabel).value, en.yesterdayLabel);
    await tapSave(tester);
    final sent = DateTime.parse(bodyOf(_writes.single)['date'] as String);
    final now = DateTime.now();
    expect(sent, DateTime(now.year, now.month, now.day - 1, stored.hour, stored.minute));
  });

  testWidgets('hundredths of an old kyat entry stay when the amount is left alone', (tester) async {
    await _open(tester, {'amount': 10000.55});
    await typeNote(tester, 'tea');
    await tapSave(tester);
    final sent = bodyOf(_writes.single);
    expect(sent.containsKey('amount'), isFalse);
    expect(sent['description'], 'tea');
  });

  testWidgets('a category that is hidden now stays on its tile, and is sent as it was', (tester) async {
    await _open(tester, {'main_category': 'Trips', 'sub_category': 'Hotel', 'category_id': 'c-gone'});
    expect(find.byKey(const ValueKey('category-tile-c-gone')), findsOneWidget);
    expect(_page(tester).saveReady, isTrue);
    await press(tester, '1');
    await tapSave(tester);
    final sent = bodyOf(_writes.single);
    expect((sent['main_category'], sent['sub_category'], sent['category_id']), ('Trips', 'Hotel', 'c-gone'));
  });

  testWidgets('categories that could not be read are read again by More', (tester) async {
    categoriesFail = true;
    await _open(tester);
    expect(_page(tester).chosen!.sub, 'Lunch');
    expect(_page(tester).saveReady, isTrue);
    categoriesFail = false;
    await chooseCategory(tester, 'Groceries');
    expect(_page(tester).chosen!.id, 'c-groc');
  });

  testWidgets('a keyboard types the amount, and Enter saves', (tester) async {
    await _open(tester);
    await tester.sendKeyEvent(LogicalKeyboardKey.backspace);
    await tester.sendKeyEvent(LogicalKeyboardKey.digit7);
    await tester.pumpAndSettle();
    expect(amountShown(tester), '10,007');
    await tester.sendKeyEvent(LogicalKeyboardKey.enter);
    await tester.pumpAndSettle();
    expect(bodyOf(_writes.single)['amount'], 10007);
    expect(closedWith, isTrue);
  });

  for (final deletes in [false, true]) {
    testWidgets('a keyboard goes on after a ${deletes ? 'delete' : 'save'} that took a while and failed', (tester) async {
      await _open(tester);
      final answer = Completer<void>();
      final serve = ApiService.httpClientOverride!;
      ApiService.httpClientOverride = MockClient((request) async {
        if (request.method == 'GET') return http.Response.fromStream(await serve.send(http.Request('GET', request.url)));
        await answer.future;
        return refusal(422, 'x');
      });
      if (deletes) {
        await tapOn(tester, _delete);
        await tester.tap(inPanel(find.text(en.delete)));
      } else {
        await tester.tap(saveButton);
      }
      for (var i = 0; i < 10; i++) {
        await tester.pump(const Duration(milliseconds: 200));
      }
      await tester.sendKeyEvent(LogicalKeyboardKey.digit9);
      answer.complete();
      await tester.pumpAndSettle();
      expect(find.text('server says x'), findsOneWidget);
      expect(amountShown(tester), '10,000', reason: 'nothing is typed meanwhile');

      ApiService.httpClientOverride = serve;
      await tester.sendKeyEvent(LogicalKeyboardKey.digit6);
      await tester.pumpAndSettle();
      expect(amountShown(tester), '100,006');
      await tester.sendKeyEvent(LogicalKeyboardKey.enter);
      await tester.pumpAndSettle();
      expect((_writes.single.method, bodyOf(_writes.single)['amount']), ('PUT', 100006));
      expect(closedWith, isTrue);
    });
  }

  group("an admin changes a former member's entry", () {
    const byMay = {'member_id': 'm3', 'display_name': 'Su Su'};

    testWidgets('that they paid themselves: who paid stays, there is no account to pick or send', (tester) async {
      await openScreen(tester, EditTransactionScreen(transaction: _entry({'added_by': byMay, 'paid_by_move_id': 'mv'})),
          family: AdminFamily(), mode: BookMode.family);
      final name = en.familyFormerName('Su Su');
      void expectPaid() {
        final paid = tester.widget<EntryCell>(find.byKey(PaidByLine.lineKey));
        expect((paid.label, paid.value, paid.onTap), (en.accountPaidFrom, name, null));
      }

      expectPaid();
      expect(_cell(tester, en.addedByLabel).value, name);
      expect(find.byKey(AccountPickerField.fieldKey), findsNothing);
      expect(find.byKey(EditTransactionScreen.splitKey), findsNothing);
      await tapOn(tester, find.text(en.inflow));
      expectPaid();
      await tapOn(tester, find.text(en.outflow));
      await chooseCategory(tester, 'Groceries');
      await tapSave(tester);
      final sent = bodyOf(_writes.single);
      expect(sent['category_id'], 'c-groc');
      expect(sent.containsKey('account_id'), isFalse);
      expect(closedWith, isTrue);
    });

    testWidgets('on the wallet: the wallet stays', (tester) async {
      await openScreen(tester, EditTransactionScreen(transaction: _entry({'added_by': byMay})),
          family: AdminFamily(), mode: BookMode.family);
      expect(tester.widget<EntryCell>(find.byKey(WalletLine.lineKey)).value, en.accountFamilyWallet);
      expect(find.byKey(AccountPickerField.fieldKey), findsNothing);
      await press(tester, '5');
      await tapSave(tester);
      final sent = bodyOf(_writes.single);
      expect(sent['amount'], 100005);
      expect(sent.containsKey('account_id'), isFalse);
    });
  });

  testWidgets('leaving with changes asks first', (tester) async {
    await _open(tester);
    await press(tester, '5');
    await tapOn(tester, find.byTooltip(en.goBack));
    expect(find.text(en.discardChanges), findsOneWidget);
    await tapOn(tester, find.text(en.discard));
    expect(closedWith, isNull);
    expect(_writes, isEmpty);
  });

  group('locked', () {
    const byMum = {'member_id': 'm2', 'display_name': 'Mum'};
    const byMe = {'member_id': 'm1', 'display_name': 'Dad'};

    for (final (name, addedBy, readOnly) in [
      ("another member's entry", byMum, false),
      ('my entry in a read-only family', byMe, true),
    ]) {
      testWidgets('$name: shows all of it, and nothing can be tapped or typed', (tester) async {
        final semantics = tester.ensureSemantics();
        await openScreen(
          tester,
          EditTransactionScreen(
              transaction: _entry({'added_by': addedBy, 'description': 'Meter bill', 'for_whom': ['m1']})),
          family: FakeFamily(readOnly: readOnly),
          mode: BookMode.family,
        );
        expect(amountShown(tester), '10,000');
        expect({for (final cell in tester.widgetList<EntryCell>(find.byWidgetPredicate((w) => w is EntryCell))) cell.label: cell.value}, {
          en.categoryLabel: 'Food · Lunch',
          en.accountPaidFrom: en.accountFamilyWallet,
          en.dateLabel: _cell(tester, en.dateLabel).value,
          en.forWhomLabel: 'Dad',
          en.noteLabel: 'Meter bill',
        });
        expect(find.text(en.addedByName(addedBy['display_name']!)), findsOneWidget);
        expect(find.text(readOnly ? en.familyReadOnlyBanner : en.entryNotYoursReason), findsOneWidget);

        // Only Back.
        final page = find.byType(EntryFormPage);
        final tappable = find.byWidgetPredicate((w) => w is InkResponse && w.onTap != null);
        expect(find.descendant(of: page, matching: tappable), findsOneWidget);
        expect(find.ancestor(of: find.byIcon(Icons.arrow_back_rounded), matching: tappable), findsOneWidget);
        for (final what in [WalletLine.lineKey, ForWhomPicker.rowKey]) {
          expect(tester.getSemantics(find.byKey(what)), isNot(containsSemantics(isButton: true)));
          expect(tester.getSemantics(find.byKey(what)), isNot(containsSemantics(hasTapAction: true)));
        }
        for (final gone in [_delete, saveButton]) {
          expect(gone, findsNothing);
        }

        await tester.sendKeyEvent(LogicalKeyboardKey.digit7);
        await tester.sendKeyEvent(LogicalKeyboardKey.enter);
        await tester.pumpAndSettle();
        expect(amountShown(tester), '10,000');
        expect(_writes, isEmpty);
        await tapOn(tester, find.byTooltip(en.goBack));
        expect(closedWith, isNull);
        semantics.dispose();
      });
    }

    testWidgets('an entry that has no note shows no line for it', (tester) async {
      await openScreen(tester, EditTransactionScreen(transaction: _entry({'added_by': byMum})),
          family: FakeFamily(), mode: BookMode.family);
      expect(find.text(en.noteLabel), findsNothing);
      expect(find.text(en.addNoteHint), findsNothing);
    });
  });
}
