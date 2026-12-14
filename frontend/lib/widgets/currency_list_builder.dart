import 'package:flutter/widgets.dart';
import 'package:frontend/services/currency_directory.dart';

/// Rebuilds [builder] whenever the server's currency list changes, so a picker
/// always shows the list as it is now.
class CurrencyListBuilder extends StatelessWidget {
  final WidgetBuilder builder;

  const CurrencyListBuilder({super.key, required this.builder});

  @override
  Widget build(BuildContext context) => ValueListenableBuilder<int>(
        valueListenable: CurrencyDirectory.changes,
        builder: (context, _, __) => builder(context),
      );
}
