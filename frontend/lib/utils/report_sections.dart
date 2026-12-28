import 'package:frontend/services/currency_directory.dart';

/// One card of an insight report. No [title]: the text before the first one.
/// No [body]: a title right above the next title (the report's own, say).
typedef ReportSection = ({String? title, String body});

final RegExp _heading = RegExp(r'^\s*(#{1,6})\s+(.+?)(?:\s+#+)?\s*$');
final RegExp _boldLine = RegExp(r'^\s*(?:\d+\.\s*)?\*\*((?:(?!\*\*).){1,80})\*\*\s*:?\s*$');
final RegExp _fence = RegExp(r'^\s*(```|~~~)');
final RegExp _rulesOnly = RegExp(r'^[\s*_-]*$');

/// Everything in a title that is no letter, digit or currency sign.
final RegExp _between = RegExp(r'[^\p{L}\p{M}\p{N}\p{Sc}]+', unicode: true);

List<String> _words(String text) => text.toLowerCase().split(_between).where((w) => w.isNotEmpty).toList();

/// Whether [text] only names currencies: "MMK", "Ks (MMK):", "US Dollar", "ကျပ်".
/// A report writes such a line above the figures of one currency.
bool isCurrencyOnly(String text) {
  final words = _words(text);
  var named = false;
  for (final word in words) {
    var known = false;
    for (final c in CurrencyDirectory.all) {
      final name = _words(c.name);
      final my = c.nameMy ?? '';
      if (word == c.code ||
          _words(c.symbol).contains(word) ||
          word == name.last ||
          word == '${name.last}s' ||
          (word.length > 2 && my.endsWith(word))) {
        known = named = true;
      } else if (name.contains(word) || (word.length > 2 && my.startsWith(word))) {
        known = true; // "US", "Myanmar": a currency only together with its name
      }
    }
    if (!known) return false;
  }
  return named;
}

/// The report [content] as cards, or an empty list when it has no titles.
///
/// The AI marks its sections now with Markdown headings ("## 📊 Summary"), now
/// with bold lines ("**📊 Summary**"). With headings, those of the highest
/// level that occurs more than once are the titles (a single one above them is
/// the report's own); deeper headings and bold lines are part of a card.
/// Without headings, the lines that are all bold are, except one that only
/// names a currency. The same with one heading in all and two or more such
/// lines: that heading is the report's own title. A bold start of a longer line
/// ("**Food:** aim for…") is never a title, nor is anything inside code. A
/// heading that only names a currency is no title either, it is text.
///
/// All text is in one of the cards. Only a last heading of the cards' own level
/// is left out when nothing follows it: the report ended before that section. A
/// last bold line may be a closing word ("**Keep it up!**").
List<ReportSection> splitReport(String content) {
  final lines = content.replaceAll('\r\n', '\n').split('\n');
  final headings = <({int line, int level, String title})>[];
  final boldLines = <({int line, String title})>[];
  String? fence;
  for (var i = 0; i < lines.length; i++) {
    final sign = _fence.firstMatch(lines[i])?[1];
    if (sign != null && (fence == null || fence == sign)) {
      fence = fence == null ? sign : null;
      continue;
    }
    if (fence != null) continue;
    final heading = _heading.firstMatch(lines[i]);
    if (heading != null) {
      if (!isCurrencyOnly(heading[2]!)) headings.add((line: i, level: heading[1]!.length, title: heading[2]!));
      continue;
    }
    final bold = _boldLine.firstMatch(lines[i])?[1];
    if (bold != null && !isCurrencyOnly(bold)) boldLines.add((line: i, title: bold));
  }

  final List<({int line, String title})> titles;
  var byLevel = false;
  if (headings.isEmpty) {
    titles = boldLines;
  } else if (headings.length == 1 && boldLines.length > 1) {
    // Alone above them it is a title too, and so it is further down; with text
    // around it above them it is in the text before the first title.
    final h = headings.single;
    final first = boldLines.first.line;
    final alone = [
      for (var i = 0; i < first; i++)
        if (i != h.line) lines[i]
    ].every(_rulesOnly.hasMatch);
    titles = [if (h.line > first || alone) (line: h.line, title: h.title), ...boldLines]
      ..sort((a, b) => a.line.compareTo(b.line));
  } else {
    byLevel = true;
    final levels = [for (final h in headings) h.level]..sort();
    final repeated = levels.where((level) => levels.where((other) => other == level).length > 1);
    final level = repeated.isEmpty ? levels.first : repeated.first;
    titles = [
      for (final h in headings)
        if (h.level == level) (line: h.line, title: h.title)
    ];
  }
  if (titles.isEmpty) return [];

  String text(int from, int to) {
    // Whole lines, so that the indentation of a first list line stays.
    final part = lines.sublist(from, to).join('\n').trimRight().replaceFirst(RegExp(r'^(?:[^\S\n]*\n)+'), '');
    return _rulesOnly.hasMatch(part) ? '' : part;
  }

  final intro = text(0, titles.first.line);
  final cards = [
    if (intro.isNotEmpty) (title: null, body: intro),
    for (final (i, t) in titles.indexed)
      (title: _plain(t.title), body: text(t.line + 1, i + 1 < titles.length ? titles[i + 1].line : lines.length)),
  ];
  if (byLevel && cards.last.body.isEmpty) cards.removeLast();
  return cards;
}

/// A title is drawn as it is, not as Markdown: "## **Summary**" without its signs.
String _plain(String title) => title.replaceAll(RegExp(r'\*+|__|`'), '').trim();
