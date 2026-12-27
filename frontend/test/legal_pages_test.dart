import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/screens/settings/privacy_policy_screen.dart';
import 'package:frontend/screens/settings/terms_and_conditions_screen.dart';

import 'screen_reader_labels_test.dart' show pumpScreen;

void main() {
  for (final (name, screen) in [
    ('privacy', PrivacyPolicyScreen()),
    ('terms', TermsAndConditionsScreen()),
  ]) {
    testWidgets('every card on the $name page is equally wide', (tester) async {
      await pumpScreen(tester, screen, 'en');
      final cards = find.byType(Card, skipOffstage: false);
      final widths = {for (final e in cards.evaluate()) e.size!.width};
      expect(cards.evaluate().length, greaterThan(3));
      expect(widths, hasLength(1), reason: '$widths');
    });
  }
}
