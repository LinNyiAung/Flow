import 'dart:io';

import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/services/localization_service.dart';

/// The AI helper is Ko Toe Pwar (ကိုတိုးပွား) wherever it talks to the user or
/// does something for them. "AI" stays for the technology and the rules.
void main() {
  final en = AppLocalizations(const Locale('en'));
  final my = AppLocalizations(const Locale('my'));
  const enName = 'Ko Toe Pwar';

  // The helper's strings, in both languages.
  final helper = <String, String Function(AppLocalizations)>{
    'aiAssistant': (l) => l.aiAssistant,
    'aiInsights': (l) => l.aiInsights,
    'aiReasoningLabel': (l) => l.aiReasoningLabel,
    'getAiPoweredBudgetSuggestions': (l) => l.getAiPoweredBudgetSuggestions,
    'generateAiBudget': (l) => l.generateAiBudget,
    'aiWillAnalyzeAndSuggestBudgets': (l) => l.aiWillAnalyzeAndSuggestBudgets,
    'aiOptimizedBudget': (l) => l.aiOptimizedBudget,
    'aiAnalyzesSpendingAndSuggestsAmounts': (l) => l.aiAnalyzesSpendingAndSuggestsAmounts,
    'budgetWasAutomaticallyCreatedAi': (l) => l.budgetWasAutomaticallyCreatedAi,
    'nextBudgetWillBeAiOptimized': (l) => l.nextBudgetWillBeAiOptimized,
    'aiBudgetSuggestion': (l) => l.aiBudgetSuggestion,
    'aiAnalysis': (l) => l.aiAnalysis,
    'helloAi': (l) => l.helloAi,
    'aiIsTyping': (l) => l.aiIsTyping,
    'aiIsResponding': (l) => l.aiIsResponding,
    'askAi': (l) => l.askAi,
    'aiFinancialAssistant': (l) => l.aiFinancialAssistant,
    'aiFinancialAssistantDes': (l) => l.aiFinancialAssistantDes,
    'clearChatConsequence': (l) => l.clearChatConsequence,
    'assistantAnswersFromRecords': (l) => l.assistantAnswersFromRecords,
    'weeklyInsightsReceiptScanningVoiceAiBudgets': (l) => l.weeklyInsightsReceiptScanningVoiceAiBudgets,
    'planFeature_chat': (l) => l.planFeatureName('chat'),
    'planFeature_budget_suggestion': (l) => l.planFeatureName('budget_suggestion'),
  };

  for (final entry in helper.entries) {
    test('${entry.key} names Ko Toe Pwar, not "AI"', () {
      final e = entry.value(en);
      final m = entry.value(my);
      expect(e, contains(enName));
      expect(e, isNot(matches(RegExp(r'\bAI\b'))));
      expect(m, contains(_myName));
      expect(m, isNot(contains('AI')));
    });
  }

  test('the chat bar subtitle keeps it clear he is an AI', () {
    expect(en.aiMoneyHelper, 'Your AI money helper');
    expect(my.aiMoneyHelper, contains('AI'));
    expect(my.aiMoneyHelper, isNot(en.aiMoneyHelper));
  });

  test('the greeting introduces him', () {
    expect(en.helloAi, "Mingalaba! I'm Ko Toe Pwar, your money helper.");
    expect(en.aiIsResponding, 'Ko Toe Pwar is thinking…');
  });

  test('"AI" stays in the terms, privacy policy and plan limits', () {
    for (final l in [en, my]) {
      expect(l.planCostCapTitle, contains('AI'));
      expect(l.planCostCapBody, contains('AI'));
      expect(l.termsAiFeaturesTitle, contains('AI'));
      expect(l.termsAiFeaturesBody, contains('AI'));
      expect(l.termsUserResponsibilitiesBody, contains('AI'));
      expect(l.privacyAiProcessingTitle, contains('AI'));
    }
  });

  test('the privacy texts say where the records go, and promise nothing else about it', () {
    for (final l in [en, my]) {
      for (final text in [l.privacyPolicyBody, l.privacyDataSharingBody, l.privacyAiProcessingBody]) {
        // Outside companies, said plainly, but not which ones (owner's choice, 2026-12-31).
        expect(text, contains(identical(l, en) ? 'the outside AI providers we use' : 'ပြင်ပ AI ဝန်ဆောင်မှုပေးသူများ'));
      }
      // Reports written without a tap are named too.
      expect(l.privacyAiProcessingBody, allOf(contains('Plus'), contains('Pro')));
    }
    // A family book's are written for all its members, whoever pays for them.
    expect(
        en.privacyAiProcessingBody,
        contains('• A member of your family book uses an AI feature in that book, '
            'or its weekly or monthly insights are written\n'));
    expect(my.privacyAiProcessingBody, contains('ထိုစာရင်း၏ အပတ်စဉ် သို့မဟုတ် လစဉ် သုံးသပ်ချက်များကို ရေးသောအခါ'));
    expect(en.privacyPolicyBody, contains('for you or your family book'));
    expect(my.privacyPolicyBody, contains('သင့်မိသားစုစာရင်းအတွက်'));
    expect(en.privacyPolicyBody, isNot(contains('third parties')));
    expect(my.privacyPolicyBody, isNot(contains('တတိယပါတီ')));
    expect(en.privacyPolicySubtitle, contains('Jan 2027'));
    expect(my.privacyPolicySubtitle, contains('ဇန်နဝါရီ ၂၀၂၇'));
  });

  test('no text says records are used to improve AI: there is no AI model of our own', () {
    for (final l in [en, my]) {
      for (final text in [
        l.privacyPolicyBody,
        l.privacyUseInfoBody,
        l.privacyAiProcessingBody,
        l.termsDataProcessingBody,
      ]) {
        expect(text, isNot(matches(RegExp(r'improve our AI|AI algorithm|our AI models|anonymi[sz]ed', caseSensitive: false))));
        expect(text, isNot(contains('အမည်ဝှက်')));
      }
    }
    // No promise on the providers' behalf: what they do is up to their own terms.
    expect(
        en.privacyAiProcessingBody,
        endsWith('We have no AI models of our own, and we do not use your records to train any. '
            'The outside AI providers handle what we send them under their own terms.'));
    expect(my.privacyAiProcessingBody, contains('AI မော်ဒယ်'));
    expect(my.privacyAiProcessingBody, contains('လေ့ကျင့်ရန် ကျွန်ုပ်တို့ အသုံးမပြုပါ။'));
  });

  test('no app text names an AI company or model', () {
    final names = RegExp(r'open\s?ai|gemini|claude|chat\s?gpt|\bgpt|anthropic|\bgoogle\b', caseSensitive: false);
    final lines = File('lib/services/localization_service.dart').readAsLinesSync();
    expect([for (final (i, line) in lines.indexed) if (names.hasMatch(line)) i + 1], isEmpty);
  });

  test('a plan limit sentence still reads naturally with the new name', () {
    expect(en.planLimitReachedBody(en.planFeatureName('chat')), "You've used all of your Ko Toe Pwar chat.");
    expect(en.planLimitLockedBody(en.planFeatureName('chat')), "Ko Toe Pwar chat isn't part of your plan.");
  });
}

// Spelled out once: the name in Myanmar script.
const _myName = 'ကိုတိုးပွား';
