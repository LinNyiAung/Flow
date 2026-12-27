import 'dart:math' as math;

import 'package:frontend/models/user.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/widgets/amount_entry_dialog.dart';
import 'package:frontend/widgets/entry_rows.dart' show smallestUnit;

/// A typed amount in [currency] (null: not known yet), or what to say at its
/// field: the one way the forms read one. Nothing is dropped or guessed (see
/// [parseAmountInput]), so what is saved is what the person sees.
///
/// [zero]: nothing is an amount too. [minus]: so is less than nothing (an
/// account's balance). [stored]: the amount there is already, which may have
/// more decimals than the currency (an older app allowed that) and can stay.
({double? value, String? problem}) readTypedAmount(
  String text,
  Currency? currency,
  AppLocalizations l, {
  bool zero = false,
  bool minus = false,
  double? stored,
}) {
  final typed = text.trim();
  final below = minus && typed.startsWith('-');
  final read = parseAmountInput(below ? typed.substring(1) : typed, decimals: math.max(2, currency?.decimals ?? 2));
  final size = zero && read.error == AmountInputError.notPositive ? 0.0 : read.value;
  if (size == null) {
    return (
      value: null,
      problem: read.error == AmountInputError.ambiguous ? l.amountAmbiguousFormat : l.pleaseEnterAValidAmount,
    );
  }
  final amount = below && size != 0 ? -size : size;
  int hundredths(double value) => (value * 100).round();
  if (currency != null &&
      hundredths(amount) % smallestUnit(currency) != 0 &&
      (stored == null || hundredths(amount) != hundredths(stored))) {
    return (value: null, problem: l.amountTooManyDecimals(currency.displayCode));
  }
  return (value: amount, problem: null);
}
