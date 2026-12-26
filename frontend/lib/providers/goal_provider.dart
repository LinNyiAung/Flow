import 'package:flutter/material.dart';
import 'package:frontend/models/user.dart';  // NEW - import Currency
import '../models/goal.dart';
import '../services/api_service.dart';

class GoalProvider with ChangeNotifier {
  List<Goal> _goals = [];
  GoalsSummary? _summary;
  bool _isLoading = false;
  String? _error;
  bool _errorReported = false;
  String? _errorCode;

  /// The contributions that got no answer, by goal, amount (negative: taken
  /// out) and what the goal was shown to hold: the key each was sent with. The
  /// same one sent again, also from a sheet opened anew, goes with the same key
  /// and so is stored once. Once the goal shows another amount it is a new one,
  /// also when the goal holds the old amount again later (see [_seen]).
  final Map<(String, double, double?), _Unanswered> _unanswered = {};

  /// Numbers the calls that answer with goals, in the order they start.
  int _calls = 0;
  MultiCurrencyGoalsSummary? _multiCurrencySummary;

  /// Bumped on [reset]; responses for an older session are discarded.
  int _generation = 0;

  /// Clears all per-user state (called on logout / user switch).
  void reset() {
    _generation++;
    _goals = [];
    _goalsOf = _failedOf = null;
    _summary = null;
    _multiCurrencySummary = null;
    _isLoading = false;
    _error = null;
    _errorReported = false;
    _errorCode = null;
    _unanswered.clear();
    notifyListeners();
  }

  /// What the last answer that came, and the last that failed, were asked for.
  (GoalStatus?, Currency?)? _goalsOf;
  (GoalStatus?, Currency?)? _failedOf;

  /// Whether these goals could not be read, so that [goals] says nothing about
  /// them. False when an earlier answer for the same ones is still there.
  bool loadFailed({GoalStatus? statusFilter, Currency? currency}) =>
      _failedOf == (statusFilter, currency) && _goalsOf != _failedOf;

  MultiCurrencyGoalsSummary? get multiCurrencySummary => _multiCurrencySummary;

  List<Goal> get goals => _goals;
  GoalsSummary? get summary => _summary;
  bool get isLoading => _isLoading;
  String? get error => _error;

  /// The last error is one the app already reported itself (a Family-mode
  /// `no_family`): a screen must not show it again.
  bool get errorReported => _errorReported;

  /// The server's `detail.code` of the last error, or null. Decide from this,
  /// never from [error].
  String? get errorCode => _errorCode;

  List<Goal> get activeGoals => _goals.where((g) => g.status == GoalStatus.active).toList();
  List<Goal> get achievedGoals => _goals.where((g) => g.status == GoalStatus.achieved).toList();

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

  /// Puts [goal] in place of its older copy in the list; false when the list
  /// has none.
  bool _replace(Goal goal) {
    final index = _goals.indexWhere((g) => g.id == goal.id);
    if (index == -1) return false;
    _goals[index] = goal;
    return true;
  }

  /// The [call] answered that the goal holds [amount]. A contribution without
  /// an answer is forgotten when the goal has changed since and is back at the
  /// amount it was sent at. While the goal holds another amount it is kept: a
  /// screen may still show the old one. [changed]: a contribution was just
  /// stored, so the goal changed even if no other amount was ever read. An
  /// answer older than what is known already says nothing.
  void _seen(int call, String goalId, double amount, {bool changed = false}) {
    _unanswered.removeWhere((contribution, sent) {
      final (id, _, shown) = contribution;
      if (id != goalId || call < sent.knownFrom) return false;
      sent.knownFrom = call;
      if (changed || shown != amount) sent.goalChanged = true;
      return sent.goalChanged && shown == amount;
    });
  }

  Future<void> fetchMultiCurrencySummary() async {
  final gen = _generation;
  try {
    final result = await ApiService.getMultiCurrencyGoalsSummary();
    if (gen != _generation) return;
    _multiCurrencySummary = result;
    notifyListeners();
  } catch (e) {
    print("Error fetching multi-currency goals summary: $e");
  }
}

  Future<bool> createGoal({
    required String name,
    required double targetAmount,
    DateTime? targetDate,
    required GoalType goalType,
    double initialContribution = 0.0,
    required Currency currency,  // NEW
    String? saveKey,
  }) async {
    _setLoading(true);
    _setError(null);
    final gen = _generation;

    try {
      final goal = await ApiService.createGoal(
        name: name,
        targetAmount: targetAmount,
        targetDate: targetDate,
        goalType: goalType,
        initialContribution: initialContribution,
        currency: currency,  // NEW
        saveKey: saveKey,
      );

      // Signed out meanwhile: the list is not this person's any more.
      if (gen != _generation) return true;
      if (!_replace(goal)) _goals.insert(0, goal);
      await fetchSummary();
      await fetchMultiCurrencySummary();
      _setLoading(false);
      return true;
    } catch (e) {
      // Another person's, or another book's, by now. An error that the app has
      // said itself is kept: the form must not say it a second time.
      if (gen != _generation && !(e is ApiException && e.reported)) return false;
      _setErrorFrom(e);
      _setLoading(false);
      return false;
    }
  }

  Future<void> fetchGoals({
    GoalStatus? statusFilter,
    Currency? currency,  // NEW
  }) async {
    _setLoading(true);
    _setError(null);
    final gen = _generation;
    final call = ++_calls;
    final asked = (statusFilter, currency);

    try {
      final result = await ApiService.getGoals(
        statusFilter: statusFilter,
        currency: currency,  // NEW
      );
      if (gen != _generation) return;
      _goals = result;
      _goalsOf = asked;
      if (_failedOf == asked) _failedOf = null;
      for (final goal in result) {
        _seen(call, goal.id, goal.currentAmount);
      }
      _setLoading(false);
    } catch (e) {
      if (gen != _generation) return;
      _failedOf = asked;
      _setErrorFrom(e);
      _setLoading(false);
    }
  }

  Future<void> fetchSummary({Currency? currency}) async {  // NEW - add currency parameter
    final gen = _generation;
    try {
      final result = await ApiService.getGoalsSummary(currency: currency);
      if (gen != _generation) return;
      _summary = result;
      notifyListeners();
    } catch (e) {
      print("Error fetching goals summary: $e");
    }
  }

  Future<Goal?> getGoal(String goalId) async {
    final gen = _generation;
    final call = ++_calls;
    try {
      final goal = await ApiService.getGoal(goalId);
      if (gen == _generation) {
        _seen(call, goal.id, goal.currentAmount);
        if (_replace(goal)) notifyListeners();
      }
      return goal;
    } catch (e) {
      _setErrorFrom(e);
      return null;
    }
  }

  Future<bool> updateGoal({
    required String goalId,
    String? name,
    double? targetAmount,
    DateTime? targetDate,
    GoalType? goalType,
  }) async {
    _setLoading(true);
    _setError(null);

    try {
      final updatedGoal = await ApiService.updateGoal(
        goalId: goalId,
        name: name,
        targetAmount: targetAmount,
        targetDate: targetDate,
        goalType: goalType,
      );

      final index = _goals.indexWhere((g) => g.id == goalId);
      if (index != -1) {
        _goals[index] = updatedGoal;
      }

      await fetchSummary();
      await fetchMultiCurrencySummary();
      _setLoading(false);
      return true;
    } catch (e) {
      _setErrorFrom(e);
      _setLoading(false);
      return false;
    }
  }

  /// [shownAmount]: what the goal holds on the screen it is sent from.
  /// [saveKey]: the sheet's own, used unless this very contribution was already
  /// sent without an answer (see [_unanswered]).
  Future<bool> contributeToGoal({
    required String goalId,
    required double amount,
    double? shownAmount,
    String? saveKey,
  }) async {
    _setLoading(true);
    _setError(null);
    final gen = _generation;
    final call = ++_calls;
    final contribution = (goalId, amount, shownAmount);
    final key = _unanswered[contribution]?.key ?? saveKey;
    // Its answer may be that of the first try, with nothing stored now.
    final again = _unanswered.values.any((sent) => sent.key == key);

    try {
      final updatedGoal = await ApiService.contributeToGoal(
        goalId: goalId,
        amount: amount,
        saveKey: key,
      );

      // Signed out meanwhile: the list is not this person's any more.
      if (gen != _generation) return true;
      _unanswered.removeWhere((_, sent) => sent.key == key);
      _seen(call, goalId, updatedGoal.currentAmount, changed: !again);
      _replace(updatedGoal);

      await fetchSummary();
      await fetchMultiCurrencySummary();
      _setLoading(false);
      return true;
    } catch (e) {
      if (gen == _generation && e is ApiException) {
        if (e.outcomeUnknown && key != null) _unanswered[contribution] ??= _Unanswered(key, call);
        if (e.isAlreadySaved) {
          _unanswered.removeWhere((_, sent) => sent.key == key);
          // An earlier try was stored: read what it changed.
          await Future.wait([getGoal(goalId), fetchSummary(), fetchMultiCurrencySummary()]);
        }
      }
      // Another person's, or another book's, by now. An error that the app has
      // said itself is kept: the form must not say it a second time.
      if (gen != _generation && !(e is ApiException && e.reported)) return false;
      _setErrorFrom(e);
      _setLoading(false);
      return false;
    }
  }

  Future<bool> deleteGoal(String goalId) async {
    _setLoading(true);
    _setError(null);

    try {
      await ApiService.deleteGoal(goalId);
      _goals.removeWhere((g) => g.id == goalId);
      await fetchSummary();
      await fetchMultiCurrencySummary();
      _setLoading(false);
      return true;
    } catch (e) {
      _setErrorFrom(e);
      _setLoading(false);
      return false;
    }
  }

  void clearError() {
    _error = null;
    _errorReported = false;
    _errorCode = null;
    notifyListeners();
  }
}

/// A contribution that got no answer: the key it was sent with, the latest call
/// that told what its goal holds (first its own), and whether the goal has held
/// another amount since.
class _Unanswered {
  _Unanswered(this.key, this.knownFrom);

  final String key;
  int knownFrom;
  bool goalChanged = false;
}
