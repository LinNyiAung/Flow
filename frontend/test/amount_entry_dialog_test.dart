import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/widgets/amount_entry_dialog.dart';

/// The amount asked for where Ko Toe Pwar could not read one.
void main() {
  final en = AppLocalizations(const Locale('en'));

  /// What the dialog answers to [typed]; 'open' while it stays.
  Future<Object?> answerTo(WidgetTester tester, String typed) async {
    Object? answer = 'open';
    await tester.pumpWidget(MaterialApp(
      localizationsDelegates: const [AppLocalizations.delegate],
      home: Builder(
        builder: (context) => TextButton(
          onPressed: () async => answer = await showAmountEntryDialog(context, currency: Currency.mmk),
          child: const Text('ask'),
        ),
      ),
    ));
    await tester.pumpAndSettle();
    await tester.tap(find.text('ask'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), typed);
    await tester.tap(find.text(en.save));
    await tester.pumpAndSettle();
    return answer;
  }

  testWidgets('Myanmar digits are digits, in the middle of a number too', (tester) async {
    expect(await answerTo(tester, '1၅၀0'), 1500);
  });

  testWidgets('a sign is not dropped: -500 is no amount', (tester) async {
    expect(await answerTo(tester, '-500'), 'open');
    expect(find.text('-500'), findsOneWidget);
    expect(find.text(en.validationAmountInvalid), findsOneWidget);
  });
}
