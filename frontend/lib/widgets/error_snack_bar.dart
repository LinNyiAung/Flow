import 'package:flutter/material.dart';

/// A failure said at the bottom of the screen: the scheme's error colour with
/// the text colour that belongs on it (dark's error is a pale pink, on which
/// the theme's own light snackbar text can't be read).
SnackBar errorSnackBar(ColorScheme scheme, String message) => SnackBar(
      content: Text(message, style: TextStyle(color: scheme.onError)),
      backgroundColor: scheme.error,
    );
