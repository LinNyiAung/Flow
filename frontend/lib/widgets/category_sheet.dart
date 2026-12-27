import 'package:flutter/material.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/category_icons.dart';
import 'package:frontend/utils/category_names.dart';
import 'package:frontend/widgets/app_bottom_sheet.dart';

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

/// Picks a category in a bottom sheet: the main ones, then the subs of the one
/// tapped. Null when it was closed without picking. [chosen] is ticked;
/// [loading] says that [categories] is empty because it is still being read.
Future<CategoryPick?> showCategorySheet(
  BuildContext context, {
  required List<Category> categories,
  bool loading = false,
  CategoryPick? chosen,
}) {
  final localizations = AppLocalizations.of(context);
  Category? viewing;
  return showAppBottomSheet<CategoryPick>(
    context: context,
    builder: (sheetContext) {
      return StatefulBuilder(
        builder: (context, setSheetState) {
          final scheme = Theme.of(context).colorScheme;
          final main = viewing;
          return SizedBox(
            height: MediaQuery.of(context).size.height * 0.7,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                if (main == null)
                  // Large text on a small phone leaves room for the list.
                  ConstrainedBox(
                    constraints: BoxConstraints(maxHeight: MediaQuery.of(context).size.height * 0.25),
                    child: SingleChildScrollView(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(localizations.pickCategoryTitle, style: Theme.of(context).textTheme.titleLarge),
                          SizedBox(height: 4),
                          Text(
                            localizations.thenChooseSubCategoryHint,
                            style: TextStyle(fontSize: 13, color: scheme.onSurfaceVariant),
                          ),
                        ],
                      ),
                    ),
                  )
                else
                  Row(
                    children: [
                      Tooltip(
                        message: localizations.goBack,
                        child: InkWell(
                          onTap: () => setSheetState(() => viewing = null),
                          borderRadius: BorderRadius.circular(18),
                          child: Container(
                            width: 36,
                            height: 36,
                            decoration: BoxDecoration(color: AppTheme.trackFor(context), shape: BoxShape.circle),
                            child: Icon(Icons.arrow_back_rounded, size: 20),
                          ),
                        ),
                      ),
                      SizedBox(width: 12),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              categoryLabel(context, main.mainCategory, main.nameMy),
                              style: Theme.of(context).textTheme.titleMedium,
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                            ),
                            Text(
                              localizations.chooseSubCategoryTitle,
                              style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                SizedBox(height: 14),
                Expanded(
                  child: Container(
                    decoration: BoxDecoration(
                      color: Theme.of(context).cardTheme.color,
                      borderRadius: BorderRadius.circular(16),
                    ),
                    clipBehavior: Clip.antiAlias,
                    child: main == null
                        ? (categories.isEmpty
                            ? Center(
                                child: loading
                                    ? CircularProgressIndicator()
                                    : Text(localizations.noCategoriesLabel, style: TextStyle(color: scheme.onSurfaceVariant)),
                              )
                            : ListView.separated(
                                itemCount: categories.length,
                                separatorBuilder: (_, __) => Divider(height: 1, indent: 66),
                                itemBuilder: (context, index) {
                                  final cat = categories[index];
                                  return ListTile(
                                    leading: Container(
                                      width: 36,
                                      height: 36,
                                      decoration: BoxDecoration(
                                        color: scheme.secondaryContainer,
                                        shape: BoxShape.circle,
                                      ),
                                      child: Icon(iconForCategory(cat.icon, cat.mainCategory), size: 20, color: AppTheme.accentFor(sheetContext)),
                                    ),
                                    title: Text(
                                      categoryLabel(context, cat.mainCategory, cat.nameMy),
                                      style: TextStyle(fontWeight: FontWeight.w600),
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                    ),
                                    subtitle: Text(
                                      localizations.subCategoriesCount(cat.subCategories.length),
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                    ),
                                    trailing: Icon(Icons.chevron_right_rounded, color: AppTheme.hintFor(context)),
                                    onTap: () => setSheetState(() => viewing = cat),
                                  );
                                },
                              ))
                        : ListView.separated(
                            itemCount: main.subChoices.length,
                            separatorBuilder: (_, __) => Divider(height: 1, indent: 16),
                            itemBuilder: (context, index) {
                              final (name, id) = main.subChoices[index];
                              final pick = CategoryPick(
                                main: main.mainCategory,
                                sub: name,
                                id: id,
                                mainMy: main.nameMy,
                                subMy: main.subById(id)?.nameMy,
                                icon: main.icon,
                              );
                              return ListTile(
                                title: Text(
                                  categoryLabel(context, name, pick.subMy),
                                  style: TextStyle(fontWeight: FontWeight.w600),
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                ),
                                trailing: pick.isSame(chosen) ? Icon(Icons.check_circle_rounded, color: AppTheme.accentFor(sheetContext)) : null,
                                onTap: () => Navigator.pop(sheetContext, pick),
                              );
                            },
                          ),
                  ),
                ),
              ],
            ),
          );
        },
      );
    },
  );
}
