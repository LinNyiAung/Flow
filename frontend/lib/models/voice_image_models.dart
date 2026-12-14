import 'package:frontend/utils/date_parsing.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';

/// `POST /api/transactions/transcribe-audio`. [voiceToken] is present only
/// when the server counted a non-empty transcript; send it back with the exact
/// same text to the text extraction so the voice entry counts as one use. A
/// silent recording has an empty [transcription] and no token.
class TranscriptionResult {
  final String transcription;
  final String? voiceToken;

  const TranscriptionResult({required this.transcription, this.voiceToken});

  bool get isSilent => transcription.trim().isEmpty;

  factory TranscriptionResult.fromJson(Map<String, dynamic> json) {
    final token = json['voice_token'];
    return TranscriptionResult(
      transcription: json['transcription'] is String
          ? json['transcription'] as String
          : '',
      voiceToken: token is String && token.isNotEmpty ? token : null,
    );
  }
}

class TransactionExtractionRequest {
  final String? text;
  final String? base64Image;
  final String type; // 'voice' or 'image'

  TransactionExtractionRequest({
    this.text,
    this.base64Image,
    required this.type,
  });

  Map<String, dynamic> toJson() {
    return {
      if (text != null) 'text': text,
      if (base64Image != null) 'base64_image': base64Image,
      'type': type,
    };
  }
}

class ExtractedTransactionData {
  final TransactionType type;
  final String mainCategory;
  final String subCategory;

  /// The sub category's id when the server knows it; null from an older one.
  final String? categoryId;
  final DateTime date;
  final String? description;
  final double amount;
  final Currency currency;  // ADDED CURRENCY
  final double confidence;
  final String? reasoning;

  /// Family book: who it was for (member ids), as chosen in the entry form.
  /// null: not chosen (Whole family), and `for_whom` is not sent.
  final List<String>? forWhom;

  /// `entry`, or `move` (money between two of the person's own accounts: no
  /// type or category). Only the personal book's voice reading makes moves.
  final String kind;

  /// The account the server matched (or the person picked): the entry's
  /// account, or a move's from-side. null: not matched; the default is used.
  final String? accountId;

  /// A move's to-side; null when not matched.
  final String? toAccountId;

  ExtractedTransactionData({
    required this.type,
    required this.mainCategory,
    required this.subCategory,
    this.categoryId,
    required this.date,
    this.description,
    required this.amount,
    required this.currency,  // ADDED CURRENCY
    required this.confidence,
    this.reasoning,
    this.forWhom,
    this.kind = 'entry',
    this.accountId,
    this.toAccountId,
  });

  bool get isMove => kind == 'move';

  factory ExtractedTransactionData.fromJson(Map<String, dynamic> json) {
    return ExtractedTransactionData(
      type: json['type'] == 'inflow'
          ? TransactionType.inflow
          : TransactionType.outflow,
      mainCategory: json['main_category'] ?? '', // a move has none
      subCategory: json['sub_category'] ?? '',
      categoryId: json['category_id'] as String?,
      date: parseWallClock(json['date']),
      description: json['description'],
      // The backend returns amount 0 / confidence 0 when the AI couldn't
      // read an amount (see [needsAmount]).
      amount: (json['amount'] as num?)?.toDouble() ?? 0,
      currency: Currency.fromString(json['currency'] ?? 'usd'),  // ADDED CURRENCY WITH FALLBACK
      confidence: (json['confidence'] as num?)?.toDouble() ?? 0,
      reasoning: json['reasoning'],
      forWhom: json['for_whom'] is List
          ? List<String>.unmodifiable((json['for_whom'] as List).whereType<String>())
          : null,
      kind: json['kind'] == 'move' ? 'move' : 'entry',
      accountId: json['account_id'] as String?,
      toAccountId: json['to_account_id'] as String?,
    );
  }

  /// The AI couldn't read an amount: the user must enter one (> 0) before
  /// this item can be saved — the backend rejects amount <= 0 with 422.
  bool get needsAmount => !(amount > 0);

  /// [description], [reasoning], [forWhom], [accountId] and [toAccountId] are cleared by passing null;
  /// left out, every field keeps its value.
  ExtractedTransactionData copyWith({
    TransactionType? type,
    String? mainCategory,
    String? subCategory,
    Object? categoryId = _unset,
    DateTime? date,
    Object? description = _unset,
    double? amount,
    Currency? currency,
    double? confidence,
    Object? reasoning = _unset,
    Object? forWhom = _unset,
    Object? accountId = _unset,
    Object? toAccountId = _unset,
  }) {
    return ExtractedTransactionData(
      type: type ?? this.type,
      mainCategory: mainCategory ?? this.mainCategory,
      subCategory: subCategory ?? this.subCategory,
      categoryId: identical(categoryId, _unset) ? this.categoryId : categoryId as String?,
      date: date ?? this.date,
      description: identical(description, _unset) ? this.description : description as String?,
      amount: amount ?? this.amount,
      currency: currency ?? this.currency,
      confidence: confidence ?? this.confidence,
      reasoning: identical(reasoning, _unset) ? this.reasoning : reasoning as String?,
      forWhom: identical(forWhom, _unset) ? this.forWhom : forWhom as List<String>?,
      kind: kind,
      accountId: identical(accountId, _unset) ? this.accountId : accountId as String?,
      toAccountId: identical(toAccountId, _unset) ? this.toAccountId : toAccountId as String?,
    );
  }

  Map<String, dynamic> toJson() {
    return {
      'type': type.name,
      'main_category': mainCategory,
      'sub_category': subCategory,
      if (categoryId != null) 'category_id': categoryId,
      'date': toWallClockString(date),
      'description': description,
      'amount': amount,
      'currency': currency.code,  // ADDED CURRENCY
      // As New entry sends it: family book only; [] is Whole family.
      if (forWhom != null) 'for_whom': forWhom,
      // null: the server picks the default account.
      if (accountId != null) 'account_id': accountId,
    };
  }

  /// A move's body for `batch-create` (`moves`): both sides must be set.
  Map<String, dynamic> toMoveJson() {
    return {
      'from_account_id': accountId,
      'to_account_id': toAccountId,
      'amount': amount,
      'date': toWallClockString(date),
      if (description != null && description!.trim().isNotEmpty) 'description': description,
    };
  }
}

/// [ExtractedTransactionData.copyWith]: "not given", for the fields that can
/// be cleared with null.
const Object _unset = Object();

// NEW: Model for multiple transaction extractions
class MultipleExtractedTransactions {
  final List<ExtractedTransactionData> transactions;
  final int totalCount;
  final double overallConfidence;

  /// May mention how many items were omitted (zero / invalid amounts).
  final String? analysis;

  MultipleExtractedTransactions({
    required this.transactions,
    required this.totalCount,
    required this.overallConfidence,
    this.analysis,
  });

  MultipleExtractedTransactions copyWith({
    List<ExtractedTransactionData>? transactions,
  }) {
    return MultipleExtractedTransactions(
      transactions: transactions ?? this.transactions,
      totalCount: totalCount,
      overallConfidence: overallConfidence,
      analysis: analysis,
    );
  }

  factory MultipleExtractedTransactions.fromJson(Map<String, dynamic> json) {
    final transactions = ((json['transactions'] as List?) ?? const [])
        .map((tx) => ExtractedTransactionData.fromJson(tx))
        .toList();
    return MultipleExtractedTransactions(
      transactions: transactions,
      totalCount: (json['total_count'] as num?)?.toInt() ?? transactions.length,
      overallConfidence: (json['overall_confidence'] as num?)?.toDouble() ?? 0,
      analysis: json['analysis'],
    );
  }
}