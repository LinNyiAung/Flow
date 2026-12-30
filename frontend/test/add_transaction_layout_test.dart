import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/screens/transactions/add_transaction_screen.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/widgets/entry_form.dart';

import 'support/entry_rows_support.dart';

/// The new entry screen on every size of phone: the amount, the keypad and
/// Save are seen together, and nothing overflows (an overflow fails a test by
/// itself).

final _amount = find.byKey(const ValueKey('amount-display'));
Finder _key(String label) => find.byKey(ValueKey('keypad-$label'));

void _expectSeenTogether(String where) {
  for (final what in [_amount, _key('1'), _key('⌫'), saveButton]) {
    expect(what.hitTestable(), findsOneWidget, reason: '$where: $what');
  }
}

void main() {
  setUp(startServer);
  setUpAll(loadMyanmarFont);

  const phones = [Size(320, 568), Size(360, 640), Size(360, 740), Size(390, 844)];
  const wideAndLow = Size(740, 360);

  for (final size in [...phones, wideAndLow]) {
    for (final language in ['en', 'my']) {
      for (final text in [1.0, 1.3, 2.0]) {
        final where = '${size.width.toInt()} x ${size.height.toInt()}, $language, text x$text';
        // Elsewhere everything scrolls.
        final together = size != wideAndLow && text < 2;

        testWidgets('$where: empty, missing, filled', (tester) async {
          final l = AppLocalizations(Locale(language));
          await openScreen(tester, const AddTransactionScreen(), size: size, locale: Locale(language), text: text);
          if (together) _expectSeenTogether(where);

          await tapSave(tester);
          expect(find.text(l.validationAmountRequired).hitTestable(), findsOneWidget);

          await press(tester, '123456789012');
          await chooseCategory(tester, language == 'my' ? 'နေ့လယ်စာ' : 'Lunch');
          expect(find.text(l.validationAmountRequired), findsNothing);
          expect(find.text(l.chooseCategoryFallback), findsNothing);
          expect(find.text('123,456,789,012'), findsOneWidget);
          if (together) _expectSeenTogether(where);
          for (final label in [l.accountPaidFrom, l.dateLabel, l.noteLabel, l.repeatLabel]) {
            await tester.ensureVisible(find.widgetWithText(EntryCell, label));
          }
        });

        testWidgets('$where: family, several, and a save that failed', (tester) async {
          final l = AppLocalizations(Locale(language));
          final sub = language == 'my' ? 'နေ့လယ်စာ' : 'Lunch';
          await openScreen(
            tester,
            const AddTransactionScreen(),
            size: size,
            locale: Locale(language),
            text: text,
            family: FakeFamily(),
            mode: BookMode.family,
          );
          await tester.ensureVisible(find.byKey(AddTransactionScreen.bookChipKey));
          await tester.pumpAndSettle();
          if (together) _expectSeenTogether(where);
          await press(tester, '4500');
          await chooseCategory(tester, sub);
          await addToList(tester);
          await press(tester, '3000');
          await chooseCategory(tester, sub);
          if (together) _expectSeenTogether(where);
          saveAnswers.add(lost);
          await tapSave(tester);
          expect(find.text(l.tryAgain).hitTestable(), findsOneWidget);
          // The font of the tests is twice as wide as the real one, and so is
          // the message: on the small phones it takes the room of the keypad.
          if (together && (size.height > 800 || size.width > 320 && text == 1)) _expectSeenTogether(where);
        });
      }
    }
  }

  testWidgets('nothing scrolls on usual phones, and the details are in sight', (tester) async {
    for (final size in const [Size(360, 640), Size(360, 740), Size(390, 844)]) {
      await openScreen(tester, const AddTransactionScreen(), size: size);
      final page = find.byType(EntryFormPage);
      expect(find.descendant(of: page, matching: find.byType(Scrollable)), findsNothing, reason: '$size');
      expect(find.text(en.repeatLabel).hitTestable(), findsOneWidget, reason: '$size');
    }
  });

  /// As a person who scrolls to it.
  Future<void> reach(WidgetTester tester, Finder what) async {
    if (what.hitTestable().evaluate().isEmpty) await tester.ensureVisible(what);
    await tester.pumpAndSettle();
    await tester.tap(what);
    await tester.pumpAndSettle();
  }

  // The last one is so low that the amount scrolls away.
  for (final (size, text, amountStays) in const [
    (Size(800, 360), 1.0, true),
    (Size(800, 360), 2.0, true),
    (Size(568, 320), 1.0, true),
    (Size(568, 320), 1.3, true),
    (Size(480, 250), 1.0, false),
  ]) {
    testWidgets('a low window, $size x$text: each Save says what is missing, and the amount is seen while typing',
        (tester) async {
      Finder said(String message) => find.text(message).hitTestable();
      Future<void> open() async {
        await openScreen(tester, const AddTransactionScreen(), size: size, text: text);
        // A status bar and a bar of the phone.
        tester.view.padding = FakeViewPadding(top: 24 * tester.view.devicePixelRatio, bottom: 16 * tester.view.devicePixelRatio);
        await tester.pumpAndSettle();
      }

      await open();
      for (var i = 0; i < 2; i++) {
        await reach(tester, saveButton);
        expect(said(en.validationAmountRequired), findsOneWidget, reason: 'Save ${i + 1}');
      }
      for (final key in ['3', '0', '000']) {
        await reach(tester, _key(key));
        if (amountStays) expect(_amount.hitTestable(), findsOneWidget, reason: key);
      }
      for (var i = 0; i < 2; i++) {
        await reach(tester, saveButton);
        expect(said(en.chooseCategoryFallback), findsOneWidget, reason: 'then Save ${i + 1}');
        if (amountStays) expect(_amount.hitTestable(), findsOneWidget);
      }
      expect(amountShown(tester), '30,000');
    });
  }

  testWidgets('a very low window: each tap on Add another says what is missing', (tester) async {
    await openScreen(tester, const AddTransactionScreen(), size: const Size(480, 200));
    for (var i = 0; i < 2; i++) {
      await reach(tester, find.byKey(AddTransactionScreen.addKey));
      expect(find.text(en.validationAmountRequired).hitTestable(), findsOneWidget, reason: 'tap ${i + 1}');
    }
  });

  testWidgets('a low window: with another entry in the form its tiles are in sight', (tester) async {
    await openScreen(tester, const AddTransactionScreen(), size: wideAndLow);
    final lunch = find.byKey(const ValueKey('category-tile-c-lunch'));
    Future<void> fill(String key) async {
      await reach(tester, _key(key));
      await reach(tester, lunch);
    }

    await fill('5');
    await reach(tester, find.byKey(AddTransactionScreen.addKey));
    expect(lunch.hitTestable(), findsOneWidget, reason: 'added');
    await fill('6');
    await reach(tester, _key('0'));
    expect(lunch.hitTestable(), findsNothing);
    await reach(tester, find.byKey(AddTransactionScreen.clearKey));
    expect(lunch.hitTestable(), findsOneWidget, reason: 'cleared');
    await tester.ensureVisible(saveButton);
    await tester.pumpAndSettle();
    expect(lunch.hitTestable(), findsNothing);
    await reach(tester, find.byKey(AddTransactionScreen.addedKey));
    await tapOn(tester, inPanel(find.text('Lunch')));
    expect(amountShown(tester), '5');
    expect(lunch.hitTestable(), findsOneWidget, reason: 'to be corrected');
  });

  testWidgets('a wide window that is high enough shows all of it', (tester) async {
    await openScreen(tester, const AddTransactionScreen(), size: const Size(1280, 800));
    _expectSeenTogether('1280 x 800');
    expect(find.text(en.repeatLabel).hitTestable(), findsOneWidget);
  });

  testWidgets('a message in a wide, low window comes into sight', (tester) async {
    await openScreen(tester, const AddTransactionScreen(), size: wideAndLow);
    await tapSave(tester);
    expect(find.text(en.validationAmountRequired).hitTestable(), findsOneWidget);
  });
}
