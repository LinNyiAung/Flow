import 'package:frontend/models/user.dart';
import 'package:intl/intl.dart';

/// The key of the keypads that takes the last digit away.
const String deleteKey = '⌫';

/// The digits an amount can have, without the dot.
const int maxAmountDigits = 12;

/// The keys of the last row of a keypad: `000` where [decimals] (of the
/// currency) is 0, else the dot.
List<String> lastKeypadRow(int decimals) => [decimals == 0 ? '000' : '.', '0', deleteKey];

/// The typed amount [text] after [key] was pressed: a digit, `000`, `.` or
/// [deleteKey]. A key that can't be typed there changes nothing. [decimals]
/// are those of the currency.
String typeAmount(String text, String key, {required int decimals}) {
  if (key == deleteKey) {
    if (text.isEmpty) return text;
    final shorter = text.substring(0, text.length - 1);
    // No dot is left behind in a currency without decimals (kyat), where an
    // older amount may still carry some.
    return decimals == 0 && shorter.endsWith('.') ? shorter.substring(0, shorter.length - 1) : shorter;
  }
  if (key == '.') {
    if (decimals == 0 || text.contains('.')) return text;
    return text.isEmpty ? '0.' : '$text.';
  }
  if (key == '000') {
    if (text.isEmpty || text == '0') return text;
    // As many as still fit.
    for (var i = 0; i < 3; i++) {
      text = typeAmount(text, '0', decimals: decimals);
    }
    return text;
  }
  final dot = text.indexOf('.');
  if (dot >= 0 && text.length - dot - 1 >= decimals) return text;
  if (text.replaceAll('.', '').length >= maxAmountDigits) return text;
  return text == '0' ? key : '$text$key';
}

/// The typed amount [text] as it is shown: "4,500", "0" while it is empty.
String shownAmount(String text) {
  final dot = text.indexOf('.');
  final whole = dot == -1 ? text : text.substring(0, dot);
  final grouped = NumberFormat('#,##0', 'en_US').format(int.tryParse(whole) ?? 0);
  return dot == -1 ? grouped : '$grouped.${text.substring(dot + 1)}';
}

/// The number that was typed; null when there is none.
double? typedAmount(String text) =>
    double.tryParse(text.endsWith('.') ? text.substring(0, text.length - 1) : text);

/// [amount] as typed text in [currency]: its decimals, without trailing zeros.
String amountAsTyped(double amount, Currency currency) {
  var s = amount.toStringAsFixed(currency.decimals);
  if (s.contains('.')) {
    s = s.replaceFirst(RegExp(r'0+$'), '');
    if (s.endsWith('.')) s = s.substring(0, s.length - 1);
  }
  return s;
}

/// Cuts the typed decimals that [currency] does not have.
String trimAmountTo(String text, Currency currency) {
  final dot = text.indexOf('.');
  if (dot == -1) return text;
  if (currency.decimals == 0) return text.substring(0, dot);
  final end = dot + 1 + currency.decimals;
  return end >= text.length ? text : text.substring(0, end);
}
