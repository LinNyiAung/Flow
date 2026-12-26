import 'package:flutter/material.dart';

/// The filled "Save" pill at the right of the New entry / Edit transaction
/// top bars. Shows a spinner (and ignores taps) while [saving]; greyed out
/// and inert when [onPressed] is null (an entry the user can't change).
class AppBarSaveButton extends StatelessWidget {
  const AppBarSaveButton({
    super.key,
    required this.label,
    required this.saving,
    required this.onPressed,
  });

  final String label;
  final bool saving;
  final VoidCallback? onPressed;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Padding(
      padding: const EdgeInsets.only(left: 8, right: 12),
      child: Center(
        child: Semantics(
          button: true,
          enabled: !saving && onPressed != null,
          child: GestureDetector(
            onTap: saving ? null : onPressed,
            child: Container(
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 9),
              decoration: BoxDecoration(
                color: saving || onPressed == null ? scheme.outline : scheme.primary,
                borderRadius: BorderRadius.circular(20),
              ),
              child: saving
                  ? const SizedBox(
                      width: 16,
                      height: 16,
                      child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                    )
                  // Large text on a small phone is drawn smaller, so that the
                  // bar holds it and the title.
                  : ConstrainedBox(
                      constraints: BoxConstraints(maxWidth: MediaQuery.sizeOf(context).width * 0.35),
                      child: FittedBox(
                        fit: BoxFit.scaleDown,
                        child: Text(
                          label,
                          maxLines: 1,
                          softWrap: false,
                          style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w600, fontSize: 14),
                        ),
                      ),
                    ),
            ),
          ),
        ),
      ),
    );
  }
}
