import 'package:flutter/material.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/category_icons.dart';
import 'package:frontend/utils/category_names.dart';
import 'package:frontend/widgets/entry_sheet.dart';

/// A category as it was picked: the main and sub names, the sub's id (null
/// from an older server), and what they are shown with.
class CategoryPick {
  const CategoryPick({required this.main, required this.sub, this.id, this.mainMy, this.subMy, this.icon});

  final String main;
  final String sub;
  final String? id;
  final String? mainMy;
  final String? subMy;

  /// The main's icon key.
  final String? icon;

  /// Whether both are the same category: by id, or by the names when either
  /// has no id.
  bool isSame(CategoryPick? other) {
    if (other == null) return false;
    if (id != null && other.id != null) return id == other.id;
    return main == other.main && sub == other.sub;
  }
}

/// Picks a category in a panel: a search field, then every group with its
/// categories. Null when it was closed without picking. [chosen] is solid;
/// [loading] gives the list when it is still being read: until then the panel
/// shows [categories], or that it is loading when there are none.
Future<CategoryPick?> showCategorySheet(
  BuildContext context, {
  required List<Category> categories,
  Future<List<Category>>? loading,
  CategoryPick? chosen,
}) =>
    showEntrySheet<CategoryPick>(
      context,
      title: AppLocalizations.of(context).pickCategoryTitle,
      scrolls: false,
      builder: (_) => _CategoryList(categories: categories, loading: loading, chosen: chosen),
    );

class _CategoryList extends StatefulWidget {
  const _CategoryList({required this.categories, this.loading, this.chosen});

  final List<Category> categories;
  final Future<List<Category>>? loading;
  final CategoryPick? chosen;

  @override
  State<_CategoryList> createState() => _CategoryListState();
}

class _CategoryListState extends State<_CategoryList> {
  final _search = TextEditingController();
  final _chosenKey = GlobalKey();
  bool _shownChosen = false;

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  /// The categories of [group] that [query] leaves: all of them when the
  /// group's own name has it. English and Myanmar names both count, whatever
  /// the app's language.
  static List<CategoryPick> _found(Category group, String query) {
    bool has(String? name) => name != null && name.toLowerCase().contains(query);
    final whole = query.isEmpty || has(group.mainCategory) || has(group.nameMy);
    return [
      for (final (name, id) in group.subChoices)
        if (whole || has(name) || has(group.subById(id)?.nameMy))
          CategoryPick(
            main: group.mainCategory,
            sub: name,
            id: id,
            mainMy: group.nameMy,
            subMy: group.subById(id)?.nameMy,
            icon: group.icon,
          ),
    ];
  }

  /// Once, when the list is first there: the chosen one is brought into sight.
  void _showChosen() {
    if (_shownChosen) return;
    _shownChosen = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      final chip = _chosenKey.currentContext;
      if (chip == null) return;
      Scrollable.ensureVisible(chip, alignmentPolicy: ScrollPositionAlignmentPolicy.keepVisibleAtEnd);
    });
  }

  @override
  Widget build(BuildContext context) => LayoutBuilder(
        builder: (context, room) => Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            // Large text over a keyboard leaves room for the list too.
            ConstrainedBox(
              constraints: BoxConstraints(maxHeight: room.maxHeight / 2),
              child: SingleChildScrollView(
                padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
                // The hint names the field only while it is empty.
                child: MergeSemantics(
                  child: Semantics(
                    label: _search.text.isEmpty ? null : AppLocalizations.of(context).searchCategories,
                    child: TextField(
                      controller: _search,
                      textInputAction: TextInputAction.search,
                      onChanged: (_) => setState(() {}),
                      decoration: InputDecoration(
                        prefixIcon: const Icon(Icons.search_rounded, size: 22),
                        hintText: AppLocalizations.of(context).searchCategories,
                      ),
                    ),
                  ),
                ),
              ),
            ),
            Expanded(
              child: FutureBuilder<List<Category>>(
                future: widget.loading,
                initialData: widget.categories,
                builder: (context, read) => _groups(
                  context,
                  read.data ?? widget.categories,
                  isLoading: read.connectionState == ConnectionState.waiting,
                ),
              ),
            ),
          ],
        ),
      );

  Widget _groups(BuildContext context, List<Category> categories, {required bool isLoading}) {
    final l = AppLocalizations.of(context);
    final muted = Theme.of(context).colorScheme.onSurfaceVariant;
    Widget message(String text) => SingleChildScrollView(
          padding: const EdgeInsets.all(24),
          child: Center(child: Text(text, textAlign: TextAlign.center, style: TextStyle(color: muted))),
        );
    if (categories.isEmpty) {
      return isLoading ? const Center(child: CircularProgressIndicator()) : message(l.noCategoriesLabel);
    }
    final query = _search.text.trim().toLowerCase();
    final groups = [
      for (final group in categories) (group, _found(group, query)),
    ].where((g) => g.$2.isNotEmpty).toList();
    if (groups.isEmpty) {
      return message(query.isEmpty ? l.noCategoriesLabel : l.categoryNoMatch(_search.text.trim()));
    }
    _showChosen();
    return SingleChildScrollView(
      keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
      padding: const EdgeInsets.fromLTRB(16, 4, 16, 16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          for (final (i, (group, picks)) in groups.indexed) ...[
            if (i > 0) const SizedBox(height: 18),
            Semantics(
              header: true,
              child: Text(
                categoryLabel(context, group.mainCategory, group.nameMy),
                style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: muted),
              ),
            ),
            const SizedBox(height: 8),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [for (final pick in picks) _chip(context, pick)],
            ),
          ],
        ],
      ),
    );
  }

  Widget _chip(BuildContext context, CategoryPick pick) {
    final selected = pick.isSame(widget.chosen);
    final chip = SheetChip(
      icon: iconForCategory(pick.icon, pick.main),
      label: categoryLabel(context, pick.sub, pick.subMy),
      selected: selected,
      padding: const EdgeInsets.fromLTRB(10, 6, 14, 6),
      onTap: () => Navigator.pop(context, pick),
    );
    return selected ? KeyedSubtree(key: _chosenKey, child: chip) : chip;
  }
}
