import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/screens/home/home_screen.dart';
import 'package:frontend/screens/repeats/repeat_screen.dart';
import 'package:frontend/screens/repeats/repeats_screen.dart';
import 'package:frontend/widgets/entry_form.dart';
import 'package:frontend/widgets/recurrence_settings.dart';

import '../support/accounts.dart';
import '../support/harness.dart';
import 'transaction_flows.dart';

void recurringFlows() {
  group('04 Recurring', () {
    e2eTest('recurring: add transaction with Repeat monthly + preview', (t) async {
      await login(plus);
      await openAddTransaction();
      await typeAmount('45');
      await pickTile();
      final note = 'e2e recurring ${DateTime.now().millisecondsSinceEpoch}';
      await addNote(note);
      step('repeat → sheet');
      final repeat = find.widgetWithText(EntryCell, L.repeatLabel);
      await tap(repeat);
      await waitFor(find.byType(RecurrenceSettings));
      step('choose monthly');
      await tap(find.descendant(of: find.byType(RecurrenceSettings), matching: find.text(L.monthly)));
      await settle(1500);
      check(hasText(L.dayOfMonth), 'Monthly recurrence: no day-of-month selector');
      await scrollTo(find.text(L.next5Occurrences),
          scrollable: find.descendant(of: find.byType(BottomSheet), matching: find.byType(Scrollable)).first);
      final preview = find.byKey(const ValueKey('repeat-next-dates'));
      final gotPreview = await waitFor(preview, timeout: const Duration(seconds: 10), orNull: true);
      check(gotPreview, 'Recurrence preview did not list upcoming occurrences');
      if (gotPreview) {
        final dates = T.widget<Text>(preview).data!.split(', ');
        check(dates.length == 5, 'Recurrence preview shows ${dates.length} dates instead of 5');
      }
      step('done');
      await tap(find.descendant(of: find.byType(BottomSheet), matching: find.text(L.doneLabel)));
      check(find.descendant(of: repeat, matching: find.text(L.monthly)).evaluate().isNotEmpty,
          'Repeat does not say Monthly');
      await saveAdd();
      await expectSoon(find.byType(HomeScreen), 'Saving a recurring transaction did not return to Home');
      final api = (await apiTransactions(plus, limit: 30)).where((x) => x['description'] == note).toList();
      // The entry starts a repeat with its own id, and links to it.
      final id = api.isEmpty ? null : api.first['id'];
      check(api.length == 1 && id != null && api.first['repeat_id'] == id,
          'Recurring entry does not link the repeat it started (repeat_id == id): ${api.map((x) => x['repeat_id'])}');
      final repeats = ((await apiGet(await apiToken(plus), '/api/repeats')) as Map)['items'] as List;
      final made = repeats.where((r) => r['id'] == id).toList();
      check(made.length == 1 && made.first['schedule']?['frequency'] == 'monthly' && made.first['status'] == 'active',
          'GET /api/repeats does not list the new monthly repeat $id: ${made.map((r) => r['schedule'])}');
    });

    e2eTest('recurring: open + close repeat sheet quickly (preview race)', (t) async {
      await login(plus);
      await openAddTransaction();
      for (var i = 0; i < 3; i++) {
        step('open repeat sheet #$i and close immediately');
        final repeat = find.widgetWithText(EntryCell, L.repeatLabel);
        Future<void> choose(String how) =>
            tap(find.descendant(of: find.byType(RecurrenceSettings), matching: find.text(how)), settleMs: 50);
        await tap(repeat, settleMs: 50);
        await waitFor(find.byType(RecurrenceSettings));
        await choose(L.monthly);
        await tap(find.descendant(of: find.byType(BottomSheet), matching: find.text(L.doneLabel)), visible: false, settleMs: 200);
        // turn it off again
        await tap(repeat, settleMs: 200);
        await waitFor(find.byType(RecurrenceSettings));
        await choose(L.offLabel);
        await tap(find.descendant(of: find.byType(BottomSheet), matching: find.text(L.doneLabel)), settleMs: 200);
      }
      await settle(2500);
      await back();
    });

    e2eTest('recurring: change the seeded monthly rent repeat to weekly', (t) async {
      await login(plus);
      await openTransactionsList();
      step('open Repeats from the entries app bar');
      await tap(find.byKey(const ValueKey('entries-repeats')));
      await waitFor(find.byType(RepeatsScreen));
      await settle(1500);
      step('find rent');
      final rent = find.text('Apartment rent');
      final found = await scrollTo(rent, maxSwipes: 10);
      if (!found) {
        appBug('Seeded rent repeat (Apartment rent) not found in Repeats');
        return;
      }
      check(hasTextContaining('Monthly on the'), 'Repeats list: the rent row does not show its monthly schedule');
      await tap(rent.first);
      await waitFor(find.byType(RepeatScreen));
      await settle(1500);
      check(hasTextContaining('Monthly on the'), 'Repeat screen: the schedule row does not show the monthly schedule');
      step('open the schedule sheet');
      await scrollTo(find.byKey(const ValueKey('repeat-schedule')));
      await tap(find.byKey(const ValueKey('repeat-schedule')));
      await waitFor(find.byType(RecurrenceSettings));
      await tap(find.descendant(of: find.byType(RecurrenceSettings), matching: find.text(L.weekly)));
      await settle(1500);
      check(hasText(L.repeatOn), 'Weekly recurrence: no weekday selector');
      await tap(find.descendant(of: find.byType(BottomSheet), matching: find.text(L.doneLabel)));
      check(hasTextContaining('Every '), 'Repeat screen: the schedule row not updated after choosing weekly');
      step('save');
      await tap(find.byKey(const ValueKey('repeat-save')));
      await expectSoon(find.text(L.repeatUpdated), 'Saving the rent repeat did not say it was updated');
      final repeats = ((await apiGet(await apiToken(plus), '/api/repeats')) as Map)['items'] as List;
      final id = repeats.firstWhere((r) => r['description'] == 'Apartment rent', orElse: () => null)?['id'];
      final saved = id == null ? null : await apiGet(await apiToken(plus), '/api/repeats/$id');
      check(saved is Map && saved['schedule']?['frequency'] == 'weekly',
          'Rent repeat not saved as weekly: ${saved is Map ? saved['schedule'] : saved}');
    });
  });
}
