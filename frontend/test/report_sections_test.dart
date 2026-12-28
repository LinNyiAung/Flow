import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/utils/report_sections.dart';

/// The cards as "title | body" with the line breaks of the body as "/".
List<String> _cards(String report) =>
    [for (final s in splitReport(report)) '${s.title ?? '-'} | ${s.body.replaceAll('\n', '/')}'];

void main() {
  test('headings of the highest repeated level are the cards; the rest stays inside', () {
    expect(
      _cards('# Weekly report\n14-20 Dec\n\n## 📊 Summary\n**MMK**\n- In: Ks5\n\n**USD**\n- In: \$5\n'
          '## 💰 Spending\n### Food\nKs3\n**Tip**\nCook.'),
      [
        '- | # Weekly report/14-20 Dec',
        '📊 Summary | **MMK**/- In: Ks5//**USD**/- In: \$5',
        '💰 Spending | ### Food/Ks3/**Tip**/Cook.',
      ],
    );
  });

  test('the only level makes cards, once or more', () {
    expect(_cards('## Summary\n**Food**\nKs3'), ['Summary | **Food**/Ks3']);
    expect(_cards('### A\na\n### B\nb'), ['A | a', 'B | b']);
    // No level twice: the highest.
    expect(_cards('# Report\nHi\n## Summary\na'), ['Report | Hi/## Summary/a']);
  });

  test('one heading above two or more bold titles: the bold lines make the cards, the heading is still shown', () {
    expect(
      _cards('# Weekly report\n\n**📊 Summary**\n**MMK**\n- In: Ks5\n\n**💰 Spending**\nFood.'),
      ['Weekly report | ', '📊 Summary | **MMK**/- In: Ks5', '💰 Spending | Food.'],
    );
    expect(
      _cards('Hello.\n# Weekly report\n14-20 Dec\n**Summary**\na\n**Spending**\nb'),
      ['- | Hello./# Weekly report/14-20 Dec', 'Summary | a', 'Spending | b'],
    );
    // A heading further down is a title among them, so it is not hidden in the card above it.
    expect(_cards('**Summary**\na\n## Spending\nb\n**Goals**\nc'), ['Summary | a', 'Spending | b', 'Goals | c']);
    // Currencies are no titles, so there is only one bold title here.
    expect(_cards('## Summary\n**MMK**\na\n**USD**\nb\n**Tip**\nc'), ['Summary | **MMK**/a/**USD**/b/**Tip**/c']);
    // Several headings: they make the cards.
    expect(_cards('# Report\n## Summary\n**A**\na\n**B**\nb'), ['Report | ## Summary/**A**/a/**B**/b']);
  });

  test('without headings the bold lines are the titles, but not a currency', () {
    expect(
      _cards('**📊 Summary**\n**MMK**\n- In: Ks5\n**USD (\$):**\n- In: \$5\n2. **💰 Spending**\n**Food:** Ks3'),
      ['📊 Summary | **MMK**/- In: Ks5/**USD (\$):**/- In: \$5', '💰 Spending | **Food:** Ks3'],
    );
    expect(_cards('**A** and **B**\ntext'), isEmpty);
  });

  test('a Myanmar report', () {
    expect(
      _cards('မင်္ဂလာပါ။\n\n**📊 အကျဉ်းချုပ်**\n**ကျပ် (MMK)**\n- ဝင်ငွေ: Ks5\n\n**💰 အသုံးစရိတ်**\n- အစားအသောက်'),
      ['- | မင်္ဂလာပါ။', '📊 အကျဉ်းချုပ် | **ကျပ် (MMK)**/- ဝင်ငွေ: Ks5', '💰 အသုံးစရိတ် | - အစားအသောက်'],
    );
    expect(_cards('## 📊 အကျဉ်းချုပ်\n**MMK**\n- Ks5\n## 💰 အသုံးစရိတ်\n- Ks3'),
        ['📊 အကျဉ်းချုပ် | **MMK**/- Ks5', '💰 အသုံးစရိတ် | - Ks3']);
  });

  test('a title with nothing of its own is kept, but for a last heading that nothing follows', () {
    expect(_cards('**Weekly report**\n\n**Summary**\nText'), ['Weekly report | ', 'Summary | Text']);
    expect(_cards('## Goals\n---\n## Wins\nText\n## Next'), ['Goals | ', 'Wins | Text']);
  });

  test('no text is lost: a bold closing line or a last smaller heading is shown', () {
    expect(_cards('**Summary**\na\n**Spending**\nb\n\n**Keep it up!**'),
        ['Summary | a', 'Spending | b', 'Keep it up! | ']);
    expect(_cards('Well done.\n**Keep it up!**'), ['- | Well done.', 'Keep it up! | ']);
    expect(_cards('**Summary**\na\n**Spending**\nb\n### See you next week'),
        ['Summary | a', 'Spending | b', 'See you next week | ']);
    expect(_cards('## A\na\n## B\nb\n### See you'), ['A | a', 'B | b/### See you']);
    expect(_cards('**အကျဉ်းချုပ်**\na\n**ဆက်လုပ်ပါ။**'), ['အကျဉ်းချုပ် | a', 'ဆက်လုပ်ပါ။ | ']);
  });

  test('a colon outside the bold signs', () {
    expect(_cards('**Summary**:\na\n**Spending** :\nb'), ['Summary | a', 'Spending | b']);
    expect(_cards('**Summary**\n**MMK**:\na\n**USD**:\nb'), ['Summary | **MMK**:/a/**USD**:/b']);
  });

  test('a heading that only names a currency is never a card', () {
    expect(_cards('## Summary\n### MMK\na\n### USD\nb'), ['Summary | ### MMK/a/### USD/b']);
    expect(_cards('# Report\n## MMK\na\n## USD\nb\n### Food\nc\n### Bus\nd'),
        ['- | # Report/## MMK/a/## USD/b', 'Food | c', 'Bus | d']);
    expect(_cards('## Summary\na\n## MMK\nb\n## Spending\nc'), ['Summary | a/## MMK/b', 'Spending | c']);
    expect(_cards('### MMK\na\n### USD\nb'), isEmpty);
    expect(_cards('**Summary**\n### MMK\na\n**Spending**\n### ကျပ်\nb'), ['Summary | ### MMK/a', 'Spending | ### ကျပ်/b']);
  });

  test('a rule above the first title is no text; signs of a title are not shown', () {
    expect(_cards('---\n\n## **Summary** ##\nText\n## `B`\nb'), ['Summary | Text', 'B | b']);
  });

  test('no titles, or only in code: no cards', () {
    expect(splitReport('Just text.\n**MMK**\nKs5'), isEmpty);
    expect(splitReport('```\n## not a title\n**nor this**\n```'), isEmpty);
    expect(splitReport(''), isEmpty);
  });

  test('what only names a currency', () {
    for (final text in ['MMK', 'mmk', 'Ks', 'MMK (Ks)', 'Ks (MMK):', 'USD', '\$', '฿ (THB)', '🇲🇲 MMK', 'MMK / USD', 'ကျပ်', 'မြန်မာကျပ် (MMK)', 'US Dollar', 'US Dollars', 'Kyats', 'Myanmar Kyat (MMK)']) {
      expect(isCurrencyOnly(text), isTrue, reason: text);
    }
    for (final text in ['', '📊', 'Summary', 'MMK summary', 'TIP', 'Myanmar', 'US', 'Ks5,000', 'MMK အကျဉ်းချုပ်']) {
      expect(isCurrencyOnly(text), isFalse, reason: text);
    }
  });
}
