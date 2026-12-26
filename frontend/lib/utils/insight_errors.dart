import 'package:frontend/services/localization_service.dart';

/// Matches a rate-limit hint inside a raw error message, e.g. the legacy
/// backend's `500 "Failed to generate insights: 429 RESOURCE_EXHAUSTED"`.
final RegExp _rateLimitHint = RegExp(
  r'(?<!\d)429(?!\d)|rate[\s_-]?limit|resource[\s_]?exhausted|too many requests',
  caseSensitive: false,
);

/// The AI can't answer just now, from the status and the raw message: the AI
/// companies are down, busy or out of credit (502 / 503, or from an older server
/// a 429 or a 500 naming one), or the server slowed the requests down (429).
/// Never the plan's own allowance: that is a [PlanLimitException].
bool insightAiUnavailable(int? statusCode, String? rawMessage) =>
    statusCode == 429 ||
    statusCode == 502 ||
    statusCode == 503 ||
    (rawMessage != null && _rateLimitHint.hasMatch(rawMessage));

/// User-facing message for a failed insights request, chosen from the HTTP
/// status code carried by the provider ([InsightProvider.errorStatusCode] /
/// [InsightProvider.actionErrorStatusCode]).
String insightErrorMessage(
  int? statusCode,
  AppLocalizations localizations, {
  String? rawMessage,
}) {
  if (insightAiUnavailable(statusCode, rawMessage)) {
    return localizations.insightsTemporarilyUnavailable;
  }
  if (statusCode != null && statusCode >= 500) {
    return localizations.insightsServerError;
  }
  return localizations.insightsGenericError;
}
