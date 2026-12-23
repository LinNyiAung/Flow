import 'package:flutter/material.dart';
import 'package:frontend/models/user.dart';  // NEW: import Currency
import '../models/budget.dart';
import '../services/api_service.dart';

class BudgetProvider with ChangeNotifier {
  List<Budget> _budgets = [];
  BudgetSummary? _summary;
  bool _isLoading = false;
  String? _error;
  bool _errorReported = false;
  Currency? _selectedCurrency;  // NEW: track selected currency for filtering
  MultiCurrencyBudgetSummary? _multiCurrencySummary;

  /// Bumped on [reset]; responses for an older session are discarded.
  int _generation = 0;

  /// The filter each open Budgets screen shows, the last one read last.
  final Map<Object, ({bool activeOnly, Currency? currency})> _views = {};

  /// Clears all per-user state (called on logout / user switch).
  void reset() {
    _generation++;
    _budgets = [];
    _summary = null;
    _multiCurrencySummary = null;
    _selectedCurrency = null;
    _isLoading = false;
    _error = null;
    _planLimit = null;
    _views.clear();
    notifyListeners();
  }

  /// [screen] lists the budgets with this filter, until [closeView].
  void showView(Object screen, {required bool activeOnly, Currency? currency}) {
    _views.remove(screen);
    _views[screen] = (activeOnly: activeOnly, currency: currency);
  }

  void closeView(Object screen) => _views.remove(screen);

  /// Reads the list again for a screen that changed budget figures elsewhere:
  /// with the filter of the open Budgets screen, so the list still matches its
  /// chips; the active budgets when none is open.
  Future<void> reload() {
    final view = _views.isEmpty ? null : _views.values.last;
    return fetchBudgets(activeOnly: view?.activeOnly ?? true, currency: view?.currency);
  }

  /// Set when the last AI suggestion request was refused by the plan (locked,
  /// used up or the monthly AI limit); null otherwise.
  PlanLimitException? _planLimit;
  PlanLimitException? get planLimit => _planLimit;

  List<Budget> get budgets => _budgets;
  BudgetSummary? get summary => _summary;
  bool get isLoading => _isLoading;
  String? get error => _error;

  /// The last error is one the app already reported itself (a Family-mode
  /// `no_family`): a screen must not show it again.
  bool get errorReported => _errorReported;
  Currency? get selectedCurrency => _selectedCurrency;  // NEW
  MultiCurrencyBudgetSummary? get multiCurrencySummary => _multiCurrencySummary;

  List<Budget> get activeBudgets => _budgets
      .where((b) => b.isActive && b.status == BudgetStatus.active)
      .toList();
  List<Budget> get upcomingBudgets => _budgets
      .where((b) => b.isUpcoming || b.status == BudgetStatus.upcoming)
      .toList();
  List<Budget> get completedBudgets =>
      _budgets.where((b) => b.status == BudgetStatus.completed).toList();
  List<Budget> get exceededBudgets =>
      _budgets.where((b) => b.status == BudgetStatus.exceeded).toList();

  void _setLoading(bool loading) {
    _isLoading = loading;
    notifyListeners();
  }

  void _setError(String? error) {
    _error = error;
    if (error == null) _errorReported = false;
    notifyListeners();
  }

  /// Sets [error] from a failed call, remembering whether the app already
  /// said it itself (see [errorReported]).
  void _setErrorFrom(Object e) {
    _errorReported = e is ApiException && e.reported;
    _error = e.toString().replaceAll('Exception: ', '');
    notifyListeners();
  }

  // NEW: Set selected currency for filtering
  void setSelectedCurrency(Currency currency) {
    _selectedCurrency = currency;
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
  }) async {
    _setLoading(true);
    _setError(null);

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
      );

      _budgets.insert(0, budget);
      await fetchSummary(currency: currency);  // NEW: fetch summary for this currency
      _setLoading(false);
      return true;
    } catch (e) {
      _setErrorFrom(e);
      _setLoading(false);
      return false;
    }
  }

  Future<void> fetchBudgets({
    bool activeOnly = false,
    BudgetPeriod? period,
    Currency? currency,  // NEW - optional filter
  }) async {
    _setLoading(true);
    _setError(null);
    final gen = _generation;

    try {
      final result = await ApiService.getBudgets(
        activeOnly: activeOnly,
        period: period,
        currency: currency,  // NEW
      );
      if (gen != _generation) return;
      _budgets = result;
      _setLoading(false);
    } catch (e) {
      if (gen != _generation) return;
      _setErrorFrom(e);
      _setLoading(false);
    }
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

      final index = _budgets.indexWhere((b) => b.id == budgetId);
      if (index != -1) {
        _budgets[index] = updatedBudget;
      }

      await fetchSummary(currency: updatedBudget.currency);  // NEW: use budget's currency
      _setLoading(false);
      return true;
    } catch (e) {
      _setErrorFrom(e);
      _setLoading(false);
      return false;
    }
  }

  Future<bool> deleteBudget(String budgetId) async {
    _setLoading(true);
    _setError(null);

    try {
      // Get the budget's currency before deleting. The budget may not be in
      // the cached list (e.g. opened from a notification or a filtered
      // list) — then fall back to the selected currency / default summary.
      Currency? budgetCurrency;
      for (final b in _budgets) {
        if (b.id == budgetId) {
          budgetCurrency = b.currency;
          break;
        }
      }

      await ApiService.deleteBudget(budgetId);
      _budgets.removeWhere((b) => b.id == budgetId);

      await fetchSummary(currency: budgetCurrency ?? _selectedCurrency);
      _setLoading(false);
      return true;
    } catch (e) {
      _setErrorFrom(e);
      _setLoading(false);
      return false;
    }
  }

  Future<void> refreshBudget(String budgetId) async {
    try {
      await ApiService.refreshBudget(budgetId);
      await fetchBudgets(currency: _selectedCurrency);  // NEW: refresh with selected currency
    } catch (e) {
      print("Error refreshing budget: $e");
    }
  }

  void clearError() {
    _error = null;
    _errorReported = false;
    notifyListeners();
  }
}