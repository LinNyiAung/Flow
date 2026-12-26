import 'package:flutter/widgets.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:provider/provider.dart';

/// Whether the app shows the family book (the entries on screen belong to
/// it). False where the family providers aren't in the tree.
bool showsFamilyBook(BuildContext context, {bool listen = true}) =>
    Provider.of<BookModeProvider?>(context, listen: listen)?.isFamily ?? false;

/// A family-wallet move leg's label in the family book (and the fallback in
/// the personal one), from the book it is in and its type: money into the
/// family wallet is the personal outflow and the family inflow.
String moveLabel(AppLocalizations l, Transaction t, {required bool familyBook}) {
  final intoFamily = familyBook ? t.type == TransactionType.inflow : t.type == TransactionType.outflow;
  return intoFamily ? l.transferToFamily : l.transferFromFamily;
}

/// Whether the signed-in person may change (edit or delete) [t]: always in a
/// personal book; in the family book whoever added it. An admin may too, but
/// only when the adder is no longer an active account member of the family
/// (former, a placeholder, unknown, or no recorded adder), exactly as the
/// server says. Tests status and kind, never role.
bool canChangeEntry(Transaction t, {required bool familyBook, FamilyProvider? family}) {
  if (!familyBook) return true;
  if (family == null) return false;
  final adderId = t.addedBy?.memberId;
  final me = family.me?.id;
  if (me != null && adderId == me) return true;
  if (!family.isAdmin) return false;
  if (adderId == null) return true;
  for (final m in family.members) {
    if (m.id == adderId) return !(m.isActive && m.isAccount);
  }
  return true;
}

/// Whether the signed-in person made move leg [t] (only they can undo it): a
/// personal leg is always theirs; a family leg when they added it.
bool madeMove(Transaction t, {required bool familyBook, FamilyProvider? family}) {
  if (!familyBook) return true;
  final me = family?.me?.id;
  return me != null && t.addedBy?.memberId == me;
}

/// Whether [a] and [b] name the same members, in any order.
bool sameMembers(List<String> a, List<String> b) => a.length == b.length && a.toSet().containsAll(b);

/// [ref]'s name, with "(former)" when the family lists them as a former member.
String memberRefName(AppLocalizations l, FamilyMemberRef ref, FamilyProvider? family) {
  for (final m in family?.members ?? const <FamilyMember>[]) {
    if (m.id == ref.memberId) {
      return m.isFormer ? l.familyFormerName(ref.displayName) : ref.displayName;
    }
  }
  return ref.displayName;
}

/// "Whole family" for no tags, else the names of the tagged members in the
/// family's order (former ones marked; unknown ids skipped).
String forWhomSummary(AppLocalizations l, List<String> forWhom, FamilyProvider? family) {
  if (forWhom.isEmpty) return l.wholeFamily;
  final names = <String>[];
  for (final m in family?.members ?? const <FamilyMember>[]) {
    if (forWhom.contains(m.id)) names.add(m.isFormer ? l.familyFormerName(m.displayName) : m.displayName);
  }
  return names.isEmpty ? l.wholeFamily : names.join(', ');
}

/// The message for a refused move, undo or entry: the server's own (already
/// localized) `detail.message` for every `move_*` and `account_*` code, except
/// a read-only family, which has the app's own banner wording.
String moveErrorMessage(AppLocalizations l, Object error) {
  if (error is ApiException) {
    if (error.code == 'family_read_only') return l.familyReadOnlyBanner;
    if (error.message.trim().isNotEmpty && (error.code != null || error.statusCode == null)) {
      return error.message.trim();
    }
  }
  return l.genericErrorOccurred;
}
