import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/goal.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/goal_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/goals/goal_detail_screen.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/money.dart';
import 'package:provider/provider.dart';

class _Money extends TransactionProvider {
  _Money(this.available, this.currency);

  final double available;
  final Currency currency;

  @override
  Balance? get balance => Balance(
        currency: currency,
        balance: available,
        availableBalance: available,
        allocatedToGoals: 0,
        totalInflow: 0,
        totalOutflow: 0,
      );

  @override
  Future<void> fetchBalance({Currency? currency}) async {}
}

void main() {
  final l = AppLocalizations(const Locale('en'));

  /// What 25%, 50% and 100% put in the amount box (null: the button is off).
  Future<List<String?>> quick(
    WidgetTester tester, {
    required double target,
    required double held,
    required double available,
    Currency currency = Currency.mmk,
    bool withdraw = false,
  }) async {
    tester.view.physicalSize = const Size(390 * 3, 1400 * 3);
    tester.view.devicePixelRatio = 3;
    addTearDown(tester.view.reset);
    final now = DateTime.now();
    await tester.pumpWidget(MultiProvider(
      key: UniqueKey(),
      providers: [
        ChangeNotifierProvider(create: (_) => GoalProvider()),
        ChangeNotifierProvider<TransactionProvider>(create: (_) => _Money(available, currency)),
      ],
      child: MaterialApp(
        localizationsDelegates: const [AppLocalizations.delegate],
        supportedLocales: const [Locale('en'), Locale('my')],
        home: GoalDetailScreen(
          goal: Goal(
            id: 'g1',
            bookId: 'u1',
            name: 'Bike',
            targetAmount: target,
            currentAmount: held,
            goalType: GoalType.savings,
            status: GoalStatus.active,
            progressPercentage: 10,
            createdAt: now,
            updatedAt: now,
            currency: currency,
          ),
        ),
      ),
    ));
    await tester.pump();
    await tester.tap(find.text(l.manageFunds));
    await tester.pump();
    await tester.pump(const Duration(seconds: 1));
    if (withdraw) {
      await tester.tap(find.text(l.withdraw).first);
      await tester.pump();
    await tester.pump(const Duration(seconds: 1));
    }
    final texts = <String?>[];
    for (final label in ['25%', '50%', '100%']) {
      final button = find.widgetWithText(OutlinedButton, label);
      if (tester.widget<OutlinedButton>(button).onPressed == null) {
        texts.add(null);
        continue;
      }
      await tester.tap(button);
      await tester.pump();
      texts.add(tester.widget<TextField>(find.byType(TextField)).controller!.text);
    }
    return texts;
  }

  testWidgets('Add: shares of what the goal still needs, in whole kyat', (tester) async {
    expect(await quick(tester, target: 500000, held: 150000, available: 1587000), ['87500', '175000', '350000']);
  });

  testWidgets('Add: never more than the available money', (tester) async {
    expect(await quick(tester, target: 500000, held: 150000, available: 100000), ['87500', '100000', '100000']);
    expect(await quick(tester, target: 500000, held: 150000, available: 0), [null, null, null]);
    expect(await quick(tester, target: 500000, held: 150000, available: -5), [null, null, null]);
  });

  testWidgets('Add: at the currency\'s decimals', (tester) async {
    expect(await quick(tester, target: 100.10, held: 0.05, available: 5000, currency: Currency.usd),
        ['25.01', '50.02', '100.05']);
  });

  testWidgets('Withdraw: shares of what the goal holds', (tester) async {
    expect(await quick(tester, target: 500000, held: 150001, available: 10, withdraw: true),
        ['37500', '75000', '150001']);
  });

  testWidgets('an amount that can\'t be sent is said at the box, not behind the sheet', (tester) async {
    await quick(tester, target: 500000, held: 150000, available: 1000);
    final box = find.byType(TextField);
    Finder error(String text) => find.descendant(of: box, matching: find.text(text));
    Future<void> add() async {
      await tester.tap(find.widgetWithText(ElevatedButton, l.add));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));
    }

    await tester.enterText(box, '');
    await add();
    expect(error(l.validationAmountRequired), findsOneWidget);
    await tester.enterText(box, '0');
    await tester.pump(const Duration(milliseconds: 300));
    expect(error(l.validationAmountRequired), findsNothing, reason: 'typing clears it');
    await add();
    expect(error(l.pleaseEnterAValidAmount), findsOneWidget);
    expect(find.byType(SnackBar), findsNothing);
  });

  testWidgets('Edit goal: the goal\'s sign and whole kyat; errors at their boxes', (tester) async {
    await quick(tester, target: 500000, held: 150000, available: 1000);
    // Not pumpAndSettle: the goal's history never stops loading here.
    Future<void> settle() async {
      for (var i = 0; i < 5; i++) {
        await tester.pump(const Duration(milliseconds: 200));
      }
    }

    await tester.tap(find.text(l.dialogCancel));
    await settle();
    await tester.tap(find.byIcon(Icons.edit_rounded));
    await settle();
    final (name, amount) = (find.byType(TextField).first, find.byType(TextField).last);
    expect(find.descendant(of: amount, matching: find.text('Ks')), findsOneWidget);
    expect(tester.widget<TextField>(amount).controller!.text, '500000');

    await tester.enterText(name, ' ');
    await tester.enterText(amount, 'x');
    await tester.tap(find.widgetWithText(ElevatedButton, l.save));
    await settle();
    expect(find.descendant(of: name, matching: find.text(l.enterAGoalName)), findsOneWidget);
    expect(find.descendant(of: amount, matching: find.text(l.pleaseEnterAValidAmount)), findsOneWidget);
    expect(find.byType(SnackBar), findsNothing);
  });

  test('formatAmountWithin never rounds up, and keeps exact cents', () {
    expect(formatAmountWithin(1587000, Currency.mmk), '1587000');
    expect(formatAmountWithin(99.9, Currency.mmk), '99');
    expect(formatAmountWithin(0.29, Currency.usd), '0.29');
    expect(formatAmountWithin(12.5, Currency.usd), '12.50');
    expect(formatAmountWithin(12.999, Currency.usd), '12.99');
  });
}
