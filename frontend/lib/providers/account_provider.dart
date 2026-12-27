import 'package:flutter/foundation.dart';
import 'package:frontend/models/account.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/services/api_service.dart';

/// The person's personal accounts and their balances. Not book data: an
/// account list is the person's own whatever book is showing, so it is kept
/// when the Personal / Family mode changes and cleared on sign-out ([reset]).
///
/// [load] records a failure in [error]; the changing methods throw the
/// [ApiException] (its message is the server's, in the person's language)
/// after leaving the list as the server has it.
class AccountProvider extends ChangeNotifier {
  List<Account> _accounts = [];
  Map<String, String> _lastUsed = {};
  List<FamilyWalletBalance>? _familyWallet;
  bool _loading = false;
  bool _loaded = false;
  String? _error;

  /// Bumped on [reset]; answers for an older session are dropped.
  int _generation = 0;

  /// Bumped by every [load]; only the latest call's answer is applied, so a
  /// slow older answer can't overwrite a newer list.
  int _loadSeq = 0;

  /// The newest [load]: one it replaced waits for it.
  Future<void>? _latestLoad;

  /// Every account, archived ones included, in position order.
  List<Account> get accounts => _accounts;

  /// Currency code -> id of the account last used in it.
  Map<String, String> get lastUsed => _lastUsed;

  /// The family's wallets; null when not in a family.
  List<FamilyWalletBalance>? get familyWallet => _familyWallet;

  bool get isLoading => _loading;
  bool get loaded => _loaded;
  String? get error => _error;

  List<Account> get activeAccounts => [for (final a in _accounts) if (!a.archived) a];
  List<Account> get archivedAccounts => [for (final a in _accounts) if (a.archived) a];

  /// Clears everything (sign-out or another person).
  void reset() {
    _generation++;
    _accounts = [];
    _lastUsed = {};
    _familyWallet = null;
    _loading = false;
    _loaded = false;
    _error = null;
    notifyListeners();
  }

  /// Reads the accounts. When a newer call replaces this one, this one is done
  /// only when that one is: whoever awaited it then sees the newest answer.
  Future<void> load() {
    final seq = ++_loadSeq;
    final loading = _load(seq);
    // Not when a listener has already started a newer one.
    if (seq == _loadSeq) _latestLoad = loading;
    return loading;
  }

  /// [load], for when the list in hand is known to be old (a change may have
  /// been stored without an answer): until it is read again, and if it can't
  /// be, it is not [loaded], so that nobody takes it for the server's.
  Future<void> readAgain() {
    _loaded = false;
    return load();
  }

  Future<void> _load(int seq) async {
    final generation = _generation;
    _loading = true;
    _error = null;
    notifyListeners();
    try {
      final overview = await ApiService.getAccounts();
      if (generation != _generation) return;
      if (seq != _loadSeq) return _latestLoad!;
      _apply(overview);
      _loaded = true;
    } catch (e) {
      if (generation != _generation) return;
      if (seq != _loadSeq) return _latestLoad!;
      _error = e.toString().replaceAll('Exception: ', '');
    }
    _loading = false;
    notifyListeners();
  }

  void _apply(AccountsOverview overview) {
    _accounts = [...overview.accounts]..sort((a, b) => a.position.compareTo(b.position));
    _lastUsed = overview.lastUsed;
    _familyWallet = overview.familyWallet;
  }

  /// Where a new entry in [currency] goes by default: the account last used
  /// in it, else the first account in that currency that is not archived.
  Account? defaultFor(String currency) {
    final lastId = _lastUsed[currency];
    for (final a in _accounts) {
      if (a.id == lastId && !a.archived && a.currency == currency) return a;
    }
    for (final a in _accounts) {
      if (!a.archived && a.currency == currency) return a;
    }
    return null;
  }

  Account? byId(String id) {
    for (final a in _accounts) {
      if (a.id == id) return a;
    }
    return null;
  }

  /// The personal accounts' total per currency code, archived ones included.
  Map<String, double> totals() {
    final totals = <String, double>{};
    for (final a in _accounts) {
      totals[a.currency] = (totals[a.currency] ?? 0) + a.balance;
    }
    return totals;
  }

  Future<Account> create({
    required String name,
    required String kind,
    required Currency currency,
    double openingBalance = 0,
    String? saveKey,
  }) async {
    final Account account;
    try {
      account = await ApiService.createAccount(
          name: name, kind: kind, currency: currency, openingBalance: openingBalance, saveKey: saveKey);
    } on ApiException catch (e) {
      // An earlier try was stored: read the list that has it.
      if (e.isAlreadySaved) await load();
      rethrow;
    }
    await load();
    return account;
  }

  Future<Account> update(
    String id, {
    String? name,
    String? kind,
    double? openingBalance,
    Currency? currency,
  }) async {
    final account = await ApiService.updateAccount(id,
        name: name, kind: kind, openingBalance: openingBalance, currency: currency);
    await load();
    return account;
  }

  /// Puts the non-archived accounts in [ids] order (shown at once; the server's
  /// order is read back, and restored if it refused).
  Future<void> reorder(List<String> ids) async {
    final active = {for (final a in activeAccounts) a.id: a};
    final order = [for (final id in ids) if (active.containsKey(id)) active[id]!];
    _accounts = [
      ...order,
      ..._accounts.where((a) => a.archived),
    ];
    notifyListeners();
    try {
      await ApiService.reorderAccounts(ids);
    } finally {
      await load();
    }
  }

  Future<void> archive(String id) async {
    await ApiService.archiveAccount(id);
    await load();
  }

  Future<void> restore(String id) async {
    await ApiService.restoreAccount(id);
    await load();
  }

  Future<void> delete(String id) async {
    await ApiService.deleteMoneyAccount(id);
    await load();
  }

  /// Corrects the account's balance to [balance]; returns the correction entry
  /// (null when it already matched). The balances are read again after.
  Future<Transaction?> setBalance(String id, double balance) async {
    final result = await ApiService.setAccountBalance(id, balance);
    await load();
    return result.correction;
  }
}
