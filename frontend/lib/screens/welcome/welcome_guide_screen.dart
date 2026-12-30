import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart' show LengthLimitingTextInputFormatter;
import 'package:frontend/models/account.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/navigation/close_screens.dart';
import 'package:frontend/navigation/open_new_entry.dart';
import 'package:frontend/platform/platform_info.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/screens/accounts/account_edit_sheet.dart' show accountKindIcon;
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/currency_directory.dart';
import 'package:frontend/services/fcm_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/services/notification_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/refresh_home.dart';
import 'package:frontend/utils/typed_amount.dart';
import 'package:frontend/widgets/amount_entry_dialog.dart' show AmountDigitsFormatter;
import 'package:frontend/widgets/app_bottom_sheet.dart';
import 'package:frontend/widgets/currency_list_builder.dart';
import 'package:frontend/widgets/daily_reminder_card.dart';
import 'package:frontend/widgets/mascot.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:permission_handler/permission_handler.dart';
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

  /// The amount and the name of `cash`, `bank`, `kbz` or `wave`, or of one that
  /// was added (`new1`, `new2`, ...), and what takes that one out again.
  static Key amountKey(String line) => ValueKey('welcome-amount-$line');
  static Key nameKey(String line) => ValueKey('welcome-name-$line');
  static Key removeKey(String line) => ValueKey('welcome-remove-$line');

  /// "Add another account", and a kind in the list that it opens.
  static const Key addAccountKey = ValueKey('welcome-add-account');
  static Key kindKey(String kind) => ValueKey('welcome-kind-$kind');

  @override
  State<WelcomeGuideScreen> createState() => _WelcomeGuideScreenState();
}

/// One line of the accounts page: one of the four that are always there, or one
/// that the person [added]. [saveKey] goes with every try to add it, so that it
/// is added once; [account] is what it became.
class _Line {
  _Line(this.id, this.kind, {this.brand, this.added = false}) {
    // A long name shows its start again once it is left, not its end.
    nameFocus.addListener(() {
      if (!nameFocus.hasFocus && nameScroll.hasClients) nameScroll.jumpTo(0);
    });
  }

  final String id;
  final String kind;
  final String? brand;
  final bool added;
  final TextEditingController name = TextEditingController();
  final TextEditingController amount = TextEditingController();
  final FocusNode nameFocus = FocusNode();
  final FocusNode amountFocus = FocusNode();
  final ScrollController nameScroll = ScrollController();
  final String saveKey = newSaveKey();
  Account? account;

  /// The last try to add or change it got no answer: the server may have it as
  /// it was then.
  bool unsure = false;

  /// The names that tries to add it went with (but for those that the server
  /// refused), for finding what became of one.
  final Set<String> sentAs = {};

  /// What was in the fields when it was last saved (at first: when the page
  /// opened).
  String saved = '';
  String savedName = '';

  /// The name it starts with.
  String firstName = '';

  String get nameNow => name.text.trim();

  /// The names it has, or may have, on the server.
  Set<String> get heldNames => {
        if (account != null) account!.name.toLowerCase() else if (unsure) ...sentAs.map((n) => n.toLowerCase()),
      };

  /// To become an account: an amount was typed, or a name.
  bool get isWanted => amount.text.trim().isNotEmpty || (nameNow.isNotEmpty && nameNow != firstName);

  bool get isUnsaved => amount.text.trim() != saved.trim() || nameNow != savedName;

  void dispose() {
    name.dispose();
    amount.dispose();
    nameFocus.dispose();
    amountFocus.dispose();
    nameScroll.dispose();
  }
}

class _WelcomeGuideScreenState extends State<WelcomeGuideScreen> {
  final List<_Line> _lines = [
    _Line('cash', 'cash'),
    _Line('bank', 'bank'),
    _Line('kbz', 'mobile_wallet', brand: 'KBZPay'),
    _Line('wave', 'mobile_wallet', brand: 'WavePay'),
  ];

  /// Lines that were taken out: a field may still be on its way off the screen.
  final List<_Line> _takenOut = [];
  int _addedLines = 0;
  bool _named = false;

  _Page _page = _Page.hello;
  bool _busy = false;

  /// What went wrong when the page was to be left.
  String? _problem;
  final GlobalKey _problemKey = GlobalKey();

  late Currency _currency;

  /// A try to change it got no answer (as for [_Line.unsure]).
  bool _currencyUnsure = false;

  /// Whether the person had accounts before the guide: then the page that adds
  /// them is left out, so that nothing is added a second time.
  _Known _accountsKnown = _Known.no;
  bool _hadAccounts = false;

  /// An older server has no reminder: then that page is left out.
  _Known _reminderKnown = _Known.no;
  bool _hasReminder = true;
  String? _reminder;
  String? _storedReminder;
  bool _reminderUnsure = false;

  /// The phone doesn't let the app show notifications, so none would come.
  bool _notificationsOff = false;
  AppLifecycleListener? _lifecycleListener;

  /// A slow server doesn't hold the person up on the page before.
  static const Duration _patience = Duration(seconds: 10);

  @override
  void initState() {
    super.initState();
    _currency = context.read<AuthProvider>().defaultCurrency;
    if (!PlatformInfo.isWeb) {
      // They may have been allowed in the phone's settings.
      _lifecycleListener = AppLifecycleListener(
        onInactive: () => _phoneAsked = true,
        onResume: () {
          if (_page == _Page.reminder) unawaited(_checkNotifications());
        },
      );
    }
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (!_named) {
      _named = true;
      final l = AppLocalizations.of(context);
      for (final line in _lines) {
        line.name.text = line.firstName = line.savedName = line.brand ?? l.accountKindName(line.kind);
      }
    }
    final route = ModalRoute.of(context);
    if (widget.reopened && route != null) screenCloser[route] = _closeForNotice;
  }

  @override
  void dispose() {
    _lifecycleListener?.dispose();
    for (final line in [..._lines, ..._takenOut]) {
      line.dispose();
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
      _reminderUnsure = false;
      _hasReminder = answer.knowsReminder;
      _reminder = _storedReminder = answer.dailyReminderTime;
    } catch (_) {
      _reminderKnown = _Known.failed;
    }
  }

  Future<void> _checkNotifications() async {
    if (PlatformInfo.isWeb) return;
    try {
      final status = await Permission.notification.status;
      if (status.isGranted) unawaited(FCMService().notificationsAllowed());
      if (mounted) setState(() => _notificationsOff = !status.isGranted);
    } catch (e) {
      debugPrint('Could not check the notifications: $e');
    }
  }

  /// Asks for them, or opens the phone's settings when the phone no longer lets
  /// the app ask.
  Future<void> _allowNotifications() async {
    _phoneAsked = false;
    final allowed = await NotificationService().requestPermissions();
    if (allowed) unawaited(FCMService().notificationsAllowed());
    if (mounted) setState(() => _notificationsOff = !allowed);
    // Whoever has just said no to the phone's own question is left alone.
    if (!allowed && !_phoneAsked) await openAppSettings();
  }

  /// The phone put its question over the app.
  bool _phoneAsked = false;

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
        if (_currency == auth.defaultCurrency && !_currencyUnsure) return null;
        _currencyUnsure = !await auth.updateDefaultCurrency(currency: _currency);
        return _currencyUnsure ? auth.error ?? l.failedToUpdateCurrency : null;
      case _Page.accounts:
        return _accountsKnown == _Known.yes ? _saveAccounts(l) : null;
      case _Page.reminder:
        if (_reminder == _storedReminder && !_reminderUnsure) return null;
        _reminderUnsure = true;
        final known = await ApiService.setDailyReminder(_reminder);
        _reminderUnsure = false;
        if (!known) return l.dailyReminderUnavailable;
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
    final names = <String>{};
    for (final line in _lines) {
      if (line.isWanted || line.account != null || line.unsure) {
        if (line.nameNow.isEmpty) {
          if (line.isWanted || line.account != null) return _nameNeeded(l, line);
        } else if (!names.add(line.nameNow.toLowerCase())) {
          return l.accountNameTwice(line.nameNow);
        }
        // Counted as the server does: a Myanmar letter with its signs is several.
        if (line.nameNow.runes.length > _longestName) {
          return '${l.accountKindName(line.kind)}: ${l.accountNameTooLong}';
        }
      }
      final text = line.amount.text;
      if (text.trim().isEmpty) {
        amounts[line] = null;
        continue;
      }
      final read = readTypedAmount(text, _currency, l, zero: true);
      if (read.problem != null) return '${line.nameNow}: ${read.problem}';
      amounts[line] = read.value;
    }
    final waiting = [..._lines];
    while (waiting.isNotEmpty) {
      final line = await _nextToSend(provider, waiting, names);
      waiting.remove(line);
      final amount = amounts[line];
      if (line.account == null) {
        if (line.isWanted) {
          line.account = await _sent(provider, line, () => _create(provider, line, amount ?? 0));
        } else if (line.unsure) {
          // Taken out again, after a try that may have been stored.
          await provider.readAgain();
          if (!provider.loaded) return provider.error ?? l.voiceMoveAccountsLoadFailed;
          line.account = _find(provider, line);
          line.unsure = false;
          if (line.account != null && line.nameNow.isEmpty) return _nameNeeded(l, line);
        }
        if (line.account == null) continue;
      }
      // Added before (the person came back to this page, or the answer to an
      // earlier try was lost): changed to what the page says now.
      final account = line.account!;
      final name = line.nameNow;
      final newName = line.unsure || account.name != name;
      final newAmount = line.unsure || account.openingBalance != (amount ?? 0);
      final newCurrency = line.unsure || account.currencyEnum != _currency;
      if (newName || newAmount || newCurrency) {
        line.account = await _sent(
          provider,
          line,
          () => provider.update(
            account.id,
            name: newName ? name : null,
            openingBalance: newAmount ? amount ?? 0 : null,
            currency: newCurrency ? _currency : null,
          ),
        );
      }
      line.saved = line.amount.text;
      line.savedName = name;
      // Skipped meanwhile: what was not sent yet stays unsent.
      if (!mounted) return null;
    }
    return null;
  }

  static const int _longestName = 40; // the server's limit

  String _nameNeeded(AppLocalizations l, _Line line) => '${l.accountKindName(line.kind)}: ${l.accountNameNeeded}';

  /// The next of [waiting] to send: the first whose name no other of them still
  /// has on the server, which refuses a name that is taken. Where each waits
  /// for another (two names changed over), one is given a name in between.
  Future<_Line> _nextToSend(AccountProvider provider, List<_Line> waiting, Set<String> names) async {
    for (final line in waiting) {
      final name = line.nameNow.toLowerCase();
      if (!waiting.any((other) => other != line && other.heldNames.contains(name))) return line;
    }
    for (final line in waiting) {
      final account = line.account;
      if (account == null) continue;
      final start = String.fromCharCodes(line.nameNow.runes.take(_longestName - 5));
      var number = 2;
      while (names.contains('$start ($number)'.toLowerCase()) ||
          provider.accounts.any((a) => a.name.toLowerCase() == '$start ($number)'.toLowerCase())) {
        number++;
      }
      line.account = await _sent(provider, line, () => provider.update(account.id, name: '$start ($number)'));
      return _nextToSend(provider, waiting, names);
    }
    return waiting.first;
  }

  Future<Account> _create(AccountProvider provider, _Line line, double amount) async {
    final name = line.nameNow;
    final firstTry = line.sentAs.add(name);
    try {
      return await provider.create(
          name: name, kind: line.kind, currency: _currency, openingBalance: amount, saveKey: line.saveKey);
    } on ApiException catch (e) {
      // An earlier try was stored with another amount or name; the list is read
      // again by now.
      final stored = e.isAlreadySaved ? _find(provider, line) : null;
      if (stored != null) return stored;
      final status = e.statusCode;
      if (firstTry && status != null && status < 500) line.sentAs.remove(name);
      rethrow;
    }
  }

  /// The account that a try to add [line] made. The person had none before, so
  /// a name it was sent with is enough, unless it is another line's by now.
  Account? _find(AccountProvider provider, _Line line) {
    final others = {for (final other in _lines) if (other != line) other.account?.id};
    for (final account in provider.accounts) {
      if (account.kind == line.kind && line.sentAs.contains(account.name) && !others.contains(account.id)) return account;
    }
    return null;
  }

  /// "Add another account": its kind first, then a line for its name and amount.
  Future<void> _addLine() async {
    final l = AppLocalizations.of(context);
    FocusManager.instance.primaryFocus?.unfocus();
    final kind = await showAppBottomSheet<String>(
      context: context,
      builder: (sheet) => SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(l.welcomeAccountKind, style: Theme.of(sheet).textTheme.titleLarge),
            const SizedBox(height: 8),
            for (final kind in accountKinds)
              ListTile(
                key: WelcomeGuideScreen.kindKey(kind),
                contentPadding: EdgeInsets.zero,
                leading: Icon(accountKindIcon(kind)),
                title: Text(l.accountKindName(kind)),
                onTap: () => Navigator.pop(sheet, kind),
              ),
          ],
        ),
      ),
    );
    if (kind == null || !mounted || _busy || _page != _Page.accounts) return;
    final line = _Line('new${++_addedLines}', kind, added: true);
    setState(() => _lines.add(line));
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && _lines.contains(line)) line.nameFocus.requestFocus();
    });
  }

  void _takeOut(_Line line) => setState(() {
        _lines.remove(line);
        _takenOut.add(line);
        _problem = null;
      });

  /// Sends a change to [line]'s account. After one that got no answer the app's
  /// own list may be an old one: it is read again before anything relies on it
  /// (Home, the entry form), also when the guide is closed by then.
  Future<Account> _sent(AccountProvider provider, _Line line, Future<Account> Function() send) async {
    try {
      final account = await send();
      line.unsure = false;
      return account;
    } catch (e) {
      final status = e is ApiException ? e.statusCode : null;
      if (status == null || status >= 500) {
        line.unsure = true;
        unawaited(provider.readAgain());
      }
      // Which one it is, when there are several.
      if (e is ApiException && e.code == 'account_name_taken') {
        throw ApiException('${line.nameNow}: ${e.message}', statusCode: e.statusCode, code: e.code);
      }
      rethrow;
    }
  }

  /// Runs [work] with the page locked (Skip stays open); a problem it answers
  /// or throws is shown.
  Future<void> _run(Future<String?> Function() work) => _busy ? Future.value() : _running = _runLocked(work);

  Future<void>? _running;

  Future<void> _runLocked(Future<String?> Function() work) async {
    final navigator = Navigator.of(context);
    final auth = context.read<AuthProvider>();
    final person = auth.user?.id;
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
    if (!mounted) {
      // Skipped meanwhile: Home was there before what was just stored.
      unawaited(_showOnHome(navigator, auth, person));
      return;
    }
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

  /// Leaves the page without what could not be saved: with what the server has,
  /// which is asked when the last try got no answer.
  Future<void> _goOn() => _run(() async {
        final auth = context.read<AuthProvider>();
        if (_currencyUnsure) {
          await auth.refreshUserSilently().timeout(_patience, onTimeout: () {});
        }
        _currency = auth.defaultCurrency;
        if (_reminderUnsure) {
          _reminderKnown = _Known.no;
          await _checkReminder();
        }
        _reminder = _storedReminder;
        if (mounted) await _goForward();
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
      if (mounted) await _checkNotifications();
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
    final auth = context.read<AuthProvider>();
    auth.finishWelcome();
    // While a save runs, _run does this once it has ended.
    if (!_busy &&
        (_currencyUnsure ||
            // Home is under Settings, and doesn't know of the new accounts.
            widget.reopened && _lines.any((line) => line.account != null || line.unsure))) {
      unawaited(_showOnHome(navigator, auth, auth.user?.id));
    }
    if (widget.reopened) {
      toHome ? navigator.popUntil((route) => route.isFirst) : navigator.pop();
    }
    if (addEntry) unawaited(openNewEntry(navigator));
  }

  /// A tapped notice closes the guide: after the save that is running, and
  /// asked first when an amount in it is not saved.
  Future<bool> _closeForNotice(bool Function() wanted) async {
    while (_busy && mounted) {
      await _running;
      // Not saved, which the page says now.
      if (_problem != null) return false;
    }
    if (!mounted) return true;
    if (!wanted()) return false;
    final unsaved = _lines.any((line) => line.isUnsaved);
    if (unsaved && !await confirmDiscardChanges(context)) return false;
    if (!mounted) return true;
    if (!wanted()) return false;
    _finish(toHome: false);
    return true;
  }

  /// Home's figures again, once the guide is closed: [person] is who had it.
  Future<void> _showOnHome(NavigatorState navigator, AuthProvider auth, String? person) async {
    if (_currencyUnsure) await auth.refreshUserSilently();
    if (person == null || auth.user?.id != person || !navigator.mounted) return;
    final home = navigator.context;
    if (home.mounted) await refreshHomeFigures(home);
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
                          // The theme's is as wide as the screen, which always put
                          // Back under it and moved this up from the second page on.
                          style: FilledButton.styleFrom(minimumSize: const Size(140, 52)),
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
                color: page == _page ? AppTheme.accentFor(context) : scheme.outlineVariant,
                borderRadius: BorderRadius.circular(4),
              ),
            ),
        ],
      ),
    );
  }

  List<Widget> _content(AppLocalizations l) => switch (_page) {
        _Page.hello => _heading(l.welcomeHelloTitle, l.welcomeHelloBody, MascotPose.aibuddyHappy, MascotMotion.mingalaba, 260),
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
            if (_accountsKnown == _Known.yes) ...[
              for (final line in _lines) _accountFields(l, line),
              OutlinedButton.icon(
                key: WelcomeGuideScreen.addAccountKey,
                onPressed: _busy ? null : _addLine,
                icon: const Icon(Icons.add_rounded),
                label: Text(l.welcomeAddAccount, textAlign: TextAlign.center),
              ),
              const SizedBox(height: 12),
              Text(
                l.welcomeAccountsLater,
                textAlign: TextAlign.center,
                style: TextStyle(fontSize: 13, height: 1.5, color: Theme.of(context).colorScheme.onSurfaceVariant),
              ),
            ] else
              ..._notRead(l, l.voiceMoveAccountsLoadFailed, _checkAccounts),
          ],
        _Page.reminder => [
            ..._heading(l.welcomeReminderTitle, l.welcomeReminderBody, MascotPose.mailHappy, MascotMotion.reminder, 160),
            const SizedBox(height: 16),
            if (_reminderKnown == _Known.yes)
              DailyReminderCard(
                time: _reminder,
                onChanged: (time) => setState(() => _reminder = time),
                onAllow: _notificationsOff ? _allowNotifications : null,
              )
            else
              ..._notRead(l, l.welcomeReminderNotRead, _checkReminder),
          ],
        _Page.ready => [
            ..._heading(l.welcomeReadyTitle, l.welcomeReadyBody, MascotPose.quickaddJoy, MascotMotion.quickadd, 260),
            const SizedBox(height: 24),
            FilledButton(onPressed: () => _finish(addEntry: true), child: Text(l.welcomeFirstEntry)),
            const SizedBox(height: 8),
            OutlinedButton(onPressed: _finish, child: Text(l.welcomeGoHome)),
            const SizedBox(height: 8),
            TextButton(key: WelcomeGuideScreen.backKey, onPressed: _goBack, child: Text(l.goBack)),
          ],
      };

  List<Widget> _heading(String title, String body, [MascotPose? pose, MascotMotion? motion, double size = 120]) => [
        if (pose != null) ...[
          Center(child: Mascot(pose, motion: motion, size: mascotSizeFor(context, size))),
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

  /// An account's name and what is in it: beside each other, or under each
  /// other where that is too narrow.
  Widget _accountFields(AppLocalizations l, _Line line) {
    final name = TextField(
      key: WelcomeGuideScreen.nameKey(line.id),
      controller: line.name,
      focusNode: line.nameFocus,
      scrollController: line.nameScroll,
      inputFormatters: [LengthLimitingTextInputFormatter(_longestName)],
      textInputAction: TextInputAction.next,
      // To its amount, not to what takes the line out.
      onEditingComplete: line.amountFocus.requestFocus,
      decoration: InputDecoration(
        // The type stands on the box, whatever the name in it.
        label: Text(
          l.accountKindName(line.kind),
          semanticsLabel: '${l.accountKindName(line.kind)}: ${l.accountName}',
        ),
        floatingLabelBehavior: FloatingLabelBehavior.always,
        hintText: l.name,
        prefixIcon: Padding(
          padding: const EdgeInsets.only(left: 12, right: 8),
          child: Icon(accountKindIcon(line.kind)),
        ),
        prefixIconConstraints: const BoxConstraints(minHeight: 48),
        // Not once it may be an account: that is deleted in Accounts.
        suffixIcon: line.added && line.account == null && !line.unsure
            ? IconButton(
                key: WelcomeGuideScreen.removeKey(line.id),
                tooltip: l.welcomeTakeOut,
                icon: const Icon(Icons.close_rounded),
                onPressed: _busy ? null : () => _takeOut(line),
              )
            : null,
      ),
    );
    final amount = TextField(
      key: WelcomeGuideScreen.amountKey(line.id),
      controller: line.amount,
      focusNode: line.amountFocus,
      keyboardType: const TextInputType.numberWithOptions(decimal: true),
      inputFormatters: const [AmountDigitsFormatter()],
      textInputAction: line == _lines.last ? TextInputAction.done : TextInputAction.next,
      decoration: InputDecoration(
        // Only a screen reader needs to be told what this is, and whose.
        label: ListenableBuilder(
          listenable: line.name,
          builder: (_, __) => Semantics(
            label: '${line.nameNow.isEmpty ? l.accountKindName(line.kind) : line.nameNow}: ${l.welcomeAmountNow}',
            child: const SizedBox.shrink(),
          ),
        ),
        floatingLabelBehavior: FloatingLabelBehavior.always,
        hintText: '0',
        suffixText: _currency.symbol.isEmpty ? _currency.displayCode : _currency.symbol,
      ),
    );
    return Padding(
      key: ValueKey(line.id),
      padding: const EdgeInsets.only(bottom: 14),
      child: LayoutBuilder(
        builder: (context, box) {
          final narrow = box.maxWidth < MediaQuery.textScalerOf(context).scale(320);
          return Flex(
            direction: narrow ? Axis.vertical : Axis.horizontal,
            mainAxisSize: MainAxisSize.min,
            children: narrow
                ? [name, const SizedBox(height: 8), amount]
                : [Expanded(flex: 5, child: name), const SizedBox(width: 8), Expanded(flex: 4, child: amount)],
          );
        },
      ),
    );
  }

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
