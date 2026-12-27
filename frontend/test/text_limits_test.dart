import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/text_limits.dart';
import 'package:frontend/widgets/entry_rows.dart';
import 'package:frontend/widgets/note_dialog.dart';

final _en = AppLocalizations(const Locale('en'));

/// A page with one button that opens the note dialog; answers what it gave.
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
    await tester.tap(find.text(_en.save));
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
    await tester.tap(find.text(_en.save));
    await tester.pumpAndSettle();
    expect(answers.single, '${'b' * 799}c');
  });

  testWidgets('blanks round the note go; Cancel answers nothing', (tester) async {
    var answers = await _openNote(tester, '  tea ');
    await tester.tap(find.text(_en.save));
    await tester.pumpAndSettle();
    expect(answers.single, 'tea');
    answers = await _openNote(tester, 'tea');
    await tester.tap(find.text(_en.dialogCancel));
    await tester.pumpAndSettle();
    expect(answers.single, isNull);
  });

  test('a row in Several entries and Split has the same limit', () {
    expect(EntryRow().noteLimit, noteMaxLength);
    expect(EntryRow(note: 'c' * 700).noteLimit, 700);
  });
}
