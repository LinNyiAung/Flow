import 'package:flutter/widgets.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/family_entries.dart';
import 'package:provider/provider.dart';

/// The account part of an entry row's subtitle, or null for none.
///
/// * Personal book: the name of the account it is on.
/// * Family book: "Paid by (name)" when a member paid it from their own
///   account, and never an account name: a family row carries no personal
///   account.
String? entryAccountNote(BuildContext context, AppLocalizations l, Transaction t, {required bool familyBook}) {
  if (familyBook) {
    final by = t.addedBy;
    if (t.paidByMoveId == null || by == null) return null;
    return l.accountPaidBy(memberRefName(l, by, Provider.of<FamilyProvider?>(context, listen: false)));
  }
  final id = t.accountId;
  if (id == null) return null;
  return Provider.of<AccountProvider?>(context)?.byId(id)?.name;
}
