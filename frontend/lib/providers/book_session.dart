import 'dart:async';

import 'package:flutter/widgets.dart';
import 'package:frontend/navigation/close_screens.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/services/api_service.dart';

/// Ties the Personal / Family mode to the rest of the app (owned by the app
/// root; kept out of `main.dart` so it can be tested):
///
/// - **a mode change** closes every screen above Home (they hold the other
///   book's data), then resets the providers that hold book data
///   ([resetBookData]); Home itself is rebuilt by its key (R18);
/// - **sign-in** reloads the family and the user's remembered mode; a
///   remembered Family mode waits until the family is confirmed (R19), and
///   for what is typed above Home by then ([_openRememberedFamily]);
/// - **the family turns out to be gone** (left, removed, deleted): back to
///   Personal;
/// - **a Family-mode request answered `no_family`**: back to Personal, reload
///   the family, and say why ([showMessage], once per switch);
/// - **the person joins, makes or leaves a family** (the known family
///   changes): [onFamilyChanged], so what depends on it (the family wallet
///   the accounts list carries) is read again.
class BookSession {
  final BookModeProvider books;
  final FamilyProvider family;
  final GlobalKey<NavigatorState> navigatorKey;

  /// Resets the providers that hold one book's data.
  final VoidCallback resetBookData;

  /// Shows a short message (a snackbar).
  final void Function(String message) showMessage;

  /// "You're no longer in this family", in the app's current language.
  final String Function() noLongerMemberText;

  /// The known family changed (joined, made, left, removed, deleted): not
  /// called when it first becomes known after sign-in.
  final VoidCallback? onFamilyChanged;

  /// The waits before each retry of a family request that failed before the
  /// family was known; the last one repeats until it works.
  final List<Duration> familyRetryDelays;

  static const List<Duration> defaultFamilyRetryDelays = [
    Duration(seconds: 5),
    Duration(seconds: 15),
    Duration(minutes: 1),
    Duration(minutes: 5),
  ];

  BookSession({
    required this.books,
    required this.family,
    required this.navigatorKey,
    required this.resetBookData,
    required this.showMessage,
    required this.noLongerMemberText,
    this.onFamilyChanged,
    this.familyRetryDelays = defaultFamilyRetryDelays,
  }) : assert(familyRetryDelays.isNotEmpty);

  Timer? _familyRetry;
  int _familyRetries = 0;

  /// The family id last seen once the family was known ([_familySeen]).
  String? _familyId;
  bool _familySeen = false;

  void attach() {
    books.onModeChanged = _onModeChanged;
    family.addListener(_onFamilyChanged);
    ApiService.onNoFamily = _onNoFamily;
  }

  void detach() {
    if (books.onModeChanged == _onModeChanged) books.onModeChanged = null;
    family.removeListener(_onFamilyChanged);
    if (ApiService.onNoFamily == _onNoFamily) ApiService.onNoFamily = null;
    _cancelFamilyRetry();
  }

  /// A user signed in: their family and their remembered mode.
  void signedIn(String userId) {
    _cancelFamilyRetry();
    unawaited(family.refresh());
    unawaited(books.load(userId));
  }

  /// Logout or another account.
  void reset() {
    _cancelFamilyRetry();
    _familySeen = false;
    _familyId = null;
    family.reset();
    books.reset();
  }

  void _onModeChanged() {
    navigatorKey.currentState?.popUntil((route) => route.isFirst);
    resetBookData();
  }

  void _onFamilyChanged() {
    if (family.loaded) {
      _cancelFamilyRetry();
      if (family.inFamily && books.familyPending && (navigatorKey.currentState?.canPop() ?? false)) {
        unawaited(_openRememberedFamily());
      } else {
        books.familyKnown(family.inFamily);
      }
      final id = family.family?.id;
      final changed = _familySeen && id != _familyId;
      _familySeen = true;
      _familyId = id;
      if (changed) onFamilyChanged?.call();
      return;
    }
    // The family request failed (network, 5xx, an unexpected answer) before
    // the family was known. That is not "no family": keep the remembered
    // Family mode pending and ask again later.
    if (family.error != null && !family.isLoading && _familyRetry == null) {
      final delays = familyRetryDelays;
      final wait = delays[_familyRetries < delays.length ? _familyRetries : delays.length - 1];
      _familyRetries++;
      _familyRetry = Timer(wait, () {
        _familyRetry = null;
        if (!family.loaded) unawaited(family.refresh());
      });
    }
  }

  bool _openingFamily = false;

  /// The family's answer came late, with screens open above Home by now: they
  /// are closed as for a tapped notice, so nothing typed is lost without a
  /// question. Whoever keeps it stays in the personal book.
  Future<void> _openRememberedFamily() async {
    if (_openingFamily) return;
    _openingFamily = true;
    final person = books.userId;
    bool wanted() => books.familyPending && books.userId == person && family.loaded && family.inFamily;
    try {
      final closed = await closeScreensAboveHome(navigatorKey.currentState!, wanted: wanted);
      if (!wanted()) return;
      closed ? books.familyKnown(true) : books.stayPersonal();
    } finally {
      _openingFamily = false;
    }
  }

  void _cancelFamilyRetry() {
    _familyRetry?.cancel();
    _familyRetry = null;
    _familyRetries = 0;
  }

  void _onNoFamily() {
    if (!books.fallBackToPersonal()) return;
    unawaited(family.refresh());
    showMessage(noLongerMemberText());
  }
}
