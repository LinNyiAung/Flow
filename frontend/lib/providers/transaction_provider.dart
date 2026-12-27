import 'package:flutter/material.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/recurring_transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:provider/provider.dart';
import '../models/transaction.dart';
import '../models/voice_image_models.dart';
import '../services/api_service.dart';
import '../providers/chat_provider.dart'; // Add this import for AI integration

class TransactionProvider with ChangeNotifier {
  List<Transaction> _transactions = [];
  // The server may have more entries than [_transactions]: the last fetch
  // filled its limit.
  bool _moreOnServer = false;
  bool _listFailed = false;
  // Every outflow from the last 7 days, for Home's Spending pace card (the
  // recent list above is capped, so it can miss days in a busy week).
  List<Transaction> _weekOutflows = [];
  bool _weekKnown = false;
  bool _weekFailed = false;
  int _weekRequestId = 0;
  Balance? _balance;
  bool _balanceFailed = false;
  bool _isLoading = false;
  String? _error;

  /// Bumped on [reset]; responses for an older session are discarded.
  int _generation = 0;
  // Latest balance request; an older response (e.g. for the previous default
  // currency) must not overwrite a newer one.
  int _balanceRequestId = 0;

  // Error of the last create/update/delete only. [error] is shared with
  // background fetches (e.g. Home's refresh), so a form screen reads this one
  // to report why *its* save failed.
  String? _writeError;
  String? _writeErrorCode;
  bool _writeOutcomeUnknown = false;

  List<Transaction> get transactions => _transactions;

  /// The last read of [transactions] failed: an empty list says nothing then.
  bool get listFailed => _listFailed;

  List<Transaction> get weekOutflows => _weekOutflows;

  /// Whether [weekOutflows] was ever read; until then it is empty without
  /// saying that nothing was spent.
  bool get weekKnown => _weekKnown;

  /// The last read of [weekOutflows] failed, with nothing read before.
  bool get weekFailed => _weekFailed && !weekKnown;

  /// Null until it was read (that is not zero).
  Balance? get balance => _balance;

  /// The last read of [balance] failed, with nothing read before.
  bool get balanceFailed => _balanceFailed && balance == null;

  /// The balance when it is one in [currency]; null while that is not known.
  Balance? balanceIn(Currency currency) => balance?.currency == currency ? balance : null;

  /// The last try to load the balance failed, and there is none in [currency].
  bool balanceFailedIn(Currency currency) => _balanceFailed && balanceIn(currency) == null;

  bool get isLoading => _isLoading;
  String? get error => _error;
  String? get writeError => _writeError;

  /// The server's `detail.code` of the last failed write (e.g.
  /// `entry_changed`), or null. Decide from this, never from [writeError].
  String? get writeErrorCode => _writeErrorCode;

  /// Whether the last failed write got no answer that says if it was stored.
  bool get writeOutcomeUnknown => _writeOutcomeUnknown;

  /// Clears all per-user state (called on logout / user switch).
  void reset() {
    _generation++;
    _transactions = [];
    _moreOnServer = false;
    _listFailed = false;
    _weekOutflows = [];
    _weekKnown = false;
    _weekFailed = false;
    _balance = null;
    _balanceFailed = false;
    _isLoading = false;
    _error = null;
    _writeError = null;
    _writeErrorCode = null;
    _writeOutcomeUnknown = false;
    notifyListeners();
  }

  // Helper to update loading state
  void _setLoading(bool loading) {
    _isLoading = loading;
    notifyListeners();
  }

  // Helper to update error state
  void _setError(String? error) {
    _error = error;
    notifyListeners();
  }

  // Error state for create/update/delete: sets both the shared [error] (kept
  // for existing listeners) and [writeError].
  void _setWriteError(String? error, {String? code, bool outcomeUnknown = false}) {
    _writeError = error;
    _writeErrorCode = error == null ? null : code;
    _writeOutcomeUnknown = outcomeUnknown;
    _setError(error);
  }

  // Helper method to refresh AI data after transaction operations
  void _refreshAiData(BuildContext? context) {
    if (context != null) {
      try {
        Provider.of<ChatProvider>(context, listen: false).refreshAiData();
      } catch (e) {
        print('Error refreshing AI data: $e');
      }
    }
  }

  /// Reads what a save changes: it was stored, or may have been, without this
  /// provider being told what.
  Future<void> readAgain(BuildContext context) {
    _refreshAiData(context);
    return _readFigures();
  }

  Future<void> _readFigures() => Future.wait([fetchTransactions(), fetchBalance(), fetchWeekSpending()]);

  /// The server's order: date, then when it was recorded, then id.
  static int _newestFirst(Transaction a, Transaction b) {
    final byDate = b.date.compareTo(a.date);
    if (byDate != 0) return byDate;
    final byCreated = b.createdAt.compareTo(a.createdAt);
    return byCreated != 0 ? byCreated : b.id.compareTo(a.id);
  }

  /// Puts [transaction] where the server lists it, replacing its older copy.
  /// One older than every row here is left out while the server has more:
  /// entries that are not loaded may come before it.
  void _place(Transaction transaction) {
    final others = [for (final t in _transactions) if (t.id != transaction.id) t];
    if (_moreOnServer && _transactions.isNotEmpty && _newestFirst(transaction, _transactions.last) > 0) {
      _transactions = others;
      return;
    }
    final before = others.indexWhere((t) => _newestFirst(transaction, t) < 0);
    _transactions = others..insert(before == -1 ? others.length : before, transaction);
  }

  // Note: filtered / paginated lists (Transactions screen, analytics) are
  // kept local to their screens — this list is Home's unfiltered recent set.

  // Create a new transaction - UPDATED with context parameter
  Future<bool> createTransaction({
  required TransactionType type,
  required String mainCategory,
  required String subCategory,
  String? categoryId,
  required DateTime date,
  String? description,
  required double amount,
  required Currency currency,  // NEW
  BuildContext? context,
  TransactionRecurrence? recurrence,
  List<String>? forWhom,
  String? accountId,
  BookMode? bookOverride,
  String? saveKey,
}) async {
  _setLoading(true);
  _setWriteError(null);
  final gen = _generation;
  // An entry added to the other book (New entry's book chip) never joins
  // this list, which shows the app's current book.
  final otherBook = bookOverride != null && bookOverride != ApiService.bookMode;

  try {
    final transaction = await ApiService.createTransaction(
      type: type,
      mainCategory: mainCategory,
      subCategory: subCategory,
      categoryId: categoryId,
      date: date,
      description: description,
      amount: amount,
      currency: currency,  // NEW
      recurrence: recurrence,
      forWhom: forWhom,
      accountId: accountId,
      bookOverride: otherBook ? bookOverride : null,
      saveKey: saveKey,
    );

    // Signed out meanwhile: the list is not this person's any more.
    if (gen != _generation) return true;
    if (!otherBook) _place(transaction);
    await Future.wait([fetchBalance(), fetchWeekSpending()]);
    
    _refreshAiData(context);
    
    _setLoading(false);
    return true;
  } catch (e) {
    if (gen == _generation && e is ApiException && e.isAlreadySaved) {
      // An earlier try was stored: read what it changed.
      if (context != null && context.mounted) _refreshAiData(context);
      await _readFigures();
    }
    // Another person's, or another book's, by now; the reason a family entry
    // was refused is still the form's to show.
    if (gen != _generation && !(e is ApiException && e.reported)) return false;
    _setWriteError(
      e.toString().replaceAll('Exception: ', ''),
      code: e is ApiException ? e.code : null,
      outcomeUnknown: e is ApiException && e.outcomeUnknown,
    );
    _setLoading(false);
    return false;
  }
}

  /// Stores several entries, and [moves] between the person's own accounts, at
  /// once: all of them, or none.
  Future<bool> createTransactions(
    List<ExtractedTransactionData> entries, {
    List<ExtractedTransactionData> moves = const [],
    BuildContext? context,
    BookMode? bookOverride,
    String? saveKey,
  }) =>
      _storeTogether(
        (book) async => (await ApiService.batchCreateTransactions(
          transactions: entries,
          moves: moves,
          bookOverride: book,
          saveKey: saveKey,
        ))
            .transactions,
        context: context,
        bookOverride: bookOverride,
        readsList: moves.isNotEmpty,
      );

  /// Splits a stored entry into [parts] (see [ApiService.splitTransaction]).
  Future<bool> splitTransaction(
    String transactionId,
    List<EntryPart> parts, {
    BuildContext? context,
    BookMode? bookOverride,
    String? saveKey,
  }) =>
      _storeTogether(
        (book) => ApiService.splitTransaction(transactionId, parts: parts, bookOverride: book, saveKey: saveKey),
        context: context,
        bookOverride: bookOverride,
      );

  /// Sends several entries in one request ([send] gets the book when it is not
  /// the app's), and takes them into the list. [readsList]: the answer does not
  /// hold all that is new in it (the two sides of a move).
  Future<bool> _storeTogether(
    Future<List<Transaction>> Function(BookMode? book) send, {
    BuildContext? context,
    BookMode? bookOverride,
    bool readsList = false,
  }) async {
    _setLoading(true);
    _setWriteError(null);
    final gen = _generation;
    final otherBook = bookOverride != null && bookOverride != ApiService.bookMode;
    try {
      final stored = await send(otherBook ? bookOverride : null);
      // Signed out meanwhile: the list is not this person's any more.
      if (gen != _generation) return true;
      if (!otherBook) stored.forEach(_place);
      if (context != null && context.mounted) _refreshAiData(context);
      await Future.wait([if (readsList) fetchTransactions(), fetchBalance(), fetchWeekSpending()]);
      _setLoading(false);
      return true;
    } catch (e) {
      if (gen == _generation && e is ApiException && e.isAlreadySaved) {
        // An earlier try was stored: read what it changed.
        if (context != null && context.mounted) _refreshAiData(context);
        await _readFigures();
      }
      // As in [createTransaction].
      if (gen != _generation && !(e is ApiException && e.reported)) return false;
      _setWriteError(
        e.toString().replaceAll('Exception: ', ''),
        code: e is ApiException ? e.code : null,
        outcomeUnknown: e is ApiException && e.outcomeUnknown,
      );
      _setLoading(false);
      return false;
    }
  }

  // Update an existing transaction - UPDATED with context parameter
Future<bool> updateTransaction({
  required String transactionId,
  TransactionType? type,
  String? mainCategory,
  String? subCategory,
  String? categoryId,
  DateTime? date,
  String? description,
  double? amount,
  Currency? currency,  // NEW
  BuildContext? context,
  List<String>? forWhom,
  String? accountId,
  BookMode? bookOverride,
}) async {
  _setLoading(true);
  _setWriteError(null);
  final otherBook = bookOverride != null && bookOverride != ApiService.bookMode;

  try {
    final updatedTransaction = await ApiService.updateTransaction(
      transactionId: transactionId,
      type: type,
      mainCategory: mainCategory,
      subCategory: subCategory,
      categoryId: categoryId,
      date: date,
      description: description,
      amount: amount,
      currency: currency,  // NEW
      forWhom: forWhom,
      accountId: accountId,
      bookOverride: bookOverride,
    );

    // One that wasn't listed joins only if it is newer than the oldest here;
    // one of the other book never does.
    final listed = _transactions.any((t) => t.id == transactionId);
    if (listed || (!otherBook && _transactions.isNotEmpty && _newestFirst(updatedTransaction, _transactions.last) < 0)) {
      _place(updatedTransaction);
    }

    await Future.wait([fetchBalance(), fetchWeekSpending()]);
    
    _refreshAiData(context);
    
    _setLoading(false);
    return true;
  } catch (e) {
    _setWriteError(e.toString().replaceAll('Exception: ', ''), code: e is ApiException ? e.code : null);
    _setLoading(false);
    return false;
  }
}

  // Delete a transaction - UPDATED with context parameter
  Future<bool> deleteTransaction(String transactionId, {BuildContext? context, BookMode? bookOverride}) async {
    _setLoading(true);
    _setWriteError(null);

    try {
      await ApiService.deleteTransaction(transactionId, bookOverride: bookOverride);
      _transactions.removeWhere((t) => t.id == transactionId);
      await Future.wait([fetchBalance(), fetchWeekSpending()]);
      
      // Refresh AI data after deleting transaction
      _refreshAiData(context);
      
      _setLoading(false);
      return true;
    } catch (e) {
      _setWriteError(e.toString().replaceAll('Exception: ', ''), code: e is ApiException ? e.code : null);
      _setLoading(false);
      return false;
    }
  }

  /// Undoes a move the user made: both legs go together. Throws the
  /// server's refusal (an [ApiException] with its code) for the caller to
  /// explain; on success both legs leave the list and the balance reloads.
  Future<void> undoMove(String moveId, {BuildContext? context}) async {
    // Looked up before the request: [context] may be gone once it answers.
    ChatProvider? chat;
    if (context != null) {
      try {
        chat = Provider.of<ChatProvider>(context, listen: false);
      } catch (_) {
        // No chat in the tree (tests): nothing to refresh.
      }
    }
    await ApiService.undoMove(moveId);
    _transactions.removeWhere((t) => t.moveId == moveId);
    _weekOutflows = _weekOutflows.where((t) => t.moveId != moveId).toList();
    notifyListeners();
    await Future.wait([fetchBalance(), fetchWeekSpending()]);
    chat?.refreshAiData();
  }

  // Fetch all transactions for the user, optionally filtered by type and date range
  Future<void> fetchTransactions({
  TransactionType? type,
  DateTime? startDate,
  DateTime? endDate,
  Currency? currency,  // NEW
  int? limit,
  int? skip,
}) async {
  _setLoading(true);
  _setError(null);
  final gen = _generation;

  try {
    final int nonNullableLimit = limit ?? 50;
    final int nonNullableSkip = skip ?? 0;

    final result = await ApiService.getTransactions(
      type: type,
      startDate: startDate,
      endDate: endDate,
      currency: currency,  // NEW
      limit: nonNullableLimit,
      skip: nonNullableSkip,
    );
    if (gen != _generation) return;
    _transactions = result;
    _moreOnServer = result.length >= nonNullableLimit;
    _listFailed = false;
    _setLoading(false);
  } catch (e) {
    if (gen != _generation) return;
    _listFailed = true;
    _setError(e.toString().replaceAll('Exception: ', ''));
    _setLoading(false);
  }
}

  // Fetch every outflow from the last 7 calendar days (all currencies) for
  // the Spending pace card. Bounds are the phone's local day boundaries, as
  // the list screen's filter uses (transaction dates are local date-times).
  Future<void> fetchWeekSpending({DateTime? today}) async {
    final gen = _generation;
    final requestId = ++_weekRequestId;
    _weekFailed = false; // loading again
    final now = today ?? DateTime.now();
    try {
      final result = await ApiService.getTransactions(
        type: TransactionType.outflow,
        startDate: DateTime(now.year, now.month, now.day - 6),
        endDate: DateTime(now.year, now.month, now.day), // today, all of it (sent as a day)
        limit: 10000,
      );
      if (gen != _generation || requestId != _weekRequestId) return;
      // A move between accounts is not spending.
      _weekOutflows = result.where((t) => !t.isMove).toList();
      _weekKnown = true;
      notifyListeners();
    } catch (e) {
      debugPrint("Error fetching week spending: $e");
      if (gen != _generation || requestId != _weekRequestId) return;
      _weekFailed = true;
      notifyListeners();
    }
  }

  // Fetch a single transaction by ID
  Future<Transaction?> getTransaction(String transactionId) async {
    try {
      return await ApiService.getTransaction(transactionId);
    } catch (e) {
      _setError(e.toString().replaceAll('Exception: ', ''));
      return null;
    }
  }

  // Fetch the user's financial balance and totals
Future<void> fetchBalance({Currency? currency}) async {
  final gen = _generation;
  final requestId = ++_balanceRequestId;
  _balanceFailed = false; // loading again
  try {
    final result = await ApiService.getBalance(currency: currency);
    if (gen != _generation || requestId != _balanceRequestId) return;
    _balance = result;
    notifyListeners();
  } catch (e) {
    debugPrint("Error fetching balance: $e");
    if (gen != _generation || requestId != _balanceRequestId) return;
    _balanceFailed = true;
    notifyListeners();
  }
}

  // Clear any displayed error message
  void clearError() {
    _error = null;
    notifyListeners();
  }
}