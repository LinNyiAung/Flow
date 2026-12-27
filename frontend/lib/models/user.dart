import 'package:frontend/services/currency_directory.dart';
import 'package:frontend/utils/date_parsing.dart';

/// The plans a user can be on. The server stores `free`, `plus` or `pro`;
/// anything else (e.g. a stray legacy value) is treated as Free.
enum Plan {
  free,
  plus,
  pro;

  static Plan fromString(String? value) {
    final name = value?.toLowerCase();
    return Plan.values.firstWhere(
      (e) => e.name == name,
      orElse: () => Plan.free,
    );
  }
}

/// One currency of the server's list. Symbol, names and decimals come from the
/// list ([CurrencyDirectory]); no logic may branch on a particular code.
/// Equal when the codes are equal.
class Currency {
  final String code;
  final String symbol;
  final String name;
  final String? nameMy;
  final int decimals;
  final int position;
  final bool active;

  const Currency({
    required this.code,
    required this.symbol,
    required this.name,
    this.nameMy,
    required this.decimals,
    this.position = 0,
    this.active = true,
  });

  /// A code the list does not know: no symbol, two decimals, switched off.
  Currency.unknown(String code)
      : code = code.toLowerCase(),
        symbol = '',
        name = code.toUpperCase(),
        nameMy = null,
        decimals = 2,
        position = 0,
        active = false;

  // The three built-ins: defaults and the fallback until the list loads.
  // Defaults only; never branch on them.
  static const Currency mmk =
      Currency(code: 'mmk', symbol: 'Ks', name: 'Myanmar Kyat', nameMy: 'မြန်မာကျပ်', decimals: 0, position: 1);
  static const Currency usd =
      Currency(code: 'usd', symbol: '\$', name: 'US Dollar', nameMy: 'အမေရိကန်ဒေါ်လာ', decimals: 2, position: 2);
  static const Currency thb =
      Currency(code: 'thb', symbol: '฿', name: 'Thai Baht', nameMy: 'ထိုင်းဘတ်', decimals: 2, position: 3);

  /// The built-ins in position order.
  static const List<Currency> builtIns = [mmk, usd, thb];

  /// The currency with [code] (any case): the list's entry, else a built-in,
  /// else [Currency.unknown]. Never another currency.
  static Currency fromString(String code) {
    final lower = code.toLowerCase();
    final known = CurrencyDirectory.byCode(lower);
    if (known != null) return known;
    for (final c in builtIns) {
      if (c.code == lower) return c;
    }
    return Currency.unknown(code);
  }

  factory Currency.fromJson(Map<String, dynamic> json) => Currency(
        code: (json['code'] as String).toLowerCase(),
        symbol: (json['symbol'] as String?) ?? '',
        name: json['name'] as String,
        nameMy: json['name_my'] as String?,
        decimals: (json['decimals'] as num).toInt(),
        position: (json['position'] as num?)?.toInt() ?? 0,
        active: (json['active'] as bool?) ?? true,
      );

  Map<String, dynamic> toJson() => {
        'code': code,
        'symbol': symbol,
        'name': name,
        'name_my': nameMy,
        'decimals': decimals,
        'position': position,
        'active': active,
      };

  /// The name in [languageCode]: the Myanmar name for `'my'` when set.
  String nameFor(String languageCode) {
    final my = nameMy;
    return languageCode == 'my' && my != null && my.isNotEmpty ? my : name;
  }

  /// The name with its code, e.g. "US Dollar (USD)", in [languageCode].
  String labelFor(String languageCode) => '${nameFor(languageCode)} ($displayCode)';

  /// The code in capitals ("MMK").
  String get displayCode => code.toUpperCase();

  @override
  bool operator ==(Object other) => other is Currency && other.code == code;

  @override
  int get hashCode => code.hashCode;

  @override
  String toString() => 'Currency($code)';
}

class User {
  final String id;
  final String name;
  final String email;
  final DateTime createdAt;

  /// The plan stored on the account. An expired Plus / Pro plan is still
  /// stored as such until the server's hourly job moves it to Free: use
  /// [effectivePlan] (or [isPaid] / [isPro]) to know what the user has now.
  final Plan plan;
  final DateTime? subscriptionExpiresAt;

  /// True while the user is on the one-time Plus trial. `/api/auth/me` does
  /// not carry this; it is filled in from `/api/plan` (see
  /// AuthProvider.applyPlanStatus).
  final bool isTrial;
  final DateTime? trialEndsAt;
  final Currency defaultCurrency;
  final bool isVerified;
  final bool hasClaimedFreeTrial;

  /// Server-side UI language preference ('en' | 'my'), when provided.
  final String? language;

  /// The welcome guide has been seen or skipped. True when the server doesn't
  /// say (an older one).
  final bool welcomeDone;

  User({
    required this.id,
    required this.name,
    required this.email,
    required this.createdAt,
    this.plan = Plan.free,
    this.subscriptionExpiresAt,
    this.isTrial = false,
    this.trialEndsAt,
    this.defaultCurrency = Currency.mmk,
    this.isVerified = false,
    this.hasClaimedFreeTrial = false,
    this.language,
    this.welcomeDone = true,
  });

  User copyWith({
    String? name,
    Plan? plan,
    DateTime? subscriptionExpiresAt,
    bool clearSubscriptionExpiresAt = false,
    bool? isTrial,
    DateTime? trialEndsAt,
    bool clearTrialEndsAt = false,
    Currency? defaultCurrency,
    bool? isVerified,
    bool? hasClaimedFreeTrial,
    String? language,
    bool? welcomeDone,
  }) {
    return User(
      id: id,
      name: name ?? this.name,
      email: email,
      createdAt: createdAt,
      plan: plan ?? this.plan,
      subscriptionExpiresAt: clearSubscriptionExpiresAt
          ? null
          : (subscriptionExpiresAt ?? this.subscriptionExpiresAt),
      isTrial: isTrial ?? this.isTrial,
      trialEndsAt:
          clearTrialEndsAt ? null : (trialEndsAt ?? this.trialEndsAt),
      defaultCurrency: defaultCurrency ?? this.defaultCurrency,
      isVerified: isVerified ?? this.isVerified,
      hasClaimedFreeTrial: hasClaimedFreeTrial ?? this.hasClaimedFreeTrial,
      language: language ?? this.language,
      welcomeDone: welcomeDone ?? this.welcomeDone,
    );
  }

  /// The plan the user has right now: a paid plan whose end date has passed
  /// counts as Free at once (the server does the same).
  Plan get effectivePlan {
    if (plan == Plan.free) return Plan.free;
    final expires = subscriptionExpiresAt;
    if (expires != null && !expires.isAfter(DateTime.now())) return Plan.free;
    return plan;
  }

  bool get isPaid => effectivePlan != Plan.free;
  bool get isPro => effectivePlan == Plan.pro;

  /// A paid plan that has run out and is still stored as paid.
  bool get isExpired => plan != Plan.free && effectivePlan == Plan.free;

  factory User.fromJson(Map<String, dynamic> json) {
    return User(
      id: json['id'],
      name: json['name'],
      email: json['email'],
      createdAt: parseInstant(json['created_at']),
      plan: Plan.fromString(json['subscription_type'] as String?),
      subscriptionExpiresAt: parseInstantOrNull(json['subscription_expires_at']),
      isTrial: json['is_trial'] == true,
      trialEndsAt: parseInstantOrNull(json['trial_ends_at']),
      defaultCurrency: Currency.fromString(json['default_currency'] ?? 'mmk'),
      isVerified: json['is_verified'] ?? false,
      hasClaimedFreeTrial: json['has_claimed_free_trial'] == true,
      language: json['language'] is String ? json['language'] as String : null,
      welcomeDone: json['welcome_done'] != false,
    );
  }

  Map<String, dynamic> toJson() {
    return {
      'id': id,
      'name': name,
      'email': email,
      'created_at': createdAt.toIso8601String(),
      'subscription_type': plan.name,
      'subscription_expires_at': subscriptionExpiresAt?.toIso8601String(),
      'is_trial': isTrial,
      'trial_ends_at': trialEndsAt?.toIso8601String(),
      'default_currency': defaultCurrency.code,
      'is_verified': isVerified,
      'has_claimed_free_trial': hasClaimedFreeTrial,
      if (language != null) 'language': language,
      'welcome_done': welcomeDone,
    };
  }
}
class AuthResponse {
  final String accessToken;
  final String tokenType;
  final User user;

  AuthResponse({
    required this.accessToken,
    required this.tokenType,
    required this.user,
  });

  factory AuthResponse.fromJson(Map<String, dynamic> json) {
    return AuthResponse(
      accessToken: json['access_token'],
      tokenType: json['token_type'],
      user: User.fromJson(json['user']),
    );
  }
}

/// `GET /api/auth/subscription-status`. [plan] is what the user has right now
/// (an expired Plus / Pro plan is Free); [storedPlan] is what is stored.
class SubscriptionStatus {
  final Plan storedPlan;
  final Plan plan;
  final bool isPaid;
  final bool isTrial;
  final DateTime? expiresAt;
  final bool isExpired;

  SubscriptionStatus({
    required this.storedPlan,
    required this.plan,
    required this.isPaid,
    required this.isTrial,
    this.expiresAt,
    required this.isExpired,
  });

  factory SubscriptionStatus.fromJson(Map<String, dynamic> json) {
    final stored = Plan.fromString(json['subscription_type'] as String?);
    final plan = json['plan'] is String
        ? Plan.fromString(json['plan'] as String)
        : stored;
    return SubscriptionStatus(
      storedPlan: stored,
      plan: plan,
      isPaid: json['is_paid'] ?? plan != Plan.free,
      isTrial: json['is_trial'] == true,
      expiresAt: parseInstantOrNull(json['expires_at']),
      isExpired: json['is_expired'] ?? false,
    );
  }
}