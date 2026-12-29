import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';
import 'package:flutter/widgets.dart';
import 'package:flutter_timezone/flutter_timezone.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/services/opening_answers.dart';
import 'package:frontend/models/account.dart';
import 'package:frontend/models/app_config.dart';
import 'package:frontend/models/app_version.dart';
import 'package:frontend/models/book_deletion.dart';
import 'package:frontend/models/budget.dart';
import 'package:frontend/models/chat.dart';
import 'package:frontend/models/custom_insight.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/family_spending.dart';
import 'package:frontend/models/feedback.dart';
import 'package:frontend/models/goal.dart';
import 'package:frontend/models/goal_entry.dart';
import 'package:frontend/models/insight.dart';
import 'package:frontend/models/notification.dart';
import 'package:frontend/models/notification_preferences.dart';
import 'package:frontend/models/plan_status.dart';
import 'package:frontend/models/recurring_transaction.dart';
import 'package:frontend/models/repeat.dart';
import 'package:frontend/models/report.dart';
import 'package:frontend/models/voice_image_models.dart';
import 'package:frontend/platform/streaming_client.dart';
import 'package:frontend/utils/contact_details.dart';
import 'package:frontend/utils/date_parsing.dart';
import 'package:http/http.dart' as http;
import 'package:http_parser/http_parser.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../models/user.dart';
import '../models/transaction.dart';

/// A downloaded report, PDF or Excel: the raw bytes plus the filename the
/// server chose.
class ReportFile {
  static const String pdf = 'application/pdf';
  static const String excel = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';

  final Uint8List bytes;
  final String filename;
  final String mimeType;

  const ReportFile({required this.bytes, required this.filename, this.mimeType = pdf});
}

/// The newest published Android build, for the web "Get the Android app" link.
class AndroidDownload {
  final String version;
  final String url;

  const AndroidDownload({required this.version, required this.url});
}

/// Extracts the filename from a `Content-Disposition` header, falling back to
/// [fallback] when the header is missing or carries no filename.
String reportFilenameFromContentDisposition(String? header, {String fallback = 'financial_report.pdf'}) {
  if (header != null) {
    final match = RegExp(r'filename="?([^"]+)"?').firstMatch(header);
    if (match != null) {
      return match.group(1)!;
    }
  }
  return fallback;
}

/// The multipart content type for an uploaded recording or photo, chosen from
/// the filename's extension (case-insensitive).
MediaType uploadContentType(String filename) {
  final dot = filename.lastIndexOf('.');
  final ext = dot < 0 ? '' : filename.substring(dot + 1).toLowerCase();
  switch (ext) {
    case 'wav':
      return MediaType('audio', 'wav');
    case 'webm':
      return MediaType('audio', 'webm');
    case 'm4a':
      return MediaType('audio', 'mp4');
    case 'png':
      return MediaType('image', 'png');
    case 'jpg':
    case 'jpeg':
      return MediaType('image', 'jpeg');
    case 'webp':
      return MediaType('image', 'webp');
    case 'heic':
      return MediaType('image', 'heic');
    default:
      return MediaType('application', 'octet-stream');
  }
}

/// One part of a split entry.
typedef EntryPart = ({double amount, String? categoryId, String? description});

/// Error raised for any failed API call. [toString] keeps the historical
/// `Exception: message` shape so existing `replaceAll('Exception: ', '')`
/// call sites keep producing a clean message.
class ApiException implements Exception {
  final String message;
  final int? statusCode;

  /// The server's `detail.code` (e.g. `no_family`, `family_read_only`), or
  /// null when the error carried none. Decide from this, never from [message].
  final String? code;

  /// The app root was already told about this error and says so itself (a
  /// Family-mode `no_family`: back to Personal, with its own message; see
  /// [ApiService.onNoFamily]). A screen must not show it a second time.
  final bool reported;

  /// A save got no answer that says whether it was stored; [message] says so.
  final bool outcomeUnknown;

  ApiException(this.message, {this.statusCode, this.code, this.reported = false, this.outcomeUnknown = false});

  /// The `detail.code` of an error body `{"detail": {"code": ...}}`, or null.
  static String? codeOf(String body) {
    try {
      final decoded = jsonDecode(body);
      if (decoded is! Map) return null;
      final detail = decoded['detail'];
      if (detail is! Map) return null;
      final code = detail['code'];
      return code is String && code.isNotEmpty ? code : null;
    } on FormatException {
      return null;
    }
  }

  /// An earlier try with the same key was stored (see [ApiService._store]) and
  /// this one was not.
  bool get isAlreadySaved => code == ApiService.alreadySavedCode;

  /// The server refused this account because it is suspended (HTTP 423).
  bool get isAccountSuspended =>
      statusCode == 423 && code == ApiService.accountSuspendedCode;

  @override
  String toString() => 'Exception: $message';
}

/// Login/protected call rejected because the account's e-mail address has
/// not been verified yet (HTTP 403).
class EmailNotVerifiedException extends ApiException {
  EmailNotVerifiedException(super.message) : super(statusCode: 403);
}

/// A plan check refused an AI or paid request: HTTP 403 `plan_feature_locked`
/// (the feature is not in the user's plan) or HTTP 429 `plan_limit_reached`
/// (this period's allowance is used up) / `plan_cost_cap` (the hidden monthly
/// AI limit). Decide what to do from [code], never from [message]; [message]
/// is already in the user's language, so it may be shown.
class PlanLimitException extends ApiException {
  static const String codeLocked = 'plan_feature_locked';
  static const String codeLimitReached = 'plan_limit_reached';
  static const String codeCostCap = 'plan_cost_cap';
  static const List<String> codes = [codeLocked, codeLimitReached, codeCostCap];

  @override
  String get code => super.code!;

  /// The quota feature key (`chat`, `entry`, ...), or null on the few routes
  /// that only need a paid plan.
  final String? feature;

  /// When the allowance is back; null for a locked feature.
  final DateTime? resetsAt;

  /// True when a higher plan exists, so the sheet offers Upgrade.
  final bool upgradeAvailable;

  PlanLimitException({
    required String code,
    required int statusCode,
    String message = '',
    this.feature,
    this.resetsAt,
    this.upgradeAvailable = false,
  }) : super(message, statusCode: statusCode, code: code);

  bool get isLocked => code == codeLocked;
  bool get isLimitReached => code == codeLimitReached;
  bool get isCostCap => code == codeCostCap;

  /// Parses an error response body of the shape
  /// `{"detail": {"code", "feature", "resets_at", "upgrade_available",
  /// "message"}}`. Returns null for any other body (a plain 403 / 429, a
  /// non-JSON page, an unknown code).
  static PlanLimitException? tryParse(int statusCode, String body) {
    if (statusCode != 403 && statusCode != 429) return null;
    final dynamic decoded;
    try {
      decoded = jsonDecode(body);
    } on FormatException {
      return null;
    }
    if (decoded is! Map) return null;
    final detail = decoded['detail'];
    if (detail is! Map) return null;
    final code = detail['code'];
    if (code is! String || !codes.contains(code)) return null;
    final feature = detail['feature'];
    return PlanLimitException(
      code: code,
      statusCode: statusCode,
      message: detail['message'] is String ? detail['message'] as String : '',
      feature: feature is String && feature.isNotEmpty ? feature : null,
      resetsAt: parseInstantOrNull(detail['resets_at']),
      upgradeAvailable: detail['upgrade_available'] == true,
    );
  }
}

/// A custom insight request the server refused for a reason of its own (not a
/// plan check, which is a [PlanLimitException]): body
/// `{"detail": {"code": "custom_insight_*", "message", "resets_at"}}`.
/// Decide what to do from [code], never from [message]; [message] is already
/// in the user's language, so it may be shown.
class CustomInsightRequestException extends ApiException {
  static const String invalidRange = 'custom_insight_invalid_range';
  static const String invalidInstruction = 'custom_insight_invalid_instruction';
  static const String noData = 'custom_insight_no_data';
  static const String pending = 'custom_insight_pending';
  static const String attempts = 'custom_insight_attempts';
  static const String notReady = 'custom_insight_not_ready';

  @override
  String get code => super.code!;

  /// When the daily attempts are back (only for [attempts]); else null.
  final DateTime? resetsAt;

  CustomInsightRequestException({
    required String code,
    required int statusCode,
    String message = '',
    this.resetsAt,
  }) : super(message, statusCode: statusCode, code: code);

  /// Null for any body that is not a `custom_insight_*` error (a plan error,
  /// a plain 404, FastAPI's list-shaped 422, a non-JSON page).
  static CustomInsightRequestException? tryParse(int statusCode, String body) {
    final dynamic decoded;
    try {
      decoded = jsonDecode(body);
    } on FormatException {
      return null;
    }
    if (decoded is! Map) return null;
    final detail = decoded['detail'];
    if (detail is! Map) return null;
    final code = detail['code'];
    if (code is! String || !code.startsWith('custom_insight_')) return null;
    return CustomInsightRequestException(
      code: code,
      statusCode: statusCode,
      message: detail['message'] is String ? detail['message'] as String : '',
      resetsAt: parseInstantOrNull(detail['resets_at']),
    );
  }
}

/// HTTP client used for every API call: applies per-endpoint timeouts and
/// reports invalidated sessions (401 / unverified 403) to [ApiService].
class _ApiClient extends http.BaseClient {
  final http.Client _network = http.Client();

  http.Client get _inner => ApiService.httpClientOverride ?? _network;

  static const Duration defaultTimeout = Duration(seconds: 20);
  static const Duration longTimeout = Duration(seconds: 90);

  /// Auth / app-version calls are the first requests after app start, so they
  /// must survive a Render cold start (30–60 s).
  static const Duration coldStartTimeout = Duration(seconds: 60);

  /// Insights GET can generate AND translate in a single request.
  static const Duration insightsTimeout = Duration(seconds: 180);

  static const List<String> _coldStartPrefixes = [
    '/api/auth/',
    '/api/opening',
    '/api/app/check-version',
    // Fetched by the web login screen, often as the very first request.
    '/api/app/latest-android',
  ];

  /// Endpoints that run AI generation, uploads or report rendering.
  static const List<String> _longRunningPrefixes = [
    '/api/chat',
    '/api/transactions/transcribe-audio',
    '/api/transactions/extract',
    '/api/transactions/batch-create',
    '/api/budgets/ai-suggest',
    '/api/reports',
    // Translating a custom insight runs the AI inside the request.
    '/api/custom-insights',
  ];

  static Duration timeoutFor(Uri url) {
    final path = url.path;
    if (path.startsWith('/api/insights')) return insightsTimeout;
    for (final prefix in _longRunningPrefixes) {
      if (path.startsWith(prefix)) return longTimeout;
    }
    for (final prefix in _coldStartPrefixes) {
      if (path.startsWith(prefix)) return coldStartTimeout;
    }
    return defaultTimeout;
  }

  /// Sends [request] and reports a refusal of the sign-in, a suspended account
  /// and the owner's switches to [ApiService]. Answered from the opening
  /// instead of the network when that brought this very answer (see
  /// [OpeningAnswers]).
  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) async {
    final brought = ApiService._opening.take(request);
    if (brought != null) {
      return http.StreamedResponse(
        http.ByteStream.fromBytes(brought),
        200,
        contentLength: brought.length,
        request: request,
        headers: const {'content-type': 'application/json; charset=utf-8'},
      );
    }
    ApiService._opening.dropIfChanging(request);

    final (response, bytes) = await exchange(request);
    if (response.statusCode == 401 ||
        response.statusCode == 403 ||
        response.statusCode == 423 ||
        response.statusCode == 503) {
      final body = utf8.decode(bytes, allowMalformed: true);
      if (response.statusCode == 423) {
        await ApiService.checkAccountSuspended(request, response.statusCode, body);
      } else if (response.statusCode != 503) {
        await ApiService.checkSessionInvalidated(request, response.statusCode, body);
      }
      ApiService.checkAppControlSignal(response.statusCode, body);
    }
    return http.StreamedResponse(
      http.ByteStream.fromBytes(bytes),
      response.statusCode,
      contentLength: bytes.length,
      request: response.request,
      headers: response.headers,
      isRedirect: response.isRedirect,
      persistentConnection: response.persistentConnection,
      reasonPhrase: response.reasonPhrase,
    );
  }

  /// Sends [request] with ONE overall deadline covering the connection,
  /// upload, headers AND the body download (previously only `send()` was
  /// timed, so a server that stalled mid-body hung the caller forever).
  ///
  /// The body is buffered here; every caller of this client reads the whole
  /// body anyway. The streaming chat uses its own client and is not
  /// affected (it applies an idle timeout per chunk instead).
  ///
  /// The answer comes as it is, whatever its status: nobody is told.
  Future<(http.StreamedResponse, Uint8List)> exchange(http.BaseRequest request) async {
    final timeout = timeoutFor(request.url);
    final stopwatch = Stopwatch()..start();
    try {
      final response = await _inner.send(request).timeout(timeout);
      final remaining = timeout - stopwatch.elapsed;
      final bytes = await readBodyWithTimeout(
        response.stream,
        remaining > Duration.zero ? remaining : Duration.zero,
      );
      return (response, bytes);
    } on TimeoutException {
      throw ApiException(ApiService.timeoutMessage);
    } on SocketException {
      throw ApiException(ApiService.networkErrorMessage);
    } on http.ClientException catch (e) {
      throw ApiException('${ApiService.networkErrorMessage} (${e.message})');
    }
  }
}

/// Reads [stream] to the end, failing with a [TimeoutException] (and
/// cancelling the subscription, which releases the connection) if it has
/// not finished within [timeout].
@visibleForTesting
Future<Uint8List> readBodyWithTimeout(Stream<List<int>> stream, Duration timeout) {
  final completer = Completer<Uint8List>();
  final builder = BytesBuilder(copy: false);
  late final StreamSubscription<List<int>> subscription;
  final timer = Timer(timeout, () {
    subscription.cancel();
    if (!completer.isCompleted) {
      completer.completeError(TimeoutException('Response body timed out', timeout));
    }
  });
  subscription = stream.listen(
    builder.add,
    onError: (Object error, StackTrace stackTrace) {
      timer.cancel();
      if (!completer.isCompleted) completer.completeError(error, stackTrace);
    },
    onDone: () {
      timer.cancel();
      if (!completer.isCompleted) completer.complete(builder.takeBytes());
    },
    cancelOnError: true,
  );
  return completer.future;
}

/// The shape of [ApiService.getTransactions], for screens that take their
/// transactions from a replaceable loader (tests).
typedef TransactionLoader = Future<List<Transaction>> Function({
  int limit,
  int skip,
  TransactionType? type,
  DateTime? startDate,
  DateTime? endDate,
  Currency? currency,
});

class ApiService {
  /// Override at build/run time, e.g.
  /// `flutter run --dart-define=API_BASE_URL=http://10.80.21.130:8000`.
  static const String baseUrl = String.fromEnvironment(
    'API_BASE_URL',
    defaultValue: 'http://10.80.21.130:8000',
  );

  static final _ApiClient _client = _ApiClient();

  static OpeningAnswers _opening = OpeningAnswers();

  /// Test seam: starts with no opening answers, on the clock [now].
  @visibleForTesting
  static void resetOpening({DateTime Function()? now}) => _opening = OpeningAnswers(now: now);

  /// Test seam: when set, every call goes to this client (e.g. a
  /// `MockClient`) instead of the network, still through the app's
  /// timeouts and session-expired handling.
  @visibleForTesting
  static http.Client? httpClientOverride;

  /// Client-side timeout applied to a request for [url].
  @visibleForTesting
  static Duration timeoutFor(Uri url) => _ApiClient.timeoutFor(url);

  /// True when [error] means the stored session is definitely invalid
  /// (401, or 403 "Email not verified") — as opposed to a timeout, network
  /// failure or server error, after which the session should be kept.
  static bool isSessionRejection(Object error) {
    if (error is EmailNotVerifiedException) return true;
    if (error is! ApiException) return false;
    if (error.statusCode == 401) return true;
    return error.statusCode == 403 &&
        error.message.toLowerCase().contains('email not verified');
  }

  /// Current UI language ('en' | 'my'); kept in sync by the app so that
  /// services without a BuildContext can localize messages / requests.
  static String currentLanguage = 'en';

  static AppLocalizations get _strings =>
      AppLocalizations(Locale(currentLanguage));

  static String get timeoutMessage => _strings.errorRequestTimedOut;

  static String get networkErrorMessage => _strings.errorNetworkUnreachable;

  /// Invoked (once per token) when the backend reports that the stored
  /// session is no longer valid, with the token the rejected request used
  /// (always the currently stored token). Set by the app to log out and
  /// show login; it must only remove that exact token.
  static void Function(String token)? onSessionExpired;

  /// Token already reported to [onSessionExpired] (dedupes the burst of
  /// 401s that parallel requests produce).
  static String? _notifiedExpiredToken;

  /// Called after a request that may have used up, or hit, a plan allowance
  /// (an AI answer, or a plan error), so the app refreshes `GET /api/plan`
  /// and every counter shows the new numbers. Set by the app root.
  static VoidCallback? onPlanUsageChanged;

  /// Called after any response that says a feature is paused (403
  /// `feature_paused`) or that the app is under maintenance (503
  /// `maintenance`), so the app reads the config again. Set by the app root.
  static void Function()? onAppControlSignal;

  /// Fires [onAppControlSignal] when the response is a paused-feature or
  /// maintenance refusal.
  @visibleForTesting
  static void checkAppControlSignal(int statusCode, String body) {
    final callback = onAppControlSignal;
    if (callback == null) return;
    final code = ApiException.codeOf(body);
    if ((statusCode == 403 && code == 'feature_paused') ||
        (statusCode == 503 && code == 'maintenance')) {
      callback();
    }
  }

  /// The refusal code (HTTP 409) for a save whose key already stored something
  /// else: an earlier try with other content, or something deleted since.
  static const String alreadySavedCode = 'already_saved';

  /// The refusal code for a suspended account (HTTP 423).
  static const String accountSuspendedCode = 'account_suspended';

  /// Called with the request's bearer token when an authenticated request is
  /// refused with 423 `account_suspended` while that token is still the
  /// stored one. Set by the app root (main.dart).
  static void Function(String token)? onAccountSuspended;

  /// Fires [onAccountSuspended] for a 423 `account_suspended` refusal. Like
  /// [checkSessionInvalidated], it ignores a late answer for a token that is
  /// no longer the stored one. Unlike it, it does not skip change-password and
  /// delete-account: a 423 there is not "wrong password".
  @visibleForTesting
  static Future<void> checkAccountSuspended(
    http.BaseRequest request,
    int statusCode,
    String body,
  ) async {
    if (statusCode != 423) return;
    final callback = onAccountSuspended;
    if (callback == null) return;
    final usedToken = _bearerToken(request.headers['Authorization']);
    if (usedToken == null) return;
    if (ApiException.codeOf(body) != accountSuspendedCode) return;
    if (await getToken() != usedToken) return;
    callback(usedToken);
  }

  /// The book every call works on: Family mode sends `X-Book: family`, so
  /// the server answers from the family book. Set only by `BookModeProvider`.
  static BookMode bookMode = BookMode.personal;

  /// The refusal code for "you are not in a family (any more)".
  static const String noFamilyCode = 'no_family';

  /// Called when a request made in Family mode is refused with `no_family`
  /// (the person left, was removed or the family was deleted while the app
  /// was open). Set by the app root: back to Personal, and say why.
  static VoidCallback? onNoFamily;

  /// Auth endpoints whose 401/403 means "wrong credentials / unverified",
  /// not "session expired".
  static const List<String> _sessionCheckExemptPaths = [
    '/api/auth/login',
    '/api/auth/register',
    '/api/auth/resend-verification',
    '/api/auth/verify-email-code',
    '/api/auth/forgot-password',
    '/api/auth/change-password',
    '/api/auth/delete-account',
    '/api/auth/fcm-token',
  ];

  /// The bearer token of an `Authorization` header value, or null.
  static String? _bearerToken(String? authorization) {
    if (authorization == null) return null;
    const prefix = 'Bearer ';
    if (!authorization.startsWith(prefix)) return null;
    final token = authorization.substring(prefix.length).trim();
    return token.isEmpty ? null : token;
  }

  /// Reports a 401 / unverified 403 to [onSessionExpired] — but only when
  /// the request was authenticated with the token that is stored NOW. A
  /// late 401 for an older token (e.g. a request started before logout +
  /// login) must never sign out the fresh session.
  @visibleForTesting
  static Future<void> checkSessionInvalidated(
    http.BaseRequest request,
    int statusCode,
    String body,
  ) async {
    final usedToken = _bearerToken(request.headers['Authorization']);
    if (usedToken == null) return;
    final path = request.url.path;
    if (_sessionCheckExemptPaths.any(path.startsWith)) return;
    final isUnverified =
        statusCode == 403 && body.toLowerCase().contains('email not verified');
    if (statusCode != 401 && !isUnverified) return;
    if (await getToken() != usedToken) return;
    if (_notifiedExpiredToken == usedToken) return;
    _notifiedExpiredToken = usedToken;
    onSessionExpired?.call(usedToken);
  }

  /// Extracts a human-readable message from an error response:
  /// * `detail` string (400 business errors, 401/403/404, ...)
  /// * `detail` list of `{loc, msg}` (422 validation errors) → joined msgs
  /// * non-JSON bodies (proxy / 5xx pages) → [fallback]
  static String errorMessage(http.Response response, String fallback) {
    final body = response.body.trim();
    if (body.isNotEmpty) {
      try {
        final decoded = jsonDecode(body);
        dynamic detail;
        if (decoded is Map) {
          detail = decoded['detail'] ?? decoded['message'] ?? decoded['error'];
        } else {
          detail = decoded;
        }
        final message = _detailToMessage(detail);
        if (message != null && message.trim().isNotEmpty) return message.trim();
      } on FormatException {
        // Non-JSON body (HTML error page, plain text from a proxy, ...).
      }
    }
    if (response.statusCode >= 500) {
      return '$fallback (${response.statusCode})';
    }
    return fallback;
  }

  static String? _detailToMessage(dynamic detail) {
    if (detail == null) return null;
    if (detail is String) return detail;
    if (detail is List) {
      final messages = <String>[];
      for (final item in detail) {
        if (item is Map && item['msg'] != null) {
          var msg = item['msg'].toString().replaceFirst('Value error, ', '');
          final loc = item['loc'];
          if (loc is List && loc.isNotEmpty) {
            final field = loc.last.toString();
            if (field != 'body' && int.tryParse(field) == null) {
              msg = '$field: $msg';
            }
          }
          messages.add(msg);
        } else if (item != null) {
          messages.add(item.toString());
        }
      }
      return messages.isEmpty ? null : messages.join('\n');
    }
    if (detail is Map && detail['msg'] != null) return detail['msg'].toString();
    // Plan errors: {"code", "feature", "message", ...}; the message is
    // already in the user's language.
    if (detail is Map && detail['message'] is String) {
      return detail['message'] as String;
    }
    return detail.toString();
  }

  /// A [PlanLimitException] for a plan error (403 / 429 with a plan code),
  /// otherwise a plain [ApiException] with the server's message.
  static ApiException apiError(http.Response response, String fallback) {
    final planError = PlanLimitException.tryParse(
      response.statusCode,
      response.body,
    );
    if (planError != null) {
      onPlanUsageChanged?.call();
      return planError;
    }
    final code = ApiException.codeOf(response.body);
    final onNoFamily = ApiService.onNoFamily;
    final reported = code == noFamilyCode && bookMode == BookMode.family && onNoFamily != null;
    if (reported) onNoFamily();
    return ApiException(
      _categoryErrorMessage(code, errorMessage(response, fallback)),
      statusCode: response.statusCode,
      code: code,
      reported: reported,
    );
  }

  /// The server's refusals of a category (422 `unknown_category` and
  /// `category_hidden`) come in English; in the app's language they read as
  /// [_strings] say. A batch's "Transaction #2: " lead is kept.
  static String _categoryErrorMessage(String? code, String serverMessage) {
    final String text;
    switch (code) {
      case 'unknown_category':
        text = _strings.errorCategoryUnavailable;
      case 'category_hidden':
        text = _strings.errorCategoryHidden;
      default:
        return serverMessage;
    }
    final lead = RegExp(r'^Transaction #\d+[^:]*: ').firstMatch(serverMessage)?.group(0) ?? '';
    return '$lead$text';
  }

  static Future<String?> getToken() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getString('access_token');
  }

  static Future<void> saveToken(String token) async {
    final prefs = await SharedPreferences.getInstance();
    _opening.drop();
    await prefs.setString('access_token', token);
  }

  static Future<void> removeToken() async {
    final prefs = await SharedPreferences.getInstance();
    _opening.drop();
    await prefs.remove('access_token');
  }

  /// Removes the stored token only if it is still [token], so a token saved
  /// by a newer login is never deleted by an older logout / failed check.
  static Future<void> removeTokenIfMatches(String token) async {
    final prefs = await SharedPreferences.getInstance();
    if (prefs.getString('access_token') == token) {
      _opening.drop();
      await prefs.remove('access_token');
    }
  }

  /// Stores [replacement], the renewed token of the same person, only if the
  /// stored token is still [expected] and
  /// [cancelled] (when given) is false. Both are checked in the same
  /// synchronous step as the write, so a logout or sign-in that starts
  /// before it always wins. Returns whether the token was stored.
  static Future<bool> replaceTokenIfMatches(
    String expected,
    String replacement, {
    bool Function()? cancelled,
  }) async {
    final prefs = await SharedPreferences.getInstance();
    if (prefs.getString('access_token') != expected) return false;
    if (cancelled != null && cancelled()) return false;
    _opening.renewed('Bearer $expected', 'Bearer $replacement');
    // setString updates the cache before it returns its future.
    await prefs.setString('access_token', replacement);
    return true;
  }

  /// The headers of every call. [book] overrides [bookMode] for this one
  /// call (an entry added to the other book).
  static Future<Map<String, String>> _getHeaders({BookMode? book}) async {
    final token = await getToken();
    final timezone = await _deviceTimezone();
    return {
      'Content-Type': 'application/json',
      if (token != null) 'Authorization': 'Bearer $token',
      if ((book ?? bookMode) == BookMode.family) 'X-Book': 'family',
      // The phone's zone decides the person's "today" on the server.
      if (timezone != null) 'X-Timezone': timezone,
    };
  }

  /// Sends a request that stores something new and [read]s the answer.
  /// [saveKey] is the form's own (`SaveGuard.saveKey`): with it the server
  /// stores the request once, however often it is sent. So when nothing says
  /// whether it was stored, the error says that it may have been, and that
  /// trying again is safe.
  static Future<T> _store<T>(
    String path,
    Map<String, dynamic> body, {
    required T Function(dynamic json) read,
    required String fallback,
    BookMode? book,
    String? saveKey,
  }) async {
    final headers = {
      ...await _getHeaders(book: book),
      if (saveKey != null) 'Idempotency-Key': saveKey,
    };
    final encoded = jsonEncode(body);
    try {
      final response = await _client.post(Uri.parse('$baseUrl$path'), headers: headers, body: encoded);
      if (response.statusCode < 200 || response.statusCode >= 300) throw apiError(response, fallback);
      return read(jsonDecode(response.body));
    } catch (e) {
      if (saveKey == null || _isRefusal(e)) rethrow;
      throw ApiException(_strings.saveMaybeStored, outcomeUnknown: true);
    }
  }

  /// Whether [error] is the server's own "no", after which nothing is stored.
  /// No answer, one that can't be read, and a 5xx that gives no code (a proxy's
  /// page, a crash) are not.
  static bool _isRefusal(Object error) {
    if (error is! ApiException) return false;
    final status = error.statusCode;
    return status != null && (status < 500 || error.code != null);
  }

  static Future<String> Function()? _timezoneReader;
  static bool _deviceTimezoneEnabled = false;
  static String? _timezone;
  static final RegExp _headerSafe = RegExp(r'^[\x21-\x7E]{1,64}$');

  /// Called once by `main()`: from then on requests carry the phone's zone,
  /// read with [FlutterTimezone.getLocalTimezone] (on web, the browser's).
  /// Widget tests never run `main()`, so they never wait on the plugin.
  static void enableDeviceTimezone() => _deviceTimezoneEnabled = true;

  /// Test seam: replaces the phone's timezone reader; a reader that throws
  /// stands for a failed read. Setting it forgets the zone read so far.
  @visibleForTesting
  static Future<String> Function()? get timezoneOverride => _timezoneReader;

  @visibleForTesting
  static set timezoneOverride(Future<String> Function()? reader) {
    _timezoneReader = reader;
    _timezone = null;
  }

  static Future<String> _readPlatformTimezone() async =>
      (await FlutterTimezone.getLocalTimezone()).identifier;

  /// The phone's IANA zone name (e.g. `Asia/Bangkok`), read once and kept.
  /// Null when it cannot be read or the read takes over 2 seconds (tried
  /// again on the next request): the request then goes without it and the
  /// server keeps the saved zone.
  static Future<String?> _deviceTimezone() async {
    final known = _timezone;
    if (known != null) return known;
    final reader = _timezoneReader ?? (_deviceTimezoneEnabled ? _readPlatformTimezone : null);
    if (reader == null) return null;
    try {
      final name = await reader().timeout(const Duration(seconds: 2));
      if (!_headerSafe.hasMatch(name)) return null;
      return _timezone = name;
    } catch (_) {
      return null;
    }
  }

  // ==================== APP VERSION ====================

  /// Check whether the current installed version is up to date.
  /// [currentVersion] e.g. "1.2.0"
  /// [platform] "android" or "ios"
  static Future<VersionCheckResponse> checkAppVersion({
    required String currentVersion,
    required String platform,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/api/app/check-version'),
      headers: await _getHeaders(),
      body: jsonEncode({
        'current_version': currentVersion,
        'platform': platform,
      }),
    );

    if (response.statusCode == 200) {
      return VersionCheckResponse.fromJson(jsonDecode(response.body));
    } else {
      throw apiError(response, 'Failed to check app version');
    }
  }

  static String _serverLanguage(String lang) => (lang == 'my' || lang == 'mm') ? 'my' : 'en';

  /// What the owner has switched in the admin panel: maintenance, paused
  /// features, the announcement. Works signed in or out (the token is sent
  /// when there is one). [lang] is the app's language; Myanmar (`my`, or
  /// `mm` as the insights name it) is asked for as `my`, anything else `en`.
  static Future<AppConfig> getAppConfig({required String lang}) async {
    final response = await _client.get(
      Uri.parse('$baseUrl/api/app/config?lang=${_serverLanguage(lang)}'),
      headers: await _getHeaders(),
    );
    if (response.statusCode != 200) {
      throw apiError(response, 'Failed to load app config');
    }
    final json = jsonDecode(response.body);
    if (json is! Map<String, dynamic>) {
      throw ApiException('Failed to load app config');
    }
    return AppConfig.fromJson(json);
  }

  /// The newest published Android build, or null when none is published or
  /// the request fails for any reason. Public endpoint: sends no auth header.
  static Future<AndroidDownload?> getLatestAndroidDownload() async {
    try {
      final response = await _client.get(
        Uri.parse('$baseUrl/api/app/latest-android'),
      );
      if (response.statusCode != 200) return null;
      final json = jsonDecode(response.body);
      if (json is! Map) return null;
      final version = json['version'];
      final url = json['download_url'];
      if (version is! String || url is! String) return null;
      return AndroidDownload(version: version, url: url);
    } catch (_) {
      return null;
    }
  }

  // ==================== FCM ====================

  /// Registers this device's push token for the signed-in person.
  /// [previousToken]: the token this device registered before (Firebase
  /// replaced it); the server moves that device's row to [fcmToken].
  static Future<void> updateFCMToken(String fcmToken, {String? previousToken}) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/api/auth/update-fcm-token'),
      headers: await _getHeaders(),
      body: jsonEncode({
        'fcm_token': fcmToken,
        if (previousToken != null) 'previous_token': previousToken,
      }),
    );

    if (response.statusCode != 200) {
      throw apiError(response, 'Failed to update FCM token');
    }
  }

  /// Test seam: when set, [deleteFCMToken] calls it instead of the request.
  @visibleForTesting
  static Future<void> Function(String authToken, String fcmToken)? deleteFcmTokenOverride;

  /// Unregisters this device ([fcmToken]) so the previous user stops
  /// receiving pushes on it after logout. Must be called while the token is
  /// valid.
  static Future<void> deleteFCMToken({String? authToken, required String fcmToken}) async {
    final override = deleteFcmTokenOverride;
    if (override != null && authToken != null) {
      await override(authToken, fcmToken);
      return;
    }
    final headers = await _getHeaders();
    if (authToken != null) headers['Authorization'] = 'Bearer $authToken';
    final response = await _client.delete(
      Uri.parse('$baseUrl/api/auth/fcm-token'),
      headers: headers,
      body: jsonEncode({'fcm_token': fcmToken}),
    );

    if (response.statusCode != 200 && response.statusCode != 204) {
      throw apiError(response, 'Failed to remove FCM token');
    }
  }

  /// Always succeeds server-side (no account enumeration).
  static Future<void> resendVerificationCode({required String email, bool onlyIfNeeded = false}) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/api/auth/resend-verification'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({'email': email, 'only_if_needed': onlyIfNeeded}),
    );

    if (response.statusCode != 200) {
      throw apiError(response, 'Failed to send a new code');
    }
  }

  /// Verifies a new person's address with the [code] from the e-mail, and
  /// signs them in. A refused code has [ApiException.code] `wrong_code`,
  /// `code_expired` or `code_locked`.
  static Future<AuthResponse> verifyEmailCode({
    required String email,
    required String password,
    required String code,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/api/auth/verify-email-code'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({'email': email, 'password': password, 'code': code}),
    );
    if (response.statusCode != 200) throw apiError(response, 'Could not check the code');
    final authResponse = AuthResponse.fromJson(jsonDecode(response.body));
    await saveToken(authResponse.accessToken);
    return authResponse;
  }

  // Auth methods (keeping existing ones)
  static Future<AuthResponse> register({
    required String name,
    required String email,
    required String password,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/api/auth/register'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({'name': name, 'email': email, 'password': password}),
    );

    if (response.statusCode == 200) {
      final authResponse = AuthResponse.fromJson(jsonDecode(response.body));
      // Unverified accounts get a token back, but every protected endpoint
      // rejects it until the e-mail is verified — never store it.
      if (authResponse.user.isVerified) {
        await saveToken(authResponse.accessToken);
      }
      return authResponse;
    } else {
      throw apiError(response, 'Registration failed');
    }
  }

  static Future<AuthResponse> login({
    required String email,
    required String password,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/api/auth/login'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({'email': email, 'password': password}),
    );

    if (response.statusCode == 200) {
      final authResponse = AuthResponse.fromJson(jsonDecode(response.body));
      if (!authResponse.user.isVerified) {
        throw EmailNotVerifiedException('Email not verified');
      }
      await saveToken(authResponse.accessToken);
      return authResponse;
    } else if (response.statusCode == 403) {
      throw EmailNotVerifiedException(
        errorMessage(response, 'Email not verified'),
      );
    } else {
      throw apiError(response, 'Login failed');
    }
  }

  static Future<void> requestPasswordResetOtp({required String email}) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/api/auth/forgot-password/request-otp'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({'email': email}),
    );

    if (response.statusCode != 200) {
      throw apiError(response, 'Failed to send OTP');
    }
  }

  static Future<String> verifyPasswordResetOtp({
    required String email,
    required String otp,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/api/auth/forgot-password/verify-otp'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({'email': email, 'otp': otp}),
    );

    if (response.statusCode == 200) {
      final data = jsonDecode(response.body);
      return data['reset_token'] as String;
    } else {
      throw apiError(response, 'Invalid OTP');
    }
  }

  static Future<void> resetPassword({
    required String email,
    required String resetToken,
    required String newPassword,
    required String confirmPassword,
  }) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/api/auth/forgot-password/reset-password'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({
        'email': email,
        'reset_token': resetToken,
        'new_password': newPassword,
        'confirm_password': confirmPassword,
      }),
    );

    if (response.statusCode != 200) {
      throw apiError(response, 'Failed to reset password');
    }
  }

  static Future<void> updateLanguage(String language) async {
    final response = await _client.put(
      Uri.parse('$baseUrl/api/auth/language'),
      headers: await _getHeaders(),
      body: jsonEncode({'language': language}),
    );

    if (response.statusCode != 200) {
      throw apiError(response, 'Failed to update language');
    }
  }

  static Future<void> deleteAccount({required String password}) async {
    final response = await _client.delete(
      Uri.parse('$baseUrl/api/auth/delete-account'),
      headers: await _getHeaders(),
      body: jsonEncode({'password': password}),
    );

    if (response.statusCode == 200) {
      await removeToken();
      return;
    } else {
      throw apiError(response, 'Failed to delete account');
    }
  }

  /// `GET /api/opening`: one request that brings what the app asks for while it
  /// opens with a stored session; [_client] then answers those requests from it
  /// (see [OpeningAnswers]).
  ///
  /// Throws only when no answer came (offline, time-out), as any call does. Any
  /// other answer than the agreed one (an older server's 404, a refusal, an
  /// error) is left alone and nobody is told: the app's own requests follow and
  /// get the real one.
  static Future<void> askOpening() async {
    final opening = _opening.begin();
    final language = _serverLanguage(currentLanguage);
    final request = http.Request('GET', Uri.parse('$baseUrl/api/opening?lang=$language'))
      ..headers.addAll(await _getHeaders(book: BookMode.personal));
    final (response, body) = await _client.exchange(request);
    if (response.statusCode == 200) _opening.keep(opening, request, body);
  }

  /// `POST /api/auth/renew-session` with the stored token: a fresh token
  /// with the full lifetime. Returned, not stored: the caller stores it only
  /// if that session is still the current one. A 401 (expired / revoked)
  /// goes to [onSessionExpired] like any other call.
  static Future<String> renewSession() async {
    final response = await _client.post(
      Uri.parse('$baseUrl/api/auth/renew-session'),
      headers: await _getHeaders(),
    );

    if (response.statusCode != 200) {
      throw apiError(response, 'Failed to renew the session');
    }
    final data = jsonDecode(response.body);
    final token = data is Map ? data['access_token'] : null;
    if (token is! String || token.isEmpty) {
      throw ApiException('Failed to renew the session');
    }
    return token;
  }

  static Future<User> getCurrentUser() async {
    final response = await _client.get(
      Uri.parse('$baseUrl/api/auth/me'),
      headers: await _getHeaders(),
    );

    if (response.statusCode == 200) {
      return User.fromJson(jsonDecode(response.body));
    } else {
      throw apiError(response, 'Failed to get user info');
    }
  }

  static Future<User> updateDefaultCurrency({
    required Currency currency,
  }) async {
    final response = await _client.put(
      Uri.parse('$baseUrl/api/auth/currency'),
      headers: await _getHeaders(),
      body: jsonEncode({'default_currency': currency.code}),
    );

    if (response.statusCode == 200) {
      return User.fromJson(jsonDecode(response.body));
    } else {
      throw apiError(response, 'Failed to update currency');
    }
  }

  /// The person has seen (or skipped) the welcome guide. Safe to repeat.
  static Future<void> markWelcomeDone() async {
    final response = await _client.post(
      Uri.parse('$baseUrl/api/auth/welcome-done'),
      headers: await _getHeaders(),
    );
    if (response.statusCode != 200) throw apiError(response, 'Failed to close the welcome guide');
  }

  static Future<User> updateProfile({required String name}) async {
    final response = await _client.put(
      Uri.parse('$baseUrl/api/auth/profile'),
      headers: await _getHeaders(),
      body: jsonEncode({'name': name}),
    );

    if (response.statusCode == 200) {
      return User.fromJson(jsonDecode(response.body));
    } else {
      throw apiError(response, 'Failed to update profile');
    }
  }

  /// [fcmToken]: this device's push token. The server signs out every
  /// other device and keeps only this one (without it, every device).
  static Future<void> changePassword({
    required String currentPassword,
    required String newPassword,
    required String confirmPassword,
    String? fcmToken,
  }) async {
    final response = await _client.put(
      Uri.parse('$baseUrl/api/auth/change-password'),
      headers: await _getHeaders(),
      body: jsonEncode({
        'current_password': currentPassword,
        'new_password': newPassword,
        'confirm_password': confirmPassword,
        if (fcmToken != null) 'fcm_token': fcmToken,
      }),
    );

    if (response.statusCode == 200) {
      // Changing the password revokes every previously issued token; the
      // response carries a fresh one that must replace the stored token.
      try {
        final data = jsonDecode(response.body);
        final newToken = data is Map ? data['access_token'] : null;
        if (newToken is String && newToken.isNotEmpty) {
          await saveToken(newToken);
        }
      } on FormatException {
        // Older backend without a token in the response.
      }
      return;
    } else {
      throw apiError(response, 'Failed to change password');
    }
  }

  // ==================== SUBSCRIPTION ====================

  static Future<User> claimFreeTrial() async {
    final response = await _client.post(
      Uri.parse('$baseUrl/api/auth/claim-free-trial'),
      headers: await _getHeaders(),
    );
 
    if (response.statusCode == 200) {
      return User.fromJson(jsonDecode(response.body));
    } else {
      throw apiError(response, 'Failed to claim free trial');
    }
  }

  static Future<SubscriptionStatus> getSubscriptionStatus() async {
    final response = await _client.get(
      Uri.parse('$baseUrl/api/auth/subscription-status'),
      headers: await _getHeaders(),
    );

    if (response.statusCode == 200) {
      return SubscriptionStatus.fromJson(jsonDecode(response.body));
    } else {
      throw apiError(response, 'Failed to get subscription status');
    }
  }

  /// The user's plan, trial state, each feature's allowance this period, every
  /// plan's limits and the upgrade contact message.
  static Future<PlanStatus> getPlanStatus() async {
    final response = await _client.get(
      Uri.parse('$baseUrl/api/plan'),
      headers: await _getHeaders(),
    );

    if (response.statusCode == 200) {
      return PlanStatus.fromJson(jsonDecode(response.body));
    } else {
      throw apiError(response, 'Failed to get plan');
    }
  }

  /// The currency list (every currency, switched-off ones included, in
  /// position order). Public: sends no auth header.
  static Future<List<Currency>> getCurrencies() async {
    final response = await _client.get(Uri.parse('$baseUrl/api/currencies'));
    if (response.statusCode != 200) {
      throw apiError(response, 'Failed to load currencies');
    }
    final decoded = jsonDecode(response.body);
    final items = decoded is Map ? decoded['items'] : null;
    if (items is! List) throw ApiException('Failed to load currencies');
    return items.whereType<Map>().map((m) => Currency.fromJson(Map<String, dynamic>.from(m))).toList();
  }

  /// The owner's contact details from the public plan endpoint (no sign-in
  /// needed), so a suspended person can reach the owner.
  static Future<OwnerContact> getPublicOwnerContact() async {
    final response = await _client.get(Uri.parse('$baseUrl/api/plan/public'));

    if (response.statusCode == 200) {
      final decoded = jsonDecode(response.body);
      return OwnerContact.fromJson(decoded is Map ? decoded['owner_contact'] : null);
    } else {
      throw apiError(response, 'Failed to get contact details');
    }
  }

  /// Asks the owner for [plan] (Plus or Pro); [note] and [viberNumber] (the
  /// number to reach the user on; 422 when it is not a number) are optional. A request
  /// that is already pending is replaced. The server answers 400 (with a
  /// readable message) when the user already has that plan or a higher one.
  /// [billing] ([PlanBilling.month] / [PlanBilling.year]) is the price the
  /// user picked; left out when the plan has no price (422 "billing: …" when
  /// the plan no longer has that price).
  static Future<UpgradeRequest> requestUpgrade({
    required Plan plan,
    String? note,
    String? viberNumber,
    String? billing,
  }) async {
    final trimmed = note?.trim() ?? '';
    final viber = viberNumber?.trim() ?? '';
    final response = await _client.post(
      Uri.parse('$baseUrl/api/plan/upgrade-request'),
      headers: await _getHeaders(),
      body: jsonEncode({
        'plan': plan.name,
        if (trimmed.isNotEmpty) 'note': trimmed,
        if (viber.isNotEmpty) 'viber_number': viber,
        if (billing != null) 'billing': billing,
      }),
    );

    if (response.statusCode == 200) {
      final request = UpgradeRequest.tryParse(jsonDecode(response.body));
      if (request != null) return request;
      throw ApiException(
        'Failed to send the upgrade request',
        statusCode: response.statusCode,
      );
    } else {
      throw apiError(response, 'Failed to send the upgrade request');
    }
  }

  static void _notifyPlanUsage() => onPlanUsageChanged?.call();

  // Notification Preferences
  static Future<NotificationPreferencesResponse>
  getNotificationPreferences() async {
    final response = await _client.get(
      Uri.parse('$baseUrl/api/notifications/preferences'),
      headers: await _getHeaders(),
    );

    if (response.statusCode == 200) {
      return NotificationPreferencesResponse.fromJson(
        jsonDecode(response.body),
      );
    } else {
      throw apiError(response, 'Failed to get notification preferences');
    }
  }

  static Future<NotificationPreferencesResponse> updateNotificationPreferences({
    required Map<String, bool> preferences,
  }) async {
    final response = await _client.put(
      Uri.parse('$baseUrl/api/notifications/preferences'),
      headers: await _getHeaders(),
      body: jsonEncode({'preferences': preferences}),
    );

    if (response.statusCode == 200) {
      return NotificationPreferencesResponse.fromJson(
        jsonDecode(response.body),
      );
    } else {
      throw apiError(response, 'Failed to update notification preferences');
    }
  }

  /// Sets the daily reminder to [time] ("HH:MM" on the person's own clock), or
  /// turns it off (null), and nothing else. True once the server says that it
  /// has that time; false from an older one, which leaves the field out of its
  /// answer (and refuses a request without `preferences`, so none are sent).
  static Future<bool> setDailyReminder(String? time) async {
    const failed = 'Failed to update the daily reminder';
    final response = await _client.put(
      Uri.parse('$baseUrl/api/notifications/preferences'),
      headers: await _getHeaders(),
      body: jsonEncode({'preferences': <String, bool>{}, 'daily_reminder_time': time}),
    );
    if (response.statusCode != 200) throw apiError(response, failed);
    final stored = NotificationPreferencesResponse.fromJson(jsonDecode(response.body));
    if (!stored.knowsReminder) return false;
    if (stored.dailyReminderTime != time) throw ApiException(failed);
    return true;
  }

  static Future<void> resetNotificationPreferences() async {
    final response = await _client.post(
      Uri.parse('$baseUrl/api/notifications/preferences/reset'),
      headers: await _getHeaders(),
    );

    if (response.statusCode != 200) {
      throw apiError(response, 'Failed to reset notification preferences');
    }
  }

  // Transaction CRUD methods
  static Future<Transaction> createTransaction({
    required TransactionType type,
    required String mainCategory,
    required String subCategory,
    String? categoryId,
    required DateTime date,
    String? description,
    required double amount,
    required Currency currency,
    TransactionRecurrence? recurrence,
    List<String>? forWhom,
    String? accountId,
    BookMode? bookOverride,
    String? saveKey,
  }) async {
    // [bookOverride]: the book this one entry goes to when it isn't the
    // app's current book (New entry's book chip); null follows [bookMode].
    final body = {
      'type': type.name,
      'main_category': mainCategory,
      'sub_category': subCategory,
      // The id wins on the server; the names stay for an older server.
      if (categoryId != null) 'category_id': categoryId,
      'date': toWallClockString(date),
      'description': description,
      'amount': amount,
      'currency': currency.code, // NEW
    };
    if (recurrence != null) {
      body['recurrence'] = recurrence.toJson();
    }
    // Family book only: who it was for (left out or [] = Whole family).
    if (forWhom != null) {
      body['for_whom'] = forWhom;
    }
    // The account it is paid from / received into (`family_wallet` for the
    // family's wallet); left out, the server picks the default.
    if (accountId != null) {
      body['account_id'] = accountId;
    }
    return _store('/api/transactions', body,
        read: (json) => Transaction.fromJson(json),
        fallback: 'Failed to create transaction',
        book: bookOverride,
        saveKey: saveKey);
  }

  static Future<List<DateTime>> previewRecurrence({
    required TransactionRecurrence recurrence,
    required DateTime startDate,
    int count = 5,
  }) async {
    if (recurrence.config == null) {
      throw Exception('Recurrence config is required');
    }

    // Build the request body with all config fields: the start is a local
    // date-time (as transaction dates are), the end a calendar date.
    final requestBody = {
      'start_date': toWallClockString(startDate),
      'frequency': recurrence.config!.frequency.name,
      if (recurrence.config!.dayOfWeek != null)
        'day_of_week': recurrence.config!.dayOfWeek,
      if (recurrence.config!.dayOfMonth != null)
        'day_of_month': recurrence.config!.dayOfMonth,
      if (recurrence.config!.month != null) 'month': recurrence.config!.month,
      if (recurrence.config!.dayOfYear != null)
        'day_of_year': recurrence.config!.dayOfYear,
      if (recurrence.config!.endDate != null)
        'end_date': toCalendarDateString(recurrence.config!.endDate!),
    };

    final response = await _client.post(
      Uri.parse('$baseUrl/api/transactions/preview-recurrence?count=$count'),
      headers: await _getHeaders(),
      body: jsonEncode(requestBody),
    );

    if (response.statusCode == 200) {
      final data = jsonDecode(response.body);
      final List<dynamic> occurrences = data['occurrences'];
      return occurrences.map((date) => parseWallClock(date)).toList();
    } else {
      throw apiError(response, 'Failed to preview recurrence');
    }
  }

  static Future<List<Transaction>> getTransactions({
    int limit = 50,
    int skip = 0,
    TransactionType? type,
    DateTime? startDate,
    DateTime? endDate,
    Currency? currency, // NEW
    String? repeatId,
    String? search,
  }) async {
    String url = '$baseUrl/api/transactions?limit=$limit&skip=$skip';

    if (type != null) {
      url += '&transaction_type=${type.name}';
    }
    if (currency != null) {
      // NEW
      url += '&currency=${currency.code}';
    }
    if (repeatId != null) {
      url += '&repeat_id=${Uri.encodeComponent(repeatId)}';
    }
    if (search != null && search.isNotEmpty) {
      url += '&search=${Uri.encodeComponent(search)}';
    }
    // Transaction dates are local date-times, so the start bound is too. The
    // end is the last day included (its time is ignored), sent as a day: the
    // server then includes all of it, up to its last microsecond.
    if (startDate != null) {
      url += '&start_date=${Uri.encodeComponent(toWallClockString(startDate))}';
    }
    if (endDate != null) {
      url += '&end_date=${toCalendarDateString(endDate)}';
    }
    final response = await _client.get(
      Uri.parse(url),
      headers: await _getHeaders(),
    );
    if (response.statusCode == 200) {
      final List<dynamic> data = jsonDecode(response.body);
      return data.map((json) => Transaction.fromJson(json)).toList();
    } else {
      throw apiError(response, 'Failed to get transactions');
    }
  }

  static Future<Transaction> getTransaction(String transactionId) async {
    final response = await _client.get(
      Uri.parse('$baseUrl/api/transactions/$transactionId'),
      headers: await _getHeaders(),
    );

    if (response.statusCode == 200) {
      return Transaction.fromJson(jsonDecode(response.body));
    } else {
      throw apiError(response, 'Failed to get transaction');
    }
  }

  static Future<Transaction> updateTransaction({
    required String transactionId,
    TransactionType? type,
    String? mainCategory,
    String? subCategory,
    String? categoryId,
    DateTime? date,
    String? description,
    double? amount,
    Currency? currency, // NEW
    List<String>? forWhom,
    String? accountId,
    BookMode? bookOverride,
  }) async {
    // [bookOverride]: as for createTransaction (an account's history).
    final Map<String, dynamic> updateData = {};
    // Family book: null keeps who it was for; [] makes it Whole family.
    if (forWhom != null) updateData['for_whom'] = forWhom;
    // Null keeps the account; naming one moves the entry to it.
    if (accountId != null) updateData['account_id'] = accountId;
    if (type != null) updateData['type'] = type.name;
    if (mainCategory != null) updateData['main_category'] = mainCategory;
    if (subCategory != null) updateData['sub_category'] = subCategory;
    if (categoryId != null) updateData['category_id'] = categoryId;
    if (date != null) updateData['date'] = toWallClockString(date);
    if (description != null) updateData['description'] = description;
    if (amount != null) updateData['amount'] = amount;
    if (currency != null) updateData['currency'] = currency.code; // NEW
    if (updateData.isEmpty) {
      throw Exception('No fields provided for update');
    }
    final response = await _client.put(
      Uri.parse('$baseUrl/api/transactions/$transactionId'),
      headers: await _getHeaders(book: bookOverride),
      body: jsonEncode(updateData),
    );

    if (response.statusCode == 200) {
      return Transaction.fromJson(jsonDecode(response.body));
    } else {
      throw apiError(response, 'Failed to update transaction');
    }
  }

  static Future<void> deleteTransaction(String transactionId, {BookMode? bookOverride}) async {
    final response = await _client.delete(
      Uri.parse('$baseUrl/api/transactions/$transactionId'),
      headers: await _getHeaders(book: bookOverride),
    );

    if (response.statusCode != 200) {
      throw apiError(response, 'Failed to delete transaction');
    }
  }

  static Future<List<Category>> getCategories(TransactionType type) async {
    final response = await _client.get(
      Uri.parse('$baseUrl/api/categories/${type.name}'),
      headers: await _getHeaders(),
    );

    if (response.statusCode == 200) {
      final List<dynamic> data = jsonDecode(response.body);
      return data.map((json) => Category.fromJson(json)).toList();
    } else {
      throw apiError(response, 'Failed to get categories');
    }
  }

  static Future<Balance> getBalance({Currency? currency}) async {
    String url = '$baseUrl/api/dashboard/balance';
    if (currency != null) {
      url += '?currency=${currency.code}';
    }
    final response = await _client.get(
      Uri.parse(url),
      headers: await _getHeaders(),
    );
    if (response.statusCode == 200) {
      final data = jsonDecode(response.body);
      // If currency specified, return single balance
      if (currency != null) {
        return Balance.fromJson(data);
      }

      // Otherwise, return balance for user's default currency
      // (The frontend will need to handle multi-currency case separately)
      final balances = data['balances'] as Map<String, dynamic>;
      final firstCurrency = balances.keys.first;
      return Balance.fromJson(balances[firstCurrency]);
    } else {
      throw apiError(response, 'Failed to get balance');
    }
  }

  static Future<MultiCurrencyBalance> getAllBalances() async {
    final response = await _client.get(
      Uri.parse('$baseUrl/api/dashboard/balance'),
      headers: await _getHeaders(),
    );
    if (response.statusCode == 200) {
      return MultiCurrencyBalance.fromJson(jsonDecode(response.body));
    } else {
      throw apiError(response, 'Failed to get balances');
    }
  }

  static Stream<String> streamChatMessage({
    required String message,
    List<ChatMessage>? chatHistory,
    ResponseStyle? responseStyle,
    ChatMode mode = ChatMode.standard,
    void Function(ChatStreamMeta meta)? onMeta,
  }) async* {
    final chatRequest = ChatRequest(
      message: message,
      chatHistory: chatHistory,
      responseStyle: responseStyle ?? ResponseStyle.normal,
      mode: mode,
    );

    final request = http.Request('POST', Uri.parse('$baseUrl/api/chat/stream'));
    request.headers.addAll(await _getHeaders());
    request.body = jsonEncode(chatRequest.toJson());

    // This goes past [_client], which does it for the others.
    _opening.dropIfChanging(request);

    // A dedicated client per stream so that [cancelChatStream] can abort the
    // underlying connection (cancelling the Dart subscription alone does not).
    final client = createStreamingClient();
    _activeChatClient?.close();
    _activeChatClient = client;

    try {
      final http.StreamedResponse streamedResponse;
      try {
        streamedResponse = await client
            .send(request)
            .timeout(_ApiClient.longTimeout);
      } on TimeoutException {
        throw ApiException(timeoutMessage);
      } on SocketException {
        throw ApiException(networkErrorMessage);
      } on http.ClientException catch (e) {
        throw ApiException('$networkErrorMessage (${e.message})');
      }

      if (streamedResponse.statusCode != 200) {
        final http.Response response;
        try {
          response = http.Response.bytes(
            await readBodyWithTimeout(streamedResponse.stream, _ApiClient.longTimeout),
            streamedResponse.statusCode,
            headers: streamedResponse.headers,
            request: streamedResponse.request,
          );
        } on TimeoutException {
          throw ApiException(timeoutMessage);
        }
        await checkSessionInvalidated(request, response.statusCode, response.body);
        await checkAccountSuspended(request, response.statusCode, response.body);
        checkAppControlSignal(response.statusCode, response.body);
        throw apiError(response, 'Failed to start streaming chat');
      }

      // No total timeout on the stream body (answers can stream for a long
      // time), but a stream that goes silent for too long is abandoned.
      final chunks = streamedResponse.stream.timeout(
        _chatStreamIdleTimeout,
        onTimeout: (sink) {
          sink.addError(ApiException(timeoutMessage));
          sink.close();
        },
      );

      // SSE frames (`data: {json}\n\n`) can be split across network reads:
      // keep the unfinished tail in a buffer and only parse complete lines.
      var buffer = '';
      await for (final text in chunks.transform(utf8.decoder)) {
        buffer += text;
        var newlineIndex = buffer.indexOf('\n');
        while (newlineIndex != -1) {
          final line = buffer.substring(0, newlineIndex).trimRight();
          buffer = buffer.substring(newlineIndex + 1);
          newlineIndex = buffer.indexOf('\n');

          if (!line.startsWith('data:')) continue;
          final payload = line.substring(5).trimLeft();
          if (payload.isEmpty) continue;

          final dynamic data;
          try {
            data = jsonDecode(payload);
          } on FormatException {
            continue; // malformed frame — skip it
          }
          if (data is! Map) continue;

          if (data['error'] != null) {
            throw ApiException(data['error'].toString());
          }

          // The first frame says which model answers (Advanced can fall back
          // to Standard) and carries no text.
          if (data.containsKey('mode_used')) {
            onMeta?.call(ChatStreamMeta.fromFrame(data));
          }

          final chunk = data['chunk'];
          if (chunk is String && chunk.isNotEmpty) {
            yield chunk;
          }

          if (data['done'] == true) return;
        }
      }
    } finally {
      client.close();
      if (identical(_activeChatClient, client)) _activeChatClient = null;
      // The answer (or a refusal) changed this period's chat count.
      _notifyPlanUsage();
    }
  }

  static http.Client? _activeChatClient;

  /// Longest silence tolerated between two chunks of the streaming chat.
  static const Duration _chatStreamIdleTimeout = _ApiClient.longTimeout;

  /// Aborts the in-flight chat stream (if any) by closing its HTTP client.
  static void cancelChatStream() {
    _activeChatClient?.close();
    _activeChatClient = null;
  }

  // Goals CRUD methods
  static Future<Goal> createGoal({
    required String name,
    required double targetAmount,
    DateTime? targetDate,
    required GoalType goalType,
    double initialContribution = 0.0,
    required Currency currency, // NEW
    String? saveKey,
  }) =>
      _store(
        '/api/goals',
        {
          'name': name,
          'target_amount': targetAmount,
          'target_date': targetDate == null ? null : toCalendarDateString(targetDate),
          'goal_type': goalType.name,
          'initial_contribution': initialContribution,
          'currency': currency.code, // NEW
        },
        read: (json) => Goal.fromJson(json),
        fallback: 'Failed to create goal',
        saveKey: saveKey,
      );

  static Future<List<Goal>> getGoals({
    GoalStatus? statusFilter,
    Currency? currency, // NEW
  }) async {
    String url = '$baseUrl/api/goals';

    List<String> queryParams = [];
    if (statusFilter != null) {
      queryParams.add('status_filter=${statusFilter.name}');
    }
    if (currency != null) {
      // NEW
      queryParams.add('currency=${currency.code}');
    }

    if (queryParams.isNotEmpty) {
      url += '?${queryParams.join('&')}';
    }

    final response = await _client.get(
      Uri.parse(url),
      headers: await _getHeaders(),
    );

    if (response.statusCode == 200) {
      final List<dynamic> data = jsonDecode(response.body);
      return data.map((json) => Goal.fromJson(json)).toList();
    } else {
      throw apiError(response, 'Failed to get goals');
    }
  }

  static Future<GoalsSummary> getGoalsSummary({Currency? currency}) async {
    // NEW - add currency parameter
    String url = '$baseUrl/api/goals/summary';
    if (currency != null) {
      // NEW
      url += '?currency=${currency.code}';
    }

    final response = await _client.get(
      Uri.parse(url),
      headers: await _getHeaders(),
    );

    if (response.statusCode == 200) {
      return GoalsSummary.fromJson(jsonDecode(response.body));
    } else {
      throw apiError(response, 'Failed to get goals summary');
    }
  }

  static Future<MultiCurrencyGoalsSummary>
  getMultiCurrencyGoalsSummary() async {
    final response = await _client.get(
      Uri.parse('$baseUrl/api/goals/summary/all-currencies'),
      headers: await _getHeaders(),
    );

    if (response.statusCode == 200) {
      return MultiCurrencyGoalsSummary.fromJson(jsonDecode(response.body));
    } else {
      throw apiError(response, 'Failed to get multi-currency goals summary');
    }
  }

  static Future<Goal> getGoal(String goalId) async {
    final response = await _client.get(
      Uri.parse('$baseUrl/api/goals/$goalId'),
      headers: await _getHeaders(),
    );

    if (response.statusCode == 200) {
      return Goal.fromJson(jsonDecode(response.body));
    } else {
      throw apiError(response, 'Failed to get goal');
    }
  }

  static Future<Goal> updateGoal({
    required String goalId,
    String? name,
    double? targetAmount,
    DateTime? targetDate,
    GoalType? goalType,
  }) async {
    final Map<String, dynamic> updateData = {};

    if (name != null) updateData['name'] = name;
    if (targetAmount != null) updateData['target_amount'] = targetAmount;
    if (targetDate != null)
      updateData['target_date'] = toCalendarDateString(targetDate);
    if (goalType != null) updateData['goal_type'] = goalType.name;

    if (updateData.isEmpty) {
      throw Exception('No fields provided for update');
    }

    final response = await _client.put(
      Uri.parse('$baseUrl/api/goals/$goalId'),
      headers: await _getHeaders(),
      body: jsonEncode(updateData),
    );

    if (response.statusCode == 200) {
      return Goal.fromJson(jsonDecode(response.body));
    } else {
      throw apiError(response, 'Failed to update goal');
    }
  }

  static Future<Goal> contributeToGoal({
    required String goalId,
    required double amount,
    String? saveKey,
  }) =>
      _store(
        '/api/goals/$goalId/contribute',
        {'amount': amount},
        read: (json) => Goal.fromJson(json),
        fallback: 'Failed to contribute to goal',
        saveKey: saveKey,
      );

  /// A page of [goalId]'s history, newest first.
  static Future<GoalHistoryPage> getGoalHistory(String goalId, {int limit = 10, int offset = 0}) async {
    final response = await _client.get(
      Uri.parse('$baseUrl/api/goals/$goalId/history?limit=$limit&offset=$offset'),
      headers: await _getHeaders(),
    );

    if (response.statusCode == 200) {
      return GoalHistoryPage.fromJson(jsonDecode(response.body));
    } else {
      throw apiError(response, 'Failed to load goal history');
    }
  }

  static Future<Map<String, dynamic>> deleteGoal(String goalId) async {
    final response = await _client.delete(
      Uri.parse('$baseUrl/api/goals/$goalId'),
      headers: await _getHeaders(),
    );

    if (response.statusCode == 200) {
      return jsonDecode(response.body);
    } else {
      throw apiError(response, 'Failed to delete goal');
    }
  }

  // ---------------------------------------------------------------------
  // Accounts (cash, mobile wallets, banks). Errors carry the server's
  // `detail.message` (already in the user's language) and `detail.code`.
  // ---------------------------------------------------------------------

  static Future<Map<String, dynamic>> _accountCall(
      Future<http.Response> Function(Map<String, String> headers) send, String fallback,
      {BookMode? bookOverride}) async {
    final response = await send(await _getHeaders(book: bookOverride));
    if (response.statusCode >= 200 && response.statusCode < 300) {
      final decoded = jsonDecode(response.body);
      return decoded is Map ? Map<String, dynamic>.from(decoded) : <String, dynamic>{};
    }
    throw apiError(response, fallback);
  }

  /// The caller's personal accounts, the last used account per currency, and
  /// the family wallets (null when not in a family).
  static Future<AccountsOverview> getAccounts() async => AccountsOverview.fromJson(await _accountCall(
      (h) => _client.get(Uri.parse('$baseUrl/api/accounts'), headers: h), 'Failed to load accounts'));

  static Future<Account> createAccount({
    required String name,
    required String kind,
    required Currency currency,
    double openingBalance = 0,
    String? saveKey,
  }) =>
      _store(
        '/api/accounts',
        {
          'name': name,
          'kind': kind,
          'currency': currency.code,
          'opening_balance': openingBalance,
        },
        read: (json) => Account.fromJson(json),
        fallback: 'Failed to create the account',
        saveKey: saveKey,
      );

  static Future<Account> updateAccount(
    String id, {
    String? name,
    String? kind,
    double? openingBalance,
    Currency? currency,
  }) async =>
      Account.fromJson(await _accountCall(
          (h) => _client.patch(Uri.parse('$baseUrl/api/accounts/$id'),
              headers: h,
              body: jsonEncode({
                if (name != null) 'name': name,
                if (kind != null) 'kind': kind,
                if (openingBalance != null) 'opening_balance': openingBalance,
                if (currency != null) 'currency': currency.code,
              })),
          'Failed to update the account'));

  /// Puts the non-archived accounts in [ids] order.
  static Future<void> reorderAccounts(List<String> ids) async {
    await _accountCall(
        (h) => _client.put(Uri.parse('$baseUrl/api/accounts/order'), headers: h, body: jsonEncode({'ids': ids})),
        'Failed to reorder the accounts');
  }

  static Future<Account> archiveAccount(String id) async => Account.fromJson(await _accountCall(
      (h) => _client.post(Uri.parse('$baseUrl/api/accounts/$id/archive'), headers: h), 'Failed to archive the account'));

  static Future<Account> restoreAccount(String id) async => Account.fromJson(await _accountCall(
      (h) => _client.post(Uri.parse('$baseUrl/api/accounts/$id/restore'), headers: h), 'Failed to restore the account'));

  /// Deletes an account with no entries (409 with the server's message when it
  /// has some). Not named `deleteAccount`: that signs the person out for good.
  static Future<void> deleteMoneyAccount(String id) async {
    await _accountCall(
        (h) => _client.delete(Uri.parse('$baseUrl/api/accounts/$id'), headers: h), 'Failed to delete the account');
  }

  /// Corrects the account's balance to [balance] with an entry for the
  /// difference (none when it already matched).
  static Future<SetBalanceResult> setAccountBalance(String id, double balance) async =>
      SetBalanceResult.fromJson(await _accountCall(
          (h) => _client.post(Uri.parse('$baseUrl/api/accounts/$id/set-balance'),
              headers: h, body: jsonEncode({'balance': balance})),
          'Failed to set the balance'));

  /// One account's figures from [startDate] to [endDate], both included.
  static Future<AccountAnalysis> getAccountAnalysis(String id,
          {required DateTime startDate, required DateTime endDate}) async =>
      AccountAnalysis.fromJson(await _accountCall(
          (h) => _client.get(
              Uri.parse('$baseUrl/api/accounts/$id/analysis').replace(queryParameters: {
                'start_date': toCalendarDateString(startDate),
                'end_date': toCalendarDateString(endDate),
              }),
              headers: h),
          'Failed to load the account figures'));

  // Repeats. Refusals (`not_found`, `stopped`, `payer_only`,
  // `schedule_incomplete`) carry the server's message, like the accounts.

  /// The book's repeats: active first, then the stopped and ended ones.
  static Future<List<Repeat>> getRepeats() async {
    final body = await _accountCall(
        (h) => _client.get(Uri.parse('$baseUrl/api/repeats'), headers: h), 'Failed to load repeats');
    return [for (final item in (body['items'] as List? ?? const [])) Repeat.fromJson(Map<String, dynamic>.from(item as Map))];
  }

  static Future<Repeat> getRepeat(String id, {BookMode? bookOverride}) async => Repeat.fromJson(await _accountCall(
      (h) => _client.get(Uri.parse('$baseUrl/api/repeats/$id'), headers: h), 'Failed to load the repeat',
      bookOverride: bookOverride));

  /// Changes a repeat; [fields] holds only the changed `RepeatUpdate` keys
  /// (`description: null` clears the note).
  static Future<Repeat> updateRepeat(String id, Map<String, dynamic> fields) async =>
      Repeat.fromJson(await _accountCall(
          (h) => _client.patch(Uri.parse('$baseUrl/api/repeats/$id'), headers: h, body: jsonEncode(fields)),
          'Failed to update the repeat'));

  static Future<Repeat> stopRepeat(String id) async => Repeat.fromJson(await _accountCall(
      (h) => _client.post(Uri.parse('$baseUrl/api/repeats/$id/stop'), headers: h), 'Failed to stop the repeat'));

  /// Deletes a repeat that makes no more copies (else `still_active`); the
  /// entries it made stay.
  static Future<void> deleteRepeat(String id) async {
    await _accountCall(
        (h) => _client.delete(Uri.parse('$baseUrl/api/repeats/$id'), headers: h), 'Failed to delete the repeat');
  }

  /// One page of the account's entries, newest first, with the running balance;
  /// pass the previous page's `next` as [before] for the following page.
  static Future<AccountHistoryPage> getAccountHistory(String id, {String? before, int limit = 50}) async =>
      AccountHistoryPage.fromJson(await _accountCall(
          (h) => _client.get(
              Uri.parse('$baseUrl/api/accounts/$id/history').replace(queryParameters: {
                'limit': '$limit',
                if (before != null) 'before': before,
              }),
              headers: h),
          'Failed to load the account history'));

  static Future<ChatResponse> sendChatMessage({
    required String message,
    List<ChatMessage>? chatHistory,
  }) async {
    String fullResponse = '';
    DateTime? timestamp;

    await for (final chunk in streamChatMessage(
      message: message,
      chatHistory: chatHistory,
    )) {
      fullResponse += chunk;
      timestamp ??= DateTime.now();
    }

    return ChatResponse(
      response: fullResponse,
      timestamp: timestamp ?? DateTime.now(),
    );
  }

  static Future<List<ChatMessage>> getChatHistory({int limit = 20}) async {
    final response = await _client.get(
      Uri.parse('$baseUrl/api/chat/history?limit=$limit'),
      headers: await _getHeaders(),
    );

    if (response.statusCode == 200) {
      final List<dynamic> data = jsonDecode(response.body);
      return data.map((json) => ChatMessage.fromJson(json)).toList();
    } else {
      throw apiError(response, 'Failed to get chat history');
    }
  }

  static Future<void> clearChatHistory() async {
    final response = await _client.delete(
      Uri.parse('$baseUrl/api/chat/history'),
      headers: await _getHeaders(),
    );

    if (response.statusCode != 200) {
      throw apiError(response, 'Failed to clear chat history');
    }
  }

  static Future<Insight> getInsights({
    String language = 'en',
    String insightType = 'weekly',
  }) async {
    final url =
        '$baseUrl/api/insights?language=$language&insight_type=$insightType';

    final response = await _client.get(
      Uri.parse(url),
      headers: await _getHeaders(),
    );

    if (response.statusCode == 200) {
      // A Free user's monthly insight is generated (and counted) on demand.
      _notifyPlanUsage();
      return Insight.fromJson(jsonDecode(response.body));
    } else {
      throw apiError(response, 'Failed to get insights');
    }
  }

  static Future<Insight> regenerateInsights({
    String language = 'en',
    String insightType = 'weekly',
  }) async {
    final url =
        '$baseUrl/api/insights/regenerate?language=$language&insight_type=$insightType';

    final response = await _client.post(
      Uri.parse(url),
      headers: await _getHeaders(),
    );

    if (response.statusCode == 200) {
      _notifyPlanUsage();
      return Insight.fromJson(jsonDecode(response.body));
    } else {
      throw apiError(response, 'Failed to regenerate insights');
    }
  }

  static Future<void> deleteInsights() async {
    final response = await _client.delete(
      Uri.parse('$baseUrl/api/insights'),
      headers: await _getHeaders(),
    );

    if (response.statusCode != 200) {
      throw apiError(response, 'Failed to delete insights');
    }
  }

  // ==================== CUSTOM INSIGHTS ====================

  /// A [CustomInsightRequestException] for a custom code, a
  /// [PlanLimitException] for a plan error, otherwise [apiError].
  static ApiException _customInsightError(http.Response response, String fallback) =>
      CustomInsightRequestException.tryParse(response.statusCode, response.body) ??
      apiError(response, fallback);

  /// Starts a custom insight (202, a pending report) or returns the earlier
  /// ready report for the same range and question (200, `reused`).
  static Future<CustomInsightCreateResult> createCustomInsight(
    CustomInsightRequest request,
  ) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/api/custom-insights'),
      headers: await _getHeaders(),
      body: jsonEncode(request.toJson()),
    );

    if (response.statusCode == 200 || response.statusCode == 202) {
      _notifyPlanUsage();
      return CustomInsightCreateResult.fromJson(
        Map<String, dynamic>.from(jsonDecode(response.body) as Map),
      );
    }
    throw _customInsightError(response, 'Failed to create the custom insight');
  }

  /// One page of the user's custom insights, newest first (rows without text
  /// or figures): the first page, or the one after [before] (a
  /// [CustomInsightPage.nextBefore]).
  static Future<CustomInsightPage> getCustomInsights({String? before}) async {
    final response = await _client.get(
      Uri.parse('$baseUrl/api/custom-insights')
          .replace(queryParameters: before == null ? null : {'before': before}),
      headers: await _getHeaders(),
    );

    if (response.statusCode == 200) {
      return CustomInsightPage.fromJson(
        Map<String, dynamic>.from(jsonDecode(response.body) as Map),
      );
    }
    throw _customInsightError(response, 'Failed to get custom insights');
  }

  static Future<CustomInsight> getCustomInsight(String id) async {
    final response = await _client.get(
      Uri.parse('$baseUrl/api/custom-insights/${Uri.encodeComponent(id)}'),
      headers: await _getHeaders(),
    );

    if (response.statusCode == 200) {
      return CustomInsight.fromJson(
        Map<String, dynamic>.from(jsonDecode(response.body) as Map),
      );
    }
    throw _customInsightError(response, 'Failed to get the custom insight');
  }

  /// Adds the Myanmar text to a ready report (the server returns the stored
  /// text when there already is one, and then uses nothing up).
  static Future<CustomInsight> translateCustomInsight(String id) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/api/custom-insights/${Uri.encodeComponent(id)}/translate'),
      headers: await _getHeaders(),
    );

    if (response.statusCode == 200) {
      _notifyPlanUsage();
      return CustomInsight.fromJson(
        Map<String, dynamic>.from(jsonDecode(response.body) as Map),
      );
    }
    throw _customInsightError(response, 'Failed to translate the custom insight');
  }

  static Future<void> deleteCustomInsight(String id) async {
    final response = await _client.delete(
      Uri.parse('$baseUrl/api/custom-insights/${Uri.encodeComponent(id)}'),
      headers: await _getHeaders(),
    );

    if (response.statusCode != 200) {
      throw _customInsightError(response, 'Failed to delete the custom insight');
    }
  }

  static Future<void> refreshAiData() async {
    final response = await _client.post(
      Uri.parse('$baseUrl/api/chat/refresh-data'),
      headers: await _getHeaders(),
    );

    if (response.statusCode != 200) {
      throw apiError(response, 'Failed to refresh AI data');
    }
  }

  static Future<FinancialReport> generateReport({
    required ReportPeriod period,
    DateTime? startDate,
    DateTime? endDate,
    Currency? currency, // NEW parameter
  }) async {
    // Week/month/year boundaries are in the person's zone (the X-Timezone
    // header); a custom range is its first and last day.
    final Map<String, dynamic> requestBody = {'period': period.name};

    if (currency != null) {
      // NEW
      requestBody['currency'] = currency.code;
    }

    if (period == ReportPeriod.custom) {
      if (startDate == null || endDate == null) {
        throw Exception(
          'Start date and end date are required for custom period',
        );
      }
      requestBody['start_date'] = toCalendarDateString(startDate);
      requestBody['end_date'] = toCalendarDateString(endDate);
    }

    final response = await _client.post(
      Uri.parse('$baseUrl/api/reports/generate'),
      headers: await _getHeaders(),
      body: jsonEncode(requestBody),
    );

    if (response.statusCode == 200) {
      return FinancialReport.fromJson(jsonDecode(response.body));
    } else {
      throw apiError(response, 'Failed to generate report');
    }
  }

  static Future<ReportFile> downloadReportPdf({
    required ReportPeriod period,
    DateTime? startDate,
    DateTime? endDate,
    Currency? currency, // NEW parameter
  }) async {
    final Map<String, dynamic> requestBody = {'period': period.name};

    if (currency != null) {
      // NEW
      requestBody['currency'] = currency.code;
    }

    if (period == ReportPeriod.custom) {
      if (startDate == null || endDate == null) {
        throw Exception(
          'Start date and end date are required for custom period',
        );
      }
      requestBody['start_date'] = toCalendarDateString(startDate);
      requestBody['end_date'] = toCalendarDateString(endDate);
    }

    final response = await _client.post(
      Uri.parse('$baseUrl/api/reports/download'),
      headers: await _getHeaders(),
      body: jsonEncode(requestBody),
    );

    if (response.statusCode == 200) {
      return ReportFile(
        bytes: response.bodyBytes,
        filename: reportFilenameFromContentDisposition(
          response.headers['content-disposition'],
        ),
      );
    } else {
      throw apiError(response, 'Failed to download report');
    }
  }

  /// The open book's entries in [currency] from [startDate] to [endDate], both
  /// included, as an Excel file. An older server answers 404.
  static Future<ReportFile> downloadEntriesExcel({
    required DateTime startDate,
    required DateTime endDate,
    required Currency currency,
  }) async {
    final start = toCalendarDateString(startDate);
    final end = toCalendarDateString(endDate);
    final response = await _client.get(
      Uri.parse('$baseUrl/api/reports/export.xlsx')
          .replace(queryParameters: {'start_date': start, 'end_date': end, 'currency': currency.code}),
      headers: await _getHeaders(),
    );
    if (response.statusCode != 200) throw apiError(response, 'Failed to make the Excel file');
    return ReportFile(
      bytes: response.bodyBytes,
      mimeType: ReportFile.excel,
      filename: reportFilenameFromContentDisposition(
        response.headers['content-disposition'],
        fallback: 'entries_${currency.code}_${start}_$end.xlsx',
      ),
    );
  }

  static Future<MultiCurrencyFinancialReport> generateMultiCurrencyReport({
    required ReportPeriod period,
    DateTime? startDate,
    DateTime? endDate,
  }) async {
    final Map<String, dynamic> requestBody = {'period': period.name};

    if (period == ReportPeriod.custom) {
      if (startDate == null || endDate == null) {
        throw Exception(
          'Start date and end date are required for custom period',
        );
      }
      requestBody['start_date'] = toCalendarDateString(startDate);
      requestBody['end_date'] = toCalendarDateString(endDate);
    }

    final response = await _client.post(
      Uri.parse('$baseUrl/api/reports/generate-multi-currency'),
      headers: await _getHeaders(),
      body: jsonEncode(requestBody),
    );

    if (response.statusCode == 200) {
      return MultiCurrencyFinancialReport.fromJson(jsonDecode(response.body));
    } else {
      throw apiError(response, 'Failed to generate multi-currency report');
    }
  }

  /// [language] ('en' | 'my') is sent only when the user explicitly chose
  /// it; null lets the backend auto-detect the spoken language.
  static Future<TranscriptionResult> transcribeAudio(
    Uint8List bytes, {
    required String filename,
    String? language,
  }) async {
    try {
      var request = http.MultipartRequest(
        'POST',
        Uri.parse('$baseUrl/api/transactions/transcribe-audio'),
      );

      final headers = await _getHeaders();
      request.headers.addAll(headers);

      request.files.add(
        http.MultipartFile.fromBytes(
          'audio',
          bytes,
          filename: filename,
          contentType: uploadContentType(filename),
        ),
      );

      // Only hint the speech-to-text model when the user explicitly picked
      // the spoken language; otherwise the backend auto-detects it (users
      // often speak Burmese with an English UI, or vice versa).
      if (language == 'en' || language == 'my') {
        request.fields['language'] = language!;
      }

      final streamedResponse = await _client.send(request);
      final response = await http.Response.fromStream(streamedResponse);

      if (response.statusCode == 200) {
        _notifyPlanUsage();
        return TranscriptionResult.fromJson(jsonDecode(response.body));
      } else {
        throw apiError(response, 'Failed to transcribe audio');
      }
    } on ApiException {
      rethrow;
    } catch (e) {
      throw ApiException('Audio transcription failed: $e');
    }
  }

  /// JSON body of the text extractions. [voiceToken] (from
  /// [transcribeAudio]) goes with the exact transcript so the voice entry is
  /// one use; if the text was edited the server ignores it and counts normally.
  @visibleForTesting
  static Map<String, dynamic> extractTextBody(
    String text, {
    String? voiceToken,
  }) {
    return {
      'text': text,
      if (voiceToken != null && voiceToken.isNotEmpty)
        'voice_token': voiceToken,
    };
  }

  static Future<ExtractedTransactionData> extractTransactionFromText(
    String text, {
    String? voiceToken,
  }) async {
    try {
      final response = await _client.post(
        Uri.parse('$baseUrl/api/transactions/extract-from-text'),
        headers: await _getHeaders(),
        body: jsonEncode(extractTextBody(text, voiceToken: voiceToken)),
      );

      if (response.statusCode == 200) {
        _notifyPlanUsage();
        return ExtractedTransactionData.fromJson(jsonDecode(response.body));
      } else {
        throw apiError(response, 'Failed to extract transaction');
      }
    } on ApiException {
      rethrow;
    } catch (e) {
      throw ApiException('Transaction extraction failed: $e');
    }
  }

  /// What a photo holds: one entry for a receipt or a payment, one for each
  /// payment of a payment history. Never none: a photo with nothing to record
  /// is an entry without an amount that says why.
  static Future<List<ExtractedTransactionData>> extractTransactionsFromImage(
    Uint8List bytes, {
    required String filename,
  }) async {
    try {
      var request = http.MultipartRequest(
        'POST',
        Uri.parse('$baseUrl/api/transactions/extract-multiple-from-image'),
      );

      final headers = await _getHeaders();
      request.headers.addAll(headers);

      request.files.add(
        http.MultipartFile.fromBytes(
          'image',
          bytes,
          filename: filename,
          contentType: uploadContentType(filename),
        ),
      );

      final streamedResponse = await _client.send(request);
      final response = await http.Response.fromStream(streamedResponse);

      if (response.statusCode == 200) {
        _notifyPlanUsage();
        return MultipleExtractedTransactions.fromJson(jsonDecode(response.body)).transactions;
      } else {
        throw apiError(response, 'Failed to extract from image');
      }
    } on ApiException {
      rethrow;
    } catch (e) {
      throw ApiException('Image extraction failed: $e');
    }
  }

  static Future<MultipleExtractedTransactions>
  extractMultipleTransactionsFromText(
    String text, {
    String? voiceToken,
  }) async {
    try {
      final response = await _client.post(
        Uri.parse('$baseUrl/api/transactions/extract-multiple-from-text'),
        headers: await _getHeaders(),
        body: jsonEncode(extractTextBody(text, voiceToken: voiceToken)),
      );

      if (response.statusCode == 200) {
        _notifyPlanUsage();
        return MultipleExtractedTransactions.fromJson(
          jsonDecode(response.body),
        );
      } else {
        throw apiError(response, 'Failed to extract transactions');
      }
    } on ApiException {
      rethrow;
    } catch (e) {
      throw ApiException('Transaction extraction failed: $e');
    }
  }

  /// Entries and own-account moves in one all-or-nothing call (a move is an
  /// [ExtractedTransactionData] with both account ids set). Answers what was
  /// created, as the server reports it.
  static Future<({List<Transaction> transactions, List<Map<String, dynamic>> moves})> batchCreateTransactions({
    required List<ExtractedTransactionData> transactions,
    List<ExtractedTransactionData> moves = const [],
    BookMode? bookOverride,
    String? saveKey,
  }) =>
      // [bookOverride]: as for createTransaction (New entry's book chip).
      _store(
        '/api/transactions/batch-create',
        {
          'transactions': [for (final tx in transactions) tx.toJson()],
          'moves': [for (final move in moves) move.toMoveJson()],
        },
        read: (body) => (
          transactions: [for (final json in (body['transactions'] as List? ?? const [])) Transaction.fromJson(json)],
          moves: [for (final json in (body['moves'] as List? ?? const [])) Map<String, dynamic>.from(json as Map)],
        ),
        fallback: 'Failed to create transactions',
        book: bookOverride,
        saveKey: saveKey,
      );

  /// Splits the stored entry [transactionId] into [parts], which add up to it:
  /// it becomes the first of them, the others are new. Answers all, in order.
  static Future<List<Transaction>> splitTransaction(
    String transactionId, {
    required List<EntryPart> parts,
    BookMode? bookOverride,
    String? saveKey,
  }) async {
    try {
      return await _store(
        '/api/transactions/$transactionId/split',
        {
          'parts': [
            for (final part in parts)
              {'amount': part.amount, 'category_id': part.categoryId, 'description': part.description},
          ],
        },
        read: (body) => [for (final json in body['transactions'] as List) Transaction.fromJson(json)],
        fallback: 'Failed to split the transaction',
        book: bookOverride,
        saveKey: saveKey,
      );
    } on ApiException catch (e) {
      // A server from before splitting has no such route. It says so with its
      // framework's own words; an entry that is gone has others.
      if (e.statusCode == 405 || (e.statusCode == 404 && e.message == 'Not Found')) {
        throw ApiException(_strings.splitNotYet, statusCode: e.statusCode);
      }
      rethrow;
    }
  }

  static Future<AIBudgetSuggestion> getAIBudgetSuggestions({
    required BudgetPeriod period,
    required DateTime startDate,
    DateTime? endDate,
    List<String>? includeCategories,
    int analysisMonths = 3,
    String? userContext,
    required Currency currency, // NEW - make it required
  }) async {
    final Map<String, dynamic> requestBody = {
      'period': period.name,
      'start_date': toCalendarDateString(startDate),
      'analysis_months': analysisMonths,
      'currency': currency.code, // NEW
    };

    if (endDate != null) {
      requestBody['end_date'] = toCalendarDateString(endDate);
    }

    if (includeCategories != null && includeCategories.isNotEmpty) {
      requestBody['include_categories'] = includeCategories;
    }

    if (userContext != null && userContext.isNotEmpty) {
      requestBody['user_context'] = userContext;
    }

    final response = await _client.post(
      Uri.parse('$baseUrl/api/budgets/ai-suggest'),
      headers: await _getHeaders(),
      body: jsonEncode(requestBody),
    );

    if (response.statusCode == 200) {
      _notifyPlanUsage();
      return AIBudgetSuggestion.fromJson(jsonDecode(response.body));
    } else {
      // Shown on the budget-ideas error screen: in the app language, naming
      // Ko Toe Pwar (the server's own message wins when there is one).
      throw apiError(response, _strings.budgetIdeasFailed);
    }
  }

  static Future<Budget> createBudget({
    required String name,
    required BudgetPeriod period,
    required DateTime startDate,
    DateTime? endDate,
    required List<CategoryBudget> categoryBudgets,
    required double totalBudget,
    String? description,
    bool autoCreateEnabled = false,
    bool autoCreateWithAi = false,
    required Currency currency, // NEW - make it required
    String? saveKey,
  }) async {
    final Map<String, dynamic> requestBody = {
      'name': name,
      'period': period.name,
      'start_date': toCalendarDateString(startDate),
      'category_budgets': categoryBudgets.map((cat) => cat.toJson()).toList(),
      'total_budget': totalBudget,
      'auto_create_enabled': autoCreateEnabled,
      'auto_create_with_ai': autoCreateWithAi,
      'currency': currency.code, // NEW
    };

    if (endDate != null) {
      // The budget's last day, included.
      requestBody['end_date'] = toCalendarDateString(endDate);
    }

    if (description != null) {
      requestBody['description'] = description;
    }

    return _store('/api/budgets', requestBody,
        read: (json) => Budget.fromJson(json), fallback: 'Failed to create budget', saveKey: saveKey);
  }

  static Future<List<Budget>> getBudgets({
    bool activeOnly = false,
    BudgetPeriod? period,
    Currency? currency, // NEW - optional filter
  }) async {
    String url = '$baseUrl/api/budgets?active_only=$activeOnly';

    if (period != null) {
      url += '&period=${period.name}';
    }

    if (currency != null) {
      // NEW
      url += '&currency=${currency.code}';
    }

    final response = await _client.get(
      Uri.parse(url),
      headers: await _getHeaders(),
    );

    if (response.statusCode == 200) {
      final List<dynamic> data = jsonDecode(response.body);
      return data.map((json) => Budget.fromJson(json)).toList();
    } else {
      throw apiError(response, 'Failed to get budgets');
    }
  }

  static Future<BudgetSummary> getBudgetsSummary({
    Currency?
    currency, // NEW - optional, will use user's default if not provided
  }) async {
    String url = '$baseUrl/api/budgets/summary';

    if (currency != null) {
      url += '?currency=${currency.code}';
    }

    final response = await _client.get(
      Uri.parse(url),
      headers: await _getHeaders(),
    );

    if (response.statusCode == 200) {
      return BudgetSummary.fromJson(jsonDecode(response.body));
    } else {
      throw apiError(response, 'Failed to get budgets summary');
    }
  }

  static Future<MultiCurrencyBudgetSummary>
  getMultiCurrencyBudgetsSummary() async {
    final response = await _client.get(
      Uri.parse('$baseUrl/api/budgets/summary/all-currencies'),
      headers: await _getHeaders(),
    );

    if (response.statusCode == 200) {
      return MultiCurrencyBudgetSummary.fromJson(jsonDecode(response.body));
    } else {
      throw apiError(response, 'Failed to get multi-currency budgets summary');
    }
  }

  static Future<Budget> getBudget(String budgetId) async {
    final response = await _client.get(
      Uri.parse('$baseUrl/api/budgets/$budgetId'),
      headers: await _getHeaders(),
    );

    if (response.statusCode == 200) {
      return Budget.fromJson(jsonDecode(response.body));
    } else {
      throw apiError(response, 'Failed to get budget');
    }
  }

  static Future<Budget> updateBudget({
    required String budgetId,
    String? name,
    List<CategoryBudget>? categoryBudgets,
    double? totalBudget,
    String? description,
    bool? autoCreateEnabled, // NEW
    bool? autoCreateWithAi, // NEW
  }) async {
    final Map<String, dynamic> updateData = {};

    if (name != null) updateData['name'] = name;
    if (description != null) updateData['description'] = description;
    if (totalBudget != null) updateData['total_budget'] = totalBudget;
    if (categoryBudgets != null) {
      updateData['category_budgets'] = categoryBudgets
          .map((cat) => cat.toJson())
          .toList();
    }
    if (autoCreateEnabled != null)
      updateData['auto_create_enabled'] = autoCreateEnabled; // NEW
    if (autoCreateWithAi != null)
      updateData['auto_create_with_ai'] = autoCreateWithAi; // NEW

    if (updateData.isEmpty) {
      throw Exception('No fields provided for update');
    }

    final response = await _client.put(
      Uri.parse('$baseUrl/api/budgets/$budgetId'),
      headers: await _getHeaders(),
      body: jsonEncode(updateData),
    );

    if (response.statusCode == 200) {
      return Budget.fromJson(jsonDecode(response.body));
    } else {
      throw apiError(response, 'Failed to update budget');
    }
  }

  static Future<void> deleteBudget(String budgetId) async {
    final response = await _client.delete(
      Uri.parse('$baseUrl/api/budgets/$budgetId'),
      headers: await _getHeaders(),
    );

    if (response.statusCode != 200) {
      throw apiError(response, 'Failed to delete budget');
    }
  }

  static Future<void> refreshBudget(String budgetId) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/api/budgets/$budgetId/refresh'),
      headers: await _getHeaders(),
    );

    if (response.statusCode != 200) {
      throw apiError(response, 'Failed to refresh budget');
    }
  }

  static Future<List<AppNotification>> getNotifications({
    int limit = 50,
    bool unreadOnly = false,
  }) async {
    String url =
        '$baseUrl/api/notifications?limit=$limit&unread_only=$unreadOnly';

    final response = await _client.get(
      Uri.parse(url),
      headers: await _getHeaders(),
    );

    if (response.statusCode == 200) {
      final List<dynamic> data = jsonDecode(response.body);
      return data.map((json) => AppNotification.fromJson(json)).toList();
    } else {
      throw apiError(response, 'Failed to get notifications');
    }
  }

  static Future<void> markNotificationRead(String notificationId) async {
    final response = await _client.post(
      Uri.parse('$baseUrl/api/notifications/$notificationId/mark-read'),
      headers: await _getHeaders(),
    );

    if (response.statusCode != 200) {
      throw apiError(response, 'Failed to mark notification as read');
    }
  }

  static Future<void> markAllNotificationsRead() async {
    final response = await _client.post(
      Uri.parse('$baseUrl/api/notifications/mark-all-read'),
      headers: await _getHeaders(),
    );

    if (response.statusCode != 200) {
      throw apiError(response, 'Failed to mark all notifications as read');
    }
  }

  static Future<void> deleteNotification(String notificationId) async {
    final response = await _client.delete(
      Uri.parse('$baseUrl/api/notifications/$notificationId'),
      headers: await _getHeaders(),
    );

    if (response.statusCode != 200) {
      throw apiError(response, 'Failed to delete notification');
    }
  }

  static Future<int> getUnreadNotificationCount() async {
    final response = await _client.get(
      Uri.parse('$baseUrl/api/notifications/unread-count'),
      headers: await _getHeaders(),
    );

    if (response.statusCode == 200) {
      final data = jsonDecode(response.body);
      return data['unread_count'];
    } else {
      throw apiError(response, 'Failed to get unread count');
    }
  }

  // ==================== FEEDBACK ====================

  static Future<void> submitFeedback(FeedbackCreate feedback, {String? saveKey}) =>
      _store<void>('/api/feedback', feedback.toJson(),
          read: (_) {}, fallback: 'Failed to submit feedback', saveKey: saveKey);

  // ==================== FAMILY ====================
  // Refusals come as {"detail": {"code", "message"}} with the message in the
  // user's language; the code is on the thrown ApiException.

  static Uri _familyUri([String path = '']) => Uri.parse('$baseUrl/api/family$path');

  /// Decodes a family overview answer, or throws the server's error.
  static FamilyOverview _overviewOf(http.Response response, String fallback) {
    if (response.statusCode == 200) {
      return FamilyOverview.fromJson(jsonDecode(response.body));
    }
    throw apiError(response, fallback);
  }

  /// `GET /api/family`: the caller's family, or [FamilyOverview.none] for a
  /// real "no family" answer (`{"family": null}`). Anything else (an error
  /// status, or a 200 that isn't that shape) throws, so a failed request is
  /// never taken for "not in a family".
  static Future<FamilyOverview> getFamily() async {
    final response = await _client.get(_familyUri(), headers: await _getHeaders());
    if (response.statusCode == 200) {
      Object? body;
      try {
        body = jsonDecode(response.body);
      } on FormatException {
        body = null;
      }
      final family = body is Map ? body['family'] : 0;
      if (body is! Map || !body.containsKey('family') || (family != null && family is! Map)) {
        throw ApiException('Failed to get the family', statusCode: response.statusCode);
      }
      return FamilyOverview.fromJson(body);
    }
    throw apiError(response, 'Failed to get the family');
  }

  /// Plus or Pro only (`plan_required`); `already_in_family`.
  static Future<FamilyOverview> createFamily(String name) async {
    final response = await _client.post(_familyUri(),
        headers: await _getHeaders(), body: jsonEncode({'name': name}));
    return _overviewOf(response, 'Failed to create the family');
  }

  /// Admins.
  static Future<FamilyOverview> renameFamily(String name) async {
    final response = await _client.patch(_familyUri(),
        headers: await _getHeaders(), body: jsonEncode({'name': name}));
    return _overviewOf(response, 'Failed to rename the family');
  }

  /// The owner, with the family's name typed exactly (`confirm_mismatch`).
  static Future<FamilyOverview> deleteFamily(String confirmName) async {
    final response = await _client.delete(_familyUri(),
        headers: await _getHeaders(), body: jsonEncode({'confirm_name': confirmName}));
    return _overviewOf(response, 'Failed to delete the family');
  }

  /// Admins; `placeholders_full`.
  static Future<FamilyOverview> addFamilyPlaceholder(String displayName, {String? saveKey}) =>
      _store('/api/family/placeholders', {'display_name': displayName},
          read: (json) => FamilyOverview.fromJson(json), fallback: 'Failed to add the member', saveKey: saveKey);

  /// Renames a placeholder or former member (admins), or sets an active
  /// account member's [role] to `admin` or `member` (the owner).
  static Future<FamilyOverview> updateFamilyMember(String memberId, {String? displayName, String? role}) async {
    final response = await _client.patch(_familyUri('/members/$memberId'),
        headers: await _getHeaders(),
        body: jsonEncode({
          if (displayName != null) 'display_name': displayName,
          if (role != null) 'role': role,
        }));
    return _overviewOf(response, 'Failed to update the member');
  }

  /// Admins (only the owner removes an admin).
  static Future<FamilyOverview> removeFamilyMember(String memberId) async {
    final response = await _client.delete(_familyUri('/members/$memberId'), headers: await _getHeaders());
    return _overviewOf(response, 'Failed to remove the member');
  }

  /// Anyone but the owner (`owner_must_hand_over`).
  static Future<FamilyOverview> leaveFamily() async {
    final response = await _client.post(_familyUri('/leave'), headers: await _getHeaders());
    return _overviewOf(response, 'Failed to leave the family');
  }

  /// The owner, to another active account member.
  static Future<FamilyOverview> transferFamilyOwnership(String memberId) async {
    final response = await _client.post(_familyUri('/transfer-ownership'),
        headers: await _getHeaders(), body: jsonEncode({'member_id': memberId}));
    return _overviewOf(response, 'Failed to hand over the family');
  }

  /// Admins invite by e-mail, optionally as a placeholder or former member
  /// ([linkMemberId]); `family_full`, `invite_invalid`, `already_in_family`.
  static Future<FamilyInvite> createFamilyInvite(String email, {String? linkMemberId}) async {
    final response = await _client.post(_familyUri('/invites'),
        headers: await _getHeaders(),
        body: jsonEncode({
          'email': email,
          if (linkMemberId != null) 'link_member_id': linkMemberId,
        }));
    if (response.statusCode == 200) {
      return FamilyInvite.fromJson(jsonDecode(response.body) as Map<String, dynamic>);
    }
    throw apiError(response, 'Failed to send the invitation');
  }

  /// The signed-in person's pending invitations, newest first.
  static Future<List<FamilyInvite>> getMyFamilyInvites() async {
    final response = await _client.get(_familyUri('/invites/mine'), headers: await _getHeaders());
    if (response.statusCode == 200) {
      final invites = (jsonDecode(response.body) as Map)['invites'];
      return invites is List
          ? invites.whereType<Map>().map((i) => FamilyInvite.fromJson(Map<String, dynamic>.from(i))).toList()
          : <FamilyInvite>[];
    }
    throw apiError(response, 'Failed to get your invitations');
  }

  /// Admins.
  static Future<FamilyOverview> cancelFamilyInvite(String inviteId) async {
    final response = await _client.delete(_familyUri('/invites/$inviteId'), headers: await _getHeaders());
    return _overviewOf(response, 'Failed to cancel the invitation');
  }

  /// Joins the family; the answer is its overview.
  static Future<FamilyOverview> acceptFamilyInvite(String inviteId) async {
    final response = await _client.post(_familyUri('/invites/$inviteId/accept'), headers: await _getHeaders());
    return _overviewOf(response, 'Failed to join the family');
  }

  static Future<void> declineFamilyInvite(String inviteId) async {
    final response = await _client.post(_familyUri('/invites/$inviteId/decline'), headers: await _getHeaders());
    if (response.statusCode != 200) {
      throw apiError(response, 'Failed to decline the invitation');
    }
  }

  /// Spending per person it was for, [start]..[end] as whole calendar days,
  /// in [currency] (default: the user's default currency).
  static Future<FamilyBreakdown> getFamilyBreakdown(DateTime start, DateTime end, {Currency? currency}) async {
    final uri = _familyUri('/breakdown').replace(queryParameters: {
      'start_date': toCalendarDateString(start),
      'end_date': toCalendarDateString(end),
      if (currency != null) 'currency': currency.code,
    });
    final response = await _client.get(uri, headers: await _getHeaders());
    if (response.statusCode == 200) {
      return FamilyBreakdown.fromJson(jsonDecode(response.body) as Map<String, dynamic>);
    }
    throw apiError(response, 'Failed to get the breakdown');
  }

  /// `GET /api/family/spending`: the family book's spending per person in
  /// [month] (its 1st), in [currency] (default: the family's).
  static Future<FamilySpendingOverview> getFamilySpending(DateTime month, {Currency? currency}) async {
    final uri = _familyUri('/spending').replace(queryParameters: {
      'month': spendingMonthParam(month),
      if (currency != null) 'currency': currency.code,
    });
    final response = await _client.get(uri, headers: await _getHeaders());
    if (response.statusCode == 200) {
      return FamilySpendingOverview.fromJson(jsonDecode(response.body) as Map<String, dynamic>);
    }
    throw apiError(response, 'Failed to get the family spending');
  }

  /// `GET /api/family/spending/person`: one person's [month] ([memberId]
  /// null: Whole family).
  static Future<FamilyPersonSpending> getFamilyPersonSpending(DateTime month,
      {String? memberId, Currency? currency}) async {
    final uri = _familyUri('/spending/person').replace(queryParameters: {
      'month': spendingMonthParam(month),
      if (memberId != null) 'member_id': memberId,
      if (currency != null) 'currency': currency.code,
    });
    final response = await _client.get(uri, headers: await _getHeaders());
    if (response.statusCode == 200) {
      return FamilyPersonSpending.fromJson(jsonDecode(response.body) as Map<String, dynamic>);
    }
    throw apiError(response, 'Failed to get the family spending');
  }

  /// `GET /api/family/deletions`: what was deleted from the family book,
  /// newest first. [before] is the previous page's `nextBefore`.
  static Future<BookDeletionPage> getFamilyDeletions({int limit = 30, String? before}) async {
    final uri = _familyUri('/deletions').replace(queryParameters: {
      'limit': '$limit',
      if (before != null) 'before': before,
    });
    final response = await _client.get(uri, headers: await _getHeaders());
    if (response.statusCode == 200) {
      return BookDeletionPage.fromJson(jsonDecode(response.body) as Map<String, dynamic>);
    }
    throw apiError(response, 'Failed to get the deleted items');
  }

  // ==================== MOVES ====================

  /// Moves [amount] out of the account [fromAccountId] into [toAccountId]
  /// (each one of the caller's account ids, or the literal `family_wallet`
  /// for their family's wallet in the other side's currency). Returns the
  /// move's id. A refusal keeps its code and the server's own message.
  static Future<String> createMove({
    required String fromAccountId,
    required String toAccountId,
    required double amount,
    required DateTime date,
    String? description,
    String? saveKey,
  }) =>
      _store(
        '/api/moves',
        {
          'from_account_id': fromAccountId,
          'to_account_id': toAccountId,
          'amount': amount,
          'date': toWallClockString(date),
          if (description != null && description.trim().isNotEmpty) 'description': description.trim(),
        },
        read: (body) => body is Map && body['move_id'] is String ? body['move_id'] as String : '',
        fallback: 'Failed to move the money',
        saveKey: saveKey,
      );

  /// Undoes a move the caller made: both legs go together.
  static Future<void> undoMove(String moveId) async {
    final response = await _client.delete(
      Uri.parse('$baseUrl/api/moves/$moveId'),
      headers: await _getHeaders(),
    );
    if (response.statusCode != 200) {
      throw apiError(response, 'Failed to undo the move');
    }
  }

  // ==================== TRANSACTIONS ====================
  // (All your existing transaction, goal, budget, report, insight,
  //  chat methods go here unchanged — no modifications needed.)
}
