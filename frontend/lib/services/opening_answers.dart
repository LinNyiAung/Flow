import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;

/// What one `GET /api/opening` brought: the answers of the addresses the app
/// asks for while it opens, so that it doesn't ask for each of them.
///
/// Kept by `ApiService`, which looks here before it uses the network. Only for
/// the requests of the opening itself: each answer serves once, for a short
/// time, for the same sign-in, and none is left once something may have
/// changed what the server would say.
class OpeningAnswers {
  /// How long after they came the answers may be used.
  static const Duration lifetime = Duration(seconds: 20);

  /// The calls the app makes by itself while it opens: they change nothing in
  /// the answers, so these stay. `update-fcm-token` registers this phone for
  /// the pushes, `fcm-token` ends an earlier registration. After `renew-session`
  /// the answers go over to the new token ([renewed]).
  static const Set<String> _startUpCalls = {
    '/api/auth/fcm-token',
    '/api/auth/update-fcm-token',
    '/api/app/check-version',
    '/api/auth/language',
    '/api/auth/welcome-done',
    '/api/auth/renew-session',
  };

  /// The clock; tests replace it. Not a [Stopwatch], which may stand still
  /// while the phone sleeps.
  final DateTime Function() _now;

  OpeningAnswers({DateTime Function()? now}) : _now = now ?? DateTime.now;

  Map<String, Object> _parts = {};
  String? _authorization;
  String? _timezone;
  DateTime? _arrived;

  /// Bumped by [drop]: an opening asked for before that is not kept.
  int _generation = 0;

  /// An opening is about to be asked for: forgets the one before it. The
  /// returned number goes to [keep] with the answer.
  int begin() {
    drop();
    return _generation;
  }

  /// Forgets the answers, and the one that is still on its way.
  void drop() {
    _generation++;
    _parts = {};
  }

  /// The sign-in of [from] was renewed and is [to] from now on (both as in the
  /// `Authorization` header): the same person's, so the answers brought for
  /// [from] serve on. Any others are forgotten, and one still on its way with
  /// them.
  void renewed(String from, String to) {
    if (_parts.isNotEmpty && _authorization == from) {
      _authorization = to;
    } else {
      drop();
    }
  }

  /// [drop], if [request] can change data on the server.
  void dropIfChanging(http.BaseRequest request) {
    if (request.method == 'GET' || _startUpCalls.contains(request.url.path)) return;
    drop();
  }

  /// Keeps the parts of [body], the 200 answer to [request]. Does nothing when
  /// something changed since [begin] gave [opening], or when the body is not
  /// `{"parts": {address: answer}}`: the app then asks the addresses themselves.
  void keep(int opening, http.BaseRequest request, Uint8List body) {
    if (opening != _generation) return;
    final parts = <String, Object>{};
    try {
      final decoded = jsonDecode(utf8.decode(body));
      final given = decoded is Map ? decoded['parts'] : null;
      if (given is! Map) return;
      given.forEach((address, answer) {
        if (address is String && (answer is Map || answer is List)) {
          parts[_keyOf(Uri.parse(address))] = answer as Object;
        }
      });
    } on FormatException catch (e) {
      debugPrint('The opening answer could not be read: $e');
      return;
    }
    _parts = parts;
    _authorization = request.headers['Authorization'];
    _timezone = request.headers['X-Timezone'];
    _arrived = _now();
  }

  /// The JSON body that answers [request], or null when the network has to.
  Uint8List? take(http.BaseRequest request) {
    if (_parts.isEmpty || request.method != 'GET') return null;
    final age = _now().difference(_arrived!);
    if (age.isNegative || age > lifetime) {
      _parts = {};
      return null;
    }
    final headers = request.headers;
    // The parts are always the personal book's.
    if (headers.containsKey('X-Book')) return null;
    if (headers['Authorization'] != _authorization || headers['X-Timezone'] != _timezone) return null;
    final answer = _parts.remove(_keyOf(request.url));
    return answer == null ? null : utf8.encode(jsonEncode(answer));
  }

  /// The same for two addresses with the same path and the same decoded query,
  /// in whatever order it is written.
  static String _keyOf(Uri url) {
    final query = url.queryParametersAll;
    return jsonEncode([
      url.path,
      for (final name in query.keys.toList()..sort()) [name, ...query[name]!],
    ]);
  }
}
