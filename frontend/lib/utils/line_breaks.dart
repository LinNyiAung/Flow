/// Where a line of a text may end without cutting a word or, in Myanmar (which
/// is written without spaces between words), a syllable.
class LineBreaks {
  LineBreaks(String text)
      : spaces = [
          for (var i = 1; i < text.length; i++)
            if (_isSpace(text[i - 1]) && !_isSpace(text[i])) i,
        ],
        syllables = [
          for (var i = 1; i < text.length; i++)
            if (_startsSyllable(text, i)) i,
        ],
        hyphens = [
          for (var i = 3; i < text.length - 2; i++)
            if (_startsLatinSyllable(text, i)) i,
        ];

  /// Offsets where the next line starts, after a space.
  final List<int> spaces;

  /// Offsets where the next line starts, between two Myanmar syllables.
  final List<int> syllables;

  /// Offsets where an English word can go on after a hyphen: before a consonant
  /// with a vowel after it ("Restau-rants").
  final List<int> hyphens;

  static bool _startsLatinSyllable(String text, int i) {
    const vowels = 'aeiouy';
    bool isLetter(String char) => char.compareTo('a') >= 0 && char.compareTo('z') <= 0;
    final before = text[i - 1].toLowerCase(), char = text[i], after = text[i + 1];
    return isLetter(before) &&
        isLetter(char) &&
        !vowels.contains(char) &&
        vowels.contains(after) &&
        // "ch", "sh", "th" and the like stay together.
        !(char == 'h' && !vowels.contains(before));
  }

  static bool _isSpace(String char) => char.trim().isEmpty;

  static const _stack = 0x1039; // the next consonant is written under this one
  static const _asat = 0x103A; // "်": the consonant ends the syllable
  static const _dot = 0x1037; // "့", which may come before the asat

  /// A syllable starts at a consonant or a standing vowel, unless that is the
  /// end of the one before it (asat) or stacked with its neighbour.
  /// (No RegExp: older Safari can't look behind.)
  static bool _startsSyllable(String text, int i) {
    int at(int index) => index < text.length ? text.codeUnitAt(index) : 0;
    final char = at(i);
    if (!(char >= 0x1000 && char <= 0x102A) && char != 0x103F) return false;
    final before = at(i - 1);
    if (before < 0x1000 || before > 0x109F || before == _stack) return false;
    final after = at(i + 1) == _dot ? at(i + 2) : at(i + 1);
    return after != _stack && after != _asat;
  }
}
