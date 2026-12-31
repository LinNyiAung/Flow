import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/widgets/note_dialog.dart';

import 'support/panel_support.dart';

final _en = AppLocalizations(const Locale('en'));

/// A page with one button that opens the note panel; answers what it gave.
Future<List<String?>> _openNote(WidgetTester tester, String note) async {
  final answers = <String?>[];
  await tester.pumpWidget(MaterialApp(
    localizationsDelegates: const [
      AppLocalizations.delegate,
      GlobalMaterialLocalizations.delegate,
      GlobalWidgetsLocalizations.delegate,
      GlobalCupertinoLocalizations.delegate,
    ],
    supportedLocales: const [Locale('en'), Locale('my')],
    home: Builder(
      builder: (context) => TextButton(
        onPressed: () async => answers.add(await showNoteDialog(context, note)),
        child: const Text('open'),
      ),
    ),
  ));
  await tester.pumpAndSettle();
  await tester.tap(find.text('open'));
  await tester.pumpAndSettle();
  return answers;
}

String _typed(WidgetTester tester) => tester.widget<TextField>(find.byType(TextField)).controller!.text;

void main() {
  testWidgets('a note stops at 500 letters, and counts them only near the end', (tester) async {
    final answers = await _openNote(tester, '');
    await tester.enterText(find.byType(TextField), 'a' * 449);
    await tester.pump();
    expect(find.textContaining('/500'), findsNothing);
    await tester.enterText(find.byType(TextField), 'a' * 450);
    await tester.pump();
    expect(find.text('450/500'), findsOneWidget);
    await tester.enterText(find.byType(TextField), 'a' * 600);
    await tester.pump();
    expect(find.text('500/500'), findsOneWidget);
    await tester.tap(find.text(_en.doneLabel));
    await tester.pumpAndSettle();
    expect(answers.single, 'a' * 500);
  });

  testWidgets('a Myanmar letter with its marks counts as one, and 500 of them fit on the server', (tester) async {
    await _openNote(tester, '');
    const letter = '\u1000\u103c\u102d\u102f'; // four characters
    await tester.enterText(find.byType(TextField), letter * 510);
    await tester.pump();
    expect(_typed(tester), letter * 500);
    expect(_typed(tester).runes.length, 2000);
  });

  testWidgets('typing in an older, longer note does not cut it', (tester) async {
    final old = 'b' * 800;
    final answers = await _openNote(tester, old);
    await tester.enterText(find.byType(TextField), '${'b' * 799}c');
    await tester.pump();
    await tester.tap(find.text(_en.doneLabel));
    await tester.pumpAndSettle();
    expect(answers.single, '${'b' * 799}c');
  });

  testWidgets('blanks round the note go; one that was not changed answers nothing', (tester) async {
    var answers = await _openNote(tester, 'tea');
    await tester.enterText(find.byType(TextField), '  green tea ');
    await tester.tap(find.text(_en.doneLabel));
    await tester.pumpAndSettle();
    expect(answers.single, 'green tea');
    answers = await _openNote(tester, 'tea');
    await tester.tap(find.text(_en.doneLabel));
    await tester.pumpAndSettle();
    expect(answers.single, isNull);
  });

  testWidgets('what was typed is kept however the panel is closed', (tester) async {
    final ways = <String, Future<void> Function()>{
      'the close button': () => tester.tap(find.byTooltip(_en.close)),
      'a tap beside it': () => tester.tapAt(const Offset(20, 20)),
      'a swipe down': () => tester.fling(find.text(_en.noteLabel), const Offset(0, 300), 1500),
      'back': () => tester.binding.handlePopRoute(),
    };
    for (final MapEntry(key: way, value: close) in ways.entries) {
      final answers = await _openNote(tester, 'tea');
      await tester.enterText(find.byType(TextField), 'coffee');
      await close();
      await tester.pumpAndSettle();
      expect(answers, ['coffee'], reason: way);
      expect(find.byType(TextField), findsNothing, reason: way);
    }
  });

  testWidgets('the panel is titled Note, with the field and Done above the keyboard', (tester) async {
    smallPhone(tester, keyboard: 280);
    await _openNote(tester, '');
    expect(find.text(_en.noteLabel), findsOneWidget);
    expect(find.text(_en.addNoteHint), findsOneWidget);
    expect(tester.widget<EditableText>(find.byType(EditableText)).focusNode.hasFocus, isTrue);
    expect(tester.getRect(find.byType(TextField)).bottom, lessThanOrEqualTo(568 - 280));
    await tester.ensureVisible(find.text(_en.doneLabel));
    await tester.pumpAndSettle();
    expect(tester.getRect(find.byType(FilledButton)).bottom, lessThanOrEqualTo(568 - 280));
    expect(tester.takeException(), isNull);
  });
}
