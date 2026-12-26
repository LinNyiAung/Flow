import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/widgets/convert_currency_dialog.dart';

void main() {
  final l = AppLocalizations(const Locale('en'));

  Future<List<({Currency currency, double rate})?>> open(WidgetTester tester) async {
    final answers = <({Currency currency, double rate})?>[];
    await tester.pumpWidget(MaterialApp(
      localizationsDelegates: const [AppLocalizations.delegate],
      home: Builder(
        builder: (context) => TextButton(
          onPressed: () async =>
              answers.add(await showConvertCurrencyDialog(context, from: Currency.mmk, amount: 42000)),
          child: const Text('open'),
        ),
      ),
    ));
    await tester.pumpAndSettle();
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    return answers;
  }

  /// The error under the field of type [T].
  Finder errorAt<T extends Widget>(String text) =>
      find.descendant(of: find.byWidgetPredicate((w) => w is T), matching: find.text(text));

  Future<void> convert(WidgetTester tester) async {
    await tester.tap(find.widgetWithText(FilledButton, l.convert));
    await tester.pumpAndSettle();
  }

  testWidgets('Convert says at the field what is missing, and stays open', (tester) async {
    final answers = await open(tester);
    await convert(tester);
    expect(errorAt<DropdownButtonFormField<Currency>>(l.convertCurrencyRequired), findsOneWidget);
    expect(errorAt<TextField>(l.convertRateRequired), findsOneWidget);
    expect(find.byType(SnackBar), findsNothing);

    await tester.tap(find.byType(DropdownButtonFormField<Currency>));
    await tester.pumpAndSettle();
    await tester.tap(find.textContaining(Currency.usd.name).last);
    await tester.pumpAndSettle();
    expect(find.text(l.convertCurrencyRequired), findsNothing, reason: 'answered');

    await tester.enterText(find.byType(TextField), '0');
    await convert(tester);
    expect(errorAt<TextField>(l.pleaseEnterValidExchangeRate), findsOneWidget);

    await tester.enterText(find.byType(TextField), '0.0005');
    await tester.pump();
    expect(find.textContaining(r'$21.00'), findsOneWidget, reason: 'the preview');
    await convert(tester);
    expect(answers, [(currency: Currency.usd, rate: 0.0005)]);
  });
}
