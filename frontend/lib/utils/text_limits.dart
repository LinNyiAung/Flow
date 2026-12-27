import 'dart:math';

import 'package:flutter/material.dart';

/// How much can be typed for a note and for the name of a goal or a budget, in
/// letters as a person counts them. The server allows four times as many
/// characters (`models.py`): a Myanmar letter with its marks is several.
const int noteMaxLength = 500;
const int nameMaxLength = 100;

/// The `maxLength` of a field that opens with [text]: [most], or as long as
/// [text] already is, so that typing in an older, longer one never cuts it.
int lengthLimit(int most, [String text = '']) => max(most, text.characters.length);

/// The `buildCounter` of such a field: "480/500" once it is nearly full, and
/// nothing (and no room for it) before that.
Widget? counterNearLimit(BuildContext context,
    {required int currentLength, required int? maxLength, required bool isFocused}) {
  if (maxLength == null || currentLength < maxLength * 0.9) return null;
  return Text('$currentLength/$maxLength', style: Theme.of(context).textTheme.bodySmall);
}
