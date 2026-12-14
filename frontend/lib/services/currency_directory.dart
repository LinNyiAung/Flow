import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/services/api_service.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// The server's currency list (symbol, names, decimals, order, on/off). The
/// three built-ins apply until a saved copy or the server's list loads; a
/// failed load keeps what is known.
class CurrencyDirectory {
  CurrencyDirectory._();

  static const String _prefsKey = 'currency_list_v1';

  /// Loads the list from the server; tests replace it.
  static Future<List<Currency>> Function() loader = ApiService.getCurrencies;

  static List<Currency> _list = Currency.builtIns;

  /// Bumped whenever the list changed: screens listen to redraw.
  static final ValueNotifier<int> changes = ValueNotifier<int>(0);

  /// Every currency in position order, switched-off ones included.
  static List<Currency> get all => _list;

  /// The currencies that can be chosen for something new.
  static List<Currency> get active => _list.where((c) => c.active).toList();

  /// What a picker offers: the active currencies (the built-ins if none is
  /// active, which the server does not allow). For an existing thing pass its
  /// own currency as [own]: it comes first when it is switched off.
  static List<Currency> choices({Currency? own}) {
    var list = active;
    if (list.isEmpty) list = List<Currency>.of(Currency.builtIns);
    if (own != null && !list.contains(own)) list = [own, ...list];
    return list;
  }

  /// The start value of a picker for something new: [preferred] when it can be
  /// chosen, else the first active currency.
  static Currency startingCurrency(Currency preferred) {
    final list = choices();
    return list.contains(preferred) ? list.firstWhere((c) => c == preferred) : list.first;
  }

  /// The currency with [code] (any case), or null when the list does not have it.
  static Currency? byCode(String code) {
    final lower = code.toLowerCase();
    for (final c in _list) {
      if (c.code == lower) return c;
    }
    return null;
  }

  /// Reads the saved copy (before the first frame). Never throws.
  static Future<void> loadSaved() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final raw = prefs.getString(_prefsKey);
      if (raw == null) return;
      final decoded = jsonDecode(raw);
      if (decoded is! List) return;
      final items = decoded.whereType<Map>().map((m) => Currency.fromJson(Map<String, dynamic>.from(m))).toList();
      if (items.isEmpty) return;
      _use(items);
    } catch (e) {
      debugPrint('Could not read the saved currency list: $e');
    }
  }

  /// Fetches the list, saves it and tells listeners. A failure keeps what is known.
  static Future<void> refresh() async {
    try {
      final items = await loader();
      if (items.isEmpty) return;
      _use(items);
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString(_prefsKey, jsonEncode(_list.map((c) => c.toJson()).toList()));
    } catch (e) {
      debugPrint('Could not refresh the currency list: $e');
    }
  }

  static void _use(List<Currency> items) {
    final sorted = [...items]..sort((a, b) => a.position.compareTo(b.position));
    _list = List.unmodifiable(sorted);
    changes.value++;
  }

  /// Back to the built-ins (tests).
  @visibleForTesting
  static void reset() {
    _list = Currency.builtIns;
    loader = ApiService.getCurrencies;
  }
}
