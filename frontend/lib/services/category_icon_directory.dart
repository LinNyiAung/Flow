import 'package:flutter/foundation.dart' hide Category;
import 'package:flutter/widgets.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/utils/category_icons.dart';

/// Which icon key each main category has now, so lists of entries and budget
/// lines show the icon the admin gave the main (it survives a rename), not one
/// guessed from its English name. The copy is only for icons and is refreshed
/// whenever a screen that shows them opens ([CategoryIconsRefresh]); the
/// names still guess the icon until it is loaded, or for an older server, a
/// hidden main, or an entry with no id.
class CategoryIconDirectory {
  CategoryIconDirectory._();

  /// Loads the category list of a type; tests replace it.
  static Future<List<Category>> Function(TransactionType type) loader = ApiService.getCategories;

  static final Map<String, String?> _iconByMainId = {};

  /// Bumped whenever the icons were reloaded: screens listen to redraw.
  static final ValueNotifier<int> changes = ValueNotifier<int>(0);

  /// Reloads both types' lists (a failed load keeps what is already known).
  static Future<void> refresh() async {
    var loaded = false;
    for (final type in TransactionType.values) {
      try {
        for (final cat in await loader(type)) {
          final id = cat.id;
          if (id != null) {
            _iconByMainId[id] = cat.icon;
            loaded = true;
          }
        }
      } catch (_) {
        // Display only: the name guess stays.
      }
    }
    if (loaded) changes.value++;
  }

  /// Forgets everything (tests).
  @visibleForTesting
  static void reset() {
    _iconByMainId.clear();
    loader = ApiService.getCategories;
  }

  /// The icon of the main with id [mainId], else the one guessed from [fallbackName].
  static IconData iconFor(String? mainId, String fallbackName) =>
      iconForCategory(mainId == null ? null : _iconByMainId[mainId], fallbackName);
}

/// Mix into the State of a screen that shows category icons: it refreshes the
/// icon list when the screen opens and redraws when it arrives.
mixin CategoryIconsRefresh<T extends StatefulWidget> on State<T> {
  @override
  void initState() {
    super.initState();
    CategoryIconDirectory.changes.addListener(_redrawIcons);
    CategoryIconDirectory.refresh();
  }

  void _redrawIcons() {
    if (mounted) setState(() {});
  }

  @override
  void dispose() {
    CategoryIconDirectory.changes.removeListener(_redrawIcons);
    super.dispose();
  }
}
