import 'package:flutter/material.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/services/currency_directory.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/money.dart';

/// Asks which currency to turn [amount] into, and at what rate; null when
/// cancelled. [own]: a currency always offered (the entry's own).
Future<({Currency currency, double rate})?> showConvertCurrencyDialog(
  BuildContext context, {
  required Currency from,
  required double amount,
  Currency? own,
}) =>
    showDialog(
      context: context,
      builder: (_) => _ConvertCurrencyDialog(from: from, amount: amount, own: own),
    );

class _ConvertCurrencyDialog extends StatefulWidget {
  const _ConvertCurrencyDialog({required this.from, required this.amount, this.own});

  final Currency from;
  final double amount;
  final Currency? own;

  @override
  State<_ConvertCurrencyDialog> createState() => _ConvertCurrencyDialogState();
}

class _ConvertCurrencyDialogState extends State<_ConvertCurrencyDialog> {
  final _rateController = TextEditingController();
  Currency? _to;
  String? _toError;
  String? _rateError;

  @override
  void dispose() {
    _rateController.dispose();
    super.dispose();
  }

  double? get _rate {
    final rate = double.tryParse(_rateController.text.trim());
    return rate != null && rate > 0 && rate.isFinite ? rate : null;
  }

  void _submit() {
    final l = AppLocalizations.of(context);
    final to = _to;
    final rate = _rate;
    if (to != null && rate != null) {
      Navigator.pop(context, (currency: to, rate: rate));
      return;
    }
    setState(() {
      _toError = to == null ? l.convertCurrencyRequired : null;
      _rateError = rate != null
          ? null
          : _rateController.text.trim().isEmpty
              ? l.convertRateRequired
              : l.pleaseEnterValidExchangeRate;
    });
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final language = Localizations.localeOf(context).languageCode;
    final to = _to;
    final rate = _rate;
    return AlertDialog(
      title: Text(l.convertCurrency),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Container(
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(color: AppTheme.trackFor(context), borderRadius: BorderRadius.circular(8)),
              child: Row(
                children: [
                  Text(l.current, style: TextStyle(color: scheme.onSurfaceVariant)),
                  Expanded(
                    child: Text(
                      '${widget.from.symbol} ${widget.from.labelFor(language)}',
                      textAlign: TextAlign.end,
                      style: const TextStyle(fontWeight: FontWeight.bold),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 16),
            Text(l.convertTo, style: const TextStyle(fontWeight: FontWeight.w600)),
            const SizedBox(height: 8),
            DropdownButtonFormField<Currency>(
              isExpanded: true,
              hint: Text(l.selectTargetCurrency),
              value: to,
              decoration: InputDecoration(errorText: _toError, errorMaxLines: 2),
              items: [
                for (final currency in CurrencyDirectory.choices(own: widget.own))
                  if (currency != widget.from)
                    DropdownMenuItem(
                      value: currency,
                      child: Text('${currency.symbol} - ${currency.labelFor(language)}'),
                    ),
              ],
              onChanged: (value) => setState(() {
                _to = value;
                _toError = null;
              }),
            ),
            const SizedBox(height: 16),
            Text(l.exchangeRate, style: const TextStyle(fontWeight: FontWeight.w600)),
            const SizedBox(height: 8),
            TextField(
              controller: _rateController,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              decoration: InputDecoration(
                hintText: l.egExchangeRateHint,
                // An example to follow, so it has to be readable.
                hintStyle: TextStyle(color: scheme.onSurfaceVariant),
                prefixText: '1 ${widget.from.symbol} = ',
                suffixText: to?.symbol ?? '',
                errorText: _rateError,
                errorMaxLines: 2,
              ),
              onChanged: (_) => setState(() => _rateError = null),
            ),
            const SizedBox(height: 12),
            if (to != null && rate != null)
              Container(
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(color: scheme.primaryContainer, borderRadius: BorderRadius.circular(8)),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(l.preview,
                        style: TextStyle(fontWeight: FontWeight.w600, color: AppTheme.jadeLabelFor(context))),
                    const SizedBox(height: 4),
                    Text(
                      '${formatMoney(widget.amount, widget.from)} → ${formatMoney(widget.amount * rate, to)}',
                      style: const TextStyle(fontWeight: FontWeight.bold),
                    ),
                  ],
                ),
              ),
          ],
        ),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: Text(l.dialogCancel)),
        FilledButton(onPressed: _submit, child: Text(l.convert)),
      ],
    );
  }
}
