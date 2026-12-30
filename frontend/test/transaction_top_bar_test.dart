import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/recurring_transaction.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/models/voice_image_models.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/transactions/add_transaction_screen.dart';
import 'package:frontend/screens/transactions/edit_transaction_screen.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/widgets/app_bar_title.dart';
import 'package:frontend/widgets/entry_form.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _FakeTransactions extends TransactionProvider {
  final updates = <double>[];

  @override
  Future<bool> updateTransaction({
    required String transactionId,
    TransactionType? type,
    String? mainCategory,
    String? subCategory,
    String? categoryId,
    DateTime? date,
    String? description,
    double? amount,
    Currency? currency,
    BuildContext? context,
    List<String>? forWhom,
    String? accountId,
    BookMode? bookOverride,
  }) async {
    updates.add(amount ?? -1);
    return true;
  }
}

/// The server turns the edit down.
class _RejectingTransactions extends TransactionProvider {
  static const message = 'Amount exceeds the allowed limit';

  @override
  String? get writeError => message;

  @override
  Future<bool> updateTransaction({
    required String transactionId,
    TransactionType? type,
    String? mainCategory,
    String? subCategory,
    String? categoryId,
    DateTime? date,
    String? description,
    double? amount,
    Currency? currency,
    BuildContext? context,
    List<String>? forWhom,
    String? accountId,
    BookMode? bookOverride,
  }) async =>
      false;
}

/// The server takes its time: the save stays in flight until [finish].
class _SlowTransactions extends TransactionProvider {
  final pending = Completer<bool>();
  int calls = 0;
  void finish() => pending.complete(true);

  @override
  Future<bool> updateTransaction({
    required String transactionId,
    TransactionType? type,
    String? mainCategory,
    String? subCategory,
    String? categoryId,
    DateTime? date,
    String? description,
    double? amount,
    Currency? currency,
    BuildContext? context,
    List<String>? forWhom,
    String? accountId,
    BookMode? bookOverride,
  }) {
    calls++;
    return pending.future;
  }
}

/// The server turns the new entry down.
class _RejectingNewEntry extends TransactionProvider {
  static const message = 'Daily entry limit reached';

  @override
  String? get writeError => message;

  @override
  Future<bool> createTransaction({
    required TransactionType type,
    required String mainCategory,
    required String subCategory,
    String? categoryId,
    required DateTime date,
    String? description,
    required double amount,
    required Currency currency,
    BuildContext? context,
    TransactionRecurrence? recurrence,
    List<String>? forWhom,
    String? accountId,
    BookMode? bookOverride,
    String? saveKey,
  }) async =>
      false;
}

Transaction _lunch() {
  final d = DateTime(2026, 11, 10, 12);
  return Transaction(
    id: 't1',
    bookId: 'u1',
    type: TransactionType.outflow,
    mainCategory: 'Food & Daily Living',
    subCategory: 'Restaurants',
    date: d,
    amount: 12.5,
    currency: Currency.usd,
    createdAt: d,
    updatedAt: d,
  );
}

Future<void> _pump(
  WidgetTester tester,
  Widget Function(BuildContext) screen, {
  required Locale locale,
  required Size size,
  TransactionProvider? transactions,
  void Function(Object?)? onResult,
}) async {
  SharedPreferences.setMockInitialValues({});
  tester.view.physicalSize = size * 3;
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => AuthProvider()),
      ChangeNotifierProvider<TransactionProvider>(create: (_) => transactions ?? TransactionProvider()),
    ],
    child: MaterialApp(
      locale: locale,
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      supportedLocales: const [Locale('en'), Locale('my')],
      home: Builder(
        builder: (context) => Scaffold(
          body: Center(
            child: TextButton(
              onPressed: () async {
                final result = await Navigator.push(context, MaterialPageRoute(builder: screen));
                onResult?.call(result);
              },
              child: const Text('open'),
            ),
          ),
        ),
      ),
    ),
  ));
  await tester.pumpAndSettle();
  await tester.tap(find.text('open'));
  await tester.pumpAndSettle();
}

Finder _inBar(Finder f) => find.descendant(of: find.byType(AppBar), matching: f);

/// Everything in the bar is on screen and nothing overlaps the title.
void _expectBarFits(WidgetTester tester, String title, Finder firstAction, double width) {
  expect(tester.takeException(), isNull);
  final bar = tester.getRect(find.byType(AppBar));
  for (final f in [firstAction, _inBar(find.byType(IconButton)).first]) {
    final r = tester.getRect(f);
    expect(r.left, greaterThanOrEqualTo(0));
    expect(r.right, lessThanOrEqualTo(width));
    expect(r.bottom, lessThanOrEqualTo(bar.bottom));
  }
  final titleFinder = _inBar(find.byWidgetPredicate((w) => w is AppBarTitle && w.text == title));
  if (titleFinder.evaluate().isNotEmpty) {
    expect(tester.getRect(titleFinder).right, lessThanOrEqualTo(tester.getRect(firstAction).left));
  }
}

void main() {
  final my = AppLocalizations(const Locale('my'));
  final en = AppLocalizations(const Locale('en'));

  group('Edit transaction', () {
    testWidgets('delete is in the top bar, Save under the keypad; no Cancel button', (tester) async {
      final transactions = _FakeTransactions();
      Object? result;
      await _pump(
        tester,
        (_) => EditTransactionScreen(transaction: _lunch()),
        locale: const Locale('en'),
        size: const Size(390, 844),
        transactions: transactions,
        onResult: (r) => result = r,
      );

      expect(find.text(en.dialogCancel), findsNothing);
      expect(_inBar(find.byIcon(Icons.delete_outline_rounded)), findsOneWidget);
      final save = find.byKey(EntryFormPage.saveKey);
      expect(save.hitTestable(), findsOneWidget);
      expect(_inBar(save), findsNothing);

      await tester.tap(save);
      await tester.pumpAndSettle();
      // The amount was not touched: it is not sent.
      expect(transactions.updates, [-1]);
      expect(result, true);
    });

    Transaction entry(double amount, Currency currency) {
      final d = DateTime(2026, 11, 10, 12);
      return Transaction(
        id: 't1',
        bookId: 'u1',
        type: TransactionType.outflow,
        mainCategory: 'Food & Daily Living',
        subCategory: 'Restaurants',
        date: d,
        amount: amount,
        currency: currency,
        createdAt: d,
        updatedAt: d,
      );
    }

    testWidgets('editing only the note of a kyat entry with decimals sends no amount', (tester) async {
      final transactions = _FakeTransactions();
      await _pump(
        tester,
        (_) => EditTransactionScreen(transaction: entry(42153.7, Currency.mmk)),
        locale: const Locale('en'),
        size: const Size(390, 844),
        transactions: transactions,
      );
      expect(find.text('42,153.7'), findsWidgets);
      await tester.tap(find.byKey(EntryFormPage.saveKey));
      await tester.pumpAndSettle();
      expect(transactions.updates, [-1]);
    });

    testWidgets('a Ks0.40 entry pre-fills 0.4 and saves without retyping', (tester) async {
      final transactions = _FakeTransactions();
      await _pump(
        tester,
        (_) => EditTransactionScreen(transaction: entry(0.4, Currency.mmk)),
        locale: const Locale('en'),
        size: const Size(390, 844),
        transactions: transactions,
      );
      expect(find.text('0.4'), findsWidgets);
      await tester.tap(find.byKey(EntryFormPage.saveKey));
      await tester.pumpAndSettle();
      expect(transactions.updates, [-1]);
    });

    testWidgets('a USD 12.5 entry pre-fills 12.50', (tester) async {
      await _pump(
        tester,
        (_) => EditTransactionScreen(transaction: entry(12.5, Currency.usd)),
        locale: const Locale('en'),
        size: const Size(390, 844),
        transactions: _FakeTransactions(),
      );
      expect(find.text('12.50'), findsWidgets);
    });

    testWidgets('backspace on a kyat amount with decimals leaves no dot behind', (tester) async {
      final transactions = _FakeTransactions();
      await _pump(
        tester,
        (_) => EditTransactionScreen(transaction: entry(42153.7, Currency.mmk)),
        locale: const Locale('en'),
        size: const Size(390, 2000),
        transactions: transactions,
      );
      await tester.ensureVisible(find.byIcon(Icons.backspace_rounded));
      await tester.tap(find.byIcon(Icons.backspace_rounded));
      await tester.pump();
      expect(find.text('42,153'), findsWidgets);
      expect(find.text('42,153.'), findsNothing);
      await tester.tap(find.byKey(EntryFormPage.saveKey));
      await tester.pumpAndSettle();
      expect(transactions.updates, [42153]);
    });

    testWidgets('a changed amount is sent', (tester) async {
      final transactions = _FakeTransactions();
      await _pump(
        tester,
        (_) => EditTransactionScreen(transaction: entry(12.5, Currency.usd)),
        locale: const Locale('en'),
        size: const Size(390, 2000),
        transactions: transactions,
      );
      await tester.ensureVisible(find.byIcon(Icons.backspace_rounded));
      await tester.tap(find.byIcon(Icons.backspace_rounded));
      await tester.pump();
      await tester.ensureVisible(find.text('7'));
      await tester.tap(find.text('7'));
      await tester.pump();
      await tester.tap(find.byKey(EntryFormPage.saveKey));
      await tester.pumpAndSettle();
      expect(transactions.updates, [12.57]);
    });

    testWidgets('a rejected save says so above the keypad, and offers to try again', (tester) async {
      Object? result = 'not popped';
      await _pump(
        tester,
        (_) => EditTransactionScreen(transaction: _lunch()),
        locale: const Locale('en'),
        size: const Size(390, 600),
        transactions: _RejectingTransactions(),
        onResult: (r) => result = r,
      );

      await tester.tap(find.byKey(EntryFormPage.saveKey));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));

      // On screen, where the user is looking.
      final says = find.text(_RejectingTransactions.message);
      expect(says.hitTestable(), findsOneWidget);
      expect(tester.getRect(says).bottom,
          lessThanOrEqualTo(tester.getRect(find.byKey(const ValueKey('keypad-1'))).top));
      expect(find.text(en.tryAgain).hitTestable(), findsOneWidget);
      expect(find.byType(SnackBar), findsNothing);
      // Still on the edit screen; Save works again.
      expect(result, 'not popped');
      expect(find.byKey(EntryFormPage.saveKey).hitTestable(), findsOneWidget);
    });

    testWidgets('while saving, delete is disabled and Save does not send twice', (tester) async {
      final transactions = _SlowTransactions();
      await _pump(
        tester,
        (_) => EditTransactionScreen(transaction: _lunch()),
        locale: const Locale('en'),
        size: const Size(390, 844),
        transactions: transactions,
      );
      final delete = find.ancestor(
          of: _inBar(find.byIcon(Icons.delete_outline_rounded)), matching: find.byType(IconButton));
      expect(tester.widget<IconButton>(delete).onPressed, isNotNull);

      await tester.tap(find.byKey(EntryFormPage.saveKey));
      await tester.pump();
      expect(transactions.calls, 1);
      expect(tester.widget<IconButton>(delete).onPressed, isNull);

      // Tapping delete does nothing: no delete sheet.
      await tester.tap(delete, warnIfMissed: false);
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.text(en.deleteConfirmMessage), findsNothing);

      // Nor does tapping Save again.
      await tester.tap(find.byKey(EntryFormPage.saveKey), warnIfMissed: false);
      await tester.pump();
      expect(transactions.calls, 1);

      transactions.finish();
      await tester.pumpAndSettle();
    });

    testWidgets('Myanmar 360: title and delete fit the bar, Save the page', (tester) async {
      await _pump(
        tester,
        (_) => EditTransactionScreen(transaction: _lunch()),
        locale: const Locale('my'),
        size: const Size(360, 780),
      );
      _expectBarFits(tester, my.editTransactionTitle, _inBar(find.byIcon(Icons.delete_outline_rounded)), 360);
      final save = tester.getRect(find.byKey(EntryFormPage.saveKey));
      expect(save.right, lessThanOrEqualTo(360));
    });
  });

  group('New entry', () {
    testWidgets('a rejected save says so above the keypad, and offers to try again', (tester) async {
      Object? result = 'not popped';
      await _pump(
        tester,
        (_) => AddTransactionScreen(
          categoriesLoader: (_) async => [
            Category(mainCategory: 'Food & Daily Living', subCategories: ['Restaurants']),
          ],
        ),
        locale: const Locale('en'),
        size: const Size(390, 600),
        transactions: _RejectingNewEntry(),
        onResult: (r) => result = r,
      );

      await tester.tap(find.byKey(const ValueKey('category-tile-Restaurants')));
      await tester.pump();
      for (final key in ['1', '2']) {
        await tester.ensureVisible(find.byKey(ValueKey('keypad-$key')));
        await tester.tap(find.byKey(ValueKey('keypad-$key')));
        await tester.pump();
      }
      final save = find.byKey(EntryFormPage.saveKey);
      await tester.tap(save);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));

      // On screen, where the user is looking.
      final says = find.text(_RejectingNewEntry.message);
      expect(says.hitTestable(), findsOneWidget);
      expect(tester.getRect(says).bottom,
          lessThanOrEqualTo(tester.getRect(find.byKey(const ValueKey('keypad-1'))).top));
      expect(find.text(en.tryAgain).hitTestable(), findsOneWidget);
      expect(find.byType(SnackBar), findsNothing);
      expect(result, 'not popped');
      expect(save.hitTestable(), findsOneWidget);
    });

    testWidgets('backspace on a kyat draft with decimals leaves no dot behind', (tester) async {
      await _pump(
        tester,
        (_) => AddTransactionScreen(
          draft: ExtractedTransactionData(
            type: TransactionType.outflow,
            mainCategory: 'Food & Daily Living',
            subCategory: 'Restaurants',
            date: DateTime(2026, 11, 10),
            amount: 42153.7,
            currency: Currency.mmk,
            confidence: 0.9,
          ),
          categoriesLoader: (_) async => [
            Category(mainCategory: 'Food & Daily Living', subCategories: ['Restaurants']),
          ],
        ),
        locale: const Locale('en'),
        size: const Size(390, 2000),
      );
      await tester.ensureVisible(find.byKey(const ValueKey('keypad-⌫')));
      await tester.tap(find.byKey(const ValueKey('keypad-⌫')));
      await tester.pump();
      expect(find.text('42,153'), findsWidgets);
      expect(find.text('42,153.'), findsNothing);
    });

    for (final locale in const [Locale('my'), Locale('en')]) {
      testWidgets('${locale.languageCode} 360: the title never runs under the mic; X stays, and Save is in the page', (tester) async {
        final l = AppLocalizations(locale);
        await _pump(tester, (_) => AddTransactionScreen(), locale: locale, size: const Size(360, 780));
        _expectBarFits(tester, l.addTransactionTitle, _inBar(find.byIcon(Icons.mic_rounded)), 360);
        expect(_inBar(find.byIcon(Icons.close_rounded)), findsOneWidget);
        final save = tester.getRect(find.byKey(EntryFormPage.saveKey));
        expect(save.right, lessThanOrEqualTo(360));
      });
    }
  });
}
