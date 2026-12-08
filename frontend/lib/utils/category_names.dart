import 'package:flutter/widgets.dart';
import 'package:frontend/models/report.dart';
import 'package:frontend/services/localization_service.dart';

/// The label to show for a category: the Myanmar name when the language is
/// "my" and one is set, else the English name. Display only: the English name
/// is what is sent to the server, and ids drive all grouping and matching.
String categoryName(String english, String? myanmar, String languageCode) {
  if (languageCode == 'my' && myanmar != null && myanmar.trim().isNotEmpty) return myanmar;
  return english;
}

/// [categoryName] in the app's current language.
String categoryLabel(BuildContext context, String english, String? myanmar) =>
    categoryName(english, myanmar, AppLocalizations.of(context).locale.languageCode);

/// A report row's label: "Main > Sub" with both names in the current language
/// (the label as sent when the server's text doesn't split into main and sub).
String reportCategoryLabel(BuildContext context, CategoryBreakdown row) {
  final sub = row.subCategory;
  if (sub == null) return categoryLabel(context, row.category, row.subCategoryMy);
  return categoryPathLabel(
    context,
    main: row.mainCategory,
    mainMy: row.mainCategoryMy,
    sub: sub,
    subMy: row.subCategoryMy,
  );
}

/// "Main > Sub" (or any [separator]) with both names in the current language.
String categoryPathLabel(
  BuildContext context, {
  required String main,
  String? mainMy,
  required String sub,
  String? subMy,
  String separator = ' > ',
}) =>
    '${categoryLabel(context, main, mainMy)}$separator${categoryLabel(context, sub, subMy)}';
