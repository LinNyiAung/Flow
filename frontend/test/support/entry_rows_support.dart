import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/widgets/entry_sheet.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/budget_provider.dart';
import 'package:frontend/providers/chat_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/goal_provider.dart';
import 'package:frontend/providers/insight_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/transactions/add_transaction_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/amount_typing.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/widgets/app_bar_save_button.dart';
import 'package:frontend/widgets/entry_form.dart';
import 'package:frontend/widgets/entry_rows.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// A stub server and small helpers for the pages that save several entries at
/// once: the new entry form, voice, photo and Split.

final en = AppLocalizations(const Locale('en'));
final my = AppLocalizations(const Locale('my'));

http.Response jsonAnswer(Object? body, [int status = 200]) =>
    http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json; charset=utf-8'});

http.Response refusal(int status, String code) => jsonAnswer({
      'detail': {'code': code, 'message': 'server says $code'}
    }, status);

/// Every request, in order.
final List<http.Request> requests = [];

/// The next saves' answers, in order; then every save is stored. One that
/// throws is a save whose answer was lost.
final List<http.Response Function()> saveAnswers = [];

http.Response lost() => throw const SocketException('gone');

List<Map<String, dynamic>> accounts = [];
bool categoriesFail = false;

const _at = '2026-11-10T12:00:00Z';

Map<String, dynamic> account(String id, String name, String currency) => {
      'id': id,
      'name': name,
      'kind': 'cash',
      'currency': currency,
      'opening_balance': 0,
      'balance': 100000,
      'position': accounts.length,
      'archived': false,
    };

Map<String, dynamic> entryJson(String id, {Map<String, dynamic> with_ = const {}}) => {
      'id': id,
      'book_id': 'u1',
      'type': 'outflow',
      'main_category': 'Food',
      'sub_category': 'Lunch',
      'category_id': 'c-lunch',
      'description': null,
      'date': _at,
      'amount': 10000,
      'currency': 'mmk',
      'created_at': _at,
      'updated_at': _at,
      ...with_,
    };

/// The saves among [requests]: batches and splits.
List<http.Request> get saves => [
      for (final r in requests)
        if (r.method == 'POST' && (r.url.path == '/api/transactions/batch-create' || r.url.path.endsWith('/split'))) r
    ];

Map<String, dynamic> bodyOf(http.Request r) => jsonDecode(r.body) as Map<String, dynamic>;

String? keyOf(http.Request r) => r.headers['Idempotency-Key'];

Future<http.Response> _serve(http.Request request) async {
  requests.add(request);
  final path = request.url.path;
  final split = path.endsWith('/split');
  if (request.method == 'POST' && (split || path == '/api/transactions/batch-create')) {
    if (saveAnswers.isNotEmpty) return saveAnswers.removeAt(0)();
    final sent = bodyOf(request)[split ? 'parts' : 'transactions'] as List;
    return jsonAnswer({
      'transactions': [
        for (final (i, one) in sent.indexed) entryJson('new$i', with_: {'amount': (one as Map)['amount']}),
      ],
      'moves': [],
    });
  }
  if (path == '/api/accounts') {
    return jsonAnswer({'accounts': accounts, 'last_used': {}, 'family_wallet': null});
  }
  if (path.startsWith('/api/categories/')) {
    if (categoriesFail) return jsonAnswer({'detail': 'down'}, 500);
    final spent = path.endsWith('outflow');
    return jsonAnswer([
      if (spent)
        {
          'id': 'm-food',
          'main_category': 'Food',
          'name_my': 'အစားအသောက်',
          'sub_categories': ['Lunch', 'Groceries'],
          'subs': [
            {'id': 'c-lunch', 'name': 'Lunch', 'name_my': 'နေ့လယ်စာ'},
            {'id': 'c-groc', 'name': 'Groceries', 'name_my': 'ဟင်းသီးဟင်းရွက်နှင့် အိမ်သုံးကုန်'},
          ],
        }
      else
        {
          'id': 'm-work',
          'main_category': 'Work',
          'sub_categories': ['Salary'],
          'subs': [
            {'id': 'c-sal', 'name': 'Salary'},
          ],
        },
    ]);
  }
  if (path == '/api/dashboard/balance') {
    final one = {'currency': 'mmk', 'balance': 1, 'available_balance': 1};
    return jsonAnswer(request.url.queryParameters.containsKey('currency') ? one : {'balances': {'mmk': one}});
  }
  if (path == '/api/transactions' && request.method == 'GET') return jsonAnswer([]);
  return jsonAnswer({});
}

/// Call in `setUp`.
void startServer() {
  SharedPreferences.setMockInitialValues({'access_token': 't'});
  requests.clear();
  saveAnswers.clear();
  categoriesFail = false;
  accounts = [];
  accounts.add(account('a1', 'Cash', 'mmk'));
  accounts.add(account('a2', 'KBZPay', 'mmk'));
  accounts.add(account('a3', 'Dollars', 'usd'));
  ApiService.httpClientOverride = MockClient(_serve);
  addTearDown(() => ApiService.httpClientOverride = null);
}

/// What the server of [startSaveOnceServer] stored: the amount of each entry.
final List<double> stored = [];

/// So many of its next saves are stored, and their answers lost.
int losesAnswers = 0;

/// Its accounts can't be read.
bool accountsFail = false;

/// Call after [startServer]: new entries are stored by the server's own rule. A
/// key belongs to the first request that comes with it; the same one again is
/// answered as stored, another one is refused (409).
void startSaveOnceServer() {
  stored.clear();
  losesAnswers = 0;
  accountsFail = false;
  final byKey = <String, String>{};
  ApiService.httpClientOverride = MockClient((request) async {
    final path = request.url.path;
    if (path == '/api/accounts' && accountsFail) {
      requests.add(request);
      throw const SocketException('down');
    }
    final together = path == '/api/transactions/batch-create';
    if (request.method != 'POST' || !(together || path == '/api/transactions')) return _serve(request);
    requests.add(request);
    final sent = '$path ${request.headers['X-Book']} ${request.body}';
    final body = bodyOf(request);
    final amounts = [
      for (final one in together ? [...body['transactions'] as List, ...body['moves'] as List] : [body])
        ((one as Map)['amount'] as num).toDouble(),
    ];
    final first = byKey.putIfAbsent(keyOf(request)!, () {
      stored.addAll(amounts);
      return sent;
    });
    if (first != sent) return refusal(409, 'already_saved');
    if (losesAnswers > 0) {
      losesAnswers--;
      throw const SocketException('gone');
    }
    final answer = [for (final (i, amount) in amounts.indexed) entryJson('new$i', with_: {'amount': amount})];
    return jsonAnswer(together ? {'transactions': answer, 'moves': []} : answer.single);
  });
}

class _Auth extends AuthProvider {
  _Auth(this.currency);
  final Currency currency;
  @override
  Currency get defaultCurrency => currency;
}

class _Notifications extends NotificationProvider {
  @override
  Future<void> fetchUnreadCount() async {}
}

class FakeFamily extends FamilyProvider {
  FakeFamily({bool readOnly = false, Currency? currency}) {
    become(readOnly: readOnly, currency: currency);
  }

  /// What the server says of it changes.
  void become({required bool readOnly, Currency? currency}) {
    debugApply(FamilyOverview(
      family: Family(id: 'f', name: 'Aung family', readOnly: readOnly, currency: currency),
      myMemberId: 'm1',
      myRole: 'member',
      members: const [
        FamilyMember(id: 'm1', displayName: 'Dad', kind: 'account', role: 'member', isMe: true),
        FamilyMember(id: 'm2', displayName: 'Mum', kind: 'account', role: 'owner'),
      ],
    ));
  }
  @override
  Future<void> refresh() async {}
}

/// A family where the person is an admin, and [former] has left it.
class AdminFamily extends FamilyProvider {
  AdminFamily([String former = 'Su Su']) {
    debugApply(FamilyOverview(
      family: const Family(id: 'f', name: 'Aung family'),
      myMemberId: 'm1',
      myRole: 'admin',
      members: [
        const FamilyMember(id: 'm1', displayName: 'Dad', kind: 'account', role: 'admin', isMe: true),
        const FamilyMember(id: 'm2', displayName: 'Mum', kind: 'account', role: 'owner'),
        FamilyMember(id: 'm3', displayName: former, kind: 'account', role: 'member', status: 'former'),
      ],
    ));
  }
  @override
  Future<void> refresh() async {}
}

/// What the screen answered when it closed; [notClosed] while it is open.
Object? closedWith = notClosed;
const notClosed = 'not closed';

/// Home's list, for tests that look at what it got.
late TransactionProvider entries;

/// Opens [screen] from a page with an "open" button.
Future<void> openScreen(
  WidgetTester tester,
  Widget screen, {
  Currency currency = Currency.mmk,
  Locale locale = const Locale('en'),
  Size size = const Size(390, 844),
  double text = 1,
  FamilyProvider? family,
  BookMode mode = BookMode.personal,
  ThemeData? theme,
}) async {
  tester.view.physicalSize = size * 3;
  tester.view.devicePixelRatio = 3;
  tester.platformDispatcher.textScaleFactorTestValue = text;
  addTearDown(tester.view.reset);
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  final books = BookModeProvider();
  await books.setMode(mode);
  addTearDown(() => books.setMode(BookMode.personal));
  entries = TransactionProvider();
  closedWith = notClosed;
  await tester.pumpWidget(MultiProvider(
    key: UniqueKey(),
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => _Auth(currency)),
      ChangeNotifierProvider<TransactionProvider>.value(value: entries),
      ChangeNotifierProvider<AccountProvider>(create: (_) => AccountProvider()),
      ChangeNotifierProvider<NotificationProvider>(create: (_) => _Notifications()),
      ChangeNotifierProvider<PlanProvider>(create: (_) => PlanProvider()),
      ChangeNotifierProvider<BudgetProvider>(create: (_) => BudgetProvider()),
      ChangeNotifierProvider<GoalProvider>(create: (_) => GoalProvider()),
      ChangeNotifierProvider<InsightProvider>(create: (_) => InsightProvider()),
      ChangeNotifierProvider<ChatProvider>(create: (_) => ChatProvider()),
      ChangeNotifierProvider<BookModeProvider>.value(value: books),
      if (family != null) ChangeNotifierProvider<FamilyProvider>.value(value: family),
    ],
    child: MaterialApp(
      theme: theme,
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
                closedWith = await Navigator.push<Object?>(context, MaterialPageRoute(builder: (_) => screen));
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

/// A part of the Split page: its amount, category, note and the button that
/// takes it away.
Finder amountOf(int row) => find.byKey(EntryRowCard.amountKey(row));
Finder categoryOf(int row) => find.byKey(EntryRowCard.categoryKey(row));
Finder noteOf(int row) => find.byKey(EntryRowCard.noteKey(row));
Finder removeOf(int row) => find.byKey(EntryRowCard.removeKey(row));

/// Chooses [row] and types [amount] on the keypad in place of what it has.
/// Grouping commas are not typed.
Future<void> typeAmountOf(WidgetTester tester, int row, String amount) async {
  await tapOn(tester, amountOf(row));
  // Where everything scrolls, a key may be out of sight.
  Future<void> key(String label) async {
    final what = find.byKey(ValueKey('keypad-$label'));
    await tester.ensureVisible(what);
    await tester.pump();
    await tester.tap(what);
    await tester.pump();
  }

  // As many as an amount can have, and its dot.
  for (var i = 0; i < 13; i++) {
    await key(deleteKey);
  }
  for (final label in amount.replaceAll(',', '').split('')) {
    await key(label);
  }
  await tester.pumpAndSettle();
}

/// Writes the note of [row] in its panel.
Future<void> setNote(WidgetTester tester, int row, String note) async {
  await tapOn(tester, noteOf(row));
  await tester.enterText(inPanel(find.byType(TextField)), note);
  await tapOn(tester, inPanel(find.text(en.doneLabel)));
}

/// Picks [sub] under [main] for [row], as they read on the screen.
Future<void> pick(WidgetTester tester, int row, String main, String sub) async {
  await tapOn(tester, categoryOf(row));
  expect(inPanel(find.text(main)), findsWidgets);
  await tapOn(tester, find.widgetWithText(SheetChip, sub));
}

/// Fills [row]; null leaves that part as it is.
Future<void> fill(WidgetTester tester, int row, {String? amount, String? sub, String? note}) async {
  if (amount != null) await typeAmountOf(tester, row, amount);
  if (sub != null) await pick(tester, row, 'Food', sub);
  if (note != null) await setNote(tester, row, note);
}

/// Scrolls to [what] and taps it.
Future<void> tapOn(WidgetTester tester, Finder what) async {
  await tester.ensureVisible(what);
  await tester.pumpAndSettle();
  await tester.tap(what);
  await tester.pumpAndSettle();
}

/// Types [amount] on the keypad of the new entry form.
Future<void> press(WidgetTester tester, String amount) async {
  for (final d in amount.split('')) {
    await tapOn(tester, find.byKey(ValueKey('keypad-$d')));
  }
}

/// Picks a category from the full list of the new entry form, as it reads on
/// the screen.
Future<void> chooseCategory(WidgetTester tester, [String sub = 'Lunch']) async {
  await tapOn(tester, find.byKey(EntryFormPage.moreKey));
  await tapOn(tester, inPanel(find.text(sub)));
}

/// [what] in the panel that is open.
Finder inPanel(Finder what) => find.descendant(of: find.byType(BottomSheet), matching: what);

/// Picks a currency in the new entry form.
Future<void> chooseCurrency(WidgetTester tester, Currency currency) async {
  await tapOn(tester, find.byKey(EntryFormPage.currencyKey));
  await tapOn(tester, find.byKey(AddTransactionScreen.currencyKey(currency)));
}

/// The entry in the new entry form is of another day than today.
Future<void> chooseAnotherDay(WidgetTester tester) async {
  await tapOn(tester, find.text(en.dateLabel));
  await tapOn(tester, find.text(en.pickDateLabel));
  await tapOn(tester, find.text(DateTime.now().day == 12 ? '13' : '12').last);
  await tapOn(tester, find.text('OK'));
}

/// The account in the details of the new entry form.
EntryCell accountCell(WidgetTester tester) => tester.widget<EntryCell>(find.byKey(AccountPickerField.fieldKey));

/// The family's wallet stands out in place of the account Cash that was
/// picked, and its panel says why.
Future<void> expectWhyWallet(WidgetTester tester, AppLocalizations l) async {
  expect(accountCell(tester).value, l.accountFamilyWallet);
  expect(accountCell(tester).valueColor, isNotNull);
  await tapOn(tester, find.byKey(AccountPickerField.fieldKey));
  expect(find.text(l.severalFromWallet('Cash')), findsOneWidget);
  expect(find.byKey(AccountPickerField.choiceKey('a1')), findsNothing);
  await tapOn(tester, inPanel(find.byIcon(Icons.close_rounded)));
}

/// Picks an account in the new entry form.
Future<void> chooseAccount(WidgetTester tester, String id) async {
  await tester.ensureVisible(find.byKey(AccountPickerField.fieldKey, skipOffstage: false));
  await tester.pumpAndSettle();
  await tapOn(tester, find.byKey(AccountPickerField.fieldKey));
  await tapOn(tester, find.byKey(AccountPickerField.choiceKey(id)));
}

Future<void> typeNote(WidgetTester tester, String note) async {
  await tapOn(tester, find.byIcon(Icons.notes_rounded));
  await tester.enterText(inPanel(find.byType(TextField)), note);
  await tapOn(tester, inPanel(find.text(en.doneLabel)));
}

/// Fills the new entry form.
Future<void> typeEntry(WidgetTester tester, String amount, {String sub = 'Lunch', String? note}) async {
  await press(tester, amount);
  await chooseCategory(tester, sub);
  if (note != null) await typeNote(tester, note);
}

/// "Add another" on the new entry form.
Future<void> addToList(WidgetTester tester) => tapOn(tester, find.byKey(AddTransactionScreen.addKey));

/// Opens the list of the entries that were added there.
Future<void> openList(WidgetTester tester) {
  final line = tester.widget<EntryFormPage>(find.byType(EntryFormPage)).notice!;
  return tapOn(tester, find.text(line.text));
}

/// The amount that the new entry form shows.
String amountShown(WidgetTester tester) => tester
    .widgetList<Text>(find.descendant(of: find.byKey(const ValueKey('amount-display')), matching: find.byType(Text)))
    .last
    .data!;

/// What was said at the bottom goes away.
Future<void> waitForQuiet(WidgetTester tester) async {
  await tester.pump(const Duration(seconds: 6));
  await tester.pumpAndSettle();
}

/// Save of the new entry form, of Split, or of a form with it in its title bar.
final saveButton = find.byWidgetPredicate((w) => w.key == EntryFormPage.saveKey || w is AppBarSaveButton);

Future<void> tapSave(WidgetTester tester) async {
  await tapOn(tester, saveButton);
}

/// Whether Save is solid (or, in the title bar, on).
bool saveIsOn(WidgetTester tester) {
  final inDock = find.byKey(EntryFormPage.saveKey);
  if (inDock.evaluate().isEmpty) {
    return tester.widget<AppBarSaveButton>(find.byType(AppBarSaveButton)).onPressed != null;
  }
  return tester.widget<Material>(inDock).color == Theme.of(tester.element(inDock)).colorScheme.primary;
}

/// What an amount or a note of the Split page reads.
String textIn(WidgetTester tester, Finder field) =>
    tester.widget<Text>(find.descendant(of: field, matching: find.byType(Text))).data!;

/// The Myanmar font, so that its texts are as wide and high as on a phone.
Future<void> loadMyanmarFont() async {
  final myanmar = FontLoader('NotoSansMyanmar')
    ..addFont(rootBundle.load('assets/fonts/NotoSansMyanmar-Regular.ttf'))
    ..addFont(rootBundle.load('assets/fonts/NotoSansMyanmar-Bold.ttf'));
  await myanmar.load();
}
