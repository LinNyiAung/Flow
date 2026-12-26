import 'package:flutter/material.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:provider/provider.dart';

/// Reads again what an entry changes (Home's list, the balances, the week's
/// spending, the accounts, Ko Toe Pwar's data): for a form that was left with
/// `maybeStoredResult`. A list of the caller's own is still the caller's to
/// read.
void readEntriesAgain(BuildContext context) {
  Provider.of<TransactionProvider>(context, listen: false).readAgain(context);
  Provider.of<AccountProvider?>(context, listen: false)?.load();
}
