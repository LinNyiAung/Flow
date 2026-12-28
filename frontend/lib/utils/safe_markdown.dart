/// The custom insight text is Markdown from an AI. The app renders only the
/// plain outline (headings, bullets, bold). Anything bigger (a table, a code
/// block, HTML, an image) is shown as plain text instead, never as a broken
/// or unsafe layout.
library;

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
final RegExp _bulletItem = RegExp(r'^(\s*)(?:[•‣◦▪●]\s*|·\s+)(\S.*)$');
final RegExp _dashItem = RegExp(r'^(\s*)–\s+(\S.*)$');

/// The amount after a minus sign ("– 5,000", "– Ks5,000", "– ၅၀၀").
final RegExp _amountStart = RegExp(r'^(?:Ks|MMK|USD|THB|\$|฿)?\s?[0-9၀-၉]', caseSensitive: false);

/// A `---` / `***` rule, or the start of one.
final RegExp _rule = RegExp(r'^\s{0,3}(?:-+|([-*_])(?:\s*\1){2,})\s*$');

/// A last line that is only a sign so far: a bullet, a number, `#`s, a rule.
final RegExp _signOnly = RegExp(r'^\s*(?:[-*_+=•‣◦▪●·–]{1,3}|\d{1,3}[.)]?|#{1,6})\s*$');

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
/// an amount: "– Ks5,000" is a minus. Text that follows a list without being
/// indented is a paragraph of its own, and a `---` never makes a heading of the
/// line above it. Code stays as it is.
///
/// [streaming]: more is still coming. A last line that is only a sign yet is
/// left out, so a line never shows in one form and then in another.
String readableMarkdown(String md, {bool streaming = false}) {
  final lines = md.replaceAll('\r\n', '\n').split('\n');
  if (streaming && _signOnly.hasMatch(lines.last)) lines.removeLast();

  final out = <String>[];
  // The items the current line can stand under: how far each was indented, and
  // where its text starts now.
  final open = <({int indent, int text})>[];
  String? fence;
  var inIndentedCode = false;
  var lastText = ''; // the last line that is not blank, as written
  var lastWasItem = false, lastWasDash = false;

  for (final line in lines) {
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
    final indent = isRule ? 0 : _indentOf(line); // a rule ends the list

    var sign = '-';
    String? text;
    var isDash = false;
    if (!isRule) {
      final item = _markdownItem.firstMatch(line);
      if (item != null) {
        sign = item[2]!;
        text = item[3];
      } else {
        text = _bulletItem.firstMatch(line)?[2];
        if (text == null) {
          final dashed = _dashItem.firstMatch(line)?[2];
          final listBegan = lastWasDash ||
              (lastWasItem && !afterBlank) ||
              lastText.replaceAll(RegExp(r'[*_\s]+$'), '').endsWith(':');
          if (dashed != null && listBegan && !_amountStart.hasMatch(dashed)) {
            text = dashed;
            isDash = true;
          }
        }
      }
    }

    while (open.isNotEmpty && open.last.indent >= indent) {
      open.removeLast();
    }
    final at = open.isEmpty ? 0 : open.last.text;
    if (text != null) {
      out.add('${' ' * at}$sign $text');
      open.add((indent: indent, text: at + sign.length + 1));
    } else if (at > 0) {
      out.add('${' ' * at}${line.trimLeft()}'); // more of the item above
    } else {
      if (!afterBlank && out.isNotEmpty && (lastWasItem || isRule)) out.add('');
      out.add(line);
    }
    lastText = line;
    lastWasItem = text != null || at > 0;
    lastWasDash = isDash;
  }
  return out.join('\n');
}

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
