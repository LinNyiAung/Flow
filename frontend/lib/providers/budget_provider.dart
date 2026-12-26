import 'dart:async';

import 'package:flutter/material.dart';
import 'package:frontend/models/user.dart';  // NEW: import Currency
import '../models/budget.dart';
import '../services/api_service.dart';

/// What the chips of a Budgets screen choose.
typedef _Filter = ({bool activeOnly, Currency? currency});

class BudgetProvider with ChangeNotifier {
  /// What Home reads, and a Budgets screen before a chip is touched.
  static const _Filter _unfiltered = (activeOnly: true, currency: null);

  /// The book's budgets as last read in every currency, for Home. A Budgets
  /// screen's currency never narrows it; ended ones may be in it (after "All").
  List<Budget> _bookBudgets = [];

  /// What the open Budgets screen lists: only budgets its chips allow.
  List<Budget> _budgets = [];
  BudgetSummary? _summary;
  bool _isLoading = false;
  String? _error;
  bool _errorReported = false;
  String? _errorCode;
  MultiCurrencyBudgetSummary? _multiCurrencySummary;

  /// Bumped on [reset]; responses for an older session are discarded.
  int _generation = 0;

  /// The filter each open Budgets screen shows, the last one read last.
  final Map<Object, _Filter> _views = {};

  // Answers can land in another order than they were asked for. List reads and
  // the changes made here are numbered as they come, so that an older answer
  // never replaces newer budgets.
  int _lastNumber = 0;

  /// The last create, update or delete: a read from before it may not know it.
  int _lastChange = 0;

  /// The reads [_bookBudgets] and [_budgets] are from.
  int _bookFrom = 0;
  int _screenFrom = 0;

  /// The last read begun for Home's list, and for the open Budgets screen's;
  /// the latter ends [isLoading], whatever else lands meanwhile.
  int _bookRead = 0;
  int _screenRead = 0;

  /// The filter [_budgets] goes by.
  _Filter get _filter => _views.isEmpty ? _unfiltered : _views.values.last;

  /// Clears all per-user state (called on logout / user switch).
  void reset() {
    _generation++;
    _bookBudgets = [];
    _budgets = [];
    _summary = null;
    _multiCurrencySummary = null;
    _isLoading = false;
    _error = null;
    _errorCode = null;
    _planLimit = null;
    _views.clear();
    notifyListeners();
  }

  /// [screen] lists the budgets with this filter, until [closeView].
  void showView(Object screen, {required bool activeOnly, Currency? currency}) {
    final before = _filter;
    _views.remove(screen);
    _views[screen] = (activeOnly: activeOnly, currency: currency);
    if (_filter != before) _listKnown();
  }

  /// [screen] is gone. A Budgets screen still open under it gets its own list
  /// back.
  void closeView(Object screen) {
    final before = _filter;
    _views.remove(screen);
    if (_filter == before) return;
    _listKnown();
    // Not now: a screen being disposed can't have others rebuilt.
    scheduleMicrotask(() {
      if (_views.isNotEmpty) reload();
    });
  }

  static bool _allows(_Filter filter, Budget budget) =>
      (!filter.activeOnly || budget.isActive) && (filter.currency == null || filter.currency == budget.currency);

  /// The filter changed: until its own read is back (or if that fails), lists
  /// the budgets already known that it allows.
  void _listKnown() {
    final filter = _filter;
    _budgets = _bookBudgets.where((b) => _allows(filter, b)).toList();
    _screenFrom = _bookFrom;
  }

  /// Makes a change the server confirmed in Home's list and in the screen's.
  void _change(void Function(List<Budget> list) change) {
    _lastChange = ++_lastNumber;
    change(_bookBudgets);
    change(_budgets);
  }

  /// Reads the budgets again for a screen that changed their figures
  /// elsewhere: the open Budgets screen's list with its own filter, and Home's
  /// too when that read leaves some out.
  Future<void> reload() {
    final filter = _filter;
    return Future.wait([
      fetchBudgets(activeOnly: filter.activeOnly, currency: filter.currency),
      if (filter.currency != null) fetchBudgets(activeOnly: true),
    ]);
  }

  /// Set when the last AI suggestion request was refused by the plan (locked,
  /// used up or the monthly AI limit); null otherwise.
  PlanLimitException? _planLimit;
  PlanLimitException? get planLimit => _planLimit;

  /// The Budgets screen's list, narrowed by its chips.
  List<Budget> get budgets => _budgets;
  BudgetSummary? get summary => _summary;
  bool get isLoading => _isLoading;
  String? get error => _error;

  /// The last error is one the app already reported itself (a Family-mode
  /// `no_family`): a screen must not show it again.
  bool get errorReported => _errorReported;

  /// The server's `detail.code` of the last error, or null. Decide from this,
  /// never from [error].
  String? get errorCode => _errorCode;
  MultiCurrencyBudgetSummary? get multiCurrencySummary => _multiCurrencySummary;

  /// Every budget of the book that runs today, also one over its limit, for
  /// Home: never narrowed by the Budgets screen's chips.
  List<Budget> get activeBudgets => _bookBudgets.where((b) => b.isRunning).toList();

  void _setLoading(bool loading) {
    _isLoading = loading;
    notifyListeners();
  }

  void _setError(String? error) {
    _error = error;
    if (error == null) {
      _errorReported = false;
      _errorCode = null;
    }
    notifyListeners();
  }

  /// Sets [error] from a failed call, remembering whether the app already
  /// said it itself (see [errorReported]).
  void _setErrorFrom(Object e) {
    _errorReported = e is ApiException && e.reported;
    _errorCode = e is ApiException ? e.code : null;
    _error = e.toString().replaceAll('Exception: ', '');
    notifyListeners();
  }

  Future<void> fetchMultiCurrencySummary() async {
  final gen = _generation;
  try {
    final result = await ApiService.getMultiCurrencyBudgetsSummary();
    if (gen != _generation) return;
    _multiCurrencySummary = result;
    notifyListeners();
  } catch (e) {
    print("Error fetching multi-currency budgets summary: $e");
  }
}

  Future<AIBudgetSuggestion?> getAISuggestions({
    required BudgetPeriod period,
    required DateTime startDate,
    DateTime? endDate,
    List<String>? includeCategories,
    int analysisMonths = 3,
    String? userContext,
    required Currency currency,  // NEW - make it required
  }) async {
    _planLimit = null;
    _setLoading(true);
    _setError(null);

    try {
      final suggestion = await ApiService.getAIBudgetSuggestions(
        period: period,
        startDate: startDate,
        endDate: endDate,
        includeCategories: includeCategories,
        analysisMonths: analysisMonths,
        userContext: userContext,
        currency: currency,  // NEW
      );

      _setLoading(false);
      return suggestion;
    } catch (e) {
      if (e is PlanLimitException) _planLimit = e;
      _setErrorFrom(e);
      _setLoading(false);
      return null;
    }
  }

  Future<bool> createBudget({
    required String name,
    required BudgetPeriod period,
    required DateTime startDate,
    DateTime? endDate,
    required List<CategoryBudget> categoryBudgets,
    required double totalBudget,
    String? description,
    bool autoCreateEnabled = false,
    bool autoCreateWithAi = false,
    required Currency currency,  // NEW - make it required
    String? saveKey,
  }) async {
    _setLoading(true);
    _setError(null);
    final gen = _generation;

    try {
      final budget = await ApiService.createBudget(
        name: name,
        period: period,
        startDate: startDate,
        endDate: endDate,
        categoryBudgets: categoryBudgets,
        totalBudget: totalBudget,
        description: description,
        autoCreateEnabled: autoCreateEnabled,
        autoCreateWithAi: autoCreateWithAi,
        currency: currency,  // NEW
        saveKey: saveKey,
      );

      if (gen != _generation) return true;
      _change((list) {
        // A read may have brought it already.
        list.removeWhere((b) => b.id == budget.id);
        if (identical(list, _bookBudgets) || _allows(_filter, budget)) list.insert(0, budget);
      });
      await fetchSummary(currency: currency);  // NEW: fetch summary for this currency
      if (gen == _generation) _setLoading(false);
      return true;
    } catch (e) {
      if (gen == _generation && e is ApiException && e.isAlreadySaved) {
        // An earlier try was stored: read the budgets that have it.
        _lastChange = ++_lastNumber;
        await Future.wait([reload(), fetchSummary(currency: currency)]);
      }
      if (gen != _generation) return false;
      _setErrorFrom(e);
      _setLoading(false);
      return false;
    }
  }

  /// Reads the budget list. The answer goes to Home's list when it covers
  /// every currency, and to the open Budgets screen's when its chips (as they
  /// are by then) ask for exactly this; often to both. An answer older than
  /// what a list shows is dropped, and one from before a change made here is
  /// asked for again.
  Future<void> fetchBudgets({
    bool activeOnly = false,
    BudgetPeriod? period,
    Currency? currency,  // NEW - optional filter
  }) async {
    final _Filter filter = (activeOnly: activeOnly, currency: currency);
    final forHome = period == null && currency == null;
    bool forScreen() => period == null && filter == _filter;
    final read = ++_lastNumber;
    if (forHome) _bookRead = read;
    // A read for Home alone shows no spinner or error on the Budgets screen.
    if (forScreen()) {
      _screenRead = read;
      _setLoading(true);
      _setError(null);
    }
    final gen = _generation;
    var again = false;

    try {
      final result = await ApiService.getBudgets(
        activeOnly: activeOnly,
        period: period,
        currency: currency,  // NEW
      );
      if (gen != _generation) return;
      if (read < _lastChange) {
        // Unless a read begun since the change is to bring it.
        again = (forHome && _bookRead < _lastChange) || (forScreen() && _screenRead < _lastChange);
      } else {
        if (forHome && read > _bookFrom) {
          _bookBudgets = result;
          _bookFrom = read;
        }
        if (forScreen() && read > _screenFrom) {
          _budgets = [...result];
          _screenFrom = read;
        }
      }
    } catch (e) {
      if (gen != _generation) return;
      if (read == _screenRead) _setErrorFrom(e);
    }
    if (read == _screenRead) _isLoading = false;
    notifyListeners();
    if (again) await fetchBudgets(activeOnly: activeOnly, period: period, currency: currency);
  }

  Future<void> fetchSummary({Currency? currency}) async {  // NEW: add currency parameter
    final gen = _generation;
    try {
      final result = await ApiService.getBudgetsSummary(currency: currency);
      if (gen != _generation) return;
      _summary = result;
      notifyListeners();
    } catch (e) {
      print("Error fetching budget summary: $e");
    }
  }

  Future<Budget?> getBudget(String budgetId) async {
    try {
      return await ApiService.getBudget(budgetId);
    } catch (e) {
      _setErrorFrom(e);
      return null;
    }
  }

  Future<bool> updateBudget({
    required String budgetId,
    String? name,
    List<CategoryBudget>? categoryBudgets,
    double? totalBudget,
    String? description,
    bool? autoCreateEnabled,
    bool? autoCreateWithAi,
  }) async {
    _setLoading(true);
    _setError(null);
    final gen = _generation;

    try {
      final updatedBudget = await ApiService.updateBudget(
        budgetId: budgetId,
        name: name,
        categoryBudgets: categoryBudgets,
        totalBudget: totalBudget,
        description: description,
        autoCreateEnabled: autoCreateEnabled,
        autoCreateWithAi: autoCreateWithAi,
      );

      if (gen != _generation) return true;
      _change((list) {
        final index = list.indexWhere((b) => b.id == budgetId);
        if (index != -1) list[index] = updatedBudget;
      });

      await fetchSummary(currency: updatedBudget.currency);  // NEW: use budget's currency
      if (gen == _generation) _setLoading(false);
      return true;
    } catch (e) {
      if (gen != _generation) return false;
      _setErrorFrom(e);
      _setLoading(false);
      return false;
    }
  }

  Future<bool> deleteBudget(String budgetId) async {
    _setLoading(true);
    _setError(null);
    final gen = _generation;

    try {
      // Get the budget's currency before deleting. The budget may not be in
      // the cached lists (e.g. opened from a notification) — then the
      // default summary.
      Currency? budgetCurrency;
      for (final b in [..._budgets, ..._bookBudgets]) {
        if (b.id == budgetId) {
          budgetCurrency = b.currency;
          break;
        }
      }

      await ApiService.deleteBudget(budgetId);
      if (gen != _generation) return true;
      _change((list) => list.removeWhere((b) => b.id == budgetId));

      await fetchSummary(currency: budgetCurrency);
      if (gen == _generation) _setLoading(false);
      return true;
    } catch (e) {
      if (gen != _generation) return false;
      _setErrorFrom(e);
      _setLoading(false);
      return false;
    }
  }

  Future<void> refreshBudget(String budgetId) async {
    try {
      await ApiService.refreshBudget(budgetId);
      await reload();
    } catch (e) {
      print("Error refreshing budget: $e");
    }
  }

  void clearError() {
    _error = null;
    _errorReported = false;
    _errorCode = null;
    notifyListeners();
  }
}