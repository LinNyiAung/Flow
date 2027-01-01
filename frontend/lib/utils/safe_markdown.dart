/// The custom insight text is Markdown from an AI. The app renders only the
/// plain outline (headings, bullets, bold). Anything bigger (a table, a code
/// block, HTML, an image) is shown as plain text instead, never as a broken
/// or unsafe layout.
library;

import 'package:frontend/utils/report_sections.dart' show isCurrencyOnly;

final RegExp _separatorRow =
    RegExp(r'^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$');
final RegExp _fenceLine = RegExp(r'^\s*(```|~~~)');
final RegExp _htmlTag = RegExp(r'</?[A-Za-z][A-Za-z0-9-]*(\s[^<>\n]*)?/?>');

/// A table's `|---|` row. flutter_markdown accepts one or more dashes per
/// column (`|-|-|`), so this does too. A pipe is required, so a `---` rule is
/// not one.
bool _isSeparatorRow(String line) => line.contains('|') && _separatorRow.hasMatch(line);

final RegExp _listItem = RegExp(r'^\s*([-*+]|\d+[.)])\s');

/// True when line [i] starts an indented code block: indented 4+ spaces (or a
/// tab) right after a blank line, and not the continuation of a list item (the
/// last text line before the blank is neither a list item nor itself indented).
bool _startsIndentedCode(List<String> lines, int i) {
  final line = lines[i];
  if (!(line.startsWith('    ') || line.startsWith('\t')) || line.trim().isEmpty) return false;
  if (i == 0 || lines[i - 1].trim().isNotEmpty) return false;
  var j = i - 1;
  while (j >= 0 && lines[j].trim().isEmpty) {
    j--;
  }
  if (j < 0) return false;
  final before = lines[j];
  if (_listItem.hasMatch(before) || before.startsWith(' ') || before.startsWith('\t')) {
    return false;
  }
  return true;
}

/// True when [md] has a table (a pipe row followed by its `|---|` separator
/// row), a code fence, an indented code block, an HTML tag or an image. The
/// caller then shows [markdownToPlainText] instead of rendering Markdown.
bool hasDisallowedMarkdown(String md) {
  if (md.contains('![')) return true;
  if (_htmlTag.hasMatch(md)) return true;
  final lines = md.split('\n');
  for (var i = 0; i < lines.length; i++) {
    if (_fenceLine.hasMatch(lines[i])) return true;
    if (_startsIndentedCode(lines, i)) return true;
    if (i > 0 && lines[i - 1].contains('|') && _isSeparatorRow(lines[i])) return true;
  }
  return false;
}

/// A list line as the AI writes it: its indentation, its sign, its text. "•" and
/// its like need no space after them; a "·" does, it is also written between words.
final RegExp _markdownItem = RegExp(r'^(\s*)([-*+]|\d{1,9}[.)])\s+(\S.*)$');
final RegExp _bulletItem = RegExp(r'^(\s*)(?:[•‣◦▪●]\uFE0F?\s*|·\s+)(\S.*)$');
final RegExp _dashItem = RegExp(r'^(\s*)–\s+(\S.*)$');

/// What may stand between a dash and its amount: "– **Ks5,000**", "– (~5,000)".
final RegExp _beforeAmount = RegExp(r'^[*_(~\s]+');
final RegExp _digit = RegExp(r'[0-9၀-၉]');

/// "$5", "US$ 5", "€50": any currency sign, the app's own or not.
final RegExp _signedAmount = RegExp(r'^\p{L}{0,3}\p{Sc}\p{L}{0,3}[\s*_]*[0-9၀-၉]', unicode: true);

/// A number and the word after it.
final RegExp _numberAndWord = RegExp(r'^([0-9၀-၉][0-9၀-၉.,]*)[\s*_]*([\p{L}\p{M}\p{Sc}]*)', unicode: true);

/// Words that make a number a large one, as amounts are written.
const _largeNumbers = {
  'k', 'm', 'b', 'bn', 'mil', 'hundred', 'thousand', 'lakh', 'lakhs', 'million', 'millions', 'billion', //
};
const _largeNumbersMy = ['ရာ', 'ထောင်', 'သောင်း', 'သိန်း', 'သန်း'];

/// Whether [text], which follows a dash, is an amount, so that the dash is a
/// minus: "Ks5,000", "**US$5**", "၅၀၀ ကျပ်". Null when only the lines around it
/// can tell: a small number with another word, "3 trips by bus". In doubt it is
/// an amount: a dash too many does less harm than a minus lost.
bool? _isAmount(String text) {
  final bare = text.replaceFirst(_beforeAmount, '');
  if (_signedAmount.hasMatch(bare)) return true;
  final digit = bare.indexOf(_digit);
  if (digit < 0) return false;
  if (digit > 0) return isCurrencyOnly(bare.substring(0, digit));
  final match = _numberAndWord.firstMatch(bare)!;
  final number = match[1]!, word = match[2]!.toLowerCase();
  if (word.isEmpty || number.length > 3 || number.contains(RegExp('[.,]'))) return true;
  if (word.contains(RegExp(r'\p{Sc}', unicode: true)) || _largeNumbers.contains(word)) return true;
  if (_largeNumbersMy.any(word.startsWith)) return true;
  // Myanmar writes no spaces: the name may run on into the next word.
  for (var end = word.length; end > 1; end--) {
    if (isCurrencyOnly(word.substring(0, end))) return true;
    if (word.codeUnitAt(0) < 0x1000) break;
  }
  return null;
}

/// Whether [text] after a dash may still become an amount: nothing yet, only a
/// currency, or the start of one ("US").
bool _amountToCome(String text) {
  final bare = text.replaceFirst(_beforeAmount, '');
  return bare.isEmpty ||
      isCurrencyOnly(bare) ||
      RegExp(r'^(?:\p{L}{0,3}\p{Sc}\p{L}{0,3}|[A-Z]{1,3})[\s*_]*$', unicode: true).hasMatch(bare);
}

final RegExp _smallNumberOnly = RegExp(r'^[0-9၀-၉]{1,3}\s*$');

/// A `---` / `***` rule, or the start of one.
final RegExp _rule = RegExp(r'^\s{0,3}(?:-+|([-*_])(?:\s*\1){2,})\s*$');

final RegExp _headingLine = RegExp(r'^\s{0,3}#{1,6}(?:\s|$)');

/// A line of `=`, which Markdown takes as the underline of a heading.
final RegExp _underline = RegExp(r'^\s*=+\s*$');

/// A last line that is only a sign so far: a bullet, a number, `#`s, a rule.
final RegExp _signOnly = RegExp(r'^\s*(?:[-*_+=•‣◦▪●·–]{1,3}\uFE0F?|\d{1,3}[.)]?|#{1,6})\s*$');

/// How far a line is indented, a tab counting as four spaces.
int _indentOf(String line) {
  var width = 0;
  for (var i = 0; i < line.length && line[i].trim().isEmpty; i++) {
    width += line[i] == '\t' ? 4 : 1;
  }
  return width;
}

/// [md] with its lines as the writer meant them, for a Markdown widget with
/// `softLineBreak: true` (a single line break stays one).
///
/// The AI often starts a list line with "•", which Markdown doesn't know, so
/// the lines ran together. Such a line becomes a Markdown list item, under the
/// item it is indented below. So does a "–" line, but only where a list has
/// begun (after a line that ends with ":", or another list line) and not before
/// an amount: "– Ks5,000" is a minus. Text right under a numbered item belongs
/// to it, indented or not; under a bullet, text that is not indented is a
/// paragraph of its own. The number after the last one always starts an item,
/// which Markdown wouldn't allow right under a paragraph; another number at the
/// start of a line ("2026. A good year") is text there. A `---` never makes a
/// heading of the line above it. Code stays as it is.
///
/// [streaming]: more is still coming. A last line that is only a sign yet, or a
/// dash with only a currency, is left out, so that a line doesn't show in one
/// form and then in another.
String readableMarkdown(String md, {bool streaming = false}) {
  final lines = md.replaceAll('\r\n', '\n').split('\n');
  if (streaming && _signOnly.hasMatch(lines.last)) lines.removeLast();

  final out = <String>[];
  // The items the current line can stand under: how far each was indented, and
  // where its text starts now.
  final open = <({int indent, int text, bool numbered})>[];
  final numbers = <int, int>{}; // the last number of the list at each column
  String? fence;
  var inIndentedCode = false;
  var lastText = ''; // the last line that is not blank, as written
  var lastWasItem = false, lastWasDash = false;
  int? paragraphAt; // the column of the line above, when that is a line of text

  for (final (i, line) in lines.indexed) {
    final blank = line.trim().isEmpty;
    final fenceSign = _fenceLine.firstMatch(line)?[1];
    if (fence != null || fenceSign != null) {
      if (fence == null) {
        fence = fenceSign;
      } else if (fence == fenceSign) {
        fence = null;
      }
      out.add(line);
      lastWasItem = lastWasDash = false;
      paragraphAt = null;
      continue;
    }
    if (blank) {
      out.add(line);
      continue;
    }
    out.add(line);
    inIndentedCode = (inIndentedCode && (line.startsWith('    ') || line.startsWith('\t'))) ||
        _startsIndentedCode(out, out.length - 1);
    if (inIndentedCode) continue;
    out.removeLast();

    final afterBlank = out.isNotEmpty && out.last.trim().isEmpty;
    final isRule = _rule.hasMatch(line);
    final isHeading = _headingLine.hasMatch(line);
    final indent = isRule ? 0 : _indentOf(line); // a rule ends the list
    final above = open.where((item) => item.indent < indent).lastOrNull;
    var at = above?.text ?? 0;

    var sign = '-';
    String? text;
    var isDash = false;
    if (!isRule) {
      final item = _markdownItem.firstMatch(line);
      if (item != null) {
        sign = item[2]!;
        text = item[3];
        final number = int.tryParse(sign.substring(0, sign.length - 1));
        if (number != null) {
          final isNext = numbers[at] == number - 1;
          if (!isNext && !afterBlank && number != 1 && (paragraphAt == at || (lastWasItem && number > 99))) {
            text = null; // a number in a sentence
          } else {
            if (isNext && !afterBlank && at == 0 && paragraphAt == 0) out.add('');
            numbers
              ..removeWhere((column, _) => column > at)
              ..[at] = number;
          }
        }
      } else {
        text = _bulletItem.firstMatch(line)?[2];
        if (text == null) {
          final dashed = _dashItem.firstMatch(line)?[2];
          final listBegan = lastWasDash ||
              (lastWasItem && !afterBlank) ||
              lastText.replaceAll(RegExp(r'[*_\s]+$'), '').endsWith(':');
          if (dashed != null && listBegan) {
            if (streaming &&
                i == lines.length - 1 &&
                (_amountToCome(dashed) || (lastWasDash && _smallNumberOnly.hasMatch(dashed)))) {
              break;
            }
            final next = _dashItem.firstMatch(i + 1 < lines.length ? lines[i + 1] : '')?.group(2);
            final amongItems = lastWasDash || (next != null && _isAmount(next) == false);
            isDash = !(_isAmount(dashed) ?? !amongItems);
            if (isDash) text = dashed;
          }
        }
      }
    }

    if (text == null &&
        lastWasItem &&
        !afterBlank &&
        !isRule &&
        !isHeading &&
        !_underline.hasMatch(line) &&
        open.isNotEmpty &&
        open.last.numbered) {
      at = open.last.text; // right under a numbered item: part of it
    } else {
      open.removeWhere((item) => item.indent >= indent);
    }
    if (text != null) {
      out.add('${' ' * at}$sign $text');
      open.add((indent: indent, text: at + sign.length + 1, numbered: sign.length > 1));
    } else if (at > 0) {
      out.add('${' ' * at}${line.trimLeft()}'); // more of the item above
    } else {
      if (!afterBlank && out.isNotEmpty && (lastWasItem || isRule)) out.add('');
      out.add(line);
    }
    lastText = line;
    lastWasItem = text != null || at > 0;
    lastWasDash = isDash;
    paragraphAt = text != null || isRule || isHeading ? null : at;
  }
  return out.join('\n');
}

/// Whether an answer still being written has nothing to read yet: nothing,
/// blank lines, or only the first sign of a line ("•", "#").
bool nothingToReadYet(String md) => readableMarkdown(md, streaming: true).trim().isEmpty;

/// [md] as readable plain text: heading `#`s, `**`/`__`/`*` emphasis, code
/// fences, HTML tags, table pipes and separator rows are removed, the text and
/// the line breaks stay. Table cells of a row are joined with " · ".
String markdownToPlainText(String md) {
  final lines = md.replaceAll('\r\n', '\n').split('\n');
  final out = <String>[];
  var inTable = false;
  for (var i = 0; i < lines.length; i++) {
    var line = lines[i];
    if (_fenceLine.hasMatch(line)) continue;

    final nextIsSeparator = i + 1 < lines.length && _isSeparatorRow(lines[i + 1]);
    if (_isSeparatorRow(line)) {
      inTable = true;
      continue;
    }
    if (line.contains('|') && (nextIsSeparator || inTable)) {
      inTable = true;
      line = line
          .split('|')
          .map((c) => c.trim())
          .where((c) => c.isNotEmpty)
          .join(' · ');
    } else {
      inTable = false;
    }

    line = line
        .replaceFirst(RegExp(r'^\s{0,3}#{1,6}\s*'), '')
        .replaceFirst(RegExp(r'\s+#+\s*$'), '')
        .replaceFirstMapped(RegExp(r'^(\s*)[*+]\s+'), (m) => '${m[1]}- ')
        .replaceAllMapped(RegExp(r'!\[([^\]]*)\]\([^)]*\)'), (m) => m[1] ?? '')
        .replaceAllMapped(RegExp(r'\[([^\]]+)\]\([^)]*\)'), (m) => m[1] ?? '')
        .replaceAll(_htmlTag, '')
        .replaceAll('**', '')
        .replaceAll('__', '')
        .replaceAll('*', '')
        .replaceAll('`', '');
    out.add(line.trimRight());
  }
  return out.join('\n').trim();
}

/// [md] as the start of it reads in a small card: [markdownToPlainText]
/// without blank lines, rules and the signs of its lists.
String markdownPreview(String md) => markdownToPlainText(md)
    .split('\n')
    .where((line) => !_rule.hasMatch(line))
    .map((line) => line.replaceFirst(RegExp(r'^\s*[-•]\s+'), '').trim())
    .where((line) => line.isNotEmpty)
    .join('\n');
