import 'package:frontend/models/account.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/family_entries.dart';

/// Where a move's money came from and went to, as names for a row or the
/// detail view. A side is null when it can't be told from what is on screen.
class MoveEnds {
  final String? from;
  final String? to;

  const MoveEnds({this.from, this.to});

  bool get complete => from != null && to != null;
}

/// The two ends of the move that leg [t] belongs to.
///
/// * Personal book: the person's own accounts by name (from [accounts]), and
///   "Family wallet" for the wallet. A move between two own accounts has a leg
///   on each; the other one is looked up in [siblings] (same move id, other
///   direction), and is unknown when it isn't there.
/// * Family book: the family wallet and the member who moved the money (their
///   name, never any personal account).
MoveEnds moveEnds(
  AppLocalizations l,
  Transaction t, {
  required bool familyBook,
  required List<Account> accounts,
  List<Transaction> siblings = const [],
  FamilyProvider? family,
}) {
  final wallet = l.accountFamilyWallet;
  final out = t.type == TransactionType.outflow;
  if (familyBook) {
    final who = t.addedBy == null ? null : memberRefName(l, t.addedBy!, family);
    return out ? MoveEnds(from: wallet, to: who) : MoveEnds(from: who, to: wallet);
  }
  String? nameOf(String? id) {
    if (id == null) return null;
    for (final a in accounts) {
      if (a.id == id) return a.name;
    }
    return null;
  }

  final mine = nameOf(t.accountId);
  if (t.moveKind != 'own_accounts') {
    return out ? MoveEnds(from: mine, to: wallet) : MoveEnds(from: wallet, to: mine);
  }
  String? other;
  for (final s in siblings) {
    if (s.moveId == t.moveId && s.id != t.id && s.type != t.type) {
      other = nameOf(s.accountId);
      break;
    }
  }
  return out ? MoveEnds(from: mine, to: other) : MoveEnds(from: other, to: mine);
}

/// The "From → To" line of a move row. An unknown end of a move between two
/// own accounts falls back to "Between my accounts"; in the family book the
/// leg's own label ("Moved to family wallet").
String moveRouteText(
  AppLocalizations l,
  Transaction t, {
  required bool familyBook,
  required List<Account> accounts,
  List<Transaction> siblings = const [],
  FamilyProvider? family,
}) {
  if (familyBook) return moveLabel(l, t, familyBook: true);
  final ends = moveEnds(l, t, familyBook: false, accounts: accounts, siblings: siblings, family: family);
  if (ends.complete) return '${ends.from} → ${ends.to}';
  if (t.moveKind == 'own_accounts') return l.moveBetweenMine;
  return moveLabel(l, t, familyBook: false);
}
