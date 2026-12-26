import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:frontend/models/account.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/navigation/open_new_entry.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/screens/accounts/account_edit_sheet.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/currency_directory.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/refresh_home.dart';
import 'package:frontend/widgets/currency_list_builder.dart';
import 'package:frontend/widgets/daily_reminder_card.dart';
import 'package:frontend/widgets/mascot.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:provider/provider.dart';

enum _Page { hello, currency, accounts, reminder, ready }

/// Whether something the guide has to know first was read from the server.
enum _Known { no, yes, failed }

/// The welcome guide: what the app does, the main currency, what the person has
/// now, a daily reminder, and a first entry. Shown once to a new person in
/// place of Home (see AuthWrapper), and again from Settings ([reopened]).
///
/// What a page asks for is saved when the page is left. A save that failed says
/// so and can be tried again or left, and Skip closes the guide at any moment:
/// nothing here keeps a person out of the app.
class WelcomeGuideScreen extends StatefulWidget {
  const WelcomeGuideScreen({super.key, this.reopened = false});

  /// Opened from Settings, on top of it.
  final bool reopened;

  static const Key nextKey = ValueKey('welcome-next');
  static const Key backKey = ValueKey('welcome-back');
  static const Key skipKey = ValueKey('welcome-skip');
  static const Key goOnKey = ValueKey('welcome-go-on');

  /// The amount of `cash`, `bank`, `kbz` or `wave`.
  static Key amountKey(String line) => ValueKey('welcome-amount-$line');

  @override
  State<WelcomeGuideScreen> createState() => _WelcomeGuideScreenState();
}

/// One line of the accounts page. [saveKey] goes with every try to add it, so
/// that it is added once; [account] is what it became.
class _Line {
  _Line(this.id, this.kind, [this.brand]);

  final String id;
  final String kind;
  final String? brand;
  final TextEditingController amount = TextEditingController();
  final String saveKey = newSaveKey();
  Account? account;

  String name(AppLocalizations l) => brand ?? l.accountKindName(kind);
}

class _WelcomeGuideScreenState extends State<WelcomeGuideScreen> {
  final List<_Line> _lines = [
    _Line('cash', 'cash'),
    _Line('bank', 'bank'),
    _Line('kbz', 'mobile_wallet', 'KBZPay'),
    _Line('wave', 'mobile_wallet', 'WavePay'),
  ];

  _Page _page = _Page.hello;
  bool _busy = false;

  /// What went wrong when the page was to be left.
  String? _problem;
  final GlobalKey _problemKey = GlobalKey();

  late Currency _currency;

  /// Whether the person had accounts before the guide: then the page that adds
  /// them is left out, so that nothing is added a second time.
  _Known _accountsKnown = _Known.no;
  bool _hadAccounts = false;

  /// An older server has no reminder: then that page is left out.
  _Known _reminderKnown = _Known.no;
  bool _hasReminder = true;
  String? _reminder;
  String? _storedReminder;

  /// A slow server doesn't hold the person up on the page before.
  static const Duration _patience = Duration(seconds: 10);

  @override
  void initState() {
    super.initState();
    _currency = context.read<AuthProvider>().defaultCurrency;
  }

  @override
  void dispose() {
    for (final line in _lines) {
      line.amount.dispose();
    }
    super.dispose();
  }

  Future<void> _checkAccounts() async {
    if (_accountsKnown == _Known.yes) return;
    final provider = context.read<AccountProvider>();
    try {
      if (!provider.loaded) await provider.load().timeout(_patience);
    } on TimeoutException {
      // Not known, as below.
    }
    _accountsKnown = provider.loaded ? _Known.yes : _Known.failed;
    _hadAccounts = provider.accounts.isNotEmpty;
  }

  Future<void> _checkReminder() async {
    if (_reminderKnown == _Known.yes) return;
    try {
      final answer = await ApiService.getNotificationPreferences().timeout(_patience);
      _reminderKnown = _Known.yes;
      _hasReminder = answer.knowsReminder;
      _reminder = _storedReminder = answer.dailyReminderTime;
    } catch (_) {
      _reminderKnown = _Known.failed;
    }
  }

  bool _shows(_Page page) => switch (page) {
        _Page.accounts => !_hadAccounts,
        _Page.reminder => _hasReminder,
        _ => true,
      };

  List<_Page> get _pages => [for (final page in _Page.values) if (_shows(page)) page];

  /// Saves what this page holds; the text of what went wrong, or null.
  Future<String?> _save(AppLocalizations l) async {
    switch (_page) {
      case _Page.currency:
        final auth = context.read<AuthProvider>();
        if (_currency == auth.defaultCurrency) return null;
        if (await auth.updateDefaultCurrency(currency: _currency)) return null;
        return auth.error ?? l.failedToUpdateCurrency;
      case _Page.accounts:
        return _accountsKnown == _Known.yes ? _saveAccounts(l) : null;
      case _Page.reminder:
        if (_reminder == _storedReminder) return null;
        if (!await ApiService.setDailyReminder(_reminder)) return l.dailyReminderUnavailable;
        _storedReminder = _reminder;
        return null;
      case _Page.hello:
      case _Page.ready:
        return null;
    }
  }

  Future<String?> _saveAccounts(AppLocalizations l) async {
    final provider = context.read<AccountProvider>();
    // All of them are checked before the first is sent.
    final amounts = <_Line, double?>{};
    for (final line in _lines) {
      final text = line.amount.text.trim();
      final amount = parseAccountAmount(text);
      if (text.isNotEmpty) {
        if (amount == null || amount < 0) return '${line.name(l)}: ${l.pleaseEnterAValidAmount}';
        final point = text.indexOf('.');
        if (point >= 0 && text.length - point - 1 > _currency.decimals) {
          return '${line.name(l)}: ${l.amountTooManyDecimals(_currency.displayCode)}';
        }
      }
      amounts[line] = amount;
    }
    for (final MapEntry(key: line, value: amount) in amounts.entries) {
      if (line.account == null) {
        if (amount == null) continue;
        line.account = await _create(provider, line, line.name(l), amount);
      }
      // Added before (the person came back to this page, or the answer to an
      // earlier try was lost): changed to what the page says now.
      final account = line.account!;
      final newAmount = account.openingBalance != (amount ?? 0);
      final newCurrency = account.currencyEnum != _currency;
      if (newAmount || newCurrency) {
        line.account = await provider.update(
          account.id,
          openingBalance: newAmount ? amount ?? 0 : null,
          currency: newCurrency ? _currency : null,
        );
      }
      // Skipped meanwhile: what was not sent yet stays unsent.
      if (!mounted) return null;
    }
    return null;
  }

  Future<Account> _create(AccountProvider provider, _Line line, String name, double amount) async {
    try {
      return await provider.create(
          name: name, kind: line.kind, currency: _currency, openingBalance: amount, saveKey: line.saveKey);
    } on ApiException catch (e) {
      // An earlier try was stored with another amount; the list is read again
      // by now. The person had none before, so its name is enough.
      if (e.isAlreadySaved) {
        for (final account in provider.accounts) {
          if (account.name == name && account.kind == line.kind) return account;
        }
      }
      rethrow;
    }
  }

  /// Runs [work] with the page locked (Skip stays open); a problem it answers
  /// or throws is shown.
  Future<void> _run(Future<String?> Function() work) async {
    if (_busy) return;
    FocusManager.instance.primaryFocus?.unfocus();
    setState(() {
      _busy = true;
      _problem = null;
    });
    String? problem;
    try {
      problem = await work();
    } catch (e) {
      problem = e.toString().replaceAll('Exception: ', '');
    }
    if (!mounted) return;
    setState(() {
      _busy = false;
      _problem = problem;
    });
    if (problem == null) return;
    // It is under what the page holds, which may be higher than the screen.
    WidgetsBinding.instance.addPostFrameCallback((_) {
      final shown = _problemKey.currentContext;
      if (shown != null) Scrollable.ensureVisible(shown, alignment: 1, duration: const Duration(milliseconds: 200));
    });
  }

  Future<void> _next() => _run(() async {
        final problem = await _save(AppLocalizations.of(context));
        if (problem == null && mounted) await _goForward();
        return problem;
      });

  /// Leaves the page without what could not be saved.
  Future<void> _goOn() => _run(() async {
        _currency = context.read<AuthProvider>().defaultCurrency;
        _reminder = _storedReminder;
        await _goForward();
        return null;
      });

  Future<void> _goForward() async {
    var next = _Page.values[_page.index + 1];
    if (next == _Page.accounts) {
      await _checkAccounts();
      if (!_shows(next)) next = _Page.reminder;
    }
    if (next == _Page.reminder) {
      if (mounted) await _checkReminder();
      if (!_shows(next)) next = _Page.ready;
    }
    if (mounted) setState(() => _page = next);
  }

  void _goBack() {
    if (_busy) return;
    FocusManager.instance.primaryFocus?.unfocus();
    setState(() {
      _problem = null;
      _page = _Page.values.lastWhere((page) => page.index < _page.index && _shows(page));
    });
  }

  /// Try Again on a page that could not be read. Read now, it may turn out to
  /// be one that is left out.
  Future<void> _readAgain(Future<void> Function() check) => _run(() async {
        await check();
        if (mounted && !_shows(_page)) await _goForward();
        return null;
      });

  /// Skip, and both ends of the last page. Home takes this place by itself when
  /// the person is new (AuthWrapper).
  void _finish({bool toHome = true, bool addEntry = false}) {
    final navigator = Navigator.of(context);
    context.read<AuthProvider>().finishWelcome();
    if (widget.reopened) {
      // Home is under Settings, and doesn't know of the new accounts.
      if (_lines.any((line) => line.account != null)) unawaited(refreshHomeFigures(navigator.context));
      toHome ? navigator.popUntil((route) => route.isFirst) : navigator.pop();
    }
    if (addEntry) unawaited(openNewEntry(navigator));
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final first = _page == _Page.hello;
    final last = _page == _Page.ready;
    return PopScope<Object?>(
      canPop: first,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) _goBack();
      },
      child: Scaffold(
        body: SafeArea(
          child: Column(
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(20, 8, 8, 0),
                child: Row(
                  children: [
                    Expanded(child: _dots(l)),
                    TextButton(
                      key: WelcomeGuideScreen.skipKey,
                      onPressed: () => _finish(toHome: false),
                      child: Text(l.welcomeSkip),
                    ),
                  ],
                ),
              ),
              Expanded(
                child: AbsorbPointer(
                  absorbing: _busy,
                  child: SingleChildScrollView(
                    // Each page starts at its top.
                    key: ValueKey(_page),
                    padding: const EdgeInsets.fromLTRB(24, 16, 24, 16),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        ..._content(l),
                        if (_problem != null) ..._problemShown(l, _problem!),
                      ],
                    ),
                  ),
                ),
              ),
              if (!last)
                Padding(
                  padding: const EdgeInsets.fromLTRB(20, 8, 20, 12),
                  child: SizedBox(
                    width: double.infinity,
                    // One under the other when the text is large.
                    child: OverflowBar(
                      alignment: first ? MainAxisAlignment.end : MainAxisAlignment.spaceBetween,
                      overflowAlignment: OverflowBarAlignment.end,
                      overflowDirection: VerticalDirection.up,
                      spacing: 12,
                      children: [
                        if (!first)
                          TextButton(
                            key: WelcomeGuideScreen.backKey,
                            onPressed: _busy ? null : _goBack,
                            child: Text(l.goBack),
                          ),
                        FilledButton(
                          key: WelcomeGuideScreen.nextKey,
                          onPressed: _busy ? null : _next,
                          child: _busy
                              ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                              : Text(l.welcomeNext),
                        ),
                      ],
                    ),
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _dots(AppLocalizations l) {
    final scheme = Theme.of(context).colorScheme;
    final pages = _pages;
    return Semantics(
      label: l.welcomePage(pages.indexOf(_page) + 1, pages.length),
      child: Row(
        children: [
          for (final page in pages)
            Container(
              width: page == _page ? 20 : 8,
              height: 8,
              margin: const EdgeInsets.only(right: 6),
              decoration: BoxDecoration(
                color: page == _page ? scheme.primary : scheme.outlineVariant,
                borderRadius: BorderRadius.circular(4),
              ),
            ),
        ],
      ),
    );
  }

  List<Widget> _content(AppLocalizations l) => switch (_page) {
        _Page.hello => _heading(l.welcomeHelloTitle, l.welcomeHelloBody, MascotPose.aibuddyHappy, 180),
        _Page.currency => [
            ..._heading(l.welcomeCurrencyTitle, l.welcomeCurrencyBody),
            const SizedBox(height: 16),
            Card(
              child: CurrencyListBuilder(
                builder: (_) => Column(
                  children: [
                    for (final currency in CurrencyDirectory.choices(own: _currency))
                      RadioListTile<Currency>(
                        value: currency,
                        groupValue: _currency,
                        onChanged: (chosen) => setState(() => _currency = chosen!),
                        title: Text(currency.labelFor(l.locale.languageCode)),
                      ),
                  ],
                ),
              ),
            ),
          ],
        _Page.accounts => [
            ..._heading(l.welcomeAccountsTitle, l.welcomeAccountsBody),
            const SizedBox(height: 16),
            if (_accountsKnown == _Known.yes)
              for (final line in _lines) _amountField(l, line)
            else
              ..._notRead(l, l.voiceMoveAccountsLoadFailed, _checkAccounts),
          ],
        _Page.reminder => [
            ..._heading(l.welcomeReminderTitle, l.welcomeReminderBody, MascotPose.mailHappy),
            const SizedBox(height: 16),
            if (_reminderKnown == _Known.yes)
              DailyReminderCard(time: _reminder, onChanged: (time) => setState(() => _reminder = time))
            else
              ..._notRead(l, l.welcomeReminderNotRead, _checkReminder),
          ],
        _Page.ready => [
            ..._heading(l.welcomeReadyTitle, l.welcomeReadyBody, MascotPose.quickaddJoy, 180),
            const SizedBox(height: 24),
            FilledButton(onPressed: () => _finish(addEntry: true), child: Text(l.welcomeFirstEntry)),
            const SizedBox(height: 8),
            OutlinedButton(onPressed: _finish, child: Text(l.welcomeGoHome)),
            const SizedBox(height: 8),
            TextButton(key: WelcomeGuideScreen.backKey, onPressed: _goBack, child: Text(l.goBack)),
          ],
      };

  List<Widget> _heading(String title, String body, [MascotPose? pose, double size = 120]) => [
        if (pose != null) ...[
          Center(child: Mascot(pose, size: size)),
          const SizedBox(height: 16),
        ],
        Semantics(
          header: true,
          child: Text(title, textAlign: TextAlign.center, style: Theme.of(context).textTheme.headlineSmall),
        ),
        const SizedBox(height: 8),
        Text(
          body,
          textAlign: TextAlign.center,
          style: TextStyle(fontSize: 15, height: 1.5, color: Theme.of(context).colorScheme.onSurfaceVariant),
        ),
      ];

  Widget _amountField(AppLocalizations l, _Line line) => Padding(
        padding: const EdgeInsets.only(bottom: 12),
        child: TextField(
          key: WelcomeGuideScreen.amountKey(line.id),
          controller: line.amount,
          keyboardType: const TextInputType.numberWithOptions(decimal: true),
          inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.,]'))],
          textInputAction: line == _lines.last ? TextInputAction.done : TextInputAction.next,
          decoration: InputDecoration(
            labelText: line.name(l),
            prefixIcon: Icon(accountKindIcon(line.kind)),
            suffixText: _currency.symbol.isEmpty ? _currency.displayCode : _currency.symbol,
          ),
        ),
      );

  List<Widget> _notRead(AppLocalizations l, String text, Future<void> Function() check) => [
        Text(text, textAlign: TextAlign.center),
        const SizedBox(height: 8),
        Center(
          child: OutlinedButton(
            onPressed: _busy ? null : () => _readAgain(check),
            child: Text(l.tryAgain),
          ),
        ),
      ];

  List<Widget> _problemShown(AppLocalizations l, String problem) => [
        const SizedBox(height: 16),
        Semantics(
          liveRegion: true,
          child: Text(
            problem,
            textAlign: TextAlign.center,
            style: TextStyle(color: Theme.of(context).colorScheme.error),
          ),
        ),
        TextButton(
          key: WelcomeGuideScreen.goOnKey,
          onPressed: _goOn,
          child: Text(l.welcomeGoOn, key: _problemKey, textAlign: TextAlign.center),
        ),
      ];
}
