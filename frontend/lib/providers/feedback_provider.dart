import 'package:flutter/material.dart';
import 'package:frontend/models/feedback.dart';
import '../services/api_service.dart';

class FeedbackProvider with ChangeNotifier {
  bool _isLoading = false;
  String? _error;
  String? _errorCode;

  bool get isLoading => _isLoading;
  String? get error => _error;

  /// The server's `detail.code` of the last error, or null. Decide from this,
  /// never from [error].
  String? get errorCode => _errorCode;

  /// Clears all per-user state (called on logout / user switch).
  void reset() {
    _isLoading = false;
    _error = null;
    _errorCode = null;
    notifyListeners();
  }

  Future<bool> submitFeedback({
    required FeedbackCategory category,
    required String message,
    int? rating,
    String? saveKey,
  }) async {
    _isLoading = true;
    _error = null;
    _errorCode = null;
    notifyListeners();

    try {
      final feedback = FeedbackCreate(
        category: category,
        message: message,
        rating: rating,
      );

      await ApiService.submitFeedback(feedback, saveKey: saveKey);
      
      _isLoading = false;
      notifyListeners();
      return true;
    } catch (e) {
      _isLoading = false;
      _error = e.toString().replaceAll('Exception: ', '');
      _errorCode = e is ApiException ? e.code : null;
      notifyListeners();
      return false;
    }
  }
}