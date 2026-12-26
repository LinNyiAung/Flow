import 'package:intl/intl.dart';
import 'package:frontend/models/user.dart';

/// The app's one way to show an amount of money.
///
/// - The symbol comes first, then the number with the currency's decimals
///   ("Ks90,150" with 0, "$1,300.00" and "฿52.50" with 2). A code the list does
///   not know has no symbol and two decimals ("5.00").
/// - A minus goes before the symbol: "-$46.84", never "$-46.84".
/// - [showPlus] adds "+" to positive amounts ("+$8.80"), for gains/changes.
/// - Neither sign shows when the amount rounds to zero ("Ks0", "$0.00").
///
/// Display only: stored values and what's sent to the server are untouched.
String formatMoney(num amount, Currency currency, {bool showPlus = false}) {
  final number = formatMoneyNumber(amount.abs(), currency);
  final sign = roundsToZero(amount, currency)
      ? ''
      : amount < 0
          ? '-'
          : (showPlus && amount > 0 ? '+' : '');
  return '$sign${currency.symbol}$number';
}

/// The digits of [formatMoney] without symbol or sign ("1,300.00", "90,150"),
/// for layouts that draw the symbol themselves.
String formatMoneyNumber(num amount, Currency currency) => _formatFor(currency).format(amount);

/// A short figure for charts, where [formatMoney] doesn't fit: "Ks936K",
/// "Ks1.25M", "$1.5K", "฿300". The sign comes first and a minus before it, as in
/// [formatMoney]; K, M and B mean thousand, million and billion, the same in
/// both app languages. Below a thousand it reads as [formatMoney] does, a
/// whole amount without its zeros.
String formatMoneyCompact(num amount, Currency currency) {
  final rounded = double.parse(amount.abs().toStringAsFixed(currency.decimals));
  final String number;
  if (rounded >= 1000) {
    number = _compact.format(rounded);
  } else if (rounded == rounded.truncateToDouble()) {
    number = rounded.toStringAsFixed(0);
  } else {
    number = formatMoneyNumber(rounded, currency);
  }
  final minus = amount < 0 && rounded != 0 ? '-' : '';
  return '$minus${currency.symbol}$number';
}

final NumberFormat _compact = NumberFormat.compact(locale: 'en_US');

/// Whether [amount] reads as zero once rounded for display: to the currency's
/// decimals (from the currency list). So a rounded-away amount shows no sign ("-Ks0",
/// "+$0.00"), and "over by" checks can ignore an excess too small to show.
bool roundsToZero(num amount, Currency currency) =>
    _formatFor(currency).format(amount.abs()) == _formatFor(currency).format(0);

/// Whether [spent] is over [cap] by an amount that shows: at least one unit of
/// the currency's last decimal. So "Over by Ks0" never appears; a smaller
/// excess reads as "Remaining Ks0".
bool isOverCap(num spent, num cap, Currency currency) => spent > cap && !roundsToZero(spent - cap, currency);

final Map<int, NumberFormat> _formats = {};

/// One format per number of decimals: `#,##0` for 0, else `#,##0.` + zeros.
NumberFormat _formatFor(Currency currency) {
  final d = currency.decimals;
  return _formats.putIfAbsent(
    d,
    () => NumberFormat(d <= 0 ? '#,##0' : '#,##0.${'0' * d}', 'en_US'),
  );
}

/// [amount] as text to send: the currency's decimals, no grouping, never more
/// than [amount] ("87500" in kyat, "12.50" in dollars). For a share of what is
/// there, which rounding up would overdraw.
String formatAmountWithin(double amount, Currency currency) {
  var scale = 1.0;
  for (var i = 0; i < currency.decimals; i++) {
    scale *= 10;
  }
  // The small addition is for binary fractions (0.29 * 100 is 28.999…).
  return ((amount * scale + 1e-6).floorToDouble() / scale).toStringAsFixed(currency.decimals);
}

/// A stored [amount] as typed text: the currency's decimals at least, two at
/// most, trailing zeros beyond the currency's decimals trimmed. Keeps the
/// value as it was saved (an older build allowed cents on kyat).
String formatStoredAmount(double amount, Currency currency) {
  var s = amount.toStringAsFixed(2);
  var frac = s.length - s.indexOf('.') - 1;
  while (frac > currency.decimals && s.endsWith('0')) {
    s = s.substring(0, s.length - 1);
    frac--;
  }
  if (s.endsWith('.')) s = s.substring(0, s.length - 1);
  return s;
}
