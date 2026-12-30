import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/screens/transactions/edit_transaction_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/widgets/entry_form.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'support/entry_rows_support.dart';

/// The edit form on every size of phone: the amount, the keypad and Save are
/// seen together, and nothing overflows (an overflow fails a test by itself).
/// The font of these tests is twice as wide as the real one: what fits here
/// fits on the phone.

final _amount = find.byKey(const ValueKey('amount-display'));
final _repeat = find.byKey(EditTransactionScreen.repeatKey);
final _split = find.byKey(EditTransactionScreen.splitKey);
Finder _key(String label) => find.byKey(ValueKey('keypad-$label'));

const _byMe = {'member_id': 'm1', 'display_name': 'Dad'};
const _byMum = {'member_id': 'm2', 'display_name': 'Mum'};

/// The stub server also has the repeat r1; it refuses a save with [_refusal].
void _serveRepeatAndRefuseSaves() {
  final server = ApiService.httpClientOverride!;
  ApiService.httpClientOverride = MockClient((request) async {
    if (request.url.path == '/api/repeats/r1') {
      return jsonAnswer({
        'id': 'r1',
        'book_id': 'u1',
        'type': 'outflow',
        'main_category': 'Food',
        'sub_category': 'Lunch',
        'amount': 10000,
        'currency': 'mmk',
        'schedule': {'frequency': 'monthly', 'day_of_month': 1},
        'status': 'active',
      });
    }
    if (request.method == 'PUT') return jsonAnswer({'detail': {'code': 'x', 'message': _refusal}}, 422);
    return http.Response.fromStream(await server.send(http.Request(request.method, request.url)
      ..headers.addAll(request.headers)
      ..bodyBytes = request.bodyBytes));
  });
}

Transaction _entry([Map<String, dynamic> with_ = const {}]) => Transaction.fromJson(entryJson('t1', with_: with_));

/// As long as any that the app shows.
late String _refusal;

/// [what] is on the screen as a whole, and nothing covers it.
void _expectInSight(WidgetTester tester, Finder what, String where) {
  expect(what.hitTestable(), findsOneWidget, reason: '$where: $what');
  final screen = Offset.zero & (tester.view.physicalSize / tester.view.devicePixelRatio);
  final rect = tester.getRect(what);
  expect(rect.top >= screen.top && rect.bottom <= screen.bottom && rect.left >= 0 && rect.right <= screen.right, isTrue,
      reason: '$where: $what is at $rect');
}

void _expectSeenTogether(WidgetTester tester, String where) {
  for (final what in [_amount, _key('1'), _key('⌫'), saveButton]) {
    _expectInSight(tester, what, where);
  }
}

void main() {
  setUp(() {
    startServer();
    _serveRepeatAndRefuseSaves();
  });
  setUpAll(loadMyanmarFont);

  const wideAndLow = Size(800, 360);

  for (final size in const [Size(320, 568), Size(360, 640), Size(360, 740), Size(390, 844), wideAndLow]) {
    for (final language in ['en', 'my']) {
      for (final text in [1.0, 1.3, 2.0]) {
        final where = '${size.width.toInt()} x ${size.height.toInt()}, $language, text x$text';
        // Elsewhere everything scrolls.
        final together = size != wideAndLow && text < 2;
        // Nor with the repeat in three lines on the smallest phone.
        final besideRepeat = together && !(size.width == 320 && language == 'my' && text > 1);
        final l = AppLocalizations(Locale(language));

        testWidgets('$where: an entry of a repeat, typed over, and a save that failed', (tester) async {
          await openScreen(tester, EditTransactionScreen(transaction: _entry({'repeat_id': 'r1', 'description': 'Mohinga'})),
              size: size, locale: Locale(language), text: text);
          if (besideRepeat) {
            _expectSeenTogether(tester, where);
            _expectInSight(tester, _repeat, where);
          }

          await press(tester, '55');
          expect(amountShown(tester), '1,000,055');
          _expectInSight(tester, _amount, '$where, typing');

          await tester.ensureVisible(_split);
          await tester.pumpAndSettle();
          _expectInSight(tester, _split, where);
          _expectInSight(tester, saveButton, where);
          final split = tester.getRect(_split), save = tester.getRect(saveButton);
          expect(split.right, lessThan(save.left), reason: 'beside each other');
          expect(split.center.dy, closeTo(save.center.dy, 1));

          _refusal = l.saveMaybeStored;
          await tapSave(tester);
          // At twice the size it may take more than the screen: it scrolls.
          if (text < 2) _expectInSight(tester, find.text(_refusal), where);
          expect(find.text(_refusal).hitTestable(), findsOneWidget);
          _expectInSight(tester, find.text(l.tryAgain), where);
          expect(_repeat, findsNothing, reason: 'one line only: the failed save');
          await tester.ensureVisible(saveButton);
          await tester.pumpAndSettle();
          _expectInSight(tester, saveButton, where);

          await press(tester, '1');
          expect(find.text(l.tryAgain), findsNothing);
          expect(_repeat, findsOneWidget);
          for (final label in [l.accountPaidFrom, l.dateLabel, l.noteLabel]) {
            await tester.ensureVisible(find.widgetWithText(EntryCell, label));
          }
        });

        testWidgets('$where: an entry of the family, and what is missing', (tester) async {
          await openScreen(
            tester,
            EditTransactionScreen(
                transaction: _entry({'added_by': _byMe, 'for_whom': ['m1', 'm2'], 'amount': 123456789012, 'repeat_id': 'r1'})),
            size: size,
            locale: Locale(language),
            text: text,
            family: FakeFamily(),
            mode: BookMode.family,
          );
          expect(amountShown(tester), '123,456,789,012');
          if (besideRepeat) _expectSeenTogether(tester, where);
          for (final label in [l.accountPaidFrom, l.dateLabel, l.forWhomLabel, l.addedByLabel, l.noteLabel]) {
            await tester.ensureVisible(find.widgetWithText(EntryCell, label));
          }

          await tapOn(tester, find.text(l.inflow));
          for (var i = 0; i < 12; i++) {
            await tapOn(tester, _key('⌫'));
          }
          await tapSave(tester);
          _expectInSight(tester, find.text(l.validationAmountRequired), where);
        });

        testWidgets('$where: a member who left paid it; the names are whole', (tester) async {
          for (final name in ['Su Su', 'Ko Aung', 'Maximiliana Wintherbottom of the Riverside Family Homestead 1']) {
            for (final paid in [true, false]) {
              await openScreen(
                tester,
                EditTransactionScreen(
                    transaction: _entry({
                  'added_by': {'member_id': 'm3', 'display_name': name},
                  if (paid) 'paid_by_move_id': 'mv',
                })),
                size: size,
                locale: Locale(language),
                text: text,
                family: AdminFamily(name),
                mode: BookMode.family,
              );
              for (final key in [paid ? PaidByLine.lineKey : WalletLine.lineKey, const ValueKey('entry-added-by')]) {
                final cell = find.byKey(key);
                await tester.ensureVisible(cell);
                await tester.pumpAndSettle();
                final value = tester.widget<EntryCell>(cell).value;
                final shown = find.descendant(
                    of: cell, matching: find.byWidgetPredicate((w) => w is Text && w.semanticsLabel == value));
                expect(shown, findsOneWidget, reason: value);
                expect(tester.widget<Text>(shown).data!.replaceAll('\n', ' '), value);
                expect(tester.renderObject<RenderParagraph>(find.descendant(of: shown, matching: find.byType(RichText)))
                    .didExceedMaxLines, isFalse);
                final box = tester.getRect(cell), words = tester.getRect(shown);
                expect(words.top >= box.top && words.bottom <= box.bottom, isTrue, reason: '$value: $words in $box');
              }
              expect(tester.takeException(), isNull);
              // Without the longest name there is still room for all of it.
              if (together && size.height > 700 && name.length < 10) _expectSeenTogether(tester, where);
              await tester.ensureVisible(saveButton);
              await tester.pumpAndSettle();
              _expectInSight(tester, saveButton, where);
            }
          }
        });

        testWidgets('$where: an entry that is locked', (tester) async {
          final note = 'Meter bill of the flat and the shop, two months together ' * 2;
          await openScreen(
            tester,
            EditTransactionScreen(
                transaction: _entry(
                    {'added_by': _byMum, 'for_whom': ['m1', 'm2'], 'description': note.trim(), 'repeat_id': 'r1'})),
            size: size,
            locale: Locale(language),
            text: text,
            family: FakeFamily(),
            mode: BookMode.family,
          );
          _expectInSight(tester, _amount, where);
          for (final gone in [_key('1'), saveButton, _split, find.text(l.inflow), find.byKey(EntryFormPage.moreKey)]) {
            expect(gone, findsNothing);
          }
          // All of the note can be read, as it can't be opened.
          final shown = find.text(note.trim(), skipOffstage: false);
          expect(tester.widget<EntryCell>(find.widgetWithText(EntryCell, l.categoryLabel)).value,
              language == 'my' ? 'အစားအသောက် · နေ့လယ်စာ' : 'Food · Lunch');
          for (final what in [shown, _repeat, find.text(l.addedByName('Mum')), find.text(l.entryNotYoursReason)]) {
            await tester.scrollUntilVisible(what, 100, scrollable: find.byType(Scrollable).last);
            await tester.pumpAndSettle();
            expect(what, findsOneWidget);
          }
          expect(tester.renderObject<RenderBox>(find.text(l.entryNotYoursReason)).size.height, greaterThan(0));
          _expectInSight(tester, find.text(l.entryNotYoursReason), where);
        });
      }
    }
  }

  testWidgets('nothing scrolls on usual phones, and the details are in sight', (tester) async {
    for (final size in const [Size(360, 740), Size(390, 844)]) {
      await openScreen(tester, EditTransactionScreen(transaction: _entry()), size: size);
      final page = find.byType(EntryFormPage);
      expect(find.descendant(of: page, matching: find.byType(Scrollable)), findsNothing, reason: '$size');
      expect(find.text(en.noteLabel).hitTestable(), findsOneWidget, reason: '$size');
    }
  });
}
