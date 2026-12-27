import 'package:flutter/foundation.dart';
import 'package:frontend/models/repeat.dart';
import 'package:frontend/services/api_service.dart';

/// The current book's repeats. Book data: cleared when the book changes or
/// the person signs out ([reset]).
///
/// [load] records a failure in [error]; [update], [stop] and [delete] throw the
/// [ApiException] (its message is the server's); the first two return the
/// repeat as the server has it.
class RepeatProvider extends ChangeNotifier {
  List<Repeat> _items = [];
  bool _loading = false;
  bool _loaded = false;
  String? _error;

  /// Bumped on [reset]; answers for an older book are dropped.
  int _generation = 0;

  /// Active first, then the stopped and ended ones (the server's order).
  List<Repeat> get items => _items;
  bool get isLoading => _loading;
  bool get loaded => _loaded;
  String? get error => _error;

  void reset() {
    _generation++;
    _items = [];
    _loading = false;
    _loaded = false;
    _error = null;
    notifyListeners();
  }

  Future<void> load() async {
    final generation = _generation;
    _loading = true;
    _error = null;
    notifyListeners();
    try {
      final items = await ApiService.getRepeats();
      if (generation != _generation) return;
      _items = items;
      _loaded = true;
    } catch (e) {
      if (generation != _generation) return;
      _error = e.toString().replaceAll('Exception: ', '');
    }
    _loading = false;
    notifyListeners();
  }

  Future<Repeat> update(String id, Map<String, dynamic> fields) async {
    final repeat = await ApiService.updateRepeat(id, fields);
    await _refreshAfterChange(repeat);
    return repeat;
  }

  Future<Repeat> stop(String id) async {
    final repeat = await ApiService.stopRepeat(id);
    await _refreshAfterChange(repeat);
    return repeat;
  }

  /// One that is no longer there (deleted on another phone) is as good as
  /// deleted.
  Future<void> delete(String id) async {
    try {
      await ApiService.deleteRepeat(id);
    } on ApiException catch (e) {
      if (e.code != 'not_found') rethrow;
    }
    _items = [for (final r in _items) if (r.id != id) r];
    notifyListeners();
    await load();
  }

  /// Shows [repeat] in its place at once, then reads the list again (its
  /// order and next dates come from the server).
  Future<void> _refreshAfterChange(Repeat repeat) async {
    _items = [for (final r in _items) r.id == repeat.id ? repeat : r];
    notifyListeners();
    await load();
  }
}
