import 'dart:async';

import 'package:flutter/material.dart';
import 'package:frontend/screens/transactions/add_transaction_screen.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/read_again.dart';
import 'package:frontend/utils/refresh_home.dart';
import 'package:frontend/widgets/save_guard.dart' show maybeStoredResult;

/// Opens the new entry form with [navigator], for a place that is not Home (a
/// tapped notice, the end of the welcome guide): a saved entry is said, and
/// shown on Home, as when Home opened the form. Done when the form is closed.
Future<void> openNewEntry(NavigatorState navigator, {Widget Function()? page}) async {
  final saved = await navigator.push<Object?>(
    MaterialPageRoute(builder: (_) => page?.call() ?? const AddTransactionScreen()),
  );
  // A navigator that is gone has no context to ask.
  if (saved == null || !navigator.mounted) return;
  final context = navigator.context;
  if (!context.mounted) return;
  // Left after a try that may have been stored.
  if (saved == maybeStoredResult) readEntriesAgain(context);
  if (saved != true) return;
  unawaited(refreshHomeFigures(context));
  ScaffoldMessenger.maybeOf(context)
      ?.showSnackBar(SnackBar(content: Text(AppLocalizations.of(context).transactionAdded)));
}
