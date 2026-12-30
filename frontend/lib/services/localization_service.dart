import 'package:flutter/material.dart';
import 'package:frontend/models/budget.dart' show BudgetPeriod, BudgetStatus;
import 'package:frontend/models/goal.dart' show GoalType;
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/utils/date_locale.dart';
import 'package:intl/intl.dart';
import 'package:shared_preferences/shared_preferences.dart';

class LocalizationService {
  static const String _languageKey = 'selected_language';

  static Future<String> getSelectedLanguage() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getString(_languageKey) ?? 'en';
  }

  static Future<void> setSelectedLanguage(String languageCode) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_languageKey, languageCode);
  }

  /// Id of the user whose local language choice has not reached the server
  /// yet (PUT /api/auth/language failed or is in flight), or null.
  static const String _languageSyncPendingKey = 'language_sync_pending_user';

  static Future<String?> getLanguageSyncPendingUser() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getString(_languageSyncPendingKey);
  }

  static Future<void> setLanguageSyncPendingUser(String? userId) async {
    final prefs = await SharedPreferences.getInstance();
    if (userId == null) {
      await prefs.remove(_languageSyncPendingKey);
    } else {
      await prefs.setString(_languageSyncPendingKey, userId);
    }
  }
}

/// What to do with the language preference when a user signs in.
class LanguageSyncDecision {
  /// Language to apply locally (null = leave the local choice alone).
  final String? apply;

  /// Re-send the local choice to the server.
  final bool push;

  /// Clear the "sync pending" marker.
  final bool clearPending;

  const LanguageSyncDecision({
    this.apply,
    this.push = false,
    this.clearPending = false,
  });

  /// While [userId]'s own local change is still unsynced, the local value
  /// wins and is pushed again; otherwise the server value is applied (and
  /// a stale marker left by another account is dropped).
  static LanguageSyncDecision decide({
    required String userId,
    required String? serverLanguage,
    required String localLanguage,
    required String? pendingUserId,
  }) {
    final serverValid = serverLanguage == 'en' || serverLanguage == 'my';
    if (pendingUserId == userId) {
      if (serverLanguage == localLanguage) {
        return const LanguageSyncDecision(clearPending: true);
      }
      return const LanguageSyncDecision(push: true);
    }
    return LanguageSyncDecision(
      apply: serverValid ? serverLanguage : null,
      clearPending: pendingUserId != null,
    );
  }
}

class AppLocalizations {
  final Locale locale;

  AppLocalizations(this.locale);

  static AppLocalizations of(BuildContext context) {
    return Localizations.of<AppLocalizations>(context, AppLocalizations)!;
  }

  static const LocalizationsDelegate<AppLocalizations> delegate = _AppLocalizationsDelegate();

  static final Map<String, Map<String, String>> _localizedValues = {
    'en': {
      // Home Screen
      'toePwar': 'Toe Pwar',
      'welcomeBack': 'Welcome back,',
      'totalBalance': 'Total Balance',
      'available': 'Available',
      'allocatedToGoals': 'Allocated to Goals',
      'inflow': 'Inflow',
      'outflow': 'Outflow',
      'aiAssistant': 'Ko Toe Pwar',
      'getPersonalizedInsights': 'Get personalized insights',
      'aiInsights': 'Ko Toe Pwar\'s insights',
      'viewComprehensiveAnalysis': 'View comprehensive financial analysis',
      'recentTransactions': 'Recent',
      'seeMore': 'See all',
      'noTransactions': 'No transactions yet',
      'tapToAddFirst': 'Tap the + button to add your first transaction',
      'addTransaction': 'Add Transaction',
      'manualEntry': 'Manual Entry',
      'typeTransactionDetails': 'Type transaction details',
      'voiceInput': 'Voice Input',
      'speakYourTransaction': 'Speak your transaction',
      'scanReceipt': 'Scan Receipt',
      'takeUploadPhoto': 'Receipt or payment screenshot',
      'transactionAdded': 'Transaction added successfully!',
      'transactionUpdated': 'Transaction updated successfully!',
      'transactionDeleted': 'Transaction deleted successfully!',
      'dashboard': 'Dashboard',
      'autoCreated': 'Auto-created',
      'viewAllCurrencies':'View All Currencies',
      'allCurrencyBalances':'All Currency Balances',
      'default':'Default',


      // Additions for Drawer Navigation
      'drawerWelcome': 'Welcome',
      'drawerLogout': 'Logout',
      'dialogCancel': 'Cancel',
      'dialogLogoutConfirm': 'Are you sure you want to logout?',
      'transactions': 'Transactions',
      'goals': 'Goals',
      'budgets': 'Budgets',
      'inflowAnalytics': 'Inflow Analytics',
      'outflowAnalytics': 'Outflow Analytics',
      'financialReports': 'Financial Reports',
      'settings': 'Settings',
      'expiresOn': 'Expires',

      // Additions for Add Transaction Screen
      'addTransactionTitle': 'New entry',
      'currency': 'Currency',
      'convertCurrency': 'Convert Currency',
      'current': 'Current: ',
      'convertTo': 'Convert To: ',
      'exchangeRate': 'Exchange Rate:',
      'convert': 'Convert',
      'selectTargetCurrency': 'Select target currency',
      'amountLabel': 'Amount',
      'dateLabel': 'Date',
      'categoryLabel': 'Category',
      'selectMainCategoryHint': 'Select main category',
      'selectSubCategoryHint': 'Select sub category',
      'descriptionLabel': 'Description (Optional)',
      'descriptionHint': 'Add a note about this transaction...',
      'addOutflowButton': 'Add Outflow',
      'addInflowButton': 'Add Inflow',
      'validationAmountInvalid': 'Please enter a valid amount',
      'validationAmountPositive': 'Amount must be greater than 0',
      'validationMainCategoryRequired': 'Please select a main category',
      'validationSubCategoryRequired': 'Please select a sub category',
      'repeatFrequency': 'Repeat Frequency',
      'dayOfMonth': 'Day of Month',
      'daily': 'Daily',
      'weekly': 'Weekly',
      'monthly': 'Monthly',
      'annually': 'Annually',
      'dailyDes':'Repeats every day',
      'weeklyDes': 'Repeats on a selected day of the week',
      'monthlyDes': 'Repeats on a selected date of the month',
      'annuallyDes': 'Repeats on a selected date of the year',
      'endDate': 'End Date (Optional)',
      'next5Occurrences': 'Next 5 Occurrences',
      'enterAmountBeforeConverting': 'Please enter amount first before converting',
      'preview': 'Preview:',
      'convertCurrencyRequired': 'Choose the currency to convert to',
      'convertRateRequired': 'Enter the exchange rate',
      'pleaseEnterValidExchangeRate': 'Please enter a valid exchange rate',
      'pleaseEnterValidAmount': 'Please enter a valid amount first',
      'neverEnds': 'Never ends',

      // Additions for Edit Transaction Screen
      'editTransactionTitle': 'Edit Transaction',
      'deleteTransactionTitle': 'Delete Transaction',
      'deleteConfirmMessage': 'Are you sure you want to delete this transaction? This action cannot be undone.',
      'autoCreatedTransactionTitle': 'Auto-Created Transaction',
      'autoCreatedDescriptionRecurring': 'This was automatically created from a recurring transaction.',
      'autoCreatedDescriptionDisabled': 'This was automatically created from a recurring transaction (now disabled).',
      'stopFutureAutoCreation': 'Stop Future Auto-Creation',
      'viewParentTransaction': 'View Parent Transaction',
      'stopRecurringDialogTitle': 'Stop Recurring Transaction?',
      'stopRecurringDialogContent': 'This will stop automatic creation of future transactions.',
      'stopRecurringDialogInfo': 'Existing transactions will not be affected.',
      'stopRecurringButton': 'Stop Recurring',
      'stoppingRecurrence': 'Stopping Recurrence',
      'pleaseWait': 'Please wait...',
      'successTitle': 'Success!',
      'successAutoCreationStopped': 'Future auto-creation has been stopped',
      'errorTitle': 'Error',
      'errorLoadParentFailed': 'Failed to load parent transaction:',
      'updateTransactionButton': 'Update Transaction',
      'selectCurrencyT': 'Select currency',
      'recurringScheduleStopped': 'The recurring schedule for this transaction has been stopped.',
      'recurringSettingsStopDes': 'Recurring settings are managed by the parent transaction. Use the button above to stop future auto-creation.',
      'dismiss': 'DISMISS',

      // Additions for Image Input Screen
      'imageInputTitle': 'Image Input',
      'planFeatureLockedTitle': 'Not included in your plan',
      'planUpgradeDescImg': 'Upgrade your plan to scan a receipt or payment screenshot',
      'upgradeNowButton': 'Upgrade Now',
      'tapToAddImagePlaceholder': 'Tap to add a receipt or payment screenshot',
      'cameraOrGalleryPlaceholder': 'Camera or Gallery',
      'chooseDifferentImageButton': 'Choose Different Image',
      'analyzingReceipt': 'Reading your photo...',
      'extractedTransactionTitle': 'Extracted Transaction',
      'dataLabelType': 'Type',
      'dataLabelAmount': 'Amount',
      'dataLabelCategory': 'Category',
      'dataLabelDate': 'Date',
      'dataLabelDescription': 'Description',
      'aiReasoningLabel': 'Ko Toe Pwar\'s reasoning:',
      'confidenceLabel': 'Confidence:',
      'saveTransactionButton': 'Save Transaction',
      'saveEntriesButton': 'Save {n} entries',
      'errorCaptureImage': 'Failed to capture image:',
      'errorPickImage': 'Failed to pick image:',
      'chooseImageSourceModalTitle': 'Choose Image Source',
      'cameraListTileTitle': 'Camera',
      'cameraListTileSubtitle': 'Take a photo of a receipt',
      'galleryListTileTitle': 'Gallery',
      'galleryListTileSubtitle': 'Receipt, payment screenshot or payment history',

      // Additions for Voice Input Screen
      'voiceInputTitle': 'Voice Input',
      'planUpgradeDescVoice': 'Upgrade your plan to add transactions by voice',
      'recordingStatus': 'Recording... Tap to stop',
      'tapToRecordStatus': 'Tap to start recording\nYou can describe multiple transactions',
      'transcriptionTitle': 'Transcription',
      'errorStartRecording': 'Failed to start recording:',
      'microphoneAccessDenied': 'Microphone access is blocked. Allow it in your browser settings and try again.',
      'errorStopRecording': 'Failed to stop recording:',
      'analyzingTransactions': 'Analyzing transactions...',

      // Additions for Transactions List Screen
      'allTransactionsTitle': 'All Transactions',
      'filtersSectionTitle': 'Filters',
      'transactionTypeFilterLabel': 'Transaction Type:',
      'filterChipAll': 'All',
      'dateRangeFilterLabel': 'Date Range:',
      'selectDateRangeButton': 'Select Date Range',
      'loadingMoreIndicator': 'Loading more...',
      'loadingFigures': 'Loading',
      'homeLoadFailed': 'Your figures could not be loaded.',
      'emptyStateTitle': 'No transactions found',
      'emptyStateSubtitle': 'Try adjusting your filters or adding a transaction.',
      'clearAllFiltersButton': 'Clear All Filters',
      'clearDateFilterTooltip': 'Clear Date Filter',
      'addTransactionFabTooltip': 'Add New Transaction',
      'currencyFilter': 'Currency Filter',

      //Goals screen
      'financialGoals': 'Financial Goals',
      'goalsSummary': 'Goals Summary',
      'active': 'Active',
      'achieved': 'Achieved',
      'total': 'Total',
      'byCurrency': 'By Currency',
      'availableBalance': 'Available Balance',
      'forGoals': 'for goals',
      'availableForGoals': 'Available for Goals',
      'selected': 'Selected',
      'goalCreatedSuccessfully': 'Goal created successfully!',
      'goalDeletedSuccessfully': 'Goal deleted successfully!',
      'noGoalsYet': 'No goals yet',
      'createGoalGetStarted': 'Create your first financial goal to get started!',
      'noGoalsToShow': 'No goals to show',
      'goalsFilterHint': 'Try another filter or currency.',


      //Add goal screen
      'createNewGoal': 'Create New Goal',
      'goalName': 'Goal Name',
      'goalType': 'Goal Type',
      'targetAmount': 'Target Amount',
      'initialContribution': 'Initial Contribution (Optional)',
      'targetDate': 'Target Date (Optional)',
      'createGoal': 'Create Goal',
      'failedToCreateGoal': 'Failed to create goal',
      'pleaseEnterAGoalName': 'Please enter a goal name',
      'pleaseEnterTargetAmount': 'Please enter target amount',
      'pleaseEnterAValidAmount': 'Please enter a valid amount',
      'insufficientBalance': 'Insufficient balance',
      'selectTargetDate': 'Select target date (Optional)',
      'egEmergencyFund': 'e.g., Emergency Fund',


      // goal detail screen
      'goalInformation': 'Goal Information',
      'goalHistory': 'History',
      'goalHistoryTitle': 'Goal history',
      'goalEntryStartedWith': 'Started with',
      'goalEntryCarriedOver': 'Balance before history began',
      'goalHistoryEmpty': 'No money added yet',
      'goalHistoryShowAll': 'Show all ({n})',
      'goalHistoryLoadFailed': "Couldn't load history",
      'fundsAddedSuccessfully': 'Funds added successfully!',
      'fundsWithdrawnSuccessfully': 'Funds withdrawn successfully!',
      'manageFunds': 'Manage Funds',
      'currentProgress': 'Current Progress',
      'currentAmount': 'Current Amount',
      'remaining': 'Remaining',
      'targetDateDetail': 'Target Date',
      'created': 'Created',
      'withdraw': 'Withdraw',
      'add': 'Add',
      'editGoal': 'Edit Goal',
      'enterAGoalName': 'Please enter a goal name',
      'goalUpdatedSuccessfully': 'Goal updated successfully!',
      'failedToUpdateGoal': 'Failed to update goal',
      'save': 'Save',
      'deleteGoal': 'Delete Goal',
      'deleteGoalConfirmation': 'Are you sure you want to delete this goal? The allocated funds will be returned to your balance.',
      'delete': 'Delete',
      'failedToDeleteGoal': 'Failed to delete goal',
      'goalDetails': 'Goal Details',


      //budgets screen
      'budgetCreatedSuccessfully':'Budget created successfully!',
      'budgetDeletedSuccessfully': 'Budget deleted successfully!',
      'budgetSummary': 'Budget Summary',
      'exceeded': 'Exceeded',
      'allCurrencies': 'All Currencies',
      'createNewBudget': 'Create New Budget',
      'upcoming': 'UPCOMING',
      'exceededCap': 'EXCEEDED',
      'completed': 'COMPLETED',
      'activeCap': 'ACTIVE',
      'auto': 'AUTO',
      'noBudgetsYet': 'No budgets yet',
      'createYourFirstBudget': 'Create your first budget to track spending!',
      'noActiveBudgets': 'No active budgets',
      'noBudgetsInCurrency': 'No budgets in this currency',
      'budgetsFilterHint': 'Try “All” or another currency.',

      //create budget screen
      'categoryAlreadyExists':'This category already exists',
      'selectEndDate': 'Please select end date for custom period',
      'addOneCategoryBudget': 'Please add at least one category budget',
      'failedToCreateBudget': 'Failed to create budget',
      'createBudget': 'Create Budget',
      'selectCurrency': 'Select currency for this budget',
      'pleaseSelectCurrency': 'Please select a currency',
      'aiFeatures': 'AI Features',
      'getAiPoweredBudgetSuggestions': 'Get budget ideas from Ko Toe Pwar',
      'tapToUseAiBudgetSuggestions': 'Tap to get budget ideas from Ko Toe Pwar',
      'context': 'Context (Optional)',
      'addContext': 'Add context to help Ko Toe Pwar make a better budget',
      'generateAiBudget': 'Ask Ko Toe Pwar for a budget',
      'aiWillAnalyzeAndSuggestBudgets' : 'Ko Toe Pwar will look at your spending and suggest category budgets',
      'budgetName': 'Budget Name',
      'enterBudgetName': 'Please enter budget name',
      'budgetPeriod': 'Budget Period',
      'week': 'Week',
      'month': 'Month',
      'year': 'Year',
      'custom': 'Custom',
      'startDate': 'Start Date',
      'endDateNoOp': 'End Date',
      'autoCreateNextBudget':  'Auto-Create Next Budget',
      'automaticallyCreateNewBudget': 'Automatically create a new budget when this one ends',
      'enableAutoCreate': 'Enable Auto-Create',
      'chooseHowToCreateNextBudget': 'Choose how to create the next budget:',
      'useCurrentCategories': 'Use Current Categories',
      'keepTheSameBudgetAmounts': 'Keep the same budget amounts for all categories',
      'aiOptimizedBudget': 'Budget tuned by Ko Toe Pwar',
      'aiAnalyzesSpendingAndSuggestsAmounts': 'Ko Toe Pwar looks at your spending and suggests amounts',
      'categoryBudgets': 'Category Budgets',
      'noCategoriesAddedYet': 'No categories added yet',
      'totalBudget': 'Total Budget',
      'addCategoryBudget': 'Add Category Budget',
      'editCategoryBudget': 'Edit Category Budget',
      'subCategory': 'Sub category (optional)',
      'allNoFilter': 'All (no filter)',
      'budgetAmount': 'Budget Amount',
      'enterAmount': 'Please enter amount',
      'notesThisBudget': 'Notes about this budget',
      'egMonthlyExpenses': 'e.g., Monthly Expenses',
      'egTravelingHolidaySeason': 'e.g., "Traveling this week" or "Holiday season"',


      //edit budget screen
      'budgetUpdatedSuccessfully': 'Budget updated successfully',
      'failedToUpdateBudget': 'Failed to update budget',
      'editBudget': 'Edit Budget',
      'budgetPeriodC': 'Budget Period (Cannot be changed)',
      'period': 'Period',
      'duration': 'Duration',
      'currencyC': 'Currency (Cannot be changed)',
      'newTotalBudget': 'New Total Budget',
      'currentTotal': 'Current Total',
      'saveChanges': 'Save Changes',


      //budget detail screen
      'deleteBudget': 'Delete Budget',
      'deleteBudgetAlert': 'Are you sure you want to delete this budget? This action cannot be undone.',
      'deleted': 'deleted',
      'failedToDeleteBudget': 'Failed to delete budget',
      'startsIn': 'Starts In',
      'ended': 'Ended',
      'daysRemaining': 'Days Remaining',
      'budgetDetails': 'Budget Details',
      'budgetWasAutomaticallyCreatedAi': 'Ko Toe Pwar created this budget for you, tuned to your spending',
      'budgetWasAutomaticallyCreatedPrevious': 'This budget was automatically created from the previous budget',
      'autoCreateEnabled': 'Auto-Create Enabled',
      'nextBudgetWillBeAiOptimized': 'Ko Toe Pwar will tune the next budget to your spending',
      'nextBudgetWillUseSameAmounts': 'Next budget will use the same category amounts',
      'budgetExceeded': 'Budget Exceeded',
      'budgetExceededAlert': 'You\'ve spent more than your allocated budget. Consider reducing spending in exceeded categories.',
      'oneCategoryOverBadge': '1 CATEGORY OVER',
      'categoriesOverBadge': '{n} CATEGORIES OVER',
      'oneCategoryOverTitle': 'A category is over its cap',
      'categoriesOverTitle': '{n} categories are over their caps',
      'oneCategoryOverBody': '{names} is over its cap. Move money to it from another category, or spend less there.',
      'categoriesOverBody': '{names} are over their caps. Move money between categories, or spend less there.',
      'overByAmount': 'Over by {amount}',
      'approachingBudgetLimit': 'Approaching Budget Limit',
      'used': 'Used',
      'deleting': 'deleting',

      //ai budget suggestion screen
      'analysisSummary': 'Analysis Summary',
      'transactionsAnalyzed': 'Transactions Analyzed',
      'analysisPeriod': 'Analysis Period',
      'categoriesFound': 'Categories Found',
      'avgMonthlyIncome': 'Avg Monthly Income',
      'avgMonthlyExpenses': 'Avg Monthly Expenses',
      'activeGoals': 'Active Goals',
      'goalCountOne': '1 Goal',
      'goalCount': '{count} Goals',
      'close': 'Close',
      'aiBudgetSuggestion': 'Budget ideas from Ko Toe Pwar',
      'budgetIdeasFailed': "Ko Toe Pwar couldn't get your budget ideas. Please try again.",
      'analysisDetails': 'Analysis Details',
      'failedToGenerateSuggestion': 'Failed to Generate Suggestion',
      'tryAgain': 'Try Again',
      'dataConfidence': 'Data Confidence',
      'highConfidence': 'High confidence based on your data',
      'moderateConfidence': 'Moderate confidence - limited data',
      'lowConfidence': 'Low confidence - very limited data',
      'yourContext': 'Your Context',
      'importantNotes': 'Important Notes',
      'suggestedBudgetPlan': 'Suggested Budget Plan',
      'name': 'Name',
      'aiAnalysis': 'Ko Toe Pwar\'s analysis',
      'budgetRulesAnalysis': 'Based on your past spending',
      'insightCovers': 'Covers {range}',
      'insightCoversSoFar': 'Covers {range} (so far)',
      'useThisBudget': 'Use This Budget',


      //ai chat screen
      'responseStyle': 'Response Style',
      'chooseAiResponses': 'Choose how detailed you want Ko Toe Pwar\'s answers',
      'thinking': 'Thinking...',
      'financialAdvisor': 'Financial advisor',
      'aiMoneyHelper': 'Your AI money helper',
      'stopResponse': 'Stop response',
      'changeResponseStyle': 'Change response style',
      'clearHistory': 'Clear History',
      'loadingChatHistory': 'Loading chat history...',
      'upgradePlan': 'Upgrade your plan',
      'unlockFullCapabilities': 'Unlock full AI chat capabilities',
      'upgrade': 'Upgrade',
      'helloAi': 'Mingalaba! I\'m Ko Toe Pwar, your money helper.',
      'mascotChecking': 'Let me check your entries…',
      'mascotFindingChat': 'Let me find where we left off…',
      'mascotReadingPhoto': 'I\'m reading your photo…',
      'mascotCheckBeforeSaving': 'You can check everything before it\'s saved.',
      'mascotReadOne': 'Done! Please check it before you save.',
      'mascotReadMany': 'Done! I found {n} entries. Please check them before you save.',
      'mascotListening': 'I\'m all ears…',
      'mascotWritingDown': 'Let me write that down…',
      'mascotBudgetWorking': 'I\'m working out a budget that fits you…',
      'mascotBudgetLookingOne': 'Looking at your {currency} spending from the last month',
      'mascotBudgetLookingMany': 'Looking at your {currency} spending from the last {n} months',
      'mascotBudgetIdea': 'I have an idea! Here\'s a budget for you.',
      'mascotBudgetFailed': 'Sorry, I couldn\'t finish your budget ideas',
      'mascotWeekWorking': 'I\'m going through your week…',
      'mascotMonthWorking': 'I\'m going through your month…',
      'mascotInsightsReady': 'Your insights are ready! Here\'s what I found.',
      'mascotNoInsightsTitle': 'I don\'t have any insights for you yet',
      'mascotNoInsightsBody': 'Add transactions and goals, and I\'ll have something to tell you.',
      'mascotReportWriting': 'I\'m writing your report…',
      'mascotReportLeave': 'You can leave this page. I\'ll keep writing.',
      'mascotReportReady': 'Your report is ready! Here\'s what I found.',
      'mascotOffline': 'I can\'t get online',
      'mascotGoalDone': 'You did it!',
      'aiChatDes': 'I can help you analyze your spending, provide insights, and answer questions about your finances.',
      'tryAskingMeSomething': 'Try asking me something like:',
      'aiIsTyping': 'Ko Toe Pwar is thinking…',
      'aiIsResponding': 'Ko Toe Pwar is thinking…',
      'askAboutFinances': 'Ask me about your finances...',
      'clearChatHistory': 'Clear Chat History',
      'clearChatHistoryAlert': 'Are you sure you want to clear all chat history? This action cannot be undone.',
      'clear': 'Clear',
      'generatingInsights': 'Generating insights...',
      'insightsRegeneratedSuccessfully': 'Insights regenerated successfully!',
      'failedToRegenerateInsights': 'Failed to regenerate insights',
      'deepSpendingAnalysis': 'Deep spending analysis',
      'personalizedRecommendations': 'Personalized recommendations',
      'financialHealthScore': 'Financial health score',
      'savingsOpportunities': 'Savings opportunities',
      'budgetOptimizationTips': 'Budget optimization tips',
      'analyzingYourFinancialData': 'Analyzing your financial data...',
      'thisMayTakeFewSeconds': 'This may take a few seconds',
      'failedToLoadInsights': 'Failed to load insights',
      'noInsightsAvailable': 'No insights available',
      'addTransactionsGoalsToGenerateInsights': 'Add transactions and goals to generate insights',
      'aiGeneratedInsights': 'Ko Toe Pwar\'s insights',
      'normal': 'Normal',
      'concise': 'Concise',
      'detailed': 'Detailed',
      'balancedResponses': 'Balanced responses',
      'briefDirect': 'Brief & direct',
      'thoroughExplanations': 'Thorough explanations',

      //notification screen
      'notifications': 'Notifications',
      'markedAsRead': 'All notifications marked as read',
      'markAllRead': 'Mark all read',
      'notificationDeleted': 'Notification deleted',
      'undo': 'UNDO',
      'noNotificationsYet': 'No notifications yet',
      'notifyGoalsProgress': 'We\'ll notify you about your financial goals progress',


      //reports screen
      'selectStartEndDates': 'Please select both start and end dates',
      'reportDownloadedSuccessfully': 'Report downloaded successfully!',
      'open': 'Open',
      'currencyR': 'Currency:',
      'generatingReport': 'Generating report...',
      'selectDatesToGenerateReport': 'Select both dates to generate report',
      'select': 'Select',
      'reportPeriod': 'Report Period',
      'netBalance': 'Net Balance',
      'income': 'Income',
      'expenses': 'Expenses',
      'goalsAllocated': 'Goals Allocated',
      'dailyAverages': 'Daily Averages',
      'averageDailyIncome': 'Average Daily Income',
      'averageDailyExpenses': 'Average Daily Expenses',
      'incomeByCategory': 'Income by Category',
      'expensesByCategory': 'Expenses by Category',
      'goalsProgress': 'Goals Progress',
      'multiCurrencyReport': 'Multi-Currency Report',
      'overview': 'Overview',
      'totalTransactions': 'Total Transactions',
      'oneCurrency': '1 currency',
      'currenciesCount': '{n} currencies',
      'allGoals': 'All Goals',
      'avgDailyIncome': 'Avg. Daily Income',
      'avgDailyExpenses': 'Avg. Daily Expenses',
      'viewCategories': 'View Categories',
      'topIncomeCategories': 'Top Income Categories',
      'topExpenseCategories': 'Top Expense Categories',
      'account': 'Account',
      'editProfile': 'Edit Profile',
      'updateYourName': 'Update your name',
      'profileUpdatedSuccessfully': 'Profile updated successfully!',
      'changePassword': 'Change Password',
      'updateYourPassword': 'Update your password',
      'passwordChangedSuccessfully': 'Password changed successfully!',
      'language': 'Language',
      'changeAppLanguage': 'Change app language',
      'changeDefaultCurrency': 'Change default currency',
      'appearance': 'Appearance',
      'theme': 'Theme',
      'themeSystem': 'System',
      'themeLight': 'Light',
      'themeDark': 'Dark',
      'themeSystemDesc': 'Match device setting',
      'themeLightDesc': 'Always use light theme',
      'themeDarkDesc': 'Always use dark theme',
      'notificationSettings': 'Notification Settings',
      'manageNotificationPreferences': 'Manage notification preferences',
      'subscription': 'Plans',
      'manageSubscription': 'Manage Plan',
      'viewManageSubscription': 'View your plan and what it includes',
      'unlockMoreWithPlans': 'Get more AI with Plus or Pro',
      'about': 'About',
      'aboutToePwar': 'About Toe Pwar',


      //notification settings screen
      'notificationsEnabled': 'Notifications enabled! 🔔',
      'changeNotificationSettingsDes': 'To change notification settings, please go to your device settings.',
      'openSettings': 'Open Settings',
      'testNotification': 'Test Notification 🎉',
      'testNotificationDes': 'This is a test notification from Toe Pwar!',
      'testNotificationMsg': 'Test notification sent! Check your notification tray.',
      'resetToDefaults': 'Reset to Defaults?',
      'enableAllNotificationTypes': 'This will enable all notification types. Are you sure?',
      'notificationPreferencesReset': 'Notification preferences reset to defaults',
      'failedToResetPreferences': 'Failed to reset preferences',
      'reset': 'Reset',
      'resetToDefaultsWQ': 'Reset to defaults',
      'pushNotifications': 'Push Notifications',
      'receiveUpdatesAboutFinances': 'Receive updates about your finances',
      'sendTestNotification': 'Send Test Notification',
      'customizeNotificationsReceive': 'Customize which notifications you want to receive',
      'notificationTypes': 'Notification Types',
      'progressUpdates': 'Progress Updates',
      'notifiedMilestones': 'Notified at 25%, 50%, 75% milestones',
      'milestoneReached': 'Milestone Reached',
      'milestoneAmounts': 'Every Ks1,000,000 saved, or 1,000 in other currencies',
      'deadlineApproaching': 'Deadline Approaching',
      'reminders': 'Reminders at 14, 7, and 3 days before',
      'goalAchieved': 'Goal Achieved',
      'celebrate': 'Celebrate when you reach your target!',
      'budgetStarted': 'Budget Started',
      'whenNewBudgetBegins': 'When a new budget period begins',
      'periodEndingSoon': 'Period Ending Soon',
      'reminderBudgets': 'Reminder 3 days before period ends',
      'budgetThreshold': 'Budget Threshold',
      'alertBudget': 'Alert when 80% of budget is spent',
      'whenOverBudgetLimit': 'When you go over your budget limit',
      'autoCreatedBudget': 'Auto-Created Budget',
      'budgetCreatedAutomatically': 'New budget created automatically',
      'budgetNowActive': 'Budget Now Active',
      'whenBudgetBecomesActive': 'When an upcoming budget becomes active',
      'largeTransaction': 'Large Transaction',
      'alertsLargeExpenses': 'Alerts for unusually large expenses',
      'unusualSpending': 'Unusual Spending',
      'whenSpendingPatternsChange': 'When spending patterns change',
      'paymentReminders': 'Payment Reminders',
      'upcomingPayments': 'Upcoming recurring payments',
      'recurringCreated': 'Recurring Created',
      'recurringEnded': 'Recurring Ended',
      'whenRecurringEnds': 'When recurring series ends',
      'recurringDisabled': 'Recurring Disabled',
      'whenRecurrenceDisabled': 'When recurrence is disabled',
      'whenRecurringTransactionsCreated': 'When recurring transactions are created',
      'weeklyInsights': 'Weekly Insights',
      'whenWeeklyInsightsReady': 'Get notified when your weekly financial insights are generated every Sunday',


      //edit profile screen
      'failedUpdateProfile': 'Failed to update profile',
      'discardChanges': 'Discard Changes?',
      'discardChangesAlert': 'You have unsaved changes. Are you sure you want to discard them?',
      'keepEditing': 'Keep Editing',
      'discard': 'Discard',
      'tapIconChangeAvatar': 'Tap icon to change avatar',
      'fullName': 'Full Name',
      'enterFullName': 'Enter your full name',
      'pleaseEnterName': 'Please enter your name',
      'nameTwoCharacters': 'Name must be at least 2 characters',
      'emailAddress': 'Email Address',
      'emailCannotChanged':  'Email cannot be changed',
      'haveUnsavedChanges': 'You have unsaved changes',
      'dangerZone': 'Danger Zone',
      'dangerZoneDes': 'Deleting your account will permanently remove all your data including transactions, goals, budgets, and insights. This action cannot be undone.',
      'deleteAccount': 'Delete Account',
      'deleteAccountQ': 'Delete Account?',
      'willPermanentlyDelete': 'This will permanently delete:',
      'allYourTransactions': 'All your transactions',
      'allYourFinancialGoals': 'All your financial goals',
      'allYourBudgets': 'All your budgets',
      'allYourAiInsights': 'All your AI insights',
      'allYourChatHistory': 'All your chat history',
      'yourAccountInformation': 'Your account information',
      'actionCannotBeUndone': 'This action cannot be undone!',


      //currency settings screen
      'currencySettings': 'Currency Settings',
      'selectDefaultCurrency': 'Select Default Currency',
      'preferredCurrency': 'Choose your preferred currency',
      'eachCurrencyOwnBalance': 'You can add transactions in any currency. Each currency has its own balance.',


      //change password screen
      'passwordSixCharacters': 'Password must be at least 6 characters long',
      'currentPassword': 'Current Password',
      'enterCurrentPassword': 'Enter your current password',
      'pleaseEnterCurrentPassword': 'Please enter your current password',
      'newPassword': 'New Password',
      'enterNewPassword': 'Enter your new password',
      'pleaseEnterNewPassword': 'Please enter a new password',
      'newPasswordDifferentCurrentPassword': 'New password must be different from current password',
      'confirmNewPassword': 'Confirm New Password',
      'confirmYourNewPassword': 'Confirm your new password',
      'pleaseConfirmNewPassword': 'Please confirm your new password',
      'passwordsNotMatch': 'Passwords do not match',


      //outflow analytics screen
      'yearly': 'Yearly',
      'totalSpending': 'Total Spending',
      'spendingByCategory': 'Spending by Category',
      'noDataAvailable': 'No data available',
      'addTransactionsSeeSpendingAnalytics': 'Add some transactions to see your spending analytics',
      'byDayOfWeek': 'By Day of Week',
      'byMonth': 'By Month',
      'byYear': 'By Year',
      'customPeriod': 'Custom Period',
      'spendingDayOfWeek': 'Spending by Day of Week',
      'spendingMonth': 'Spending by Month',
      'spendingYear': 'Spending by Year',
      'spendingOverTime': 'Spending Over Time',


      //inflow analytics screen
      'totalIncome': 'Total Income',
      'addIncomeSeeAnalytics': 'Add some income transactions to see your analytics',
      'incomeDayOfWeek': 'Income by Day of Week',
      'incomeByMonth': 'Income by Month',
      'incomeByYear': 'Income by Year',
      'incomeOverTime': 'Income Over Time',



      //subscription screen
      'getStarted': 'Get Started',
      'yourPlanTitle': 'Your plan',
      'planActive': '{plan} plan active',
      'comparePlans': 'Compare plans',
      'aiBudgetSuggestions': 'Budget ideas from Ko Toe Pwar',
      'aiBudgetSuggestionsDes': 'Get smart budget recommendations based on your spending patterns',
      'voiceInputDes': 'Add transactions by simply speaking',
      'receiptScanning': 'Receipt Scanning',
      'receiptScanningDes': 'Scan receipts and auto-extract transaction details',
      'aiFinancialAssistant': 'Ko Toe Pwar',
      'aiFinancialAssistantDes': 'Chat with Ko Toe Pwar for advice on your own money',
      'aiInsightsDes': 'Get deep insights into your spending habits',
      'tryCancelAnytime': 'Try 30 days • Cancel anytime',
      'contactAdmin': 'Contact Admin to Upgrade',
      'contactSupport': 'Please contact Admin support to upgrade your plan.',


      // Feedback Screen
      'sendFeedback': 'Send Feedback',
      'weValueYourInput': 'We value your input',
      'feedbackHeaderSubtitle': 'Help us improve Toe Pwar by sharing your thoughts or reporting issues.',
      'whatIsThisRegarding': 'What is this regarding?',
      'howRateExperience': 'How would you rate your experience?',
      'tellUsMore': 'Tell us more',
      'feedbackHint': 'Describe your issue or share your ideas...',
      'submitFeedback': 'Submit Feedback',
      'pleaseSelectRating': 'Please select a rating',
      'feedbackSubmittedSuccess': 'Thank you for your feedback!',
      'feedbackFailed': 'Failed to submit feedback',
      'pleaseEnterMessage': 'Please enter a message',
      'feedbackMinLength': 'Please provide more details (at least 10 characters)',
      // Feedback Categories
      'feedbackCategoryGeneral': 'General Inquiry',
      'feedbackCategoryBug': 'Report a Bug',
      'feedbackCategoryFeature': 'Feature Request',
      'feedbackCategoryUsability': 'Usability Issue',
      'feedbackCategoryOther': 'Other',
      'feedbackDesc': 'Report bugs or request features',

      // Localization sweep — widgets/providers batch
      'badgeTryFree': 'TRY FREE',
      'badgeThreeNew': '3 NEW',
      'badgeFreeMonth': 'FREE MONTH',
      'askAi': 'Ask Ko Toe Pwar',
      'noUpcomingOccurrences': 'No upcoming occurrences',
      'repeatOn': 'Repeat On',
      'dayLabel': 'Day',
      'weekdayMon': 'Mon',
      'weekdayTue': 'Tue',
      'weekdayWed': 'Wed',
      'weekdayThu': 'Thu',
      'weekdayFri': 'Fri',
      'weekdaySat': 'Sat',
      'weekdaySun': 'Sun',
      'monthJanuary': 'January',
      'monthFebruary': 'February',
      'monthMarch': 'March',
      'monthApril': 'April',
      'monthMay': 'May',
      'monthJune': 'June',
      'monthJuly': 'July',
      'monthAugust': 'August',
      'monthSeptember': 'September',
      'monthOctober': 'October',
      'monthNovember': 'November',
      'monthDecember': 'December',

      // Localization sweep — transactions batch
      'pickCategoryTitle': 'Pick a category',
      'thenChooseSubCategoryHint': 'Then choose a sub-category inside it',
      'chooseSubCategoryTitle': 'Choose a sub-category',
      'noCategoriesLabel': 'No categories',
      'chooseCategoryFallback': 'Choose a category',
      'categoryAndSubCategoryFallback': 'Category and sub-category',
      'repeatLabel': 'Repeat',
      'partOfRepeat': 'Part of a repeat',
      'repeatKeepsGoing': 'The repeat keeps going. You can stop it in Repeats.',
      'repeatDaily': 'Daily',
      'repeatWeeklyOn': 'Every {day}',
      'repeatMonthlyOn': 'Monthly on the {day}',
      'repeatAnnuallyOn': 'Every year on {day} {month}',
      'repeatsTitle': 'Repeats',
      'repeatsActive': 'Active',
      'repeatsStopped': 'Stopped',
      'repeatsEmpty': 'No repeats yet. Turn on Repeat when you add an entry to make one.',
      'repeatNextOn': 'next: {date}',
      'repeatStoppedOn': 'stopped {date}',
      'repeatEndedOn': 'ended {date}',
      'repeatSetUpBy': 'Set up by {name}',
      'repeatChangesFromNext': 'Changes apply from the next copy.',
      'repeatStopButton': 'Stop repeat',
      'repeatStopTitle': 'Stop this repeat?',
      'repeatStopBody': 'No more entries will be made. The ones already made stay, and a stopped repeat cannot be started again.',
      'repeatNowStopped': 'Repeat stopped',
      'repeatDeleteButton': 'Delete repeat',
      'repeatDeleteTitle': 'Delete this repeat?',
      'repeatDeleteBody': 'It leaves this list for good. The entries it made stay.',
      'repeatDeleted': 'Repeat deleted',
      'repeatUpdated': 'Repeat updated',
      'repeatSeeEntries': 'Entries it made',
      'repeatCopiesOf': 'Copies of {name}',
      'repeatPaidFromArchived': '{account} is archived, so this is now paid from the Family wallet.',
      'repeatPaidFromArchivedUnnamed': 'The account is archived, so this is now paid from the Family wallet.',
      'doneLabel': 'Done',
      'offLabel': 'Off',
      'egExchangeRateHint': 'e.g., 3000',
      'speakItTooltip': 'Speak it',
      'keepItButton': 'Keep it',
      'currencyConvertedMessage': 'Currency converted! Amount updated to',
      'addAReceiptTitle': 'Add a receipt or payment screenshot',
      'whatWeReadLabel': 'WHAT WE READ',
      'whatWeReadDescription':
          'Merchant, date, amount and category. A payment history becomes one entry for each payment. '
          'Nothing is saved until you confirm.',
      'useDifferentPhotoButton': 'Use a different photo',
      'savedOneTransaction': 'Successfully saved 1 transaction',
      'savedTransactions': 'Successfully saved {n} transactions',
      'whatYouSaidLabel': 'WHAT YOU SAID',
      'fromOneRecordingLabel': 'from one recording',
      'foundLabel': 'Found',
      'transactionSingularLabel': 'Transaction',
      'multipleSpendsWarning': 'Your sentence held multiple separate spends, so they are logged separately — untick anything you did not mean.',
      'selectedTotalLabel': 'Selected total',
      'mixedCurrenciesLabel': 'Mixed currencies',
      'oneTransactionLabel': '1 transaction',
      'transactionsCountSuffix': 'transactions',

      // Localization sweep — auth screens batch
      'loginTagline': 'Money that grows because you watch it',
      'emailLabel': 'Email',
      'enterEmailError': 'Please enter your email',
      'enterValidEmailError': 'Please enter a valid email',
      'passwordLabel': 'Password',
      'enterPasswordError': 'Please enter your password',
      'forgotPasswordQuestion': 'Forgot password?',
      'getAndroidApp': 'Get the Android app',
      'androidAppVersion': 'Version {version}',
      'signIn': 'Sign in',
      'newHerePrefix': 'New here? ',
      'createAnAccount': 'Create an account',
      'registerTagline': 'Two minutes now, and the app starts learning what your money does.',
      'fullNameLabel': 'Full name',
      'passwordMinLengthError': 'Password must be at least 6 characters',
      'confirmPasswordLabel': 'Confirm password',
      'confirmPasswordError': 'Please confirm your password',
      'byContinuingAcceptPrefix': 'By continuing you accept the ',
      'termsLinkText': 'terms',
      'andConnector': ' and ',
      'privacyPolicyLinkText': 'privacy policy',
      'neverSellDataSuffix': '. We never sell your data.',
      'createAccountButton': 'Create account',
      'alreadyHaveAccountPrefix': 'Already have one? ',
      'termsAndConditionsTitle': 'Terms and Conditions',
      'welcomeToToePwarTagline': 'Welcome to Toe Pwar - Personal Finance AI',
      'termsAndConditionsBody': 'By using Toe Pwar, you agree to:\n\n1. Use the app for personal financial management only\n\n2. Provide accurate information when creating transactions\n\n3. Keep your account credentials secure\n\n4. Not misuse AI features or attempt to manipulate the system\n\n5. Understand that financial insights are suggestions, not professional advice\n\n6. Accept that Plus and Pro features require an active plan\n\n7. Allow us to process your financial data to provide personalized insights',
      'privacyPolicyTitle': 'Privacy Policy',
      'yourPrivacyMattersTitle': 'Your Privacy Matters',
      'privacyPolicyBody': 'We collect and use your data to:\n\n• Provide personalized financial insights\n• Improve our AI recommendations\n• Secure your account and transactions\n• Send important notifications about your finances\n\nWe protect your data by:\n\n• Encrypting all sensitive information\n• Allowing you to delete your data at any time\n• Following industry-standard security practices\n\nWhen you use an AI feature, such as chat, insights or a receipt photo, the records it needs are sent to the AI companies we use: Google, OpenAI and Anthropic. The same happens for insights written automatically for you or your family book, and for budgets set to be created with AI. Your records are sent to them only for these AI features.\n\nYour financial data is stored securely and used only to enhance your experience with Toe Pwar.',
      'resetPasswordTitle': 'Reset your password',
      'resetPasswordSubtitle': 'We\'ll email a six-digit code to the address on the account.',
      'emailAddressLabel': 'Email address',
      'sendCodeButton': 'Send the code',
      'enterAllSixDigitsError': 'Please enter all 6 digits',
      'newCodeSentMessage': 'A new code has been sent to your email.',
      'enterTheCodeTitle': 'Enter the code',
      'sentCodeToPrefix': 'Sent to',
      'expiresInTenMinutes': 'It expires in ten minutes.',
      'emailNotVerifiedYet': 'Your email address is not verified yet.',
      'expiresInThirtyMinutes': 'It expires in 30 minutes.',
      'wrongCodeError': 'That code is not right. Check it and try again.',
      'codeExpiredError': 'That code no longer works. Send a new one.',
      'tooManyWrongCodesError': 'Too many wrong codes. Wait 30 minutes, then send a new one.',
      'checkSpamHint': 'Nothing arrived? Check your spam folder.',
      'useDifferentAddress': 'Use a different address',
      'verifyCodeButton': 'Verify code',
      'didntGetItPrefix': 'Didn\'t get it? ',
      'resendInPrefix': 'Resend in',
      'sendNewCodeButton': 'Send a new code',
      'passwordResetTitle': 'Password reset!',
      'passwordResetSuccessMessage': 'Your password has been updated successfully. You can now log in with your new password.',
      'backToLogin': 'Back to login',
      'chooseNewPasswordTitle': 'Choose a new password',
      'codeAcceptedSubtitle': 'Code accepted. At least six characters.',
      'newPasswordLabel': 'New password',
      'pleaseEnterAPasswordError': 'Please enter a password',
      'minimumSixCharactersError': 'Minimum 6 characters',
      'confirmItLabel': 'Confirm it',
      'saveAndSignInButton': 'Save and sign in',

      // Localization sweep — legal text + force update batch
      'privacyPolicySubtitle': 'Your privacy matters to us · Last updated Dec 2026',
      'privacyIntroTitle': '1. Introduction',
      'privacyIntroBody': 'Toe Pwar ("we," "our," or "us") is committed to protecting your privacy. This Privacy Policy explains how we collect, use, disclose, and safeguard your information when you use our mobile application.',
      'privacyInfoCollectTitle': '2. Information We Collect',
      'privacyInfoCollectBody': 'We collect several types of information:\n\nPersonal Information:\n• Name and email address\n• Account credentials\n• Profile information\n\nFinancial Data:\n• Transaction details (amount, category, date)\n• Budget information\n• Financial goals\n• Account balances\n\nUsage Information:\n• App usage patterns\n• Feature interactions\n• Device information',
      'privacyUseInfoTitle': '3. How We Use Your Information',
      'privacyUseInfoBody': 'We use your information to:\n\n• Provide and maintain our services\n• Generate personalized financial insights using AI\n• Create budget recommendations\n• Send notifications about your finances\n• Improve our app and AI algorithms\n• Ensure security and prevent fraud\n• Communicate with you about updates and features',
      'privacyDataSecurityTitle': '4. Data Security',
      'privacyDataSecurityBody': 'We implement industry-standard security measures:\n\n• Encryption of sensitive data in transit and at rest\n• Secure authentication mechanisms\n• Regular security audits\n• Access controls and monitoring\n• Secure data storage practices\n\nHowever, no method of transmission over the internet is 100% secure. We cannot guarantee absolute security.',
      'privacyDataSharingTitle': '5. Data Sharing',
      'privacyDataSharingBody': 'We do not sell your personal information. We may share data only in these limited circumstances:\n\n• With your explicit consent\n• To comply with legal obligations\n• To protect our rights and prevent fraud\n• With service providers who assist our operations (under strict confidentiality agreements)\n• With the AI companies we use (Google, OpenAI and Anthropic), when an AI feature needs your records (see section 6)\n\nThird-party service providers are contractually obligated to protect your data.',
      'privacyAiProcessingTitle': '6. AI and Data Processing',
      'privacyAiProcessingBody': 'Our AI features process your financial data to:\n\n• Analyze spending patterns\n• Generate personalized insights\n• Provide budget recommendations\n• Predict future trends\n\nTo do this, we send the records a feature needs to the AI companies we use: Google, OpenAI and Anthropic. We send them only when:\n\n• You use an AI feature: chat, insights and their translation, receipt or voice entry, or budget suggestions\n• We write your weekly or monthly insights, which happens automatically on Plus and Pro\n• A budget that you or a member of your family book set to be created with AI is renewed\n• A member of your family book uses an AI feature in that book, or its weekly or monthly insights are written\n\nDepending on the feature, we send your question, photo or recording, and your entries, accounts, budgets, goals and name. For a family book, we also send its members\' names. All AI processing is done with your data privacy in mind — we use aggregated and anonymized data to improve our AI models, and your records are not used to train anything beyond that request.',
      'privacyYourRightsTitle': '7. Your Rights',
      'privacyYourRightsBody': 'You have the right to:\n\n• Access your personal information\n• Correct inaccurate data\n• Delete your account and data\n• Export your data\n• Opt-out of certain data processing\n• Withdraw consent at any time\n\nTo exercise these rights, contact us or use the app settings.',
      'privacyDataRetentionTitle': '8. Data Retention',
      'privacyDataRetentionBody': 'We retain your information for as long as:\n\n• Your account is active\n• Necessary to provide services\n• Required by law\n\nWhen you delete your account, we will permanently delete your data within 30 days, except where required by law to retain it.',
      'privacyChildrensTitle': '9. Children\'s Privacy',
      'privacyChildrensBody': 'Toe Pwar is not intended for users under 18 years of age. We do not knowingly collect information from children. If you believe we have collected information from a child, please contact us immediately.',
      'privacyIntlTransfersTitle': '10. International Data Transfers',
      'privacyIntlTransfersBody': 'Your information may be transferred to and processed in countries other than your own. We ensure appropriate safeguards are in place to protect your data in accordance with this Privacy Policy.',
      'privacyChangesTitle': '11. Changes to Privacy Policy',
      'privacyChangesBody': 'We may update this Privacy Policy periodically. We will notify you of significant changes through the app or email. Your continued use after changes indicates acceptance of the updated policy.',
      'privacyContactTitle': '12. Contact Us',
      'privacyContactBody': 'If you have questions about this Privacy Policy or our data practices:\n\nEmail: toepwarai@gmail.com\nWebsite: toepwar.app\n\nWe will respond to your inquiry within 30 days.',
      'privacySecurityNotice': 'Your data is encrypted and protected with industry-standard security measures',
      'termsTitle': 'Terms and Conditions',
      'termsSubtitle': 'Last updated: January 2025',
      'termsAcceptanceTitle': '1. Acceptance of Terms',
      'termsAcceptanceBody': 'By accessing and using Toe Pwar ("the App"), you accept and agree to be bound by these Terms and Conditions. If you do not agree to these terms, please do not use the App.',
      'termsUseOfServiceTitle': '2. Use of Service',
      'termsUseOfServiceBody': 'Toe Pwar provides personal finance management tools, including:\n\n• Transaction tracking and categorization\n• AI-powered financial insights and recommendations\n• Budget management and goal tracking\n• Financial reports and analytics\n\nYou agree to use the App for personal financial management purposes only.',
      'termsAccountRegTitle': '3. Account Registration',
      'termsAccountRegBody': 'You must provide accurate and complete information when creating an account. You are responsible for:\n\n• Maintaining the confidentiality of your account credentials\n• All activities that occur under your account\n• Notifying us immediately of any unauthorized use',
      'termsUserResponsibilitiesTitle': '4. User Responsibilities',
      'termsUserResponsibilitiesBody': 'You agree to:\n\n• Provide accurate financial information\n• Not misuse AI features or attempt to manipulate the system\n• Not use the App for any illegal purposes\n• Not share your account with others\n• Comply with all applicable laws and regulations',
      'termsAiFeaturesTitle': '5. AI-Powered Features',
      'termsAiFeaturesBody': 'Our AI features provide suggestions and insights based on your financial data. Please note:\n\n• AI insights are suggestions, not professional financial advice\n• You should verify all recommendations before taking action\n• We are not liable for decisions made based on AI suggestions\n• Results may vary based on your financial situation',
      'termsPlansSubTitle': '6. Paid Plans',
      'termsPlansSubBody': 'Plus and Pro features require an active plan:\n\n• Plans are billed according to the plan you choose\n• You can cancel at any time before the next billing cycle\n• Refunds are provided according to our refund policy\n• AI features have usage limits that depend on your plan\n• Access to Plus and Pro features ends when your plan expires',
      'termsDataProcessingTitle': '7. Data Processing',
      'termsDataProcessingBody': 'We process your financial data to:\n\n• Provide personalized insights and recommendations\n• Improve our services and AI algorithms\n• Generate reports and analytics\n• Ensure security and prevent fraud\n\nAll data processing complies with our Privacy Policy.',
      'termsIntellectualPropertyTitle': '8. Intellectual Property',
      'termsIntellectualPropertyBody': 'All content, features, and functionality of the App are owned by Toe Pwar and protected by copyright, trademark, and other laws. You may not:\n\n• Copy, modify, or distribute our content\n• Reverse engineer or attempt to extract source code\n• Use our trademarks without permission',
      'termsLimitationLiabilityTitle': '9. Limitation of Liability',
      'termsLimitationLiabilityBody': 'Toe Pwar is provided "as is" without warranties. We are not liable for:\n\n• Financial decisions made using the App\n• Loss of data or service interruptions\n• Indirect or consequential damages\n• Third-party actions or content',
      'termsTerminationTitle': '10. Termination',
      'termsTerminationBody': 'We reserve the right to:\n\n• Suspend or terminate your account for violations\n• Modify or discontinue services at any time\n• Remove content that violates these terms\n\nYou may delete your account at any time from the app settings.',
      'termsChangesTitle': '11. Changes to Terms',
      'termsChangesBody': 'We may update these Terms and Conditions periodically. Continued use of the App after changes constitutes acceptance of the new terms. We will notify users of significant changes.',
      'termsContactInfoTitle': '12. Contact Information',
      'termsContactInfoBody': 'For questions about these Terms and Conditions, please contact us at:\n\nEmail: toepwarai@gmail.com\nWebsite: toepwar.app',
      'termsAcceptanceNotice': 'By using Toe Pwar, you agree to these Terms and Conditions',
      'noBrowserFoundMessage': 'No browser found. Please visit manually:',
      'copyLabel': 'Copy',
      'forceUpdateTitle': 'Time for an update',
      'forceUpdateDefaultMessage': 'A new version is available. Please update to continue using the app.',
      'whatsNewInVersion': 'WHAT\'S NEW IN',
      'whatsNewLabel': 'WHAT\'S NEW',
      'youHaveVersion': 'You have',
      'updateNowButton': 'Update now',
      'updateSafetyNotice': 'Your records stay on the device — nothing is lost by updating.',

      // Localization sweep — settings screens batch
      'passwordStrengthWeak': 'Weak',
      'passwordStrengthFair': 'Fair',
      'passwordStrengthGood': 'Good',
      'passwordStrengthStrong': 'Strong',
      'failedToChangePassword': 'Failed to change password',
      'errorOccurred': 'An error occurred:',
      'passwordChangeSignOutNotice': 'Changing your password signs out other devices. Your transactions and budgets are untouched.',
      'defaultCurrencyUpdatedTo': 'Default currency updated to',
      'failedToUpdateCurrency': 'Failed to update currency',
      'howCurrenciesWorkHere': 'HOW CURRENCIES WORK HERE',
      'accountDeletedSuccessfully': 'Account deleted successfully',
      'failedToDeleteAccount': 'Failed to delete account',
      'ratingHelper1': 'Sorry to hear that — tell us what went wrong below.',
      'ratingHelper2': 'Thanks — what could be better?',
      'ratingHelper3': 'Good to know. What would make it great?',
      'ratingHelper4': 'Glad you like it — anything to polish?',
      'ratingHelper5': 'Wonderful! Thanks for the love.',
      'ratingHelperDefault': 'Tap a star to rate your experience',
      'charCountMinimumSuffix': '/10 minimum',
      'languageChangedToEnglish': 'Language changed to English',
      'languageChangedToBurmese': 'Language changed to Myanmar',
      'languageSettingsTitle': 'Language Settings',
      'selectLanguageLabel': 'Select Language',
      'failedToUpdatePreference': 'Failed to update preference',
      'monthlyInsightsTitle': 'Monthly Insights',
      'monthlyInsightsDesc': 'When your monthly insights are ready',
      'defaultUserName': 'User',
      'currentLanguageName': 'English',
      'appVersion': 'Version 1.0.0',
      'viewOurPrivacyPolicy': 'View our privacy policy',
      'viewTermsAndConditions': 'View terms and conditions',
      'appDescription': 'Toe Pwar is your personal finance management app with AI-powered insights and budget tracking.',
      'copyrightNotice': '© 2025 Toe Pwar. All rights reserved.',

      // Localization sweep — home/ai/insights/reports/charts/notifications/subscription batch
      'spendingPace': 'Spending pace',
      'nothingSpent': 'Nothing spent',
      'seeTransactions': 'See transactions',
      'insight': 'Insight',
      'eachCurrencyOwnBalanceNote': 'Each keeps its own balance — nothing is converted behind your back.',
      'errorLoadCurrencyBalances': 'Failed to load currency balances:',
      'suggestionCurrentBalance': 'What\'s my current balance?',
      'suggestionSpendThisMonth': 'How much did I spend this month?',
      'suggestionTopSpendingCategories': 'What are my top spending categories?',
      'suggestionMoneySavingTips': 'Give me money-saving tips',
      'suggestionIncomeVsExpenses': 'Show me my income vs expenses',
      'suggestionSpendOnFood': 'How much did I spend on food?',
      'answers': 'Answers:',
      'clearThisConversation': 'Clear this conversation?',
      'chatMessageSingular': 'message',
      'chatMessagePlural': 'messages',
      'clearChatConsequence': 'and the answers go for good. Your transactions, budgets and goals are untouched — Ko Toe Pwar reads them fresh next time.',
      'keepIt': 'Keep it',
      'fallbackQuestionTighterMonth': 'Why is this month tighter?',
      'assistantAnswersFromRecords': 'Ko Toe Pwar answers from your own records.',
      'spendingPaceCategoryComparisons': 'Spending pace, category comparisons, whether a purchase fits, what repeats — with your numbers, not general advice.',
      'tryOneMonthFree': 'Try one month free',
      'noCardRequiredCancelAnyTime': 'No card required · cancel any time',
      'errorLoadingTransactions': 'Error loading transactions:',
      'moneyInLabel': 'Money in ·',
      'moneyOutLabel': 'Money out ·',
      'avgPerEntry': 'Avg / entry',
      'spentLabel': 'spent',
      'biggestOutflowCategoryMiddle': 'is your biggest outflow category —',
      'biggestOutflowCategorySuffix': 'of spending this period.',
      'biggestIncomeSourceMiddle': 'is your biggest income source —',
      'biggestIncomeSourceSuffix': 'of what came in this period.',
      'regenerate': 'Regenerate',
      'weeklyInsightsWithPlans': 'Plus and Pro read your own transactions every week — no manual work.',
      'swipeNotificationToDelete': 'Swipe a notification to delete it',
      'justNow': 'Just now',
      'minutesAgoSuffix': 'm ago',
      'hoursAgoSuffix': 'h ago',
      'daysAgoSuffix': 'd ago',
      'errorDownloadReport': 'Failed to download report:',
      'exportThisReport': 'Export this report',
      'chartsCategoryTablesDailyAverages': 'Charts, category tables and daily averages',
      'sendItOn': 'Send it on',
      'samePdfToViberOrEmail': 'Same PDF, straight to Viber or email',
      'ofTotal': 'of total',
      'shareOfTotalBudget': '{percent} of total budget',
      'welcomeToPlusCelebration': '🎉 Welcome to Plus!',
      'oneMonthFreePlusAccess': 'You now have 1 month of free Plus access. Enjoy all features!',
      'letsGo': 'Let\'s go!',
      'couldNotClaimFreeTrial': 'Could not claim free trial.',
      'oneMonthFreeCaps': 'ONE MONTH FREE',
      'letAppReadYourMoney': 'Let the app read your money for you.',
      'weeklyInsightsReceiptScanningVoiceAiBudgets': 'Weekly insights, receipt scanning, voice entry and budget ideas from Ko Toe Pwar — on your own transactions.',
      'claiming': 'Claiming…',
      'claimOneMonthFree': 'Claim 1 month free',
      'claimDaysFree': 'Claim {n} days free',
      'tryDaysFree': 'Try {n} days free',
      'daysFreeCaps': '{n} DAYS FREE',
      'daysFreePlusAccess': 'You now have {n} days of free Plus access. Enjoy all features!',
      'noCardRequiredThenContactUs': 'No card required · then contact us to continue',

      // Localization sweep — budgets/goals batch
      'startsOnPrefix': 'Starts',
      'startsInDaysPrefix': 'Starts in',
      'endedDaysAgoPrefix': 'Ended',
      'oneDayRemaining': '1 day remaining',
      'daysRemainingSuffix': 'days remaining',
      'budgetWillStartOnPrefix': 'This budget will start on',
      'noSpendingTrackedYetSuffix': '. No spending is tracked yet.',
      'budgetEndedOnPrefix': 'This budget ended on',
      'onlyTransactionsInPrefix': 'Only transactions in',
      'willAffectThisBudgetSuffix': 'will affect this budget',
      'fixedForThisBudget': 'FIXED FOR THIS BUDGET',
      'periodCurrencyLockedNotice': 'Period and currency can\'t change once a budget has spending against it — create a new budget instead.',
      'capAlreadySpentTitle': 'This cap is already spent',
      'alreadyHaveMoreSpent': 'already have more spent than the new cap allows.',
      'alreadyHasMoreSpent': 'already has more spent than the new cap allows.',
      'totalCapLabel': 'TOTAL CAP',
      'analyzingYourPrefix': 'Analyzing your',
      'spendingPatternsSuffix': 'spending patterns...',
      'genericErrorOccurred': 'An error occurred',
      'savedTowardsGoals': 'Saved towards goals',
      'failedToLoadBalances': 'Failed to load balances:',
      'dueDatePrefix': 'Due',
      'operationFailed': 'Operation failed',
      'moneyHeldNotSpendable': 'Money held for this goal isn\'t spendable',
      'heldFundsExplanation': 'It comes out of your available balance, so the dashboard never offers you money you\'ve promised elsewhere.',

      // Insights health score
      'healthScoreTitle': 'Financial Health',
      'healthScoreAsOfToday': 'As of today',
      'healthScoreExcellent': 'Excellent',
      'healthScoreGood': 'Good',
      'healthScoreNeedsAttention': 'Needs attention',
      'healthScoreAtRisk': 'At risk',

      // Locked insights preview
      'whatYoullGetTitle': 'What you\'ll get this week',
      'sectionLastWeekSummary': 'Last Week\'s Summary',
      'sectionWeekComparison': 'Week-over-Week Comparison',
      'sectionSpendingAnalysis': 'Spending Analysis',
      'sectionBudgetPerformance': 'Budget Performance',
      'sectionGoalsProgress': 'Goals Progress',
      'sectionWinsAchievements': 'Wins & Achievements',
      'sectionAreasAttention': 'Areas for Attention',
      'sectionRecommendations': 'Recommendations for This Week',
      'sectionWeeklyChallenge': 'Weekly Challenge',
      'previewLastWeekSummary': 'Total income, total expenses, net position and number of transactions for the week, plus the key highlights worth knowing about.',
      'previewWeekComparison': 'How this week\'s income and spending changed versus the week before, with the percentage shift and what\'s driving it.',
      'previewSpendingAnalysis': 'Where your money went this week, broken down by category, with the biggest movers called out by name.',
      'previewBudgetPerformance': 'How every one of your budgets tracked against its cap this week, including which ones are close to breaching.',
      'previewGoalsProgress': 'Contributions made toward each savings goal, updated progress percentages, and whether you\'re on track or behind schedule.',
      'previewWinsAchievements': 'The good financial habits and decisions from this week worth celebrating, called out specifically so you know what\'s working.',
      'previewAreasAttention': 'Spending patterns, overruns or concerning trends from this week that are worth a closer look before they become a habit.',
      'previewRecommendations': 'Specific, actionable suggestions for the week ahead based on your own numbers — not generic advice.',
      'previewWeeklyChallenge': 'One focused, measurable goal for the week ahead, with clear steps and a reason it\'ll actually move the needle.',

      // Added: auth/session, home, insights error strings
      'validationAmountRequired': 'Please enter an amount',
      'continueReading': 'Continue reading',
      'budgetOverCapWithDays': '{name} is {percent}% over its cap with {days} days to go.',
      'budgetOverCap': '{name} is {percent}% over its cap.',
      'tapToSeeWhatToCut': 'Tap to see what to cut — and by how much.',
      'availableToSpend': 'Available to spend',
      'amountSetAsideForGoals': '{amount} set aside for goals',
      'amountTotal': '{amount} total',
      'todayLabel': 'Today',
      'errorRequestTimedOut': 'The request timed out. Please check your connection and try again.',
      'errorNetworkUnreachable': 'Could not reach the server. Please check your internet connection.',
      'saveMaybeStored': 'No answer came from the server, so this may already have been saved. You can safely try again: it will not be saved twice.',
      'saveAlreadyStored': 'Your first try had already been saved, so this one was not saved. Please check it in the list.',
      'feedbackAlreadySent': 'Your first message had already been sent, so this one was not sent.',
      'errorCategoryUnavailable': 'That category is no longer available. Please choose another one.',
      'errorCategoryHidden': 'That category has been hidden. Please choose another one.',
      'sessionExpiredSignInAgain': 'Your session has expired. Please sign in again.',
      'insightsServerError': 'Our insights service is having trouble right now. Please try again in a moment.',
      'insightsGenericError': 'We could not load your insights. Please try again.',
      'errorDetailsLabel': 'Details',
      'confirmWithPasswordLabel': 'Enter your password to confirm',
      'connectingToServer': 'Connecting to the server… this can take up to a minute.',
      'sessionRestoreFailedTitle': "Can't reach the server",
      'sessionRestoreFailedBody': "You're still signed in. We'll keep trying to connect.",
      'voiceSpokenLanguageLabel': 'Spoken language',
      'voiceLanguageAuto': 'Auto',
      'voiceLanguageEnglish': 'English',
      'voiceLanguageMyanmar': 'မြန်မာ',
      'amountNeededLabel': 'Amount needed',
      'amountNeededHint': "The amount couldn't be read. Tap to enter it.",
      'amountNeededBeforeSaving': 'Enter the missing amount before saving.',
      // Ko Toe Pwar's entries: correcting one in the full entry form
      'tapEntryToCorrectHint': 'Tap an entry to correct it.',
      'editDetailsButton': 'Edit details',
      'updateReadEntry': 'Update',
      'addToReadEntries': 'Add to list',
      'amountAmbiguousFormat': 'Unclear amount. Use a dot for decimals, e.g. 1,500.50',
      'insightsTemporarilyUnavailable': "Ko Toe Pwar can't do this right now. Please try again later.",
      'goalOverdue': 'Overdue',
      'goalOverdueWasDue': 'Overdue · was due {date}',
      'goalOverdueHint': 'The target date has passed. Extend the date to keep tracking this goal.',
      'goalExtendDate': 'Extend date',
      'deleteAccountPasswordHelper': 'Required to confirm deletion.',
      'planNameFree': 'Free',
      'planNamePlus': 'Plus',
      'planNamePro': 'Pro',
      'planNameLabel': '{plan} plan',
      'planTrialBadge': 'TRIAL',
      'planUsageLeftWeek': '{remaining} of {limit} left this week',
      'planUsageLeftMonth': '{remaining} of {limit} left this month',
      'planLimitReachedTitle': 'You\'ve reached your limit',
      'planCostCapTitle': 'Monthly AI limit reached',
      'planLimitResetsOn': 'It resets on {date}.',
      'planLimitLockedBody': '{feature} isn\'t part of your plan.',
      'planLimitReachedBody': 'You\'ve used all of your {feature}.',
      'planCostCapBody': 'You\'ve reached this month\'s AI limit.',
      'planPaidRequiredBody': 'This feature is only available on the Plus and Pro plans.',
      'planSheetNotNow': 'Not now',
      'planFeature_chat': 'Ko Toe Pwar chat',
      'planFeature_chat_advanced': 'Advanced chat',
      'planFeature_insight_monthly': 'Monthly insight',
      'planFeature_insight_weekly': 'Weekly insights',
      'planFeature_insight_translation': 'Insight translation',
      'planFeature_insight_custom': 'Custom insights',
      'planFeature_entry': 'Receipt, text and voice entry',
      'planFeature_budget_suggestion': 'Ko Toe Pwar budget ideas',
      'planFeature_reports': 'PDF and Excel reports',
      'planFamilyRow': 'Family book',
      'planFamilyJoin': 'Join',
      'planFamilyPeople': 'people',
      'planFamilyNames': '+{n} names',
      'planCurrent': 'Current plan',
      'planTrialActive': '{plan} trial',
      'planTrialEnds': 'Trial ends {date}',
      'planPerWeek': 'per week',
      'planPerMonth': 'per month',
      'planIncluded': 'Included',
      'planNotIncluded': 'Not included',
      'planContactTitle': 'Ready to upgrade?',
      'planDetailsUnavailable': 'Plan details aren\'t available right now.',
      'upgradeRequestButton': 'Upgrade to {plan}',
      'upgradeBuyButton': 'Buy {plan}',
      'upgradeRenewButton': 'Renew {plan}',
      'upgradeRequestIntro': 'We\'ll let the team know you\'d like {plan}. They\'ll be in touch to set it up.',
      'upgradeRequestNoteLabel': 'Note (optional)',
      'upgradeRequestNoteHint': 'Anything you\'d like us to know',
      'upgradeRequestSend': 'Send',
      'upgradeRequestedOn': 'Requested on {date}. We\'ll be in touch.',
      'upgradeRequestFailed': 'Couldn\'t send your request. Please try again.',
      'upgradeRequestNoteTooLong': 'Your note is too long. Please shorten it.',
      'upgradeRequestViberLabel': 'Viber number (optional)',
      'upgradeRequestViberHint': '09 123 456 789',
      'upgradeRequestViberInvalid': 'Enter a Viber number with its country code, like +959123456789 (or 09 123 456 789).',
      'upgradeRequestContactLine': 'We\'ll contact you on Viber. If you leave it empty, we\'ll email you at {email}.',
      'upgradeRequestContactLineNoEmail': 'We\'ll contact you on Viber. If you leave it empty, we\'ll email you at your account email.',
      'upgradeRequestThanks': 'Thanks! We\'ll contact you soon.',
      'upgradeRequestedViber': 'Requested on {date}. We\'ll contact you on Viber at {number}.',
      'upgradeRequestedEmail': 'Requested on {date}. We\'ll contact you by email at {email}.',
      'planPriceRow': 'Price',
      'planPriceFree': 'Free',
      'planPriceMonthly': '{price} / month',
      'planPriceYearlyOr': 'or {price} / year',
      'planPriceSave': 'save {percent}%',
      'upgradeBillingLabel': 'How would you like to pay?',
      'upgradeBillingMonthly': 'Monthly · {price}',
      'upgradeBillingYearly': 'Yearly · {price}',
      'upgradeRequestPriceChanged': 'The price has changed. Please check it and try again.',
      'accountSuspendedTitle': 'Your account is suspended',
      'accountSuspendedBody': 'You can\'t use Toe Pwar with this account right now. Your data is safe and has not been deleted. If you think this is a mistake, please contact us.',
      'accountSuspendedCheckAgain': 'Check again',
      'accountSuspendedStill': 'Your account is still suspended.',
      'accountSuspendedBackToSignIn': 'Back to sign in',
      'ownerContactTitle': 'Contact us directly',
      'acceptedPaymentsTitle': 'We accept',
      'acceptedPaymentsSemantics': 'We accept KPay and WavePay',
      'ownerContactEmail': 'Email',
      'ownerContactViber': 'Viber',
      'ownerContactEmailFailed': 'Couldn\'t open your email app. The address was copied: {email}',
      'ownerContactViberFailed': 'Couldn\'t open Viber. The number was copied: {number}',
      'ownerContactTelegram': 'Telegram',
      'ownerContactFacebook': 'Facebook',
      'ownerContactMessenger': 'Messenger',
      'ownerContactTelegramFailed': 'Couldn\'t open Telegram. The contact was copied: {contact}',
      'ownerContactFacebookFailed': 'Couldn\'t open Facebook. The link was copied: {link}',
      'ownerContactMessengerFailed': 'Couldn\'t open Messenger. The link was copied: {link}',
      'voiceNothingHeard': 'We didn\'t catch anything. Please try again.',
      'voiceRetryHint': 'Your recording was already read, so trying again does not use another entry.',
      'chatModeStandard': 'Standard',
      'chatModeAdvanced': 'Advanced',
      'chatAdvancedUsedUp': 'Advanced is used up until {date}. This answer came from Standard.',
      'chatAdvancedUsedUpNoDate': 'Advanced is used up for now. This answer came from Standard.',
      'insightLangEnglish': 'English',
      'insightLangMyanmar': 'မြန်မာ',
      'insightTabCustom': 'Custom',
      'customInsightNew': 'New custom insight',
      'customInsightLockedTitle': 'Custom insights come with Pro',
      'customInsightLockedBody': 'Pick any dates, ask a question about them, and get a saved report about your own money.',
      'customInsightUpgrade': 'Upgrade to Pro',
      'customRangeLast30Days': 'Last 30 days',
      'customRangeLast3Months': 'Last 3 months',
      'customRangeThisYear': 'This year so far',
      'customRangePick': 'Choose dates',
      'customInstructionLabel': 'What would you like to know? (optional)',
      'customInstructionHint': 'For example: where can I cut spending?',
      'customPresetWhereToSave': 'Where can I save?',
      'customPresetComparePrevious': 'Compare with the previous period',
      'customPresetBiggestChanges': 'Biggest changes',
      'customPresetBudgetsGoals': 'Check my budgets and goals',
      'customInsightCreate': 'Create insight',
      'customInsightCreating': 'Creating your insight. We\'ll let you know when it\'s ready.',
      'customInsightReused': 'You already have this insight, so here is the saved one.',
      'customRangeTooShort': 'Choose at least 7 days.',
      'customRangeTooLong': 'Choose at most 12 months.',
      'customRangeInFuture': 'The dates can\'t be in the future.',
      'customRangeEndBeforeStart': 'The end date is before the start date.',
      'customStatusPending': 'Being created…',
      'customStatusFailed': 'Couldn\'t be created. It wasn\'t counted.',
      'customStatusRefused': 'That isn\'t something I can answer from your finances',
      'customErrorPending': 'Your previous custom insight is still being created.',
      'customErrorAttempts':
          'Too many custom insights could not be created in the last 24 hours. Please try again later.',
      'customErrorAttemptsUntil':
          'Too many custom insights could not be created in the last 24 hours. Please try again after {time}.',
      'customErrorNoData': 'There are no transactions in these dates.',
      'customInsightFullInsight': 'Full insight',
      'customReportIncome': 'Income',
      'customReportSpending': 'Spending',
      'customReportNet': 'Net',
      'customReportVsPrevious': 'vs the previous period',
      'customReportNoPrevious': 'Nothing to compare with',
      'customReportTopSpending': 'Top spending',
      'customReportDeleted': 'This custom insight was deleted.',
      'customInsightDelete': 'Delete',
      'customInsightDeleteConfirm': 'Delete this custom insight?',
      'customInsightEmptyList': 'No custom insights yet.',
      'customInsightLoadMore': 'Load more',
      'insightNextOn': 'Next insight: {date}',
      'weekdayMonday': 'Monday',
      'weekdayTuesday': 'Tuesday',
      'weekdayWednesday': 'Wednesday',
      'weekdayThursday': 'Thursday',
      'weekdayFriday': 'Friday',
      'weekdaySaturday': 'Saturday',
      'weekdaySunday': 'Sunday',

      // UI audit, batch B: text that used to be English-only
      'overShort': 'Over',
      'ofAmount': 'of {amount}',
      'amountOfTotal': '{amount} of {total}',
      'oneDay': '1 day',
      'daysCount': '{n} days',
      'oneDayAgo': '1 day ago',
      'daysAgoCount': '{n} days ago',
      'approachingBudgetBody': 'You\'ve used {percent}% of your budget. Track your spending carefully.',
      'againstCurrentCap': '{amount} against the current cap',
      'netLabel': 'Net',
      'savedLabel': 'Saved',
      'entriesLabel': 'Entries',
      'perDayLabel': 'Per day',
      'daysCoveredLabel': 'Days covered',
      'oneEntry': '1 entry',
      'entriesCount': '{n} entries',
      // Monday first, as DateTime.weekday counts.
      'weekdayInitials': 'M,T,W,T,F,S,S',
      'goalTypeSavings': 'Savings',
      'goalTypeDebtReduction': 'Debt reduction',
      'goalTypeLargePurchase': 'Large purchase',
      'goalTypeSavingsHint': 'Put money aside for later',
      'goalTypeDebtReductionHint': 'Clear something you owe',
      'goalTypeLargePurchaseHint': 'Save towards one thing',
      'continueChatting': 'Continue chatting',
      'askAboutYourFinances': 'Ask me anything about your finances.',
      'heldForGoals': '{amount} held for goals',
      'nothingHeld': 'Nothing held',
      'amountToGo': '{amount} to go',
      'leftAfterThisGoal': '{amount} left after this goal',
      'familyNoLongerMember': "You're no longer in this family, so you're back in your personal book.",
      'askAboutFamily': 'Answers about your family book',
      'familyChatGreeting': "Ask me about your family's money. I answer from the family book, not your personal one.",
      'familySuggestionSpendMonth': 'How much did we spend this month?',
      'familySuggestionSpendOn': 'What did we spend on {name}?',
      'familySuggestionSpendKids': 'What did we spend on the kids?',
      'familyCustomInsightsShared': 'Reports made here are shared with your whole family.',
      'bookPersonal': 'Personal',
      'bookSheetTitle': 'Which book?',
      'bookChipLabel': 'Book: {book}. Tap to switch',
      'familyReadOnlyBanner': "This family is read-only: the owner's plan has ended.",
      'onlyAdminsChangeFamilyBudgets': 'Only admins can change family budgets.',
      'onlyAdminsChangeFamilyGoals': 'Only admins can change family goals.',
      'addMoney': 'Add money',
      'familyTitle': 'Family',
      'familyCreateOrJoin': 'Create or join a family',
      'familyCreateTitle': 'Create a family',
      'familyCreateIntro': "Keep the household's money together in one shared family book. Your personal book stays private.",
      'familyNameLabel': 'Family name',
      'familyCreateButton': 'Create family',
      'familyCreateNeedsPlan': 'Creating a family needs the Plus or Pro plan. Joining one is free.',
      'familyInvitationsTitle': 'Invitations',
      'familyInvitationsPending': '{n} waiting',
      'familyInvitationsNone': 'No invitations right now',
      'familyRoleOwner': 'Owner',
      'familyRoleAdmin': 'Admin',
      'familyRoleMember': 'Member',
      'familyNameOnly': 'Name only',
      'familyFormer': 'Former member',
      'familyYou': 'You',
      'familyMembersSection': 'Members',
      'familyMembersCount': '{n} of {max} members',
      'familyMembersOnly': '{n} members',
      'familyPlaceholdersSection': 'Name-only members',
      'familyPlaceholdersHint': 'People without the app, like young children or grandparents. Entries can be marked as for them.',
      'familyPendingInvitesSection': 'Waiting to join',
      'familyInviteAs': 'Joins as {name}',
      'familyInviteExpires': 'Expires {date}',
      'familyCancelInvite': 'Cancel invitation',
      'familyInviteCancelled': 'Invitation cancelled.',
      'familyFormerSection': 'Former members ({n})',
      'familyActionsSection': 'Manage',
      'familyRename': 'Rename family',
      'familyInviteAction': 'Invite someone',
      'familyAddName': 'Add a name',
      'familyAddNameHint': 'e.g. Ma Ma, Grandma',
      'familyMemberNameLabel': 'Name',
      'familyHandOver': 'Hand over ownership',
      'familyHandOverNone': 'Only another account member can become the owner. Invite someone first.',
      'familyHandOverConfirm': '{name} becomes the owner, and you become an admin.',
      'familyHandOverPlanNote': "The family book runs on the owner's plan. If {name} is on Free, nobody can add or change anything in it until they get Plus or Pro.",
      'familyHandOverDone': '{name} is the owner now.',
      'familyLeave': 'Leave family',
      'familyLeaveConfirm': "The entries you added stay in the family book, and money you moved in stays in the family wallet. Your personal book isn't affected.",
      'familyOwnerLeaveHint': "You're the owner: hand over ownership before you leave.",
      'familyLeft': 'You left the family.',
      'familyDelete': 'Delete family',
      'familyDeleteWarning': "This deletes the family's entries, budgets, goals and members for everyone. Personal books aren't touched, and transfers stay in each person's history.",
      'familyDeleteTypeName': 'Type "{name}" to confirm.',
      'familyDeleted': 'The family was deleted.',
      'familyMakeAdmin': 'Make admin',
      'familyRemoveAdmin': 'Remove as admin',
      'familyRenameMember': 'Rename',
      'familyRemoveMember': 'Remove from family',
      'familyRemoveConfirmTitle': 'Remove {name}?',
      'familyRemoveConfirm': 'Their entries, and anything marked as for them, stay in the family book under their name.',
      'familyInviteIntro': 'Use the email they signed up to Toe Pwar with. The invitation lasts {n} days.',
      'familyInviteThisIs': 'This is…',
      'familyInviteSomeoneNew': 'Someone new',
      'familyInviteLinkHint': 'Already in the family list? Pick their name, and the entries for them become theirs.',
      'familyInviteSend': 'Send',
      'familyInviteSent': 'Invitation sent to {email}.',
      'familyInvitedBy': 'From {name}',
      'familyJoin': 'Join',
      'familyDecline': 'Decline',
      'familyLeaveFirst': "You're already in a family. Leave it before you join another.",
      'familyJoined': 'You joined {name}.',
      'familyDeclined': 'Invitation declined.',
      'familyDeleteAccountNote': "You'll leave your family. The entries you added stay in the family book.",
      'familyDeleteAccountNoteOwner': "You own your family: it passes to the longest-standing admin (or member, if there's no admin). If nobody else is left, the family is deleted.",
      // Family entries and transfers (Task 15)
      'addingToBook': 'Adding to: {book}',
      'forWhomLabel': 'For whom',
      'forWhomTitle': 'Who was it for?',
      'forWhomHint': 'Pick one or more people, or the whole family.',
      'wholeFamily': 'Whole family',
      'familySpending': 'Family spending',
      'familySpendingTotal': 'Spent on the family',
      'familySpendingMore': '▲ {percent}% vs {month}',
      'familySpendingLess': '▼ {percent}% vs {month}',
      'familySpendingSame': 'Same as {month}',
      'familySpendingNoneBefore': 'Nothing in {month}',
      'familySpendingNew': 'New',
      'familySpendingNoneThisMonth': 'No family spending this month.',
      'familySpendingNoneYet': 'No family spending yet. Spending you add in the family book shows here by person.',
      'familySpendingCurrency': 'Currency',
      'familySpendingByCategory': 'By category',
      'familySpendingTrend': 'Last 6 months',
      'familySpendingBiggest': 'Biggest entries',
      'familySpendingSharedWith': 'Shared with {count} others',
      'familySpendingSharedWithOne': 'Shared with 1 other',
      'familySpendingAddedBy': 'Added by {names}',
      'whoWeSpentOn': 'Who we spent on',
      'noFamilySpending': 'No family spending in this period.',
      'addedByName': 'Added by {name}',
      'familyFormerName': '{name} (former)',
      'entryNotYoursReason': 'Only the person who added this entry can change it.',
      'transferTitle': 'Move money',
      'transferToFamily': 'Moved to family wallet',
      'transferFromFamily': 'Taken from family wallet',
      'familyDeletedItems': 'Deleted items',
      'familyDeletedRecent': '{n} in the last 30 days',
      'familyDeletedNone': 'Nothing has been deleted from the family book.',
      'familyDeletedBy': 'Deleted by {name} · {date}',
      'familyDeletedLoadMore': 'Show more',
      'familyDeletedLoadFailed': 'Couldn\'t load the deleted items',
      'familyDeletedEntry': 'Deleted entry',
      'familyDeletedGoal': 'Deleted goal',
      'familyDeletedBudget': 'Deleted budget',
      'familyDeletedMove': 'Undone move',
      'familyDeletedListedNote': 'It will be listed under Deleted items for the family.',
      'transferMoveButton': 'Move money',
      'transferNotIncome': 'Moving money isn\'t income or spending. It only shifts it between accounts.',
      'transferDone': 'Money moved.',
      'undoTransfer': 'Undo move',
      'undoTransferConfirm': 'Both sides are removed, and the money goes back where it came from.',
      'transferUndone': 'Move undone.',
      'transferOnlyMakerUndo': 'Only the person who made this move can undo it.',
      'maintenanceTitle': 'Under maintenance',
      'maintenanceBackBy': 'Back by {time}',
      'maintenanceRetry': 'Retry',
      'maintenanceSignIn': 'Sign in',
      'signupsClosedTitle': 'Sign-ups are closed for now',
      'accountsTitle': 'Accounts',
      'accountsEmpty': 'No accounts yet. Add your cash, wallets or bank accounts to see what each holds.',
      'accountsReloadFailed': 'Could not refresh your accounts. The figures shown may be out of date.',
      'accountAdd': 'Add account',
      'accountEdit': 'Edit account',
      'accountName': 'Account name',
      'accountKind': 'Type',
      'accountKind_cash': 'Cash',
      'accountKind_mobile_wallet': 'Mobile wallet',
      'accountKind_bank': 'Bank',
      'accountKind_other': 'Other',
      'accountOpeningBalance': 'Opening balance',
      'accountArchivedSection': 'Archived ({n})',
      'accountArchivedTag': 'Archived',
      'accountArchive': 'Archive',
      'accountRestore': 'Restore',
      'accountSetBalance': 'Set real balance',
      'accountSetBalanceHint': 'Type what this account really holds now. Toe Pwar records a correction for the difference.',
      'accountRealBalance': 'Real balance',
      'accountBalanceUpdated': 'Balance updated',
      'accountDeleteConfirm': 'Delete this account? Only an account with no entries can be deleted.',
      'accountDeleted': 'Account deleted',
      'accountTotal': 'Total',
      'accountFamilyWallet': 'Family wallet',
      'accountHistoryTitle': '{name} history',
      'accountHistoryEmpty': 'No entries on this account yet',
      'accountBalanceAfter': 'Balance {amount}',
      'accountLoadMore': 'Load more',
      'accountDragToReorder': 'Drag to reorder',
      'accountsYours': 'Your accounts',
      'accountsChangeOrder': 'Change order',
      'accountMoneyIn': 'Money in',
      'accountSpent': 'Spent',
      'accountMovedIn': 'Moved in',
      'accountMovedOut': 'Moved out',
      'accountPaidForFamily': 'Paid for family',
      'accountStartBalance': 'Start balance',
      'accountEndBalance': 'End balance',
      'accountMostSpentOn': 'Most spent on',
      'accountPreviousPeriod': 'Previous period',
      'accountNextPeriod': 'Next period',
      'accountBalanceTrend': 'Balance went from {start} to {end}',
      'accountShareSpoken': '{percent} of your {currency} money',
      'accountPaidFrom': 'Paid from',
      'accountReceivedInto': 'Received into',
      'accountPaidBy': 'Paid by {name}',
      'accountAll': 'All accounts',
      'accountByAccount': 'By account',
      'accountShareOfSpending': '{percent} of spending',
      'accountShareOfIncome': '{percent} of income',
      'accountFilterSpoken': 'Account: {name}',
      'moveFrom': 'From',
      'moveTo': 'To',
      'moveChooseAccount': 'Choose an account',
      'moveMoreThanHeld': '{name} holds {amount}. Move anyway?',
      'moveBetweenMine': 'Between my accounts',
      'moveMoneyHint': 'Between your accounts, or with the family wallet',
      'moveIsPaymentNote': 'This paid a family bill. Delete the bill to take the payment back.',
      'moveNeedsAccounts': 'Add an account first to move money.',
      'voiceMoveChooseAccounts': 'Choose both accounts for each money move, or untick it, before saving.',
      'voiceMoveNeedsTwoAccounts': 'Moving money needs two accounts in the same currency. Untick the move to save the rest.',
      'voiceMoveAccountsLoadFailed': "Couldn't load your accounts.",
      // Names of icon-only buttons, for screen readers and as tooltips.
      'openMenu': 'Open menu',
      'goBack': 'Back',
      'notificationsUnread': 'Notifications, {count} unread',
      'showPassword': 'Show password',
      'hidePassword': 'Hide password',
      'deleteLastDigit': 'Delete the last digit',
      'sendMessage': 'Send',
      'starsOutOfFive': '{count} of 5 stars',
      'editNamed': 'Edit {name}',
      'deleteNamed': 'Delete {name}',
      'previousMonth': 'Previous month',
      'nextMonth': 'Next month',
      'clearDates': 'Clear the dates',
      'removeEndDate': 'Remove the end date',
      'saveThisOne': 'Save this one',
      'removeNamed': 'Remove {name}',
      // Search in the entries list
      'searchEntries': 'Search entries',
      'clearSearch': 'Clear search',
      'searchNoMatch': 'Nothing matches "{text}"',
      'searchNoMatchFiltered': 'The filters above are on too, so they may be hiding it.',
      'entriesLoadFailed': 'Your entries could not be loaded.',
      // Several entries at once, and splitting one
      'addAnotherEntry': 'Add another entry',
      'clearEntry': 'Clear this entry',
      'clearAddedAlert': 'This entry was already in your list. If you clear it, it is not saved.',
      'finishEntryFirst': 'First finish or clear the entry in the form. {problem}',
      'startOver': 'Start over',
      'severalFull': 'You can add up to {n} entries at once.',
      'onePhotoFull': 'Up to {n} payments are read from one photo. If there are more, add another photo for the rest.',
      'severalFromWallet': 'You chose {account}, but several entries at once can only use the Family wallet. To use {account}, save each entry on its own.',
      'notSavedYet': 'Not saved yet',
      'oneStillUnsaved': 'An earlier try had already been saved, so what you changed since then is not saved yet. If you save it now, it is added as another entry. To correct the saved one instead, close this page and open it in the list.',
      'severalStillUnsaved': 'An earlier try had already been saved, so these entries are not saved yet. The ones that may be saved already are marked. Leave out those that are, then save the rest.',
      'severalLookFirst': 'An earlier try had already been saved, so these entries are not saved yet. Some of them may be saved already, also ones that are not marked. If you are not sure, close this page and look in the list first.',
      'rowSentBefore': 'Sent before: it may be saved already.',
      'splitAlreadyDone': 'An earlier try had already divided this entry, so these parts are not saved. Close this page and correct the saved parts in the list.',
      'splitNotYet': 'Splitting is not available yet. Nothing was changed. Please try again later.',
      'rowsToFix': 'Some rows are not complete. Fix what is marked in red.',
      'amountTooManyDecimals': 'Too many decimals for {currency}',
      'split': 'Split',
      'splitHint': 'Divide it over several categories',
      'splitTitle': 'Split entry',
      'splitExplain': 'Each part becomes an entry of its own, with the same date and account.',
      'splitTotal': 'To divide: {amount}',
      'splitLeft': 'Left to divide: {amount}',
      'splitOver': 'Too much by {amount}',
      'splitDone': 'All divided',
      'splitPart': 'Part {n}',
      'splitTakeRest': 'Make this part {amount}',
      'splitAddPart': 'Add a part',
      'splitNeedsTwo': 'A split needs at least two parts.',
      'splitSaveFirst': 'Save your changes first, then split the entry.',
      // Daily reminder
      'dailyReminder': 'Daily reminder',
      'dailyReminderDesc': 'Asks once a day whether you spent anything',
      'dailyReminderTime': 'Reminder time',
      'dailyReminderResetNote': 'Your daily reminder will be turned off.',
      'dailyReminderUnavailable': 'The daily reminder is not available yet.',
      'dailyReminderBlocked': 'Notifications are off for this app on your phone, so the reminder will not come.',
      'dailyReminderOnWeb': 'Here on the web, it shows in your notifications list. It pops up only in the phone app.',
      // Welcome guide
      'welcomeGuide': 'Welcome guide',
      'welcomeGuideHint': 'Go through the first steps again',
      'welcomePage': 'Page {n} of {total}',
      'welcomeSkip': 'Skip',
      'welcomeNext': 'Next',
      'welcomeGoOn': 'Go on without saving',
      'welcomeHelloTitle': 'Welcome to Toe Pwar',
      'welcomeHelloBody':
          'I am Ko Toe Pwar. Write down the money that comes in and what you spend, and I will show you where it goes. Budgets, goals and a family book are here when you want them.',
      'welcomeCurrencyTitle': 'Your main currency',
      'welcomeCurrencyBody': 'Which money do you use most? You can still write down entries in the others.',
      'welcomeAccountsTitle': 'Add your accounts',
      'welcomeAccountsBody': 'Enter what you have now to see your balance.',
      'welcomeAccountsLater': 'You can also do this later in Settings.',
      'welcomeAmountNow': 'Amount now',
      'welcomeAddAccount': 'Add another account',
      'welcomeAccountKind': 'What kind of account?',
      'welcomeTakeOut': 'Take this account out',
      'accountNameNeeded': 'Give this account a name.',
      'accountNameTooLong': 'This name is too long. Give it a shorter one.',
      'accountNameTwice': 'Two accounts are called {name}. Give each its own name.',
      'welcomeReminderTitle': 'A reminder each day?',
      'welcomeReminderBody':
          'Spending is easiest to remember on the same day. I can ask you once a day, at the time you choose.',
      'welcomeReminderNotRead': 'Your reminder could not be loaded.',
      'welcomeReadyTitle': 'All ready!',
      'welcomeReadyBody': 'Add your first entry now, or have a look around first.',
      'welcomeFirstEntry': 'Add my first entry',
      'welcomeGoHome': 'Go to Home',
      // Excel export
      'excelOneRowEach': 'Every entry, one row each',
      'excelSaved': 'Excel file downloaded',
      'excelFailed': 'The Excel file could not be downloaded:',
      'excelNoEntries': 'There are no entries in this period.',
      'excelUnavailable': 'Excel files are not available yet.',
      'noAppToOpenFile': 'There is no app on this phone that opens this file.',
      // Counts, and what could not be read
      'oneCategory': '1 category',
      'categoriesCount': '{n} categories',
      'oneSubCategory': '1 sub-category',
      'subCategoriesCount': '{n} sub-categories',
      'oneMonth': '1 month',
      'monthsCount': '{n} months',
      'repeatStaysAsItIs': 'Only this entry is deleted. Its repeat stays as it is in Repeats.',
      'goalsLoadFailed': 'Your goals could not be loaded.',
    },
    'my': {
      // Home Screen
      'toePwar': 'တိုးပွား',
      'welcomeBack': 'ပြန်လာတာ ကြိုဆိုပါတယ်၊',
      'totalBalance': 'စုစုပေါင်း လက်ကျန်ငွေ',
      'available': 'အသုံးပြုနိုင်သော',
      'allocatedToGoals': 'ရည်မှန်းချက်များသို့ ခွဲဝေထားသော',
      'inflow': 'ဝင်ငွေ',
      'outflow': 'ထွက်ငွေ',
      'aiAssistant': 'ကိုတိုးပွား',
      'getPersonalizedInsights': 'ကိုယ်ပိုင်အခြေအနေအလိုက် အကြံပြုချက်များ ရယူပါ',
      'aiInsights': 'ကိုတိုးပွား၏ သုံးသပ်ချက်များ',
      'viewComprehensiveAnalysis': 'ငွေကြေး ခွဲခြမ်းစိတ်ဖြာမှု အပြည့်အစုံ ကြည့်ရန်',
      'recentTransactions': 'လတ်တလောငွေစာရင်းသွင်းမှုများ',
      'seeMore': 'ကြည့်ရန်',
      'noTransactions': 'ငွေစာရင်းသွင်းမှု မရှိသေးပါ',
      'tapToAddFirst': 'ပထမဆုံး ငွေစာရင်းသွင်းမှုပြုလုပ်ရန် + ခလုတ်ကို နှိပ်ပါ',
      'addTransaction': 'ငွေစာရင်းသွင်းရန်',
      'manualEntry': 'ကိုယ်တိုင် ထည့်ရန်',
      'typeTransactionDetails': 'ငွေစာရင်းအသေးစိတ်ကို ရိုက်ထည့်ပါ',
      'voiceInput': 'အသံဖြင့် ထည့်ရန်',
      'speakYourTransaction': 'သင့်ငွေစာရင်းအချက်အလက်ကို ပြောပါ',
      'scanReceipt': 'ဘောက်ချာ စကင်ဖတ်ရန်',
      'takeUploadPhoto': 'ဘောက်ချာ သို့မဟုတ် ငွေပေးချေမှု စခရင်ရှော့', // needs native review
      'transactionAdded': 'ငွေစာရင်းသွင်းကို အောင်မြင်စွာ ထည့်သွင်းပြီးပါပြီ',
      'transactionUpdated': 'ငွေစာရင်းသွင်းကို အောင်မြင်စွာ ပြင်ဆင်ပြီးပါပြီ',
      'transactionDeleted': 'ငွေစာရင်းသွင်းကို အောင်မြင်စွာ ဖျက်ပြီးပါပြီ',
      'dashboard': 'ဒက်ရှ်ဘုတ်',
      'autoCreated': 'အလိုအလျောက် ဖန်တီးထားသော',
      'viewAllCurrencies':'ငွေကြေးအမျိုးအစားအားလုံးကြည့်ရန်',
      'allCurrencyBalances':'ငွေကြေးအားလုံး၏ လက်ကျန်များ',
      'default':'မူရင်း',

      // Additions for Drawer Navigation
      'drawerWelcome': 'ကြိုဆိုပါတယ်',
      'drawerLogout': 'အကောင့်ထွက်ရန်',
      'dialogCancel': 'ပယ်ဖျက်ရန်',
      'dialogLogoutConfirm': 'အကောင့်ထွက်ရန် သေချာပါသလား?',
      'transactions': 'ငွေစာရင်းများ',
      'goals': 'ရည်မှန်းချက်များ',
      'budgets': 'ဘတ်ဂျက်များ',
      'inflowAnalytics': 'ဝင်ငွေ ခွဲခြမ်းစိတ်ဖြာမှု',
      'outflowAnalytics': 'ထွက်ငွေ ခွဲခြမ်းစိတ်ဖြာမှု',
      'financialReports': 'ငွေကြေး အစီရင်ခံစာများ',
      'settings': 'ဆက်တင်များ',
      'expiresOn': 'သက်တမ်းကုန်ဆုံးမည့်ရက်',

      // Additions for Add Transaction Screen
      'addTransactionTitle': 'ငွေစာရင်းသွင်းရန်',
      'currency': 'ငွေကြေးအမျိုးအစား',
      'convertCurrency': 'ငွေကြေး ပြောင်းလဲရန်',
      'current': 'လက်ရှိ: ',
      'convertTo': 'ပြောင်းလဲမည့် ငွေကြေး: ',
      'exchangeRate': 'ငွေလဲနှုန်း:',
      'convert': 'ပြောင်းလဲရန်',
      'selectTargetCurrency': 'ပြောင်းလဲလိုသည့်ငွေကြေးအမျိုးအစားကိုရွေးပါ',
      'amountLabel': 'ပမာဏ',
      'dateLabel': 'ရက်စွဲ',
      'categoryLabel': 'အမျိုးအစား',
      'selectMainCategoryHint': 'အဓိက အမျိုးအစားကို ရွေးပါ',
      'selectSubCategoryHint': 'အမျိုးအစားခွဲကို ရွေးပါ',
      'descriptionLabel': 'ဖော်ပြချက် (မဖြစ်မနေမဟုတ်)',
      'descriptionHint': 'ဤငွေစာရင်းသွင်းမှုအကြောင်း မှတ်စုထည့်ပါ...',
      'addOutflowButton': 'ထွက်ငွေ ထည့်ရန်',
      'addInflowButton': 'ဝင်ငွေ ထည့်ရန်',
      'validationAmountInvalid': 'မှန်ကန်သော ပမာဏကို ထည့်ပါ',
      'validationAmountPositive': 'ပမာဏသည် 0 ထက်ကြီးရမည်',
      'validationMainCategoryRequired': 'အဓိက အမျိုးအစားကို ရွေးချယ်ပါ',
      'validationSubCategoryRequired': 'အမျိုးအစားခွဲကို ရွေးချယ်ပါ',
      'repeatFrequency': 'ထပ်တလဲလဲ ပြုလုပ်မည့် အကြိမ်ရေ',
      'dayOfMonth': 'လစဉ် ရက်စွဲ',
      'daily': 'နေ့စဉ်',
      'weekly': 'အပတ်စဉ်',
      'monthly': 'လစဉ်',
      'annually': 'နှစ်စဉ်',
      'dailyDes':'နေ့တိုင်း ထပ်တလဲလဲ ပြုလုပ်မည်',
      'weeklyDes': 'ရွေးချယ်ထားသော ရက်သတ္တပတ်၏ နေ့တွင် ထပ်တလဲလဲ ပြုလုပ်မည်',
      'monthlyDes': 'ရွေးချယ်ထားသော လ၏ ရက်စွဲတွင် ထပ်တလဲလဲ ပြုလုပ်မည်',
      'annuallyDes': 'ရွေးချယ်ထားသော နှစ်၏ ရက်စွဲတွင် ထပ်တလဲလဲ ပြုလုပ်မည်',
      'endDate': 'ပြီးဆုံးမည့်ရက် (မဖြစ်မနေမဟုတ်)',
      'next5Occurrences': 'နောက်ထပ် ၅ ကြိမ် ဖြစ်ပေါ်မည့်ရက်များ',
      'enterAmountBeforeConverting': 'မပြောင်းလဲမီ ပမာဏကို ဦးစွာ ထည့်သွင်းပါ',
      'preview': 'အကြိုကြည့်ရှုရန်:',
      'convertCurrencyRequired': 'ပြောင်းလဲမည့် ငွေကြေးကို ရွေးပါ',
      'convertRateRequired': 'ငွေလဲနှုန်းကို ထည့်ပါ',
      'pleaseEnterValidExchangeRate': 'ကျေးဇူးပြု၍ မှန်ကန်သော ငွေလဲနှုန်းကို ထည့်သွင်းပါ',
      'pleaseEnterValidAmount': 'ကျေးဇူးပြု၍ မှန်ကန်သော ပမာဏကို ဦးစွာ ထည့်သွင်းပါ',
      'neverEnds': 'ရပ်တန့်မည့်အချိန်မရှိပါ',

      // Additions for Edit Transaction Screen
      'editTransactionTitle': 'ငွေစာရင်းသွင်းမှု ပြင်ဆင်ရန်',
      'deleteTransactionTitle': 'ငွေစာရင်းသွင်းမှု ဖျက်ရန်',
      'deleteConfirmMessage': 'ဤငွေစာရင်းသွင်းမှုကို ဖျက်ရန် သေချာပါသလား? ဤလုပ်ဆောင်ချက်ကို ပြန်ဖျက်၍ မရပါ',
      'autoCreatedTransactionTitle': 'အလိုအလျောက် ဖန်တီးထားသော ငွေစာရင်းသွင်းမှု',
      'autoCreatedDescriptionRecurring': 'ဤငွေစာရင်းသွင်းမှုသည် အလိုအလျောက် ဖန်တီးထားခြင်း ဖြစ်သည်',
      'autoCreatedDescriptionDisabled': 'ဤငွေစာရင်းသွင်းမှုသည် အလိုအလျောက် ဖန်တီးထားခြင်း ဖြစ်သည် (ယခု ပိတ်ထားသည်)',
      'stopFutureAutoCreation': 'အလိုအလျောက် ဖန်တီးခြင်းကို ရပ်ရန်',
      'viewParentTransaction': 'မူရင်း ငွေစာရင်းသွင်းမှုကို ကြည့်ရန်',
      'stopRecurringDialogTitle': 'ထပ်တလဲလဲ ငွေစာရင်းသွင်းမှုကို ရပ်မလား?',
      'stopRecurringDialogContent': 'ဤအရာက နောင် ငွေစာရင်းသွင်းမှုများ အလိုအလျောက် ဖန်တီးခြင်းကို ရပ်တန့်စေမည်ဖြစ်သည်',
      'stopRecurringDialogInfo': 'လက်ရှိ ငွေစာရင်းသွင်းမှုများကို သက်ရောက်မှုရှိမည် မဟုတ်ပါ',
      'stopRecurringButton': 'ထပ်တလဲလဲ ပြုလုပ်ခြင်းကို ရပ်ရန်',
      'stoppingRecurrence': 'ထပ်တလဲလဲ ပြုလုပ်ခြင်း ရပ်ဆိုင်းနေသည်',
      'pleaseWait': 'ခဏ စောင့်ပါ...',
      'successTitle': 'အောင်မြင်သည်!',
      'successAutoCreationStopped': 'နောင် အလိုအလျောက် ဖန်တီးခြင်းကို ရပ်တန့်ပြီးပါပြီ',
      'errorTitle': 'အမှား',
      'errorLoadParentFailed': 'မူရင်း ငွေစာရင်းသွင်းမှုကို ဖော်ပြရန် မအောင်မြင်ပါ:',
      'updateTransactionButton': 'ငွေစာရင်းသွင်းမှုကို ပြင်ရန်',
      'selectCurrencyT': 'ငွေကြေးအမျိုးအစားကို ရွေးပါ',
      'recurringScheduleStopped': 'ဤငွေစာရင်းသွင်းမှုအတွက် ထပ်တလဲလဲ အချိန်ဇယားကို ရပ်တန့်ပြီးပါပြီ',
      'recurringSettingsStopDes': 'ထပ်တလဲလဲ ဆက်တင်များကို မူရင်း ငွေစာရင်းသွင်းမှုမှ စီမံခန့်ခွဲသည် နောင် အလိုအလျောက် ဖန်တီးခြင်းကို ရပ်ရန် အထက်ပါ ခလုတ်ကို အသုံးပြုပါ',
      'dismiss': 'ပယ်ဖျက်ရန်',

      // Additions for Image Input Screen
      'imageInputTitle': 'ပုံ ထည့်သွင်းခြင်း',
      'planFeatureLockedTitle': 'သင့်အစီအစဉ်တွင် မပါဝင်ပါ',
      'planUpgradeDescImg': 'ဘောက်ချာ သို့မဟုတ် ငွေပေးချေမှု စခရင်ရှော့ကို စကင်ဖတ်ရန် သင့်အစီအစဉ်ကို အဆင့်မြှင့်ပါ', // needs native review
      'upgradeNowButton': 'အဆင့်မြှင့်ပါ',
      'tapToAddImagePlaceholder': 'ဘောက်ချာ သို့မဟုတ် ငွေပေးချေမှု စခရင်ရှော့ ထည့်ရန် နှိပ်ပါ', // needs native review
      'cameraOrGalleryPlaceholder': 'ကင်မရာ သို့မဟုတ် ဓာတ်ပုံပြခန်း',
      'chooseDifferentImageButton': 'အခြားပုံကို ရွေးပါ',
      'analyzingReceipt': 'သင့်ပုံကို ဖတ်နေသည်...', // needs native review
      'extractedTransactionTitle': 'ထုတ်ယူထားသော ငွေစာရင်းသွင်းမှု',
      'dataLabelType': 'အမျိုးအစား',
      'dataLabelAmount': 'ပမာဏ',
      'dataLabelCategory': 'အမျိုးအစား',
      'dataLabelDate': 'ရက်စွဲ',
      'dataLabelDescription': 'ဖော်ပြချက်',
      'aiReasoningLabel': 'ကိုတိုးပွား၏ စဉ်းစားပုံ:',
      'confidenceLabel': 'ယုံကြည်စိတ်ချရမှု:',
      'saveTransactionButton': 'ငွေစာရင်းသွင်းမှု သိမ်းဆည်းရန်',
      'saveEntriesButton': 'စာရင်း {n} ခု သိမ်းဆည်းရန်', // needs native review
      'errorCaptureImage': 'ပုံရိုက်ယူရန် မအောင်မြင်ပါ:',
      'errorPickImage': 'ပုံရွေးရန် မအောင်မြင်ပါ:',
      'chooseImageSourceModalTitle': 'ပုံအရင်းမြစ်ကို ရွေးချယ်ပါ',
      'cameraListTileTitle': 'ကင်မရာ',
      'cameraListTileSubtitle': 'ဘောက်ချာ ဓာတ်ပုံရိုက်ပါ',
      'galleryListTileTitle': 'ဓာတ်ပုံပြခန်း',
      'galleryListTileSubtitle': 'ဘောက်ချာပုံ၊ ငွေပေးချေမှု စခရင်ရှော့ သို့မဟုတ် ငွေပေးချေမှု မှတ်တမ်း', // needs native review

      // Additions for Voice Input Screen
      'voiceInputTitle': 'အသံဖြင့် ထည့်ခြင်း',
      'planUpgradeDescVoice': 'အသံဖြင့် စာရင်းသွင်းရန် သင့်အစီအစဉ်ကို အဆင့်မြှင့်ပါ',
      'recordingStatus': 'အသံသွင်းနေသည်... ရပ်ရန် နှိပ်ပါ',
      'tapToRecordStatus': 'အသံသွင်းခြင်း စတင်ရန် နှိပ်ပါ\nငွေစာရင်းသွင်းမှုများစွာကို ဖော်ပြနိုင်သည်',
      'transcriptionTitle': 'ကူးယူဖော်ပြချက်',
      'errorStartRecording': 'အသံသွင်းခြင်း စတင်ရန် မအောင်မြင်ပါ:',
      'microphoneAccessDenied': 'မိုက်ခရိုဖုန်း အသုံးပြုခွင့်ကို ပိတ်ထားပါသည်။ ဘရောက်ဇာဆက်တင်တွင် ခွင့်ပြုပြီး ထပ်မံကြိုးစားပါ။',
      'errorStopRecording': 'အသံသွင်းခြင်း ရပ်ရန် မအောင်မြင်ပါ:',
      'analyzingTransactions': 'ငွေစာရင်းသွင်းမှုများကို ခွဲခြမ်းစိတ်ဖြာနေသည်...',

      // Additions for Transactions List Screen
      'allTransactionsTitle': 'ငွေစာရင်းသွင်းမှုများ အားလုံး',
      'filtersSectionTitle': 'စစ်ထုတ်မှုများ',
      'transactionTypeFilterLabel': 'ငွေစာရင်းသွင်းမှု အမျိုးအစား:',
      'filterChipAll': 'အားလုံး',
      'dateRangeFilterLabel': 'ရက်စွဲ အပိုင်းအခြား:',
      'selectDateRangeButton': 'ရက်စွဲ အပိုင်းအခြားကို ရွေးပါ',
      'loadingMoreIndicator': 'ထပ်မံ တင်နေသည်...',
      'loadingFigures': 'တင်နေသည်',
      'homeLoadFailed': 'သင်၏ ငွေစာရင်းများကို တင်၍ မရပါ။',
      'emptyStateTitle': 'ငွေစာရင်းသွင်းမှု မတွေ့ရှိပါ',
      'emptyStateSubtitle': 'သင်၏ စစ်ထုတ်မှုများကို ပြင်ဆင်ပါ သို့မဟုတ် ငွေစာရင်းသွင်းမှု ထည့်သွင်းကြည့်ပါ',
      'clearAllFiltersButton': 'စစ်ထုတ်မှုများ အားလုံး ရှင်းလင်းရန်',
      'clearDateFilterTooltip': 'ရက်စွဲ စစ်ထုတ်မှုကို ရှင်းလင်းရန်',
      'addTransactionFabTooltip': 'ငွေစာရင်းသွင်းမှု အသစ် ထည့်ရန်',
      'currencyFilter': 'ငွေကြေးအမျိုးအစား စစ်ထုတ်မှု',

      //Goals screen
      'financialGoals': 'ငွေကြေး ရည်မှန်းချက်များ',
      'goalsSummary': 'ရည်မှန်းချက်များ အကျဉ်းချုပ်',
      'active': 'ဆောင်ရွက်ဆဲ',
      'achieved': 'အောင်မြင်ပြီး',
      'total': 'စုစုပေါင်း',
      'byCurrency': 'ငွေကြေးအမျိုးအစားအလိုက်',
      'availableBalance': 'အသုံးပြုနိုင်သော လက်ကျန်ငွေ',
      'forGoals': 'ရည်မှန်းချက်များအတွက်',
      'availableForGoals': 'ရည်မှန်းချက်များအတွက် ရရှိနိုင်သော',
      'selected': 'ရွေးချယ်ထားသော',
      'goalCreatedSuccessfully': 'ရည်မှန်းချက် အောင်မြင်စွာ ဖန်တီးပြီးပါပြီ',
      'goalDeletedSuccessfully': 'ရည်မှန်းချက် အောင်မြင်စွာ ဖျက်ပြီးပါပြီ',
      'noGoalsYet': 'ရည်မှန်းချက် မရှိသေးပါ',
      'noGoalsToShow': 'ပြသရန် ရည်မှန်းချက် မရှိပါ',
      'goalsFilterHint': 'အခြား စစ်ထုတ်မှု သို့မဟုတ် ငွေကြေးကို ရွေးကြည့်ပါ',
      'createGoalGetStarted': 'စတင်ရန် သင်၏ ပထမဆုံး ငွေကြေး ရည်မှန်းချက်ကို ဖန်တီးပါ!',

      //Add goal screen
      'createNewGoal': 'ရည်မှန်းချက် အသစ် ဖန်တီးရန်',
      'goalName': 'ရည်မှန်းချက် အမည်',
      'goalType': 'ရည်မှန်းချက် အမျိုးအစား',
      'targetAmount': 'ရည်မှန်းချက် ပမာဏ',
      'initialContribution': 'ကနဦး မတည်ငွေ (မဖြစ်မနေမဟုတ်)',
      'targetDate': 'ပြီးစီးရမည့်ရက် (မဖြစ်မနေမဟုတ်)',
      'createGoal': 'ရည်မှန်းချက် ဖန်တီးရန်',
      'failedToCreateGoal': 'ရည်မှန်းချက် ဖန်တီးရန် မအောင်မြင်ပါ',
      'pleaseEnterAGoalName': 'ကျေးဇူးပြု၍ ရည်မှန်းချက် အမည်ကို ထည့်သွင်းပါ',
      'pleaseEnterTargetAmount': 'ကျေးဇူးပြု၍ ရည်မှန်းချက် ပမာဏကို ထည့်သွင်းပါ',
      'pleaseEnterAValidAmount': 'ကျေးဇူးပြု၍ မှန်ကန်သော ပမာဏကို ထည့်သွင်းပါ',
      'insufficientBalance': 'လက်ကျန်ငွေ မလုံလောက်ပါ',
      'selectTargetDate': 'ရည်မှန်းချက် ပြီးစီးရမည့်ရက်ကို ရွေးချယ်ပါ (မဖြစ်မနေမဟုတ်)',
      'egEmergencyFund': 'ဥပမာ၊ အရေးပေါ် ရန်ပုံငွေ',

      // goal detail screen
      'goalInformation': 'ရည်မှန်းချက် အချက်အလက်',
      'goalHistory': 'မှတ်တမ်း', // needs native review
      'goalHistoryTitle': 'ရည်မှန်းချက် မှတ်တမ်း', // needs native review
      'goalEntryStartedWith': 'စတင်ထည့်ငွေ', // needs native review
      'goalEntryCarriedOver': 'မှတ်တမ်းမစမီ လက်ကျန်', // needs native review
      'goalHistoryEmpty': 'ငွေ မထည့်ရသေးပါ', // needs native review
      'goalHistoryShowAll': 'အားလုံးကြည့်ရန် ({n})', // needs native review
      'goalHistoryLoadFailed': 'မှတ်တမ်းကို ဖွင့်၍မရပါ', // needs native review
      'fundsAddedSuccessfully': 'ငွေဖြည့်သွင်းမှု အောင်မြင်ပါသည်',
      'fundsWithdrawnSuccessfully': 'ငွေထုတ်ယူမှု အောင်မြင်ပါသည်',
      'manageFunds': 'ငွေဖြည့်/ငွေထုတ်',
      'currentProgress': 'လက်ရှိ တိုးတက်မှု',
      'currentAmount': 'လက်ရှိ ပမာဏ',
      'remaining': 'ကျန်ရှိသော',
      'targetDateDetail': 'ပြီးစီးရမည့်ရက်',
      'created': 'ဖန်တီးသည့်ရက်',
      'withdraw': 'ထုတ်ယူရန်',
      'add': 'ထည့်ရန်',
      'editGoal': 'ရည်မှန်းချက် ပြင်ဆင်ရန်',
      'enterAGoalName': 'ကျေးဇူးပြု၍ ရည်မှန်းချက် အမည်ကို ထည့်သွင်းပါ',
      'goalUpdatedSuccessfully': 'ရည်မှန်းချက် အောင်မြင်စွာ ပြင်ဆင်ပြီးပါပြီ',
      'failedToUpdateGoal': 'ရည်မှန်းချက် ပြင်ဆင်ရန် မအောင်မြင်ပါ',
      'save': 'သိမ်းဆည်းရန်',
      'deleteGoal': 'ရည်မှန်းချက် ဖျက်ရန်',
      'deleteGoalConfirmation': 'ဤရည်မှန်းချက်ကို ဖျက်ရန် သေချာပါသလား? ခွဲဝေထားသော ငွေများကို သင့်လက်ကျန်ငွေစာရင်းသို့ ပြန်လည်ရောက်ရှိမည်ဖြစ်သည်',
      'delete': 'ဖျက်ရန်',
      'failedToDeleteGoal': 'ရည်မှန်းချက် ဖျက်ရန် မအောင်မြင်ပါ',
      'goalDetails': 'ရည်မှန်းချက် အသေးစိတ်',

      //budgets screen
      'budgetCreatedSuccessfully':'ဘတ်ဂျက် အောင်မြင်စွာ ဖန်တီးပြီးပါပြီ',
      'budgetDeletedSuccessfully': 'ဘတ်ဂျက် အောင်မြင်စွာ ဖျက်ပြီးပါပြီ',
      'budgetSummary': 'ဘတ်ဂျက် အကျဉ်းချုပ်',
      'exceeded': 'ကျော်လွန်သွားသော',
      'allCurrencies': 'ငွေကြေးအမျိုးအစားအားလုံး',
      'createNewBudget': 'ဘတ်ဂျက် အသစ် ဖန်တီးရန်',
      'upcoming': 'မကြာမီလာမည်',
      'exceededCap': 'ကျော်လွန်သွားသော',
      'completed': 'ပြီးစီးသော',
      'activeCap': 'ဆောင်ရွက်ဆဲ',
      'auto': 'အလိုအလျောက်',
      'noBudgetsYet': 'ဘတ်ဂျက် မရှိသေးပါ',
      'noActiveBudgets': 'ဆောင်ရွက်ဆဲ ဘတ်ဂျက် မရှိပါ',
      'noBudgetsInCurrency': 'ဤငွေကြေးဖြင့် ဘတ်ဂျက် မရှိပါ',
      'budgetsFilterHint': '“အားလုံး” သို့မဟုတ် အခြား ငွေကြေးကို ရွေးကြည့်ပါ',
      'createYourFirstBudget': 'သုံးစွဲမှုကို ခြေရာခံရန် သင်၏ ပထမဆုံး ဘတ်ဂျက်ကို ဖန်တီးပါ!',

      //create budget screen
      'categoryAlreadyExists':'ဤအမျိုးအစားသည် ရှိပြီးသားဖြစ်သည်',
      'selectEndDate': 'စိတ်ကြိုက်ကာလအတွက် ပြီးဆုံးမည့်ရက်ကို ရွေးချယ်ပါ',
      'addOneCategoryBudget': 'အနည်းဆုံး အမျိုးအစား ဘတ်ဂျက်တစ်ခုကို ထည့်သွင်းပါ',
      'failedToCreateBudget': 'ဘတ်ဂျက် ဖန်တီးရန် မအောင်မြင်ပါ',
      'createBudget': 'ဘတ်ဂျက် ဖန်တီးရန်',
      'selectCurrency': 'ဤဘတ်ဂျက်အတွက် ငွေကြေးအမျိုးအစားကို ရွေးပါ',
      'pleaseSelectCurrency': 'ကျေးဇူးပြု၍ ငွေကြေးအမျိုးအစားကို ရွေးချယ်ပါ',
      'aiFeatures': 'AI ဝန်ဆောင်မှုများ',
      'getAiPoweredBudgetSuggestions': 'ကိုတိုးပွားထံမှ ဘတ်ဂျက် အကြံပြုချက်များ ရယူပါ',
      'tapToUseAiBudgetSuggestions': 'ကိုတိုးပွားထံမှ ဘတ်ဂျက် အကြံပြုချက်များ ရယူရန် နှိပ်ပါ',
      'context': 'အကြောင်းအရာ (မဖြစ်မနေမဟုတ်)',
      'addContext': 'ကိုတိုးပွား ပိုကောင်းသော ဘတ်ဂျက် ရေးဆွဲနိုင်ရန် အကြောင်းအရာ ထည့်ပါ',
      'generateAiBudget': 'ကိုတိုးပွားထံ ဘတ်ဂျက် တောင်းမည်',
      'aiWillAnalyzeAndSuggestBudgets' : 'ကိုတိုးပွားက သင့်သုံးစွဲမှုကို ခွဲခြမ်းစိတ်ဖြာပြီး အမျိုးအစားအလိုက် ဘတ်ဂျက်များကို အကြံပြုပေးပါမည်',
      'budgetName': 'ဘတ်ဂျက် အမည်',
      'enterBudgetName': 'ကျေးဇူးပြု၍ ဘတ်ဂျက် အမည်ကို ထည့်သွင်းပါ',
      'budgetPeriod': 'ဘတ်ဂျက် ကာလ',
      'week': 'အပတ်',
      'month': 'လ',
      'year': 'နှစ်',
      'custom': 'စိတ်ကြိုက်ကာလ',
      'startDate': 'စတင်မည့်ရက်',
      'endDateNoOp': 'ပြီးဆုံးမည့်ရက်',
      'autoCreateNextBudget':  'နောက်ဘတ်ဂျက်ကိုအလိုအလျောက်ဖန်တီးရန်',
      'automaticallyCreateNewBudget': 'ဤဘတ်ဂျက် ပြီးဆုံးသည့်အခါ ဘတ်ဂျက်အသစ်ကို အလိုအလျောက် ဖန်တီးပါ',
      'enableAutoCreate': 'အလိုအလျောက် ဖန်တီးခြင်း ဖွင့်ရန်',
      'chooseHowToCreateNextBudget': 'နောက်ဘတ်ဂျက်ကို မည်သို့ ဖန်တီးမည်ကို ရွေးချယ်ပါ:',
      'useCurrentCategories': 'လက်ရှိ အမျိုးအစားများကို အသုံးပြုရန်',
      'keepTheSameBudgetAmounts': 'အမျိုးအစားအားလုံးအတွက် တူညီသော ဘတ်ဂျက် ပမာဏများကို ထားရှိရန်',
      'aiOptimizedBudget': 'ကိုတိုးပွား ချိန်ညှိပေးသော ဘတ်ဂျက်',
      'aiAnalyzesSpendingAndSuggestsAmounts': 'ကိုတိုးပွားက သင့်သုံးစွဲမှုကို ကြည့်ပြီး သင့်တော်သော ပမာဏများကို အကြံပြုပေးပါမည်',
      'categoryBudgets': 'အမျိုးအစားအလိုက်ဘတ်ဂျက်များ',
      'noCategoriesAddedYet': 'အမျိုးအစားများ မထည့်သွင်းရသေးပါ',
      'totalBudget': 'စုစုပေါင်း ဘတ်ဂျက်',
      'addCategoryBudget': 'အမျိုးအစားအလိုက် ဘတ်ဂျက် ထည့်ရန်',
      'editCategoryBudget': 'အမျိုးအစား ဘတ်ဂျက် ပြင်ဆင်ရန်',
      'subCategory': 'အမျိုးအစားခွဲ (မဖြစ်မနေမဟုတ်)',
      'allNoFilter': 'အားလုံး',
      'budgetAmount': 'ဘတ်ဂျက် ပမာဏ',
      'enterAmount': 'ကျေးဇူးပြု၍ ပမာဏကို ထည့်သွင်းပါ',
      'notesThisBudget': 'ဤဘတ်ဂျက်နှင့်ပတ်သက်သော မှတ်စုများ',
      'egMonthlyExpenses': 'ဥပမာ၊ လစဉ် အသုံးစရိတ်များ',
      'egTravelingHolidaySeason': 'ဥပမာ၊ "ဒီတစ်ပတ် ခရီးသွားမယ်" သို့မဟုတ် "အားလပ်ရက် ရာသီ"',

      //edit budget screen
      'budgetUpdatedSuccessfully': 'ဘတ်ဂျက် အောင်မြင်စွာ ပြင်ဆင်ပြီးပါပြီ',
      'failedToUpdateBudget': 'ဘတ်ဂျက် ပြင်ဆင်ရန် မအောင်မြင်ပါ',
      'editBudget': 'ဘတ်ဂျက် ပြင်ဆင်ရန်',
      'budgetPeriodC': 'ဘတ်ဂျက် ကာလ (ပြောင်းလဲ၍ မရပါ)',
      'period': 'ကာလ',
      'duration': 'ကြာချိန်',
      'currencyC': 'ငွေကြေးအမျိုးအစား (ပြောင်းလဲ၍ မရပါ)',
      'newTotalBudget': 'စုစုပေါင်း ဘတ်ဂျက် အသစ်',
      'currentTotal': 'လက်ရှိ စုစုပေါင်း',
      'saveChanges': 'အပြောင်းအလဲများကို သိမ်းဆည်းရန်',

      //budget detail screen
      'deleteBudget': 'ဘတ်ဂျက် ဖျက်ရန်',
      'deleteBudgetAlert': 'ဤဘတ်ဂျက်ကို ဖျက်ရန် သေချာပါသလား? ဤလုပ်ဆောင်ချက်ကို ပြန်ပြင်၍ မရပါ',
      'deleted': 'ဖျက်လိုက်ပြီ',
      'failedToDeleteBudget': 'ဘတ်ဂျက် ဖျက်ရန် မအောင်မြင်ပါ',
      'startsIn': 'စတင်ရန် ကျန်ရှိချိန်',
      'ended': 'ပြီးဆုံးသွားပြီ',
      'daysRemaining': 'ကျန်ရှိသော ရက်များ',
      'budgetDetails': 'ဘတ်ဂျက် အသေးစိတ်',
      'budgetWasAutomaticallyCreatedAi': 'ဤဘတ်ဂျက်ကို ကိုတိုးပွားက သင့်သုံးစွဲမှုနှင့် ကိုက်ညီအောင် ချိန်ညှိ၍ အလိုအလျောက် ရေးဆွဲပေးထားခြင်း ဖြစ်ပါသည်',
      'budgetWasAutomaticallyCreatedPrevious': 'ဤဘတ်ဂျက်ကို အရင်ဘတ်ဂျက်မှ အလိုအလျောက် ဖန်တီးထားခြင်း ဖြစ်သည်',
      'autoCreateEnabled': 'အလိုအလျောက် ဖန်တီးခြင်း ဖွင့်ထားသည်',
      'nextBudgetWillBeAiOptimized': 'နောက်ဘတ်ဂျက်ကို သင့်သုံးစွဲမှုအလေ့အထပေါ် မူတည်၍ ကိုတိုးပွားက ချိန်ညှိပေးပါမည်',
      'nextBudgetWillUseSameAmounts': 'နောက်ဘတ်ဂျက်တွင် တူညီသော အမျိုးအစား ပမာဏများကို အသုံးပြုမည်',
      'budgetExceeded': 'ဘတ်ဂျက် ကျော်လွန်သွားသည်',
      'budgetExceededAlert': 'သင်သည် ခွဲဝေထားသော ဘတ်ဂျက်ထက် ပိုမို သုံးစွဲခဲ့သည် ကျော်လွန်သွားသော အမျိုးအစားများတွင် သုံးစွဲမှုကို လျှော့ချရန် စဉ်းစားပါ',
      'oneCategoryOverBadge': 'အမျိုးအစား 1 ခု ကျော်',
      'categoriesOverBadge': 'အမျိုးအစား {n} ခု ကျော်',
      'oneCategoryOverTitle': 'အမျိုးအစားတစ်ခု ကန့်သတ်ပမာဏ ကျော်နေသည်',
      'categoriesOverTitle': 'အမျိုးအစား {n} ခု ကန့်သတ်ပမာဏ ကျော်နေသည်',
      'oneCategoryOverBody': '{names} သည် ကန့်သတ်ပမာဏ ကျော်နေပါသည်။ အခြားအမျိုးအစားမှ ငွေရွှေ့ပါ သို့မဟုတ် ထိုအမျိုးအစားတွင် သုံးစွဲမှု လျှော့ပါ။',
      'categoriesOverBody': '{names} တို့သည် ကန့်သတ်ပမာဏ ကျော်နေပါသည်။ အမျိုးအစားများကြား ငွေရွှေ့ပါ သို့မဟုတ် ထိုအမျိုးအစားများတွင် သုံးစွဲမှု လျှော့ပါ။',
      'overByAmount': '{amount} ကျော်နေသည်',
      'approachingBudgetLimit': 'ဘတ်ဂျက် ကန့်သတ်ချက်သို့ နီးကပ်လာသည်',
      'used': 'အသုံးပြုပြီး',
      'deleting': 'ဖျက်နေသည်',

      //ai budget suggestion screen
      'analysisSummary': 'ခွဲခြမ်းစိတ်ဖြာချက် အကျဉ်းချုပ်',
      'transactionsAnalyzed': 'ခွဲခြမ်းစိတ်ဖြာခဲ့သော ငွေစာရင်းသွင်းမှုများ',
      'analysisPeriod': 'ခွဲခြမ်းစိတ်ဖြာမှု ကာလ',
      'categoriesFound': 'တွေ့ရှိသော အမျိုးအစားများ',
      'avgMonthlyIncome': 'ပျမ်းမျှ လစဉ် ဝင်ငွေ',
      'avgMonthlyExpenses': 'ပျမ်းမျှ လစဉ် အသုံးစရိတ်များ',
      'activeGoals': 'ဆောင်ရွက်ဆဲ ရည်မှန်းချက်များ',
      'goalCountOne': 'ရည်မှန်းချက် 1 ခု',
      'goalCount': 'ရည်မှန်းချက် {count} ခု',
      'close': 'ပိတ်ရန်',
      'aiBudgetSuggestion': 'ကိုတိုးပွား၏ ဘတ်ဂျက် အကြံပြုချက်',
      'budgetIdeasFailed': 'ကိုတိုးပွား၏ ဘတ်ဂျက် အကြံပြုချက်များကို ရယူ၍ မရပါ။ ထပ်ကြိုးစားပါ။',
      'analysisDetails': 'ခွဲခြမ်းစိတ်ဖြာချက် အသေးစိတ်',
      'failedToGenerateSuggestion': 'အကြံပြုချက် ထုတ်လုပ်ရန် မအောင်မြင်ပါ',
      'tryAgain': 'ထပ်ကြိုးစားပါ',
      'dataConfidence': 'ဒေတာ ယုံကြည်စိတ်ချရမှု',
      'highConfidence': 'သင့်ဒေတာအပေါ် အခြေခံ၍ ယုံကြည်စိတ်ချရမှု မြင့်မားသည်',
      'moderateConfidence': 'ယုံကြည်စိတ်ချရမှု အသင့်အတင့် - အချက်အလက် အကန့်အသတ်ရှိနေသည်',
      'lowConfidence': 'ယုံကြည်စိတ်ချရမှု နည်းပါး - အချက်အလက် အလွန်အကန့်အသတ်ရှိနေသည်',
      'yourContext': 'သင့် အကြောင်းအရာ',
      'importantNotes': 'အရေးကြီး မှတ်စုများ',
      'suggestedBudgetPlan': 'အကြံပြုထားသော ဘတ်ဂျက် အစီအစဉ်',
      'name': 'အမည်',
      'aiAnalysis': 'ကိုတိုးပွား၏ ခွဲခြမ်းစိတ်ဖြာချက်',
      'budgetRulesAnalysis': 'သင်၏ ယခင်အသုံးစရိတ်များအပေါ် အခြေခံထားသည်',
      'insightCovers': 'ကာလ: {range}',
      'insightCoversSoFar': 'ကာလ: {range} (ယခုအထိ)',
      'useThisBudget': 'အသုံးပြုရန်',

      //ai chat screen
      'responseStyle': 'တုံ့ပြန်မှု ပုံစံ',
      'chooseAiResponses': 'ကိုတိုးပွား၏ အဖြေများ မည်မျှအသေးစိတ်စေချင်သည်ကို ရွေးချယ်ပါ',
      'thinking': 'စဉ်းစားနေသည်...',
      'financialAdvisor': 'ငွေကြေး အကြံပေး',
      'aiMoneyHelper': 'သင့် AI ငွေကြေး အကူအညီပေးသူ',
      'stopResponse': 'တုံ့ပြန်မှုကို ရပ်ရန်',
      'changeResponseStyle': 'တုံ့ပြန်မှု ပုံစံကို ပြောင်းရန်',
      'clearHistory': 'မှတ်တမ်း ရှင်းလင်းရန်',
      'loadingChatHistory': 'ပြောဆိုမှုမှတ်တမ်းများ ဖော်ပြရန် စောင့်ဆိုင်းနေပါ....',
      'upgradePlan': 'သင့်အစီအစဉ်ကို အဆင့်မြှင့်ပါ',
      'unlockFullCapabilities': 'AI နှင့် ပြောဆိုနိုင်သည့် စွမ်းရည်အပြည့်ကို ရယူပါ',
      'upgrade': 'အဆင့်မြှင့်ရန်',
      'helloAi': 'မင်္ဂလာပါ! ကျွန်တော် ကိုတိုးပွားပါ၊ သင့်ငွေကြေး အကူအညီပေးသူပါ။',
      'mascotChecking': 'သင့်စာရင်းတွေကို ကြည့်နေပါတယ်…', // needs native review
      'mascotFindingChat': 'အရင်ပြောထားတာတွေကို ရှာနေပါတယ်…', // needs native review
      'mascotReadingPhoto': 'သင့်ပုံကို ဖတ်နေပါတယ်…', // needs native review
      'mascotCheckBeforeSaving': 'မသိမ်းခင် အားလုံးကို စစ်ကြည့်နိုင်ပါတယ်။', // needs native review
      'mascotReadOne': 'ပြီးပါပြီ! မသိမ်းခင် စစ်ကြည့်ပေးပါ။', // needs native review
      'mascotReadMany': 'ပြီးပါပြီ! စာရင်း {n} ခု တွေ့ပါတယ်။ မသိမ်းခင် စစ်ကြည့်ပေးပါ။', // needs native review
      'mascotListening': 'နားထောင်နေပါတယ်…', // needs native review
      'mascotWritingDown': 'ချရေးနေပါတယ်…', // needs native review
      'mascotBudgetWorking': 'သင်နဲ့ ကိုက်ညီမယ့် ဘတ်ဂျက်ကို တွက်နေပါတယ်…', // needs native review
      'mascotBudgetLookingOne': 'ပြီးခဲ့တဲ့ 1 လက {currency} သုံးငွေကို ကြည့်နေပါတယ်', // needs native review
      'mascotBudgetLookingMany': 'ပြီးခဲ့တဲ့ {n} လက {currency} သုံးငွေကို ကြည့်နေပါတယ်', // needs native review
      'mascotBudgetIdea': 'စိတ်ကူးရပြီ! သင့်အတွက် ဘတ်ဂျက်ပါ။', // needs native review
      'mascotBudgetFailed': 'တောင်းပန်ပါတယ်၊ ဘတ်ဂျက် အကြံပြုချက် မရလိုက်ပါဘူး', // needs native review
      'mascotWeekWorking': 'သင့်ရဲ့ အပတ်စဉ် စာရင်းကို ကြည့်နေပါတယ်…', // needs native review
      'mascotMonthWorking': 'သင့်ရဲ့ လစဉ် စာရင်းကို ကြည့်နေပါတယ်…', // needs native review
      'mascotInsightsReady': 'သင့်သုံးသပ်ချက်တွေ ရပါပြီ! တွေ့ထားတာတွေ ဒီမှာပါ။', // needs native review
      'mascotNoInsightsTitle': 'သင့်အတွက် သုံးသပ်ချက် မရှိသေးပါဘူး', // needs native review
      'mascotNoInsightsBody': 'စာရင်းနဲ့ ရည်မှန်းချက်တွေ ထည့်ပေးပါ၊ ပြောပြစရာ ရှိလာပါလိမ့်မယ်။', // needs native review
      'mascotReportWriting': 'သင့်အစီရင်ခံစာကို ရေးနေပါတယ်…', // needs native review
      'mascotReportLeave': 'ဒီစာမျက်နှာက ထွက်လို့ရပါတယ်။ ကျွန်တော် ဆက်ရေးနေပါမယ်။', // needs native review
      'mascotReportReady': 'သင့်အစီရင်ခံစာ ရပါပြီ! တွေ့ထားတာတွေ ဒီမှာပါ။', // needs native review
      'mascotOffline': 'အင်တာနက် ချိတ်လို့ မရပါဘူး', // needs native review
      'mascotGoalDone': 'အောင်မြင်သွားပါပြီ!', // needs native review
      'aiChatDes': 'သင့်သုံးစွဲမှုကို ခွဲခြမ်းစိတ်ဖြာခြင်း၊ ထိုးထွင်းသိမြင်မှုများ ပေးခြင်းနှင့် သင့်ငွေကြေးဆိုင်ရာ မေးခွန်းများကို ဖြေကြားခြင်းတို့ဖြင့် ကျွန်ုပ် ကူညီနိုင်ပါသည်',
      'tryAskingMeSomething': 'ဤကဲ့သို့ မေးကြည့်ပါ:',
      'aiIsTyping': 'ကိုတိုးပွား စဉ်းစားနေသည်…',
      'aiIsResponding': 'ကိုတိုးပွား စဉ်းစားနေသည်…',
      'askAboutFinances': 'သင့်ငွေကြေးအကြောင်း မေးပါ...',
      'clearChatHistory': 'စကားပြော မှတ်တမ်း ရှင်းလင်းရန်',
      'clearChatHistoryAlert': 'စကားပြော မှတ်တမ်း အားလုံးကို ရှင်းလင်းရန် သေချာပါသလား? ဤလုပ်ဆောင်ချက်ကို ပြန်ပြင်၍ မရပါ',
      'clear': 'ရှင်းလင်းရန်',
      'generatingInsights': 'အချက်အလက်များကို သုံးသပ်နေသည်...',
      'insightsRegeneratedSuccessfully': 'သုံးသပ်ချက်အသစ်များ ရယူပြီးပါပြီ',
      'failedToRegenerateInsights': 'သုံးသပ်ချက်အသစ်ရယူရန် အဆင်မပြေပါ',
      'deepSpendingAnalysis': 'အသုံးစရိတ်များကို အသေးစိတ် ခွဲခြမ်းစိတ်ဖြာချက်',
      'personalizedRecommendations': 'သင့်အတွက် အကြံပြုချက်များ',
      'financialHealthScore': 'ငွေကြေးဆိုင်ရာ ကျန်းမာမှု အခြေအနေ',
      'savingsOpportunities': 'ငွေပိုစုနိုင်မည့် အခွင့်အလမ်းများ',
      'budgetOptimizationTips': 'ဘတ်ဂျက်ကို အကောင်းဆုံးဖြစ်အောင် လုပ်ဆောင်ရန် အကြံပြုချက်များ',
      'analyzingYourFinancialData': 'သင့်ငွေကြေး ဒေတာကို ခွဲခြမ်းစိတ်ဖြာနေသည်...',
      'thisMayTakeFewSeconds': '၎င်းသည် စက္ကန့်အနည်းငယ် ကြာနိုင်သည်',
      'failedToLoadInsights': 'သုံးသပ်ချက်များ ဖော်ပြ၍ မရပါ',
      'noInsightsAvailable': 'သုံးသပ်ချက်များ မရရှိနိုင်ပါ',
      'addTransactionsGoalsToGenerateInsights': 'သုံးသပ်ချက်များ ပြုလုပ်ရန် ငွေစာရင်းသွင်းမှုများနှင့် ရည်မှန်းချက်များကို ထည့်ပါ',
      'aiGeneratedInsights': 'ကိုတိုးပွား၏ သုံးသပ်ချက်များ',
      'normal': 'ပုံမှန်',
      'concise': 'ကျစ်လျစ်သော',
      'detailed': 'အသေးစိတ်',
      'balancedResponses': 'မျှတသော တုံ့ပြန်မှုများ',
      'briefDirect': 'အတိုချုပ်နှင့် တိုက်ရိုက်',
      'thoroughExplanations': 'ပြည့်စုံသော ရှင်းလင်းချက်များ',

      //notification screen
      'notifications': 'အကြောင်းကြားချက်များ',
      'markedAsRead': 'အကြောင်းကြားချက်များ အားလုံးကို ဖတ်ပြီးဟု အမှတ်အသားပြုပြီးပါပြီ',
      'markAllRead': 'ဖတ်ပြီးဟုအမှတ်အသားပြုရန်',
      'notificationDeleted': 'အကြောင်းကြားချက် ဖျက်လိုက်ပြီ',
      'undo': 'ပြန်ဖျက်ရန်',
      'noNotificationsYet': 'အကြောင်းကြားချက် မရှိသေးပါ',
      'notifyGoalsProgress': 'သင်၏ ငွေကြေးဆိုင်ရာ ရည်မှန်းချက် တိုးတက်မှုအခြေအနေများကို ကျွန်ုပ်တို့ အသိပေးသွားပါမည်',

      //reports screen
      'selectStartEndDates': 'ကျေးဇူးပြု၍ စတင်မည့်ရက်နှင့် ပြီးဆုံးမည့်ရက် နှစ်ခုလုံးကို ရွေးချယ်ပါ',
      'reportDownloadedSuccessfully': 'အစီရင်ခံစာ အောင်မြင်စွာ ဒေါင်းလုဒ်လုပ်ပြီးပါပြီ',
      'open': 'ဖွင့်ရန်',
      'currencyR': 'ငွေကြေး:',
      'generatingReport': 'အစီရင်ခံစာ ထုတ်လုပ်နေသည်...',
      'selectDatesToGenerateReport': 'အစီရင်ခံစာ ထုတ်လုပ်ရန် ရက်စွဲနှစ်ခုလုံးကို ရွေးချယ်ပါ',
      'select': 'ရွေးချယ်ရန်',
      'reportPeriod': 'အစီရင်ခံစာ ကာလ',
      'netBalance': 'အသားတင် လက်ကျန်ငွေ',
      'income': 'ဝင်ငွေ',
      'expenses': 'အသုံးစရိတ်များ',
      'goalsAllocated': 'ရည်မှန်းချက်များသို့ ခွဲဝေထားသော',
      'dailyAverages': 'နေ့စဉ် ပျမ်းမျှ',
      'averageDailyIncome': 'ပျမ်းမျှ နေ့စဉ် ဝင်ငွေ',
      'averageDailyExpenses': 'ပျမ်းမျှ နေ့စဉ် အသုံးစရိတ်',
      'incomeByCategory': 'အမျိုးအစားအလိုက် ဝင်ငွေ',
      'expensesByCategory': 'အမျိုးအစားအလိုက် အသုံးစရိတ်',
      'goalsProgress': 'ရည်မှန်းချက်များ တိုးတက်မှု',
      'multiCurrencyReport': 'ငွေကြေးမျိုးစုံ အစီရင်ခံစာ',
      'overview': 'ခြုံငုံကြည့်ရှုမှု',
      'totalTransactions': 'စုစုပေါင်း ငွေစာရင်းသွင်းမှုများ',
      'oneCurrency': 'ငွေကြေး 1 မျိုး', // needs native review
      'currenciesCount': 'ငွေကြေး {n} မျိုး', // needs native review
      'allGoals': 'ရည်မှန်းချက်များ အားလုံး',
      'avgDailyIncome': 'ပျမ်းမျှ နေ့စဉ် ဝင်ငွေ',
      'avgDailyExpenses': 'ပျမ်းမျှ နေ့စဉ် အသုံးစရိတ်',
      'viewCategories': 'အမျိုးအစားများ ကြည့်ရန်',
      'topIncomeCategories': 'ထိပ်တန်း ဝင်ငွေ အမျိုးအစားများ',
      'topExpenseCategories': 'ထိပ်တန်း အသုံးစရိတ် အမျိုးအစားများ',
      'account': 'အကောင့်',
      'editProfile': 'ပရိုဖိုင် ပြင်ဆင်ရန်',
      'updateYourName': 'သင့်အမည်ကို ပြင်ပါ',
      'profileUpdatedSuccessfully': 'ပရိုဖိုင် အောင်မြင်စွာ ပြင်ပြီးပါပြီ',
      'changePassword': 'စကားဝှက် ပြောင်းရန်',
      'updateYourPassword': 'သင့်စကားဝှက်ကို ပြင်ပါ',
      'passwordChangedSuccessfully': 'စကားဝှက် အောင်မြင်စွာ ပြောင်းပြီးပါပြီ',
      'language': 'ဘာသာစကား',
      'changeAppLanguage': 'အက်ပ် ဘာသာစကား ပြောင်းရန်',
      'changeDefaultCurrency': 'မူရင်း ငွေကြေးအမျိုးအစား ပြောင်းရန်',
      'appearance': 'အသွင်အပြင်',
      'theme': 'အပြင်အဆင်',
      'themeSystem': 'စနစ်အလိုက်',
      'themeLight': 'အလင်း',
      'themeDark': 'အမှောင်',
      'themeSystemDesc': 'စက်ပစ္စည်း ဆက်တင်နှင့် ကိုက်ညီအောင်',
      'themeLightDesc': 'အလင်းအပြင်အဆင် အမြဲသုံးရန်',
      'themeDarkDesc': 'အမှောင်အပြင်အဆင် အမြဲသုံးရန်',
      'notificationSettings': 'အကြောင်းကြားချက် ဆက်တင်များ',
      'manageNotificationPreferences': 'အကြောင်းကြားချက် စိတ်ကြိုက်ရွေးချယ်မှုများကို စီမံခန့်ခွဲရန်',
      'subscription': 'အစီအစဉ်များ',
      'manageSubscription': 'အစီအစဉ်ကို စီမံရန်',
      'viewManageSubscription': 'သင့်အစီအစဉ်နှင့် ပါဝင်မှုများကို ကြည့်ရန်',
      'unlockMoreWithPlans': 'Plus သို့မဟုတ် Pro ဖြင့် AI ကို ပိုမိုအသုံးပြုပါ',
      'about': 'အကြောင်း',
      'aboutToePwar': 'တိုးပွား အကြောင်း',

      //notification settings screen
      'notificationsEnabled': 'အကြောင်းကြားချက်များ ဖွင့်ထားသည်! 🔔',
      'changeNotificationSettingsDes': 'အကြောင်းကြားချက် ဆက်တင်များကို ပြောင်းရန်၊ ကျေးဇူးပြု၍ ဆက်တင်များသို့ သွားပါ',
      'openSettings': 'ဆက်တင်များ ဖွင့်ရန်',
      'testNotification': 'စမ်းသပ် အကြောင်းကြားချက် 🎉',
      'testNotificationDes': '၎င်းသည် တိုးပွားမှ စမ်းသပ် အကြောင်းကြားချက် ဖြစ်ပါသည်!',
      'testNotificationMsg': 'စမ်းသပ် အကြောင်းကြားချက် ပေးပို့ပြီးပါပြီ! သင့်အကြောင်းကြားချက်များကို စစ်ဆေးပါ',
      'resetToDefaults': 'မူလသတ်မှတ်ချက်အတိုင်း ပြန်လည်ထားရှိမလား?',
      'enableAllNotificationTypes': '၎င်းသည် အကြောင်းကြားချက် အမျိုးအစားများ အားလုံးကို ဖွင့်ပေးမည်ဖြစ်သည် သေချာပါသလား?',
      'notificationPreferencesReset': 'အကြောင်းကြားချက် စိတ်ကြိုက်ရွေးချယ်မှုများကို မူလသတ်မှတ်ချက်အတိုင်း ပြန်လည်သတ်မှတ်ပြီးပါပြီ',
      'failedToResetPreferences': 'စိတ်ကြိုက်ရွေးချယ်မှုများကို ပြန်လည်သတ်မှတ်ရန် မအောင်မြင်ပါ',
      'reset': 'ပြန်လည်သတ်မှတ်ရန်',
      'resetToDefaultsWQ': 'မူလသတ်မှတ်ချက်အတိုင်း ပြန်လည်ထားရှိရန်',
      'pushNotifications': 'အကြောင်းကြားချက်များ',
      'receiveUpdatesAboutFinances': 'သင့်ငွေကြေးအကြောင်း အပ်ဒိတ်များကို လက်ခံရယူပါ',
      'sendTestNotification': 'စမ်းသပ် အကြောင်းကြားချက် ပေးပို့ရန်',
      'customizeNotificationsReceive': 'သင်လက်ခံလိုသော အကြောင်းကြားချက်များကို စိတ်ကြိုက်ပြုပြင်ပါ',
      'notificationTypes': 'အကြောင်းကြားချက် အမျိုးအစားများ',
      'progressUpdates': 'တိုးတက်မှု အပ်ဒိတ်များ',
      'notifiedMilestones': '၂၅%၊ ၅၀% နှင့် ၇၅% ရောက်ရှိချိန်များတွင် အသိပေးပါမည်',
      'milestoneReached': 'အောင်မြင်မှု တစ်ဆင့် ရရှိပါပြီ',
      'milestoneAmounts': 'Ks1,000,000 စုဆောင်းမိတိုင်း၊ အခြားငွေကြေးများတွင် 1,000 စုဆောင်းမိတိုင်း',
      'deadlineApproaching': 'နောက်ဆုံးရက် နီးလာသည်',
      'reminders': '၁၄၊ ၇၊ နှင့် ၃ ရက်အလိုတွင် သတိပေးချက်များ',
      'goalAchieved': 'ရည်မှန်းချက် အောင်မြင်ပြီ',
      'celebrate': 'သင်၏ ရည်မှန်းချက်ရောက်ရှိချိန်တွင် အတူတူ အောင်ပွဲခံလိုက်ပါ',
      'budgetStarted': 'ဘတ်ဂျက် စတင်ပြီ',
      'whenNewBudgetBegins': 'ဘတ်ဂျက်ကာလ အသစ် စတင်သည့်အခါ',
      'periodEndingSoon': 'ကာလ မကြာမီ ပြီးဆုံးတော့မည်',
      'reminderBudgets': 'ကာလ မကုန်ဆုံးမီ ၃ ရက်အလိုတွင် သတိပေးချက်',
      'budgetThreshold': 'ဘတ်ဂျက် ကန့်သတ်ချက်',
      'alertBudget': 'ဘတ်ဂျက်၏ ၈၀% သုံးစွဲသည့်အခါ အသိပေးပါ',
      'whenOverBudgetLimit': 'ဘတ်ဂျက် ကန့်သတ်ချက်ထက် ကျော်လွန်သွားသည့်အခါ',
      'autoCreatedBudget': 'အလိုအလျောက် ဖန်တီးထားသော ဘတ်ဂျက်',
      'budgetCreatedAutomatically': 'ဘတ်ဂျက်အသစ် အလိုအလျောက် ဖန်တီးပြီးပါပြီ',
      'budgetNowActive': 'ဘတ်ဂျက် စတင်အသက်ဝင်ပါပြီ',
      'whenBudgetBecomesActive': 'နောက်ထပ် ဘတ်ဂျက် စတင်အသက်ဝင်သည့်အခါ',
      'largeTransaction': 'ကြီးမားသော ငွေစာရင်းသွင်းမှု',
      'alertsLargeExpenses': 'ပုံမှန်မဟုတ်ဘဲ ကြီးမားသော အသုံးစရိတ်များအတွက် အကြောင်းကြားချက်များ',
      'unusualSpending': 'ပုံမှန်မဟုတ်သော သုံးစွဲမှု',
      'whenSpendingPatternsChange': 'သုံးစွဲမှု ပုံစံများ ပြောင်းလဲသည့်အခါ',
      'paymentReminders': 'ငွေပေးချေမှုအတွက် သတိပေးချက်များ',
      'upcomingPayments': 'လာမည့် ထပ်တလဲလဲ ပေးချေမှုများ',
      'recurringCreated': 'ထပ်တလဲလဲ ဖန်တီးပြီး',
      'recurringEnded': 'ထပ်တလဲလဲ ပြီးဆုံးပြီ',
      'whenRecurringEnds': 'ထပ်တလဲလဲ စီးရီး ပြီးဆုံးသည့်အခါ',
      'recurringDisabled': 'ထပ်တလဲလဲ ပိတ်ထားသည်',
      'whenRecurrenceDisabled': 'ထပ်တလဲလဲ ပြုလုပ်ခြင်း ပိတ်ထားသည့်အခါ',
      'whenRecurringTransactionsCreated': 'ထပ်တလဲလဲ ငွေစာရင်းသွင်းမှုများ ဖန်တီးသည့်အခါ',
      'weeklyInsights': 'အပတ်စဉ် ဘဏ္ဍာရေးသုံးသပ်ချက်များ',
      'whenWeeklyInsightsReady': 'တနင်္ဂနွေနေ့တိုင်း သင့်အပတ်စဉ် ဘဏ္ဍာရေးသုံးသပ်ချက်များ ထုတ်ပြီးသောအခါ အသိပေးချက်ရယူပါ',

      //edit profile screen
      'failedUpdateProfile': 'ပရိုဖိုင် ပြုပြင်ရန် မအောင်မြင်ပါ',
      'discardChanges': 'အပြောင်းအလဲများကို ပယ်ဖျက်မလား?',
      'discardChangesAlert': 'သင့်တွင် မသိမ်းဆည်းရသေးသော အပြောင်းအလဲများ ရှိသည် ၎င်းတို့ကို ပယ်ဖျက်ရန် သေချာပါသလား?',
      'keepEditing': 'ဆက်လက် ပြင်ဆင်ရန်',
      'discard': 'ပယ်ဖျက်ရန်',
      'tapIconChangeAvatar': 'ပရိုဖိုင်ပုံ ပြောင်းရန် အိုင်ကွန်ကို နှိပ်ပါ',
      'fullName': 'အမည် အပြည့်အစုံ',
      'enterFullName': 'သင့်အမည် အပြည့်အစုံကို ထည့်ပါ',
      'pleaseEnterName': 'ကျေးဇူးပြု၍ သင့်အမည်ကို ထည့်ပါ',
      'nameTwoCharacters': 'အမည်သည် အနည်းဆုံး စာလုံး ၂ လုံး ရှိရမည်',
      'emailAddress': 'အီးမေးလ် လိပ်စာ',
      'emailCannotChanged':  'အီးမေးလ်ကို ပြောင်းလဲ၍ မရပါ',
      'haveUnsavedChanges': 'သင့်တွင် မသိမ်းဆည်းရသေးသော အပြောင်းအလဲများ ရှိသည်',
      'dangerZone': 'အန္တရာယ်ရှိဇုန်',
      'dangerZoneDes': 'သင့်အကောင့်ကို ဖျက်လိုက်ပါက သင်၏ ငွေလွှဲမှတ်တမ်းများ၊ ရည်မှန်းချက်များ၊ ဘတ်ဂျက်များနှင့် သုံးသပ်ချက်များ အပါအဝင် ဒေတာအားလုံးကို အပြီးတိုင် ဖယ်ရှားသွားမည်ဖြစ်သည်။ ဤလုပ်ဆောင်ချက်ကို ပြန်လည်ပြင်ဆင်၍ မရနိုင်ပါ',
      'deleteAccount': 'အကောင့်ဖျက်ပါ',
      'deleteAccountQ': 'အကောင့်ကို ဖျက်မလား?',
      'willPermanentlyDelete': 'ဤလုပ်ဆောင်ချက်သည် အောက်ပါတို့ကို အပြီးတိုင် ဖျက်ပစ်မည်ဖြစ်သည်-',
      'allYourTransactions': 'သင်၏ ငွေလွှဲမှတ်တမ်းများ အားလုံး',
      'allYourFinancialGoals': 'သင်၏ ဘဏ္ဍာရေးဆိုင်ရာ ရည်မှန်းချက်များ အားလုံး',
      'allYourBudgets': 'သင်၏ ဘတ်ဂျက်များ အားလုံး',
      'allYourAiInsights': 'သင်၏ AI သုံးသပ်ချက်များ အားလုံး',
      'allYourChatHistory': 'သင်၏ Chat မှတ်တမ်းများ အားလုံး',
      'yourAccountInformation': 'သင်၏ အကောင့် အချက်အလက်များ',
      'actionCannotBeUndone': 'ဤလုပ်ဆောင်ချက်ကို ပြန်လည်ပြင်ဆင်၍ မရနိုင်ပါ',


      //currency settings screen
      'currencySettings': 'ငွေကြေး ဆက်တင်များ',
      'selectDefaultCurrency': 'မူရင်း ငွေကြေးအမျိုးအစားကို ရွေးချယ်ပါ',
      'preferredCurrency': 'သင်နှစ်သက်သော ငွေကြေးအမျိုးအစားကို ရွေးချယ်ပါ',
      'eachCurrencyOwnBalance': 'မည်သည့် ငွေကြေးအမျိုးအစားဖြင့်မဆို ငွေစာရင်းသွင်းမှုများ ထည့်နိုင်ပါသည် ငွေကြေးတစ်ခုစီတွင် ၎င်း၏ကိုယ်ပိုင် ငွေစာရင်း ရှိသည်',

      //change password screen
      'passwordSixCharacters': 'စကားဝှက်သည် အနည်းဆုံး စာလုံး ၆ လုံး ရှိရမည်',
      'currentPassword': 'လက်ရှိ စကားဝှက်',
      'enterCurrentPassword': 'သင့်လက်ရှိ စကားဝှက်ကို ထည့်ပါ',
      'pleaseEnterCurrentPassword': 'ကျေးဇူးပြု၍ သင့်လက်ရှိ စကားဝှက်ကို ထည့်ပါ',
      'newPassword': 'စကားဝှက် အသစ်',
      'enterNewPassword': 'သင့်စကားဝှက် အသစ်ကို ထည့်ပါ',
      'pleaseEnterNewPassword': 'ကျေးဇူးပြု၍ စကားဝှက် အသစ်ကို ထည့်ပါ',
      'newPasswordDifferentCurrentPassword': 'စကားဝှက် အသစ်သည် လက်ရှိ စကားဝှက်နှင့် မတူညီရ',
      'confirmNewPassword': 'စကားဝှက် အသစ်ကို အတည်ပြုရန်',
      'confirmYourNewPassword': 'သင့်စကားဝှက် အသစ်ကို အတည်ပြုပါ',
      'pleaseConfirmNewPassword': 'ကျေးဇူးပြု၍ စကားဝှက် အသစ်ကို အတည်ပြုပါ',
      'passwordsNotMatch': 'စကားဝှက်များ မတူညီပါ',

      //outflow analytics screen
      'yearly': 'နှစ်စဉ်',
      'totalSpending': 'စုစုပေါင်း သုံးစွဲမှု',
      'spendingByCategory': 'အမျိုးအစားအလိုက် သုံးစွဲမှု',
      'noDataAvailable': 'ဒေတာ မရရှိနိုင်ပါ',
      'addTransactionsSeeSpendingAnalytics': 'သင်၏ သုံးစွဲမှု ခွဲခြမ်းစိတ်ဖြာချက်ကို ကြည့်ရန် ငွေစာရင်းသွင်းမှုအချို့ကို ထည့်ပါ',
      'byDayOfWeek': 'ရက်သတ္တပတ်၏ နေ့အလိုက်',
      'byMonth': 'လအလိုက်',
      'byYear': 'နှစ်အလိုက်',
      'customPeriod': 'စိတ်ကြိုက်ကာလ',
      'spendingDayOfWeek': 'ရက်သတ္တပတ်၏ နေ့အလိုက် သုံးစွဲမှု',
      'spendingMonth': 'လအလိုက် သုံးစွဲမှု',
      'spendingYear': 'နှစ်အလိုက် သုံးစွဲမှု',
      'spendingOverTime': 'အချိန်ကြာလာသည်နှင့်အမျှ သုံးစွဲမှု',

      //inflow analytics screen
      'totalIncome': 'စုစုပေါင်း ဝင်ငွေ',
      'addIncomeSeeAnalytics': 'သင်၏ ခွဲခြမ်းစိတ်ဖြာချက်ကို ကြည့်ရန် ဝင်ငွေ ငွေစာရင်းသွင်းမှုအချို့ကို ထည့်ပါ',
      'incomeDayOfWeek': 'ရက်သတ္တပတ်၏ နေ့အလိုက် ဝင်ငွေ',
      'incomeByMonth': 'လအလိုက် ဝင်ငွေ',
      'incomeByYear': 'နှစ်အလိုက် ဝင်ငွေ',
      'incomeOverTime': 'အချိန်ကြာလာသည်နှင့်အမျှ ဝင်ငွေ',

      //subscription screen
      'getStarted': 'စတင်ရန်',
      'yourPlanTitle': 'သင့်အစီအစဉ်',
      'planActive': '{plan} အစီအစဉ် အသုံးပြုနေသည်',
      'comparePlans': 'အစီအစဉ်များ နှိုင်းယှဉ်ကြည့်ရန်',
      'aiBudgetSuggestions': 'ကိုတိုးပွား၏ ဘတ်ဂျက် အကြံပြုချက်များ',
      'aiBudgetSuggestionsDes': 'သင့်သုံးစွဲမှု ပုံစံများအပေါ် အခြေခံ၍ စမတ်ကျသော ဘတ်ဂျက် အကြံပြုချက်များကို ရယူပါ',
      'voiceInputDes': 'အသံဖြင့် ပြောရုံဖြင့် ငွေစာရင်းသွင်းမှုများ ထည့်ပါ',
      'receiptScanning': 'ဘောင်ချာ စကန်ဖတ်ခြင်း',
      'receiptScanningDes': 'ဘောင်ချာများကို စကန်ဖတ်ပြီး ငွေစာရင်းအသေးစိတ်ကို အလိုအလျောက် ရယူပါ',
      'aiFinancialAssistant': 'ကိုတိုးပွား',
      'aiFinancialAssistantDes': 'သင်နှင့်ကိုက်ညီမည့် ငွေကြေးဆိုင်ရာ အကြံပြုချက်များကို ကိုတိုးပွားနှင့် ဆွေးနွေးတိုင်ပင်ပါ',
      'aiInsightsDes': 'သင်၏ သုံးစွဲမှုအလေ့အထများကို အသေးစိတ် ခွဲခြမ်းစိတ်ဖြာချက်များ ရယူပါ',
      'tryCancelAnytime': 'ရက် ၃၀ စမ်းသပ်ပါ • အချိန်မရွေး ပယ်ဖျက်နိုင်သည်',
      'contactAdmin': 'အဆင့်မြှင့်ရန် Admin ကိုဆက်သွယ်ပါ',
      'contactSupport': 'အစီအစဉ်ကို အဆင့်မြှင့်ရန် Admin Support ကို ဆက်သွယ်ပါ',


      // Feedback Screen
      'sendFeedback': 'အကြံပြုချက် ပေးပို့ရန်',
      'weValueYourInput': 'သင့်အကြံပြုချက်ကို တန်ဖိုးထားပါသည်',
      'feedbackHeaderSubtitle': 'တိုးပွားကို ပိုမိုကောင်းမွန်အောင် ပြုလုပ်ရန် သင့်အကြံဉာဏ်များ မျှဝေပါ သို့မဟုတ် ပြဿနာများကို တိုင်ကြားပါ',
      'whatIsThisRegarding': 'မည်သည့်အကြောင်းအရာနှင့် ပတ်သက်ပါသလဲ?',
      'howRateExperience': 'သင့်အတွေ့အကြုံကို မည်သို့ အဆင့်သတ်မှတ်လိုပါသလဲ?',
      'tellUsMore': 'ပိုမို ပြောပြပါ',
      'feedbackHint': 'သင့်ပြဿနာ သို့မဟုတ် အကြံဉာဏ်များကို ဖော်ပြပါ...',
      'submitFeedback': 'အကြံပြုချက် တင်သွင်းရန်',
      'pleaseSelectRating': 'ကျေးဇူးပြု၍ အဆင့်သတ်မှတ်ချက် ရွေးချယ်ပါ',
      'feedbackSubmittedSuccess': 'သင့်အကြံပြုချက်အတွက် ကျေးဇူးတင်ပါသည်!',
      'feedbackFailed': 'အကြံပြုချက် ပေးပို့ရန် မအောင်မြင်ပါ',
      'pleaseEnterMessage': 'ကျေးဇူးပြု၍ စာသား ရိုက်ထည့်ပါ',
      'feedbackMinLength': 'ကျေးဇူးပြု၍ အသေးစိတ် ပိုမိုဖြည့်သွင်းပါ (အနည်းဆုံး စာလုံး ၁၀ လုံး)',
      // Feedback Categories
      'feedbackCategoryGeneral': 'အထွေထွေ မေးမြန်းချက်',
      'feedbackCategoryBug': 'ချို့ယွင်းချက် တိုင်ကြားရန်',
      'feedbackCategoryFeature': 'လုပ်ဆောင်ချက် အသစ် တောင်းဆိုရန်',
      'feedbackCategoryUsability': 'အသုံးပြုမှုဆိုင်ရာ ပြဿနာ',
      'feedbackCategoryOther': 'အခြား',
      'feedbackDesc': 'ချို့ယွင်းချက်များတင်ပြရန် သို့မဟုတ် လုပ်ဆောင်ချက်အသစ်များတောင်းဆိုရန်',

      // Localization sweep — widgets/providers batch
      'badgeTryFree': 'အခမဲ့ စမ်းသုံးပါ',
      'badgeThreeNew': 'အသစ် ၃ ခု',
      'badgeFreeMonth': 'အခမဲ့ တစ်လ',
      'askAi': 'ကိုတိုးပွားကို မေးပါ',
      'noUpcomingOccurrences': 'လာမည့် အကြိမ်များ မရှိပါ',
      'repeatOn': 'ထပ်တလဲလဲ ပြုလုပ်မည့်နေ့',
      'dayLabel': 'ရက်',
      'weekdayMon': 'တနင်္လာ',
      'weekdayTue': 'အင်္ဂါ',
      'weekdayWed': 'ဗုဒ္ဓဟူး',
      'weekdayThu': 'ကြာသပတေး',
      'weekdayFri': 'သောကြာ',
      'weekdaySat': 'စနေ',
      'weekdaySun': 'တနင်္ဂနွေ',
      'monthJanuary': 'ဇန်နဝါရီ',
      'monthFebruary': 'ဖေဖော်ဝါရီ',
      'monthMarch': 'မတ်',
      'monthApril': 'ဧပြီ',
      'monthMay': 'မေ',
      'monthJune': 'ဇွန်',
      'monthJuly': 'ဇူလိုင်',
      'monthAugust': 'သြဂုတ်',
      'monthSeptember': 'စက်တင်ဘာ',
      'monthOctober': 'အောက်တိုဘာ',
      'monthNovember': 'နိုဝင်ဘာ',
      'monthDecember': 'ဒီဇင်ဘာ',

      // Localization sweep — transactions batch
      'pickCategoryTitle': 'အမျိုးအစား ရွေးချယ်ပါ',
      'thenChooseSubCategoryHint': 'ထို့နောက် ၎င်း၏ အမျိုးအစားခွဲကို ရွေးချယ်ပါ',
      'chooseSubCategoryTitle': 'အမျိုးအစားခွဲ ရွေးချယ်ပါ',
      'noCategoriesLabel': 'အမျိုးအစားများ မရှိပါ',
      'chooseCategoryFallback': 'အမျိုးအစားတစ်ခု ရွေးပါ',
      'categoryAndSubCategoryFallback': 'အမျိုးအစားနှင့် အမျိုးအစားခွဲ',
      'repeatLabel': 'ထပ်တလဲလဲ',
      'partOfRepeat': 'ထပ်တလဲလဲ ပေးချေမှု၏ အစိတ်အပိုင်း',
      'repeatKeepsGoing': 'ထပ်တလဲလဲ ပေးချေမှုသည် ဆက်လက်ရှိနေမည်။ ၎င်းကို ထပ်တလဲလဲများ တွင် ရပ်နိုင်သည်။',
      'repeatDaily': 'နေ့စဉ်',
      'repeatWeeklyOn': '{day}တိုင်း',
      'repeatMonthlyOn': 'လတိုင်း {day} ရက်နေ့',
      'repeatAnnuallyOn': 'နှစ်တိုင်း {month} {day} ရက်',
      'repeatsTitle': 'ထပ်တလဲလဲများ',
      'repeatsActive': 'လက်ရှိ',
      'repeatsStopped': 'ရပ်ထားသည်',
      'repeatsEmpty': 'ထပ်တလဲလဲ မရှိသေးပါ။ စာရင်းထည့်ရာတွင် ထပ်တလဲလဲကို ဖွင့်လိုက်ပါက တစ်ခု ဖြစ်လာမည်။',
      'repeatNextOn': 'နောက်တစ်ကြိမ်: {date}',
      'repeatStoppedOn': '{date} တွင် ရပ်ခဲ့သည်',
      'repeatEndedOn': '{date} တွင် ပြီးဆုံးခဲ့သည်',
      'repeatSetUpBy': '{name} က ပြုလုပ်ထားသည်',
      'repeatChangesFromNext': 'ပြောင်းလဲမှုများသည် နောက်တစ်ကြိမ်မှစ၍ သက်ရောက်မည်။',
      'repeatStopButton': 'ထပ်တလဲလဲကို ရပ်မည်',
      'repeatStopTitle': 'ဤထပ်တလဲလဲကို ရပ်မလား။',
      'repeatStopBody': 'နောက်ထပ် စာရင်းများ မဖြစ်တော့ပါ။ ဖြစ်ပြီးသားများ ရှိနေမည်ဖြစ်ပြီး ရပ်ထားသော ထပ်တလဲလဲကို ပြန်စ၍ မရပါ။',
      'repeatNowStopped': 'ထပ်တလဲလဲကို ရပ်လိုက်ပါပြီ',
      'repeatDeleteButton': 'ထပ်တလဲလဲကို ဖျက်မည်', // needs native review
      'repeatDeleteTitle': 'ဤထပ်တလဲလဲကို ဖျက်မလား။', // needs native review
      'repeatDeleteBody': 'ဤစာရင်းမှ အပြီးဖျက်မည်။ ၎င်းမှ ဖြစ်ပေါ်ခဲ့သော စာရင်းများ ရှိနေမည်။', // needs native review
      'repeatDeleted': 'ထပ်တလဲလဲကို ဖျက်လိုက်ပါပြီ', // needs native review
      'repeatUpdated': 'ထပ်တလဲလဲကို ပြင်ပြီးပါပြီ',
      'repeatSeeEntries': 'ဖြစ်ပေါ်ခဲ့သော စာရင်းများ',
      'repeatCopiesOf': '"{name}" မှ ဖြစ်ပေါ်ခဲ့သော စာရင်းများ',
      'repeatPaidFromArchived': '{account} ကို သိမ်းထားသောကြောင့် ယခု မိသားစု ပိုက်ဆံအိတ်မှ ပေးချေပါသည်။',
      'repeatPaidFromArchivedUnnamed': 'အကောင့်ကို သိမ်းထားသောကြောင့် ယခု မိသားစု ပိုက်ဆံအိတ်မှ ပေးချေပါသည်။',
      'doneLabel': 'ပြီးပါပြီ',
      'offLabel': 'ပိတ်ထားသည်',
      'egExchangeRateHint': 'ဥပမာ၊ ၃၀၀၀',
      'speakItTooltip': 'အသံဖြင့် ပြောပါ',
      'keepItButton': 'ဆက်ထားမည်',
      'currencyConvertedMessage': 'ငွေကြေး ပြောင်းလဲပြီးပါပြီ! ပမာဏကို ပြောင်းလဲထားသည်',
      'addAReceiptTitle': 'ဘောက်ချာ သို့မဟုတ် ငွေပေးချေမှု စခရင်ရှော့ ထည့်ရန်', // needs native review
      'whatWeReadLabel': 'ကျွန်ုပ်တို့ ဖတ်ရှုရရှိသည်များ',
      'whatWeReadDescription': // needs native review
          'ဆိုင်အမည်၊ ရက်စွဲ၊ ပမာဏနှင့် အမျိုးအစား။ ငွေပေးချေမှု မှတ်တမ်းဆိုလျှင် ပေးချေမှုတစ်ခုစီအတွက် စာရင်းတစ်ခုစီ ဖြစ်လာပါမည်။ '
          'သင်အတည်ပြုမှသာ မှတ်တမ်းတင်ပါမည်။',
      'useDifferentPhotoButton': 'အခြားဓာတ်ပုံကို သုံးရန်',
      'savedOneTransaction': 'ငွေစာရင်း 1 ခုကို အောင်မြင်စွာ သိမ်းဆည်းပြီးပါပြီ', // needs native review
      'savedTransactions': 'ငွေစာရင်း {n} ခုကို အောင်မြင်စွာ သိမ်းဆည်းပြီးပါပြီ', // needs native review
      'whatYouSaidLabel': 'သင်ပြောခဲ့သည်များ',
      'fromOneRecordingLabel': 'အသံဖမ်းယူမှု တစ်ခုမှ',
      'foundLabel': 'တွေ့ရှိသည်',
      'transactionSingularLabel': 'ငွေစာရင်းသွင်းမှု',
      'multipleSpendsWarning': 'သင့်ဝါကျတွင် သီးခြားသုံးစွဲမှုများစွာ ပါဝင်နေသဖြင့် သီးခြားစီ မှတ်တမ်းတင်ထားပါသည် — သင်ရည်ရွယ်မထားသည်များကို အမှန်ခြစ် ဖြုတ်ပါ။',
      'selectedTotalLabel': 'ရွေးချယ်ထားသော စုစုပေါင်း',
      'mixedCurrenciesLabel': 'ရောနှောငွေကြေးအမျိုးအစားများ',
      'oneTransactionLabel': '၁ ငွေစာရင်းသွင်းမှု',
      'transactionsCountSuffix': 'ငွေစာရင်းသွင်းမှုများ',

      // Localization sweep — auth screens batch
      'loginTagline': 'စောင့်ကြည့်လေ တိုးပွားလေ ဖြစ်သော ငွေကြေး',
      'emailLabel': 'အီးမေးလ်',
      'enterEmailError': 'ကျေးဇူးပြု၍ သင့်အီးမေးလ်ကို ထည့်ပါ',
      'enterValidEmailError': 'ကျေးဇူးပြု၍ မှန်ကန်သော အီးမေးလ်ကို ထည့်ပါ',
      'passwordLabel': 'စကားဝှက်',
      'enterPasswordError': 'ကျေးဇူးပြု၍ သင့်စကားဝှက်ကို ထည့်ပါ',
      'forgotPasswordQuestion': 'စကားဝှက် မေ့နေပါသလား?',
      'getAndroidApp': 'Android အက်ပ်ကို ရယူပါ',
      'androidAppVersion': 'ဗားရှင်း {version}',
      'signIn': 'အကောင့်ဝင်ရန်',
      'newHerePrefix': 'ဒီနေရာမှာ အသစ်လား? ',
      'createAnAccount': 'အကောင့်တစ်ခု ဖန်တီးရန်',
      'registerTagline': 'အခုမိနစ်နှစ်မိနစ်လောက်ပဲ ကြာမယ်၊ အက်ပ်က သင့်ငွေကြေးရဲ့ လှုပ်ရှားမှုတွေကို စသင်ယူပါလိမ့်မယ်။',
      'fullNameLabel': 'အမည်အပြည့်အစုံ',
      'passwordMinLengthError': 'စကားဝှက်သည် အနည်းဆုံး စာလုံး ၆ လုံး ရှိရမည်',
      'confirmPasswordLabel': 'စကားဝှက်ကို အတည်ပြုပါ',
      'confirmPasswordError': 'ကျေးဇူးပြု၍ သင့်စကားဝှက်ကို အတည်ပြုပါ',
      'byContinuingAcceptPrefix': 'ဆက်လက်လုပ်ဆောင်ခြင်းဖြင့် သင်သည် ',
      'termsLinkText': 'စည်းမျဉ်းစည်းကမ်းများ',
      'andConnector': ' နှင့် ',
      'privacyPolicyLinkText': 'ကိုယ်ရေးအချက်အလက်မူဝါဒ',
      'neverSellDataSuffix': ' ကို လက်ခံပါသည်။ သင့်ဒေတာကို ကျွန်ုပ်တို့ ဘယ်သောအခါမျှ ရောင်းချမည် မဟုတ်ပါ။',
      'createAccountButton': 'အကောင့်ဖန်တီးရန်',
      'alreadyHaveAccountPrefix': 'အကောင့်ရှိပြီးသားလား? ',
      'termsAndConditionsTitle': 'စည်းမျဉ်းများနှင့် သတ်မှတ်ချက်များ',
      'welcomeToToePwarTagline': 'တိုးပွား - ကိုယ်ပိုင်ငွေကြေး AI မှ ကြိုဆိုပါသည်',
      'termsAndConditionsBody': 'တိုးပွားကို အသုံးပြုခြင်းဖြင့် သင်သည် အောက်ပါတို့ကို သဘောတူပါသည်−\n\n၁။ အက်ပ်ကို ကိုယ်ပိုင်ငွေကြေးစီမံခန့်ခွဲမှုအတွက်သာ အသုံးပြုမည်\n\n၂။ ငွေစာရင်းသွင်းမှုများပြုလုပ်ရာတွင် မှန်ကန်သောအချက်အလက်များကို ပေးမည်\n\n၃။ သင့်အကောင့်အထောက်အထားများကို လုံခြုံစွာထိန်းသိမ်းမည်\n\n၄။ AI ဝန်ဆောင်မှုများကို အလွဲသုံးစားမပြုလုပ်ခြင်း သို့မဟုတ် စနစ်ကို လှည့်ဖြားရန် မကြိုးစားခြင်း\n\n၅။ ငွေကြေးဆိုင်ရာ သုံးသပ်ချက်များသည် အကြံပြုချက်များသာဖြစ်ပြီး ကျွမ်းကျင်သူအကြံဉာဏ်မဟုတ်ကြောင်း နားလည်ခြင်း\n\n၆။ Plus နှင့် Pro အင်္ဂါရပ်များအတွက် တက်ကြွသော အစီအစဉ် လိုအပ်ကြောင်း လက်ခံခြင်း\n\n၇။ ကိုယ်ပိုင်ဆိုင်ရာသုံးသပ်ချက်များ ပေးရန် သင့်ငွေကြေးဒေတာကို ကျွန်ုပ်တို့ လုပ်ဆောင်ခွင့်ပြုခြင်း',
      'privacyPolicyTitle': 'ကိုယ်ရေးအချက်အလက်မူဝါဒ',
      'yourPrivacyMattersTitle': 'သင့်ကိုယ်ရေးကိုယ်တာ အရေးကြီးပါသည်',
      'privacyPolicyBody': 'ကျွန်ုပ်တို့သည် သင့်ဒေတာကို အောက်ပါရည်ရွယ်ချက်များအတွက် စုဆောင်းအသုံးပြုပါသည်−\n\n• ကိုယ်ပိုင်ငွေကြေးအသိအမြင်များ ပေးရန်\n• ကျွန်ုပ်တို့၏ AI အကြံပြုချက်များ တိုးတက်စေရန်\n• သင့်အကောင့်နှင့် ငွေစာရင်းများကို လုံခြုံစေရန်\n• သင့်ငွေကြေးဆိုင်ရာ အရေးကြီးသတိပေးချက်များ ပေးပို့ရန်\n\nကျွန်ုပ်တို့သည် သင့်ဒေတာကို အောက်ပါအတိုင်း ကာကွယ်ပါသည်−\n\n• အထိန်းအသိမ်းလိုအပ်သော အချက်အလက်အားလုံးကို ကုဒ်ဖြင့်ကာကွယ်ခြင်း\n• သင့်ဒေတာကို အချိန်မရွေး ဖျက်ခွင့်ပြုခြင်း\n• စက်မှုလုပ်ငန်းစံနှုန်းနှင့်ညီသော လုံခြုံရေးအလေ့အကျင့်များကို လိုက်နာခြင်း\n\nကိုတိုးပွားနှင့် စကားပြောခြင်း၊ သုံးသပ်ချက်များ သို့မဟုတ် ဘောက်ချာဓာတ်ပုံကဲ့သို့သော AI ဝန်ဆောင်မှုကို သင် အသုံးပြုသောအခါ၊ ၎င်းအတွက် လိုအပ်သော မှတ်တမ်းများကို ကျွန်ုပ်တို့ အသုံးပြုသည့် AI ကုမ္ပဏီများဖြစ်သော Google၊ OpenAI နှင့် Anthropic ထံ ပေးပို့ပါသည်။ သင့်အတွက် သို့မဟုတ် သင့်မိသားစုစာရင်းအတွက် အလိုအလျောက် ရေးပေးသော သုံးသပ်ချက်များနှင့် AI ဖြင့် ဖန်တီးရန် သတ်မှတ်ထားသော ဘတ်ဂျက်များအတွက်လည်း ထိုနည်းတူ ပေးပို့ပါသည်။ သင့်မှတ်တမ်းများကို ဤ AI ဝန်ဆောင်မှုများအတွက်သာ ၎င်းတို့ထံ ပေးပို့ပါသည်။\n\nသင့်ငွေကြေးဒေတာကို လုံခြုံစွာသိမ်းဆည်းထားပြီး တိုးပွားနှင့် သင့်အတွေ့အကြုံကို မြှင့်တင်ရန်အတွက်သာ အသုံးပြုပါသည်။',
      'resetPasswordTitle': 'သင့်စကားဝှက်ကို ပြန်လည်သတ်မှတ်ရန်',
      'resetPasswordSubtitle': 'အကောင့်ပေါ်ရှိ လိပ်စာသို့ ဂဏန်း ၆ လုံးပါ ကုဒ်ကို အီးမေးလ်ဖြင့် ပေးပို့ပါမည်။',
      'emailAddressLabel': 'အီးမေးလ်လိပ်စာ',
      'sendCodeButton': 'ကုဒ်ပို့ရန်',
      'enterAllSixDigitsError': 'ဂဏန်း ၆ လုံးလုံးကို ထည့်ပါ',
      'newCodeSentMessage': 'ကုဒ်အသစ်ကို သင့်အီးမေးလ်သို့ ပေးပို့ပြီးပါပြီ။',
      'enterTheCodeTitle': 'ကုဒ်ကို ထည့်ပါ',
      'sentCodeToPrefix': 'ပေးပို့ထားသည့်လိပ်စာ',
      'expiresInTenMinutes': '၎င်းသည် ဆယ်မိနစ်အတွင်း သက်တမ်းကုန်ဆုံးပါမည်။',
      'emailNotVerifiedYet': 'သင့်အီးမေးလ်လိပ်စာကို အတည်မပြုရသေးပါ။',
      'expiresInThirtyMinutes': '၎င်းသည် မိနစ် ၃၀ အတွင်း သက်တမ်းကုန်ဆုံးပါမည်။', // needs native review
      'wrongCodeError': 'ကုဒ် မမှန်ပါ။ စစ်ဆေးပြီး ထပ်မံကြိုးစားပါ။', // needs native review
      'codeExpiredError': 'ဤကုဒ်ကို အသုံးမပြုနိုင်တော့ပါ။ ကုဒ်အသစ် ပေးပို့ပါ။', // needs native review
      'tooManyWrongCodesError': 'ကုဒ် အကြိမ်များစွာ မှားယွင်းခဲ့ပါသည်။ မိနစ် ၃၀ စောင့်ပြီး ကုဒ်အသစ် ပေးပို့ပါ။', // needs native review
      'checkSpamHint': 'ဘာမှမရောက်သေးဘူးလား? Spam ဖိုင်တွဲကို စစ်ဆေးပါ။',
      'useDifferentAddress': 'အခြားလိပ်စာတစ်ခု သုံးပါ',
      'verifyCodeButton': 'ကုဒ်ကို အတည်ပြုရန်',
      'didntGetItPrefix': 'မရောက်သေးဘူးလား? ',
      'resendInPrefix': 'ပြန်ပို့ရန်',
      'sendNewCodeButton': 'ကုဒ်အသစ် ပေးပို့ရန်',
      'passwordResetTitle': 'စကားဝှက် ပြန်လည်သတ်မှတ်ပြီးပါပြီ!',
      'passwordResetSuccessMessage': 'သင့်စကားဝှက်ကို အောင်မြင်စွာ ပြောင်းလဲပြီးပါပြီ။ သင့်စကားဝှက်အသစ်ဖြင့် ယခု အကောင့်ဝင်နိုင်ပါပြီ။',
      'backToLogin': 'အကောင့်ဝင်ရန် ပြန်သွားမည်',
      'chooseNewPasswordTitle': 'စကားဝှက်အသစ်ကို ရွေးချယ်ပါ',
      'codeAcceptedSubtitle': 'ကုဒ်ကို လက်ခံပြီးပါပြီ။ အနည်းဆုံး စာလုံး ၆ လုံး ရှိရပါမည်။',
      'newPasswordLabel': 'စကားဝှက်အသစ်',
      'pleaseEnterAPasswordError': 'ကျေးဇူးပြု၍ စကားဝှက်တစ်ခု ထည့်ပါ',
      'minimumSixCharactersError': 'အနည်းဆုံး စာလုံး ၆ လုံး',
      'confirmItLabel': 'ထပ်မံအတည်ပြုပါ',
      'saveAndSignInButton': 'သိမ်းဆည်းပြီး အကောင့်ဝင်ရန်',

      // Localization sweep — legal text + force update batch
      'privacyPolicySubtitle': 'သင့်ကိုယ်ရေးအချက်အလက်များကို ကျွန်ုပ်တို့ တန်ဖိုးထားပါသည် · နောက်ဆုံးမွမ်းမံသည့်ရက် ဒီဇင်ဘာ ၂၀၂၆',
      'privacyIntroTitle': '၁။ နိဒါန်း',
      'privacyIntroBody': 'Toe Pwar ("ကျွန်ုပ်တို့" သို့မဟုတ် "ကျွန်ုပ်တို့၏") သည် သင့်ကိုယ်ရေးအချက်အလက်များကို ကာကွယ်ရန် အလေးထား ဆောင်ရွက်ပါသည်။ ဤကိုယ်ရေးအချက်အလက်မူဝါဒတွင် ကျွန်ုပ်တို့၏ မိုဘိုင်းအက်ပလီကေးရှင်းကို အသုံးပြုစဉ် သင့်အချက်အလက်များကို ကျွန်ုပ်တို့ မည်သို့ စုဆောင်းသည်၊ အသုံးပြုသည်၊ ထုတ်ဖော်သည်၊ ကာကွယ်စောင့်ရှောက်သည် ဆိုသည်ကို ရှင်းလင်းဖော်ပြထားပါသည်။',
      'privacyInfoCollectTitle': '၂။ ကျွန်ုပ်တို့ စုဆောင်းသော အချက်အလက်များ',
      'privacyInfoCollectBody': 'ကျွန်ုပ်တို့သည် အချက်အလက်အမျိုးအစားများစွာကို စုဆောင်းပါသည်−\n\nကိုယ်ရေးကိုယ်တာ အချက်အလက်များ−\n• အမည်နှင့် အီးမေးလ်လိပ်စာ\n• အကောင့်ဝင်ရောက်ရန် အချက်အလက်များ\n• ပရိုဖိုင်းအချက်အလက်များ\n\nငွေကြေးဆိုင်ရာ အချက်အလက်များ−\n• ငွေလွှဲငွေပေးမှု အသေးစိတ် (ပမာဏ၊ အမျိုးအစား၊ ရက်စွဲ)\n• ဘတ်ဂျက်အချက်အလက်များ\n• ငွေကြေးဆိုင်ရာ ပန်းတိုင်များ\n• အကောင့်လက်ကျန်ငွေများ\n\nအသုံးပြုမှုဆိုင်ရာ အချက်အလက်များ−\n• အက်ပ်အသုံးပြုပုံစံများ\n• ဝန်ဆောင်မှုများ အသုံးပြုမှု\n• စက်ပစ္စည်းဆိုင်ရာ အချက်အလက်များ',
      'privacyUseInfoTitle': '၃။ သင့်အချက်အလက်များကို ကျွန်ုပ်တို့ မည်သို့အသုံးပြုသည်',
      'privacyUseInfoBody': 'ကျွန်ုပ်တို့သည် သင့်အချက်အလက်များကို အောက်ပါရည်ရွယ်ချက်များအတွက် အသုံးပြုပါသည်−\n\n• ကျွန်ုပ်တို့၏ ဝန်ဆောင်မှုများကို ပံ့ပိုးပေးရန်နှင့် ထိန်းသိမ်းရန်\n• AI ကို အသုံးပြု၍ သင့်အတွက် အထူးပြင်ဆင်ထားသော ငွေကြေးဆိုင်ရာ ထိုးထွင်းသိမြင်မှုများ ထုတ်ပေးရန်\n• ဘတ်ဂျက် အကြံပြုချက်များ ဖန်တီးရန်\n• သင့်ငွေကြေးအခြေအနေနှင့် ပတ်သက်၍ အကြောင်းကြားချက်များ ပေးပို့ရန်\n• ကျွန်ုပ်တို့၏ အက်ပ်နှင့် AI algorithm များကို ပိုမိုကောင်းမွန်အောင် ပြုလုပ်ရန်\n• လုံခြုံရေးကို သေချာစေပြီး လိမ်လည်မှုများကို ကာကွယ်ရန်\n• အပ်ဒိတ်များနှင့် ဝန်ဆောင်မှုအသစ်များအကြောင်း သင့်ထံ ဆက်သွယ်အသိပေးရန်',
      'privacyDataSecurityTitle': '၄။ ဒေတာလုံခြုံရေး',
      'privacyDataSecurityBody': 'ကျွန်ုပ်တို့သည် စက်မှုလုပ်ငန်း စံနှုန်းများနှင့်အညီ လုံခြုံရေးအစီအမံများကို အကောင်အထည်ဖော်ဆောင်ရွက်ပါသည်−\n\n• ပေးပို့နေစဉ်နှင့် သိမ်းဆည်းထားစဉ် အရေးကြီးသော ဒေတာများကို ကုဒ်ဝှက်ခြင်း\n• လုံခြုံသော အထောက်အထားစိစစ်မှု စနစ်များ\n• ပုံမှန်လုံခြုံရေး စစ်ဆေးမှုများ\n• ဝင်ရောက်ခွင့် ထိန်းချုပ်မှုနှင့် စောင့်ကြည့်မှု\n• လုံခြုံသော ဒေတာသိမ်းဆည်းမှု နည်းလမ်းများ\n\nသို့ရာတွင် အင်တာနက်မှတစ်ဆင့် ပေးပို့မှု မည်သည့်နည်းလမ်းမျှ ၁၀၀ ရာခိုင်နှုန်း လုံခြုံခြင်း မရှိပါ။ ကျွန်ုပ်တို့သည် လုံခြုံရေးကို အပြည့်အဝ အာမမခံနိုင်ပါ။',
      'privacyDataSharingTitle': '၅။ ဒေတာမျှဝေခြင်း',
      'privacyDataSharingBody': 'ကျွန်ုပ်တို့သည် သင့်ကိုယ်ရေးအချက်အလက်များကို ရောင်းချခြင်း မပြုပါ။ အောက်ပါ ကန့်သတ်အခြေအနေများတွင်သာ ဒေတာများကို မျှဝေနိုင်ပါသည်−\n\n• သင့်ထံမှ တိကျသော သဘောတူညီချက် ရရှိပါက\n• ဥပဒေရေးရာ တာဝန်များကို လိုက်နာရန်\n• ကျွန်ုပ်တို့၏ အခွင့်အရေးများကို ကာကွယ်ရန်နှင့် လိမ်လည်မှုများကို တားဆီးရန်\n• ကျွန်ုပ်တို့၏ လုပ်ငန်းဆောင်ရွက်မှုများကို ကူညီပံ့ပိုးသော ဝန်ဆောင်မှုပေးသူများနှင့် (တင်းကျပ်သော လျှို့ဝှက်ချက် စာချုပ်များအောက်တွင်)\n• AI ဝန်ဆောင်မှုတစ်ခုက သင့်မှတ်တမ်းများကို လိုအပ်သောအခါ ကျွန်ုပ်တို့ အသုံးပြုသည့် AI ကုမ္ပဏီများ (Google၊ OpenAI နှင့် Anthropic) နှင့် (အပိုင်း ၆ ကို ကြည့်ပါ)\n\nတတိယပါတီ ဝန်ဆောင်မှုပေးသူများသည် သင့်ဒေတာကို ကာကွယ်ရန် စာချုပ်အရ တာဝန်ရှိပါသည်။',
      'privacyAiProcessingTitle': '၆။ AI နှင့် ဒေတာလုပ်ဆောင်မှု',
      'privacyAiProcessingBody': 'ကျွန်ုပ်တို့၏ AI ဝန်ဆောင်မှုများသည် သင့်ငွေကြေးဆိုင်ရာ ဒေတာများကို အောက်ပါ ရည်ရွယ်ချက်များအတွက် အသုံးပြုပါသည်−\n\n• အသုံးစရိတ် ပုံစံများကို ခွဲခြမ်းစိတ်ဖြာရန်\n• သင့်အတွက် အထူးပြင်ဆင်ထားသော ထိုးထွင်းသိမြင်မှုများ ထုတ်ပေးရန်\n• ဘတ်ဂျက် အကြံပြုချက်များ ပေးရန်\n• အနာဂတ် လမ်းကြောင်းများကို ခန့်မှန်းရန်\n\nဤသို့ ဆောင်ရွက်ရန် ဝန်ဆောင်မှုတစ်ခုစီအတွက် လိုအပ်သော မှတ်တမ်းများကို ကျွန်ုပ်တို့ အသုံးပြုသည့် AI ကုမ္ပဏီများဖြစ်သော Google၊ OpenAI နှင့် Anthropic ထံ ပေးပို့ပါသည်။ အောက်ပါအချိန်များတွင်သာ ပေးပို့ပါသည်−\n\n• သင်က AI ဝန်ဆောင်မှုတစ်ခုကို အသုံးပြုသောအခါ− ကိုတိုးပွားနှင့် စကားပြောခြင်း၊ သုံးသပ်ချက်များနှင့် ၎င်းတို့၏ ဘာသာပြန်၊ ဘောက်ချာ သို့မဟုတ် အသံဖြင့် စာရင်းသွင်းခြင်း၊ ဘတ်ဂျက် အကြံပြုချက်များ\n• သင့်အပတ်စဉ် သို့မဟုတ် လစဉ် သုံးသပ်ချက်များကို ရေးသောအခါ (Plus နှင့် Pro တွင် အလိုအလျောက် ရေးပေးပါသည်)\n• AI ဖြင့် ဖန်တီးရန် သင် သို့မဟုတ် သင့်မိသားစုစာရင်းရှိ အဖွဲ့ဝင်တစ်ဦးက သတ်မှတ်ထားသော ဘတ်ဂျက်ကို အသစ် ပြန်ဖန်တီးသောအခါ\n• သင့်မိသားစုစာရင်းရှိ အဖွဲ့ဝင်တစ်ဦးက ထိုစာရင်းတွင် AI ဝန်ဆောင်မှုကို အသုံးပြုသောအခါ သို့မဟုတ် ထိုစာရင်း၏ အပတ်စဉ် သို့မဟုတ် လစဉ် သုံးသပ်ချက်များကို ရေးသောအခါ\n\nဝန်ဆောင်မှုအလိုက် သင့်မေးခွန်း၊ ဓာတ်ပုံ သို့မဟုတ် အသံသွင်းချက်နှင့် သင့်ငွေစာရင်းများ၊ အကောင့်များ၊ ဘတ်ဂျက်များ၊ ရည်မှန်းချက်များနှင့် အမည်ကို ပေးပို့ပါသည်။ မိသားစုစာရင်းအတွက်ဆိုလျှင် အဖွဲ့ဝင်များ၏ အမည်များကိုလည်း ပေးပို့ပါသည်။ AI လုပ်ဆောင်မှုအားလုံးကို သင့်ဒေတာ ကိုယ်ရေးအချက်အလက်ကို ဂရုစိုက်၍ ဆောင်ရွက်ပါသည် — ကျွန်ုပ်တို့၏ AI မော်ဒယ်များကို ပိုမိုကောင်းမွန်အောင် ပြုလုပ်ရန်အတွက် စုစည်းထားပြီး အမည်ဝှက်ထားသော ဒေတာများကိုသာ အသုံးပြုပြီး၊ သင့်မှတ်တမ်းများကို ထိုတောင်းဆိုမှုမှလွဲ၍ အခြားမည်သည့်နေရာတွင်မျှ လေ့ကျင့်ရန် အသုံးမပြုပါ။',
      'privacyYourRightsTitle': '၇။ သင့်အခွင့်အရေးများ',
      'privacyYourRightsBody': 'သင့်တွင် အောက်ပါအခွင့်အရေးများ ရှိပါသည်−\n\n• သင့်ကိုယ်ရေးအချက်အလက်များကို ကြည့်ရှုခွင့်\n• မမှန်ကန်သော ဒေတာများကို ပြင်ဆင်ခွင့်\n• သင့်အကောင့်နှင့် ဒေတာများကို ဖျက်ခွင့်\n• သင့်ဒေတာများကို ထုတ်ယူခွင့်\n• အချို့သောဒေတာ လုပ်ဆောင်မှုများမှ ပယ်ချခွင့်\n• သဘောတူညီချက်ကို အချိန်မရွေး ရုပ်သိမ်းခွင့်\n\nဤအခွင့်အရေးများကို အသုံးပြုရန် ကျွန်ုပ်တို့ထံ ဆက်သွယ်ပါ သို့မဟုတ် အက်ပ်ဆက်တင်များကို အသုံးပြုပါ။',
      'privacyDataRetentionTitle': '၈။ ဒေတာသိမ်းဆည်းမှု ကာလ',
      'privacyDataRetentionBody': 'ကျွန်ုပ်တို့သည် အောက်ပါကာလများအတွင်း သင့်အချက်အလက်များကို သိမ်းဆည်းထားပါသည်−\n\n• သင့်အကောင့် အသုံးပြုနေသေးသရွေ့\n• ဝန်ဆောင်မှုများ ပေးဆောင်ရန် လိုအပ်သရွေ့\n• ဥပဒေအရ လိုအပ်သရွေ့\n\nသင့်အကောင့်ကို ဖျက်လိုက်သောအခါ၊ ဥပဒေအရ ဆက်လက်သိမ်းဆည်းထားရန် လိုအပ်သည့်အခြေအနေများမှလွဲ၍ သင့်ဒေတာများကို ရက် ၃၀ အတွင်း အပြီးအပိုင် ဖျက်သိမ်းပေးမည် ဖြစ်ပါသည်။',
      'privacyChildrensTitle': '၉။ ကလေးများ၏ ကိုယ်ရေးအချက်အလက်',
      'privacyChildrensBody': 'Toe Pwar သည် အသက် ၁၈ နှစ်အောက် အသုံးပြုသူများအတွက် ရည်ရွယ်ထားခြင်း မဟုတ်ပါ။ ကျွန်ုပ်တို့သည် ကလေးများထံမှ အချက်အလက်များကို သိလျက်နှင့် စုဆောင်းခြင်း မပြုပါ။ ကလေးတစ်ဦးထံမှ အချက်အလက်များ စုဆောင်းမိသည်ဟု သင်ယုံကြည်ပါက ကျွန်ုပ်တို့ထံ ချက်ချင်း ဆက်သွယ်ပါ။',
      'privacyIntlTransfersTitle': '၁၀။ နိုင်ငံတကာ ဒေတာလွှဲပြောင်းမှု',
      'privacyIntlTransfersBody': 'သင့်အချက်အလက်များကို သင့်နိုင်ငံမှလွဲ၍ အခြားနိုင်ငံများသို့ လွှဲပြောင်းပြီး လုပ်ဆောင်နိုင်ပါသည်။ ဤကိုယ်ရေးအချက်အလက်မူဝါဒနှင့်အညီ သင့်ဒေတာကို ကာကွယ်ရန် သင့်လျော်သော ကာကွယ်မှုအစီအမံများ ထားရှိထားကြောင်း ကျွန်ုပ်တို့ သေချာစေပါသည်။',
      'privacyChangesTitle': '၁၁။ ကိုယ်ရေးအချက်အလက်မူဝါဒ ပြောင်းလဲမှုများ',
      'privacyChangesBody': 'ကျွန်ုပ်တို့သည် ဤကိုယ်ရေးအချက်အလက်မူဝါဒကို အချိန်အခါအလိုက် မွမ်းမံနိုင်ပါသည်။ သိသာထင်ရှားသော ပြောင်းလဲမှုများကို အက်ပ် သို့မဟုတ် အီးမေးလ်မှတစ်ဆင့် အသိပေးပါမည်။ ပြောင်းလဲမှုများပြီးနောက် ဆက်လက်အသုံးပြုခြင်းသည် မွမ်းမံထားသော မူဝါဒကို လက်ခံကြောင်း ဆိုလိုပါသည်။',
      'privacyContactTitle': '၁၂။ ဆက်သွယ်ရန်',
      'privacyContactBody': 'ဤကိုယ်ရေးအချက်အလက်မူဝါဒ သို့မဟုတ် ကျွန်ုပ်တို့၏ ဒေတာကိုင်တွယ်မှုများနှင့်ပတ်သက်၍ မေးခွန်းများရှိပါက−\n\nအီးမေးလ်− toepwarai@gmail.com\nဝက်ဘ်ဆိုက်− toepwar.app\n\nသင့်စုံစမ်းမေးမြန်းမှုကို ရက် ၃၀ အတွင်း ပြန်လည်ဖြေကြားပါမည်။',
      'privacySecurityNotice': 'သင့်ဒေတာကို ကုဒ်ဝှက်ထားပြီး စက်မှုလုပ်ငန်းစံနှုန်းနှင့်ညီသော လုံခြုံရေးအစီအမံများဖြင့် ကာကွယ်ထားပါသည်',
      'termsTitle': 'စည်းမျဉ်းစည်းကမ်းများနှင့် သတ်မှတ်ချက်များ',
      'termsSubtitle': 'နောက်ဆုံးမွမ်းမံသည့်ရက်− ဇန်နဝါရီ ၂၀၂၅',
      'termsAcceptanceTitle': '၁။ စည်းကမ်းချက်များကို လက်ခံခြင်း',
      'termsAcceptanceBody': 'Toe Pwar ("အက်ပ်") ကို ဝင်ရောက်အသုံးပြုခြင်းဖြင့် သင်သည် ဤစည်းမျဉ်းစည်းကမ်းများကို လက်ခံပြီး လိုက်နာရန် သဘောတူပါသည်။ ဤစည်းကမ်းများကို သင် သဘောမတူပါက ကျေးဇူးပြု၍ ဤအက်ပ်ကို အသုံးမပြုပါနှင့်။',
      'termsUseOfServiceTitle': '၂။ ဝန်ဆောင်မှု အသုံးပြုခြင်း',
      'termsUseOfServiceBody': 'Toe Pwar သည် အောက်ပါ ကိုယ်ရေးငွေကြေးစီမံခန့်ခွဲမှု ကိရိယာများကို ပံ့ပိုးပေးပါသည်−\n\n• ငွေလွှဲငွေပေးမှုများကို ခြေရာခံခြင်းနှင့် အမျိုးအစားခွဲခြင်း\n• AI ပါဝါဖြင့် ငွေကြေးဆိုင်ရာ ထိုးထွင်းသိမြင်မှုများနှင့် အကြံပြုချက်များ\n• ဘတ်ဂျက်စီမံခန့်ခွဲမှုနှင့် ပန်းတိုင်ခြေရာခံခြင်း\n• ငွေကြေးအစီရင်ခံစာများနှင့် ခွဲခြမ်းစိတ်ဖြာမှုများ\n\nသင်သည် ဤအက်ပ်ကို ကိုယ်ရေးငွေကြေးစီမံခန့်ခွဲမှု ရည်ရွယ်ချက်အတွက်သာ အသုံးပြုရန် သဘောတူပါသည်။',
      'termsAccountRegTitle': '၃။ အကောင့်ဖွင့်လှစ်ခြင်း',
      'termsAccountRegBody': 'အကောင့်တစ်ခု ဖွင့်လှစ်ရာတွင် တိကျပြီး ပြည့်စုံသော အချက်အလက်များကို ပေးဆောင်ရပါမည်။ သင်သည် အောက်ပါအရာများအတွက် တာဝန်ရှိပါသည်−\n\n• သင့်အကောင့် ဝင်ရောက်ရန်အချက်အလက်များကို လျှို့ဝှက်ထိန်းသိမ်းခြင်း\n• သင့်အကောင့်အောက်တွင် ဖြစ်ပေါ်သော လုပ်ဆောင်ချက်အားလုံး\n• ခွင့်ပြုချက်မရှိသော အသုံးပြုမှုများကို ကျွန်ုပ်တို့ထံ ချက်ချင်း အကြောင်းကြားခြင်း',
      'termsUserResponsibilitiesTitle': '၄။ အသုံးပြုသူ တာဝန်ဝတ္တရားများ',
      'termsUserResponsibilitiesBody': 'သင်သည် အောက်ပါအချက်များကို သဘောတူပါသည်−\n\n• တိကျသော ငွေကြေးအချက်အလက်များ ပေးဆောင်ရန်\n• AI ဝန်ဆောင်မှုများကို အလွဲသုံးစားမပြုရန် သို့မဟုတ် စနစ်ကို လှည့်စားရန် မကြိုးစားရန်\n• ဤအက်ပ်ကို တရားမဝင်ရည်ရွယ်ချက်များအတွက် အသုံးမပြုရန်\n• သင့်အကောင့်ကို အခြားသူများနှင့် မမျှဝေရန်\n• သက်ဆိုင်ရာ ဥပဒေများနှင့် စည်းမျဉ်းစည်းကမ်းများအားလုံးကို လိုက်နာရန်',
      'termsAiFeaturesTitle': '၅။ AI ပါဝါဝန်ဆောင်မှုများ',
      'termsAiFeaturesBody': 'ကျွန်ုပ်တို့၏ AI ဝန်ဆောင်မှုများသည် သင့်ငွေကြေးဒေတာအပေါ် အခြေခံ၍ အကြံပြုချက်များနှင့် ထိုးထွင်းသိမြင်မှုများ ပေးပါသည်။ ကျေးဇူးပြု၍ သတိပြုပါ−\n\n• AI ၏ ထိုးထွင်းသိမြင်မှုများသည် အကြံပြုချက်များသာဖြစ်ပြီး၊ ပညာရှင်ဆန်သော ငွေကြေးအကြံဉာဏ် မဟုတ်ပါ\n• မည်သည့်လုပ်ဆောင်ချက်မဆို မလုပ်ဆောင်မီ အကြံပြုချက်များအားလုံးကို စစ်ဆေးသင့်ပါသည်\n• AI ၏ အကြံပြုချက်များအပေါ် အခြေခံ၍ ချမှတ်သော ဆုံးဖြတ်ချက်များအတွက် ကျွန်ုပ်တို့ တာဝန်မယူပါ\n• ရလဒ်များသည် သင့်ငွေကြေးအခြေအနေပေါ် မူတည်၍ ကွဲပြားနိုင်ပါသည်',
      'termsPlansSubTitle': '၆။ အခပေး အစီအစဉ်များ',
      'termsPlansSubBody': 'Plus နှင့် Pro ဝန်ဆောင်မှုများကို အသုံးပြုရန် တက်ကြွသော အစီအစဉ် လိုအပ်ပါသည်−\n\n• အစီအစဉ်များကို သင်ရွေးချယ်သော အစီအစဉ်အလိုက် ကျသင့်ငွေတောင်းခံပါမည်\n• နောက်ငွေတောင်းခံမည့် သံသရာမတိုင်မီ အချိန်မရွေး ပယ်ဖျက်နိုင်ပါသည်\n• ငွေပြန်အမ်းမှုများကို ကျွန်ုပ်တို့၏ ငွေပြန်အမ်းမူဝါဒအတိုင်း ဆောင်ရွက်ပေးပါမည်\n• AI ဝန်ဆောင်မှုများတွင် သင့်အစီအစဉ်ပေါ်မူတည်သော အသုံးပြုမှု ကန့်သတ်ချက်များ ရှိပါသည်\n• သင့်အစီအစဉ် သက်တမ်းကုန်ဆုံးသောအခါ Plus နှင့် Pro ဝန်ဆောင်မှုများ အသုံးပြုခွင့် ပြီးဆုံးသွားပါမည်',
      'termsDataProcessingTitle': '၇။ ဒေတာလုပ်ဆောင်မှု',
      'termsDataProcessingBody': 'ကျွန်ုပ်တို့သည် သင့်ငွေကြေးဒေတာများကို အောက်ပါ ရည်ရွယ်ချက်များအတွက် လုပ်ဆောင်ပါသည်−\n\n• သင့်အတွက် အထူးပြင်ဆင်ထားသော ထိုးထွင်းသိမြင်မှုများနှင့် အကြံပြုချက်များ ပေးရန်\n• ကျွန်ုပ်တို့၏ ဝန်ဆောင်မှုများနှင့် AI algorithm များကို ပိုမိုကောင်းမွန်အောင် ပြုလုပ်ရန်\n• အစီရင်ခံစာများနှင့် ခွဲခြမ်းစိတ်ဖြာမှုများ ထုတ်ပေးရန်\n• လုံခြုံရေးကို သေချာစေပြီး လိမ်လည်မှုများကို ကာကွယ်ရန်\n\nဒေတာလုပ်ဆောင်မှုအားလုံးသည် ကျွန်ုပ်တို့၏ ကိုယ်ရေးအချက်အလက်မူဝါဒနှင့် ကိုက်ညီပါသည်။',
      'termsIntellectualPropertyTitle': '၈။ ဉာဏပစ္စည်းပိုင်ဆိုင်မှု',
      'termsIntellectualPropertyBody': 'အက်ပ်၏ အကြောင်းအရာ၊ ဝန်ဆောင်မှုများနှင့် လုပ်ဆောင်နိုင်စွမ်းအားလုံးသည် Toe Pwar ပိုင်ဆိုင်ပြီး မူပိုင်ခွင့်၊ ကုန်အမှတ်တံဆိပ်နှင့် အခြားဥပဒေများဖြင့် ကာကွယ်ထားပါသည်။ သင်သည် အောက်ပါအရာများကို မပြုလုပ်ရပါ−\n\n• ကျွန်ုပ်တို့၏ အကြောင်းအရာများကို ကူးယူခြင်း၊ ပြင်ဆင်ခြင်း သို့မဟုတ် ဖြန့်ဝေခြင်း\n• Reverse engineer ပြုလုပ်ခြင်း သို့မဟုတ် source code ကို ထုတ်ယူရန် ကြိုးစားခြင်း\n• ကျွန်ုပ်တို့၏ ကုန်အမှတ်တံဆိပ်များကို ခွင့်ပြုချက်မရှိဘဲ အသုံးပြုခြင်း',
      'termsLimitationLiabilityTitle': '၉။ တာဝန်ခံမှု ကန့်သတ်ချက်',
      'termsLimitationLiabilityBody': 'Toe Pwar ကို အာမခံချက်မရှိဘဲ "ရှိသည့်အတိုင်း" ပေးအပ်ထားပါသည်။ ကျွန်ုပ်တို့သည် အောက်ပါအရာများအတွက် တာဝန်မယူပါ−\n\n• ဤအက်ပ်ကို အသုံးပြု၍ ချမှတ်သော ငွေကြေးဆိုင်ရာ ဆုံးဖြတ်ချက်များ\n• ဒေတာဆုံးရှုံးမှု သို့မဟုတ် ဝန်ဆောင်မှု အနှောင့်အယှက်များ\n• သွယ်ဝိုက်သော သို့မဟုတ် ဆက်စပ်ဆုံးရှုံးမှုများ\n• တတိယပါတီ၏ လုပ်ဆောင်ချက်များ သို့မဟုတ် အကြောင်းအရာများ',
      'termsTerminationTitle': '၁၀။ ရပ်ဆိုင်းခြင်း',
      'termsTerminationBody': 'ကျွန်ုပ်တို့တွင် အောက်ပါအခွင့်အရေးများ ရှိပါသည်−\n\n• စည်းကမ်းချိုးဖောက်မှုများအတွက် သင့်အကောင့်ကို ခေတ္တရပ်ဆိုင်း သို့မဟုတ် ရပ်ဆိုင်းရန်\n• ဝန်ဆောင်မှုများကို အချိန်မရွေး ပြင်ဆင်ရန် သို့မဟုတ် ရပ်ဆိုင်းရန်\n• ဤစည်းကမ်းချက်များကို ချိုးဖောက်သော အကြောင်းအရာများကို ဖယ်ရှားရန်\n\nသင်သည် အက်ပ်ဆက်တင်များမှတစ်ဆင့် သင့်အကောင့်ကို အချိန်မရွေး ဖျက်နိုင်ပါသည်။',
      'termsChangesTitle': '၁၁။ စည်းကမ်းချက်များ ပြောင်းလဲမှု',
      'termsChangesBody': 'ကျွန်ုပ်တို့သည် ဤစည်းမျဉ်းစည်းကမ်းများကို အချိန်အခါအလိုက် မွမ်းမံနိုင်ပါသည်။ ပြောင်းလဲမှုများပြီးနောက် ဤအက်ပ်ကို ဆက်လက်အသုံးပြုခြင်းသည် စည်းကမ်းချက်အသစ်များကို လက်ခံကြောင်း ဆိုလိုပါသည်။ သိသာထင်ရှားသော ပြောင်းလဲမှုများကို အသုံးပြုသူများအား အသိပေးပါမည်။',
      'termsContactInfoTitle': '၁၂။ ဆက်သွယ်ရန် အချက်အလက်',
      'termsContactInfoBody': 'ဤစည်းမျဉ်းစည်းကမ်းများနှင့်ပတ်သက်၍ မေးခွန်းများရှိပါက ကျေးဇူးပြု၍ အောက်ပါလိပ်စာများမှတစ်ဆင့် ကျွန်ုပ်တို့ထံ ဆက်သွယ်ပါ−\n\nအီးမေးလ်− toepwarai@gmail.com\nဝက်ဘ်ဆိုက်− toepwar.app',
      'termsAcceptanceNotice': 'Toe Pwar ကို အသုံးပြုခြင်းဖြင့် သင်သည် ဤစည်းမျဉ်းစည်းကမ်းများကို လက်ခံသဘောတူပါသည်',
      'noBrowserFoundMessage': 'ဘရောင်ဇာ မတွေ့ပါ။ ကျေးဇူးပြု၍ ဤလိပ်စာကို ကိုယ်တိုင်သွားရောက်ကြည့်ရှုပါ−',
      'copyLabel': 'ကူးယူရန်',
      'forceUpdateTitle': 'အပ်ဒိတ်လုပ်ချိန် ရောက်ပါပြီ',
      'forceUpdateDefaultMessage': 'ဗားရှင်းအသစ် ရရှိနိုင်ပါပြီ။ ဤအက်ပ်ကို ဆက်လက်အသုံးပြုရန် ကျေးဇူးပြု၍ အပ်ဒိတ်လုပ်ပါ။',
      'whatsNewInVersion': 'အသစ်ပါဝင်လာသည်များ − ဗားရှင်း',
      'whatsNewLabel': 'အသစ်ပါဝင်လာသည်များ',
      'youHaveVersion': 'သင့်တွင်ရှိသည်',
      'updateNowButton': 'ယခုပင် အပ်ဒိတ်လုပ်ပါ',
      'updateSafetyNotice': 'သင့်မှတ်တမ်းများသည် စက်ပေါ်တွင်သာ ရှိနေပါမည် — အပ်ဒိတ်လုပ်ခြင်းကြောင့် မည်သည့်အရာမျှ မပျောက်ဆုံးပါ။',

      // Localization sweep — settings screens batch
      'passwordStrengthWeak': 'အားနည်း',
      'passwordStrengthFair': 'ပျမ်းမျှ',
      'passwordStrengthGood': 'ကောင်း',
      'passwordStrengthStrong': 'အားကောင်း',
      'failedToChangePassword': 'စကားဝှက် ပြောင်းလဲခြင်း မအောင်မြင်ပါ',
      'errorOccurred': 'အမှားအယွင်း ဖြစ်ပွားခဲ့သည်:',
      'passwordChangeSignOutNotice': 'သင့်စကားဝှက်ကို ပြောင်းလဲခြင်းသည် အခြားစက်ပစ္စည်းများမှ အကောင့်ထွက်စေပါမည်။ သင့်ငွေစာရင်းများနှင့် ဘတ်ဂျက်များကို မထိခိုက်ပါ။',
      'defaultCurrencyUpdatedTo': 'မူရင်းငွေကြေးအမျိုးအစားကို ပြောင်းလဲပြီးပါပြီ -',
      'failedToUpdateCurrency': 'ငွေကြေးအမျိုးအစား ပြောင်းလဲခြင်း မအောင်မြင်ပါ',
      'howCurrenciesWorkHere': 'ဤနေရာတွင် ငွေကြေးအမျိုးအစားများ အလုပ်လုပ်ပုံ',
      'accountDeletedSuccessfully': 'အကောင့်ကို အောင်မြင်စွာ ဖျက်ပြီးပါပြီ',
      'failedToDeleteAccount': 'အကောင့် ဖျက်ခြင်း မအောင်မြင်ပါ',
      'ratingHelper1': 'စိတ်မကောင်းပါဘူး — အောက်တွင် ဘာမှားယွင်းခဲ့လဲ ပြောပြပါ။',
      'ratingHelper2': 'ကျေးဇူးတင်ပါတယ် — ဘာတွေပိုကောင်းအောင် လုပ်နိုင်မလဲ?',
      'ratingHelper3': 'သိရတာ ဝမ်းသာပါတယ်။ ဘာတွေဖြည့်စွက်ရင် အကောင်းဆုံးဖြစ်မလဲ?',
      'ratingHelper4': 'နှစ်သက်တာ ဝမ်းသာပါတယ် — ပြင်ဆင်စရာ တစ်ခုခုရှိသေးလား?',
      'ratingHelper5': 'အံ့ဖွယ်ပါပဲ! နှစ်သက်မှုအတွက် ကျေးဇူးတင်ပါတယ်။',
      'ratingHelperDefault': 'သင့်အတွေ့အကြုံကို အဆင့်သတ်မှတ်ရန် ကြယ်ကို နှိပ်ပါ',
      'charCountMinimumSuffix': '/၁၀ အနည်းဆုံး',
      'languageChangedToEnglish': 'ဘာသာစကားကို အင်္ဂလိပ်သို့ ပြောင်းလဲပြီးပါပြီ',
      'languageChangedToBurmese': 'ဘာသာစကားကို မြန်မာသို့ပြောင်းလဲပြီးပါပြီ',
      'languageSettingsTitle': 'ဘာသာစကားဆက်တင်များ',
      'selectLanguageLabel': 'ဘာသာစကားရွေးချယ်ပါ',
      'failedToUpdatePreference': 'ဆက်တင် ပြောင်းလဲခြင်း မအောင်မြင်ပါ',
      'monthlyInsightsTitle': 'လစဉ် သုံးသပ်ချက်များ',
      'monthlyInsightsDesc': 'သင့်လစဉ်သုံးသပ်ချက်များ အသင့်ဖြစ်သောအခါ',
      'defaultUserName': 'အသုံးပြုသူ',
      'currentLanguageName': 'မြန်မာ',
      'appVersion': 'ဗားရှင်း ၁.၀.၀',
      'viewOurPrivacyPolicy': 'ကျွန်ုပ်တို့၏ ကိုယ်ရေးအချက်အလက်မူဝါဒကို ကြည့်ရန်',
      'viewTermsAndConditions': 'စည်းကမ်းသတ်မှတ်ချက်များကို ကြည့်ရန်',
      'appDescription': 'တိုးပွားသည် AI နည်းပညာဖြင့် သုံးသပ်ချက်များနှင့် ဘတ်ဂျက်ခြေရာခံနိုင်သော သင့်ကိုယ်ပိုင် ငွေကြေးစီမံခန့်ခွဲမှု အက်ပ်လီကေးရှင်း ဖြစ်ပါသည်။',
      'copyrightNotice': '© ၂၀၂၅ တိုးပွား။ မူပိုင်ခွင့်အားလုံး ရယူထားသည်။',

      // Localization sweep — home/ai/insights/reports/charts/notifications/subscription batch
      'spendingPace': 'အသုံးစရိတ် အရှိန်',
      'nothingSpent': 'အသုံးစရိတ် မရှိပါ',
      'seeTransactions': 'ငွေစာရင်းများ ကြည့်ရန်',
      'insight': 'သုံးသပ်ချက်',
      'eachCurrencyOwnBalanceNote': 'တစ်ခုစီက သီးခြားလက်ကျန်ရှိပြီး၊ သင်မသိဘဲ ငွေကြေးပြောင်းလဲမှု မရှိပါ။',
      'errorLoadCurrencyBalances': 'ငွေကြေးလက်ကျန်များ ဖော်ပြရန် မအောင်မြင်ပါ:',
      'suggestionCurrentBalance': 'ကျွန်ုပ်၏ လက်ရှိလက်ကျန်ငွေ မည်မျှရှိပါသလဲ?',
      'suggestionSpendThisMonth': 'ဒီလ ကျွန်ုပ် မည်မျှ အသုံးစရိတ်သုံးခဲ့ပါသလဲ?',
      'suggestionTopSpendingCategories': 'ကျွန်ုပ်၏ အများဆုံးအသုံးစရိတ်သုံးသည့် အမျိုးအစားများက ဘာတွေလဲ?',
      'suggestionMoneySavingTips': 'ငွေကြေးချွေတာနည်းများ ပြောပြပါ',
      'suggestionIncomeVsExpenses': 'ကျွန်ုပ်၏ ဝင်ငွေနှင့် အသုံးစရိတ်ကို နှိုင်းယှဉ်ပြပါ',
      'suggestionSpendOnFood': 'အစားအသောက်အတွက် မည်မျှ အသုံးစရိတ်သုံးခဲ့ပါသလဲ?',
      'answers': 'အဖြေများ:',
      'clearThisConversation': 'ဤစကားဝိုင်းကို ရှင်းလင်းမလား?',
      'chatMessageSingular': 'စာတို',
      'chatMessagePlural': 'စာတိုများ',
      'clearChatConsequence': 'နှင့် အဖြေများ အပြီးတိုင် ပျောက်သွားပါမည်။ သင့်ငွေစာရင်းများ၊ ဘတ်ဂျက်များနှင့် ရည်မှန်းချက်များကို ထိခိုက်မှာ မဟုတ်ပါ — ကိုတိုးပွားက နောက်တစ်ကြိမ် အသစ်ပြန်ဖတ်ပါလိမ့်မည်။',
      'keepIt': 'ဆက်ထားမည်',
      'fallbackQuestionTighterMonth': 'ဘာကြောင့် ဒီလက ပိုတင်းကျပ်နေတာလဲ?',
      'assistantAnswersFromRecords': 'ကိုတိုးပွားသည် သင့်ကိုယ်ပိုင်မှတ်တမ်းများမှ အဖြေပေးပါသည်။',
      'spendingPaceCategoryComparisons': 'အသုံးစရိတ်အရှိန်၊ အမျိုးအစားနှိုင်းယှဉ်မှု၊ ဝယ်ယူမှုတစ်ခု သင့်တော်မသင့်တော်၊ ထပ်ခါထပ်ခါဖြစ်နေသည်များ — သင့်ကိုယ်ပိုင်ကိန်းဂဏန်းများနှင့်သာ၊ အထွေထွေအကြံပြုချက်မဟုတ်ပါ။',
      'tryOneMonthFree': 'တစ်လအခမဲ့ စမ်းသုံးကြည့်ပါ',
      'noCardRequiredCancelAnyTime': 'ကတ်မလိုအပ်ပါ · အချိန်မရွေး ပယ်ဖျက်နိုင်ပါသည်',
      'errorLoadingTransactions': 'ငွေစာရင်းများ ဖော်ပြရန် အမှားရှိပါသည်:',
      'moneyInLabel': 'ဝင်ငွေ ·',
      'moneyOutLabel': 'ထွက်ငွေ ·',
      'avgPerEntry': 'ပျမ်းမျှ / ခု',
      'spentLabel': 'သုံးစွဲပြီး',
      'biggestOutflowCategoryMiddle': 'သည် သင်၏ အကြီးဆုံး ထွက်ငွေအမျိုးအစား ဖြစ်ပါသည် —',
      'biggestOutflowCategorySuffix': 'ဤကာလအတွင်း အသုံးစရိတ်၏။',
      'biggestIncomeSourceMiddle': 'သည် သင်၏ အကြီးဆုံး ဝင်ငွေအရင်းအမြစ် ဖြစ်ပါသည် —',
      'biggestIncomeSourceSuffix': 'ဤကာလအတွင်း ဝင်ငွေ၏။',
      'regenerate': 'ပြန်လည်ထုတ်လုပ်ရန်',
      'weeklyInsightsWithPlans': 'Plus နှင့် Pro သည် သင့်ငွေစာရင်းများကို အပတ်စဉ် ဖတ်ပေးပါသည် — ကိုယ်တိုင်လုပ်ဆောင်စရာ မလိုပါ။',
      'swipeNotificationToDelete': 'အကြောင်းကြားစာကို ဖျက်ရန် ဘေးသို့ ပွတ်ဆွဲပါ',
      'justNow': 'အခုလေးတင်',
      'minutesAgoSuffix': ' မိနစ်က',
      'hoursAgoSuffix': ' နာရီက',
      'daysAgoSuffix': ' ရက်က',
      'errorDownloadReport': 'အစီရင်ခံစာ ဒေါင်းလုဒ်လုပ်ရန် မအောင်မြင်ပါ:',
      'exportThisReport': 'ဤအစီရင်ခံစာကို ထုတ်ယူရန်',
      'chartsCategoryTablesDailyAverages': 'ဇယားကားချပ်များ၊ အမျိုးအစား ဇယားများနှင့် နေ့စဉ်ပျမ်းမျှများ',
      'sendItOn': 'ပို့ဆက်ရန်',
      'samePdfToViberOrEmail': 'PDF အတူတူပါပဲ၊ Viber သို့မဟုတ် အီးမေးလ်သို့ တိုက်ရိုက်ပို့ရန်',
      'ofTotal': 'စုစုပေါင်း၏',
      'shareOfTotalBudget': 'စုစုပေါင်း ဘတ်ဂျက်၏ {percent}', // needs native review
      'welcomeToPlusCelebration': '🎉 Plus သို့ ကြိုဆိုပါတယ်!',
      'oneMonthFreePlusAccess': 'သင့်တွင် ယခု ၁ လ အခမဲ့ Plus အသုံးပြုခွင့် ရရှိပါပြီ။ လုပ်ဆောင်ချက်အားလုံးကို ခံစားလိုက်ပါ!',
      'letsGo': 'စလိုက်ကြရအောင်!',
      'couldNotClaimFreeTrial': 'အခမဲ့စမ်းသပ်ကာလကို ရယူ၍ မရပါ။',
      'oneMonthFreeCaps': 'တစ်လ အခမဲ့',
      'letAppReadYourMoney': 'အက်ပ်ကို သင့်ငွေကြေးအတွက် ဖတ်ခိုင်းလိုက်ပါ။',
      'weeklyInsightsReceiptScanningVoiceAiBudgets': 'အပတ်စဉ်သုံးသပ်ချက်များ၊ ဘောက်ချာစကင်ဖတ်ခြင်း၊ အသံဖြင့်ထည့်သွင်းခြင်းနှင့် ကိုတိုးပွား၏ ဘတ်ဂျက် အကြံပြုချက်များ — သင့်ကိုယ်ပိုင် ငွေစာရင်းများအပေါ်တွင်။',
      'claiming': 'ရယူနေသည်…',
      'claimOneMonthFree': '၁ လ အခမဲ့ ရယူရန်',
      'claimDaysFree': '{n} ရက် အခမဲ့ ရယူရန်',
      'tryDaysFree': '{n} ရက် အခမဲ့ စမ်းသုံးကြည့်ပါ',
      'daysFreeCaps': '{n} ရက် အခမဲ့',
      'daysFreePlusAccess': 'သင့်တွင် ယခု {n} ရက် အခမဲ့ Plus အသုံးပြုခွင့် ရရှိပါပြီ။ လုပ်ဆောင်ချက်အားလုံးကို ခံစားလိုက်ပါ!',
      'noCardRequiredThenContactUs': 'ကတ်မလိုအပ်ပါ · ဆက်လက်လုပ်ဆောင်ရန် ကျွန်ုပ်တို့ကို ဆက်သွယ်ပါ',

      // Localization sweep — budgets/goals batch
      'startsOnPrefix': 'စတင်မည်',
      'startsInDaysPrefix': 'စတင်ရန် ကျန်',
      'endedDaysAgoPrefix': 'ပြီးဆုံးခဲ့သည်',
      'oneDayRemaining': '1 ရက် ကျန်ရှိသည်',
      'daysRemainingSuffix': 'ရက် ကျန်ရှိသည်',
      'budgetWillStartOnPrefix': 'ဤဘတ်ဂျက်သည်',
      'noSpendingTrackedYetSuffix': ' တွင် စတင်မည်ဖြစ်ပြီး ယခုအထိ သုံးစွဲမှု ခြေရာခံမထားသေးပါ။',
      'budgetEndedOnPrefix': 'ဤဘတ်ဂျက်သည် ပြီးဆုံးခဲ့သည်',
      'onlyTransactionsInPrefix': 'ငွေကြေး',
      'willAffectThisBudgetSuffix': 'ဖြင့်ပြုလုပ်သော ငွေစာရင်းသွင်းမှုများသာ ဤဘတ်ဂျက်ကို သက်ရောက်ပါမည်',
      'fixedForThisBudget': 'ဤဘတ်ဂျက်အတွက် သော့ခတ်ထားသည်',
      'periodCurrencyLockedNotice': 'ဘတ်ဂျက်တွင် သုံးစွဲမှု စတင်ရှိလာပြီးနောက် ကာလနှင့် ငွေကြေးအမျိုးအစားကို ပြောင်းလဲ၍ မရတော့ပါ — ဘတ်ဂျက်အသစ် ဖန်တီးပါ။',
      'capAlreadySpentTitle': 'ဤကန့်သတ်ပမာဏကို သုံးပြီးဖြစ်သည်',
      'alreadyHaveMoreSpent': 'ကန့်သတ်ပမာဏအသစ်ထက် ပိုသုံးထားပြီးဖြစ်သည်။',
      'alreadyHasMoreSpent': 'ကန့်သတ်ပမာဏအသစ်ထက် ပိုသုံးထားပြီးဖြစ်သည်။',
      'totalCapLabel': 'စုစုပေါင်း ကန့်သတ်ပမာဏ',
      'analyzingYourPrefix': 'သင့်',
      'spendingPatternsSuffix': 'သုံးစွဲမှု ပုံစံများကို ခွဲခြမ်းစိတ်ဖြာနေသည်...',
      'genericErrorOccurred': 'အမှားတစ်ခု ဖြစ်ပွားခဲ့သည်',
      'savedTowardsGoals': 'ရည်မှန်းချက်များအတွက် စုဆောင်းထားသည်',
      'failedToLoadBalances': 'လက်ကျန်ငွေများ ဖော်ပြရန် မအောင်မြင်ပါ:',
      'dueDatePrefix': 'သတ်မှတ်ရက်',
      'operationFailed': 'လုပ်ဆောင်မှု မအောင်မြင်ပါ',
      'moneyHeldNotSpendable': 'ဤရည်မှန်းချက်အတွက် ထားရှိသော ငွေကို အသုံးမပြုနိုင်ပါ',
      'heldFundsExplanation': '၎င်းသည် သင့်အသုံးပြုနိုင်သော လက်ကျန်ငွေမှ နုတ်ယူထားခြင်းဖြစ်သောကြောင့် အခြားနေရာတွင် ကတိပြုထားသော ငွေကို ဒက်ရှ်ဘုတ်က ဘယ်တော့မှ ထပ်ပြီး မပေးတော့ပါ။',

      // Insights health score
      'healthScoreTitle': 'ငွေကြေးကျန်းမာရေး',
      'healthScoreAsOfToday': 'ယနေ့အထိ အခြေအနေ', // needs native review
      'healthScoreExcellent': 'အလွန်ကောင်း',
      'healthScoreGood': 'ကောင်း',
      'healthScoreNeedsAttention': 'အာရုံစိုက်ရန် လိုအပ်',
      'healthScoreAtRisk': 'အန္တရာယ်ရှိ',

      // Locked insights preview
      'whatYoullGetTitle': 'ဒီအပတ် သင်ရရှိမည့်အရာများ',
      'sectionLastWeekSummary': 'ပြီးခဲ့သည့်အပတ် အနှစ်ချုပ်',
      'sectionWeekComparison': 'အပတ်စဉ် နှိုင်းယှဉ်မှု',
      'sectionSpendingAnalysis': 'အသုံးစရိတ် ခွဲခြမ်းစိတ်ဖြာမှု',
      'sectionBudgetPerformance': 'ဘတ်ဂျက် စွမ်းဆောင်ရည်',
      'sectionGoalsProgress': 'ရည်မှန်းချက် တိုးတက်မှု',
      'sectionWinsAchievements': 'အောင်မြင်မှုများ',
      'sectionAreasAttention': 'အာရုံစိုက်ရန် နေရာများ',
      'sectionRecommendations': 'ဒီအပတ်အတွက် အကြံပြုချက်များ',
      'sectionWeeklyChallenge': 'အပတ်စဉ် စိန်ခေါ်မှု',
      'previewLastWeekSummary': 'ဒီအပတ်အတွက် စုစုပေါင်းဝင်ငွေ၊ စုစုပေါင်းအသုံးစရိတ်၊ အသားတင်အခြေအနေနှင့် ငွေစာရင်းအရေအတွက်၊ ထို့ပြင် သိထားသင့်သော အဓိကအချက်များ။',
      'previewWeekComparison': 'ဒီအပတ်၏ ဝင်ငွေနှင့် အသုံးစရိတ်သည် ပြီးခဲ့သည့်အပတ်နှင့် နှိုင်းယှဉ်လျှင် မည်သို့ပြောင်းလဲခဲ့သည်၊ ရာခိုင်နှုန်းအပြောင်းအလဲနှင့် အကြောင်းရင်းများ။',
      'previewSpendingAnalysis': 'ဒီအပတ် သင့်ငွေကြေး မည်သည့်နေရာသို့ရောက်ခဲ့သည်၊ အမျိုးအစားအလိုက် ခွဲခြမ်းစိတ်ဖြာပြီး အများဆုံးသုံးစွဲမှုများကို အမည်တပ်ဖော်ပြချက်။',
      'previewBudgetPerformance': 'သင့်ဘတ်ဂျက်တစ်ခုစီသည် ဒီအပတ်တွင် ကန့်သတ်ပမာဏနှင့် မည်သို့ တိုက်ဆိုင်ခဲ့သည်၊ မည်သည်များ ကန့်သတ်ချိုးဖောက်ရန် နီးကပ်နေသည်ဆိုသည်ပါ ပါဝင်သည်။',
      'previewGoalsProgress': 'ရည်မှန်းချက်တစ်ခုစီသို့ ပေးသွင်းထားသည့်ငွေများ၊ တိုးတက်မှုရာခိုင်နှုန်းများနှင့် သတ်မှတ်ကာလအတိုင်း ရှိနေသလား နောက်ကျနေသလား။',
      'previewWinsAchievements': 'ဒီအပတ်မှ ဂုဏ်ယူဖွယ် ကောင်းမွန်သော ငွေကြေးဆိုင်ရာ အလေ့အကျင့်များနှင့် ဆုံးဖြတ်ချက်များကို တိကျစွာ ဖော်ပြပေးသည်။',
      'previewAreasAttention': 'ဒီအပတ်မှ အလေ့အကျင့်တစ်ခု မဖြစ်မီ အနီးကပ် ဂရုစိုက်သင့်သော အသုံးစရိတ်ပုံစံများ၊ ကန့်သတ်ကျော်လွန်မှုများနှင့် စိုးရိမ်ဖွယ် ခြေရာများ။',
      'previewRecommendations': 'သင့်ကိုယ်ပိုင် ကိန်းဂဏန်းများအပေါ် အခြေခံသည့် လာမည့်အပတ်အတွက် တိကျသည့် လုပ်ဆောင်နိုင်သော အကြံပြုချက်များ — အထွေထွေအကြံပြုချက် မဟုတ်ပါ။',
      'previewWeeklyChallenge': 'လာမည့်အပတ်အတွက် အာရုံစိုက်ရမည့် ပန်းတိုင်တစ်ခု၊ ရှင်းလင်းသောအဆင့်များနှင့် အဘယ်ကြောင့် အထောက်အကူဖြစ်မည်ဆိုသည့် အကြောင်းရင်း။',

      // Added: auth/session, home, insights error strings
      'validationAmountRequired': 'ပမာဏ ထည့်ပါ',
      'continueReading': 'ဆက်ဖတ်ရန်',
      'budgetOverCapWithDays': '{name} သည် ကန့်သတ်ပမာဏထက် {percent}% ကျော်လွန်နေပြီး {days} ရက် ကျန်ပါသေးသည်။',
      'budgetOverCap': '{name} သည် ကန့်သတ်ပမာဏထက် {percent}% ကျော်လွန်နေပါသည်။',
      'tapToSeeWhatToCut': 'ဘာကို ဘယ်လောက် လျှော့ရမလဲ ကြည့်ရန် နှိပ်ပါ။',
      'availableToSpend': 'သုံးစွဲနိုင်သော ငွေ',
      'amountSetAsideForGoals': 'ရည်မှန်းချက်များအတွက် {amount} ဖယ်ထားသည်',
      'amountTotal': 'စုစုပေါင်း {amount}',
      'todayLabel': 'ယနေ့',
      'errorRequestTimedOut': 'တုံ့ပြန်မှု အချိန်ကုန်သွားပါသည်။ အင်တာနက်ချိတ်ဆက်မှုကို စစ်ဆေးပြီး ထပ်ကြိုးစားပါ။',
      'errorNetworkUnreachable': 'ဆာဗာသို့ ချိတ်ဆက်၍ မရပါ။ အင်တာနက်ချိတ်ဆက်မှုကို စစ်ဆေးပါ။',
      'saveMaybeStored': 'ဆာဗာမှ အဖြေ မရရှိပါ။ သိမ်းပြီးသား ဖြစ်နိုင်ပါသည်။ စိတ်ချစွာ ထပ်ကြိုးစားနိုင်ပါသည်။ နှစ်ကြိမ် သိမ်းမည် မဟုတ်ပါ။',
      'saveAlreadyStored': 'ပထမအကြိမ်က သိမ်းပြီးသား ဖြစ်သောကြောင့် ယခုတစ်ကြိမ်ကို မသိမ်းပါ။ စာရင်းတွင် စစ်ဆေးကြည့်ပါ။',
      'feedbackAlreadySent': 'ပထမအကြံပြုချက်ကို ပေးပို့ပြီးသား ဖြစ်သောကြောင့် ယခုတစ်ခုကို မပို့ပါ။',
      'errorCategoryUnavailable': 'ထိုအမျိုးအစားကို မရရှိနိုင်တော့ပါ။ အခြားတစ်ခု ရွေးပါ။',
      'errorCategoryHidden': 'ထိုအမျိုးအစားကို ဖျောက်ထားပါသည်။ အခြားတစ်ခု ရွေးပါ။',
      'sessionExpiredSignInAgain': 'သင်၏ အကောင့်ဝင်ထားမှု သက်တမ်းကုန်သွားပါပြီ။ ကျေးဇူးပြု၍ ထပ်မံ ဝင်ရောက်ပါ။',
      'insightsServerError': 'သုံးသပ်ချက် ဝန်ဆောင်မှုတွင် ယခု အခက်အခဲရှိနေပါသည်။ ခဏအကြာတွင် ထပ်ကြိုးစားပါ။',
      'insightsGenericError': 'သင့်သုံးသပ်ချက်များကို ဖော်ပြ၍ မရပါ။ ထပ်ကြိုးစားပါ။',
      'errorDetailsLabel': 'အသေးစိတ်',
      'confirmWithPasswordLabel': 'အတည်ပြုရန် သင့်စကားဝှက်ကို ထည့်ပါ',
      'connectingToServer': 'ဆာဗာသို့ ချိတ်ဆက်နေပါသည်… တစ်မိနစ်ခန့် ကြာနိုင်ပါသည်။',
      'sessionRestoreFailedTitle': 'ဆာဗာသို့ ချိတ်ဆက်၍ မရပါ',
      'sessionRestoreFailedBody': 'သင် အကောင့်ဝင်ထားဆဲ ဖြစ်ပါသည်။ ဆက်လက် ချိတ်ဆက်ရန် ကြိုးစားနေပါမည်။',
      'voiceSpokenLanguageLabel': 'ပြောမည့် ဘာသာစကား',
      'voiceLanguageAuto': 'အလိုအလျောက်',
      'voiceLanguageEnglish': 'English',
      'voiceLanguageMyanmar': 'မြန်မာ',
      'amountNeededLabel': 'ပမာဏ ထည့်ရန် လိုအပ်',
      'amountNeededHint': 'ပမာဏကို ဖတ်၍ မရပါ။ ထည့်ရန် နှိပ်ပါ။',
      'amountNeededBeforeSaving': 'မသိမ်းဆည်းမီ မပါဝင်သေးသော ပမာဏကို ထည့်ပါ။',
      // Ko Toe Pwar's entries: correcting one in the full entry form
      'tapEntryToCorrectHint': 'ပြင်ချင်တဲ့ စာရင်းကို နှိပ်ပါ။',
      'editDetailsButton': 'အသေးစိတ် ပြင်ရန်',
      'updateReadEntry': 'ပြင်မည်', // needs native review
      'addToReadEntries': 'ထည့်မည်', // needs native review
      'amountAmbiguousFormat': 'ပမာဏ မရှင်းလင်းပါ။ ဒဿမအတွက် အစက် (.) ကို သုံးပါ၊ ဥပမာ 1,500.50',
      'insightsTemporarilyUnavailable': 'ကိုတိုးပွားက ယခု လုပ်ဆောင်ပေး၍ မရသေးပါ။ နောက်မှ ထပ်ကြိုးစားပါ။',
      'goalOverdue': 'ရက်လွန်',
      'goalOverdueWasDue': 'ရက်လွန်နေပြီ · သတ်မှတ်ရက် {date}',
      'goalOverdueHint': 'ပစ်မှတ်ရက် ကျော်လွန်သွားပါပြီ။ ဤရည်မှန်းချက်ကို ဆက်လက်ခြေရာခံရန် ရက်ကို တိုးပါ။',
      'goalExtendDate': 'ရက် တိုးရန်',
      'deleteAccountPasswordHelper': 'ဖျက်ရန် အတည်ပြုချက် လိုအပ်ပါသည်။',
      'planNameFree': 'အခမဲ့',
      'planNamePlus': 'Plus',
      'planNamePro': 'Pro',
      'planNameLabel': '{plan} အစီအစဉ်',
      'planTrialBadge': 'စမ်းသုံးကာလ',
      'planUsageLeftWeek': 'ဤအပတ်တွင် {limit} ခုအနက် {remaining} ခု ကျန်သည်',
      'planUsageLeftMonth': 'ဤလတွင် {limit} ခုအနက် {remaining} ခု ကျန်သည်',
      'planLimitReachedTitle': 'သတ်မှတ်ချက် ပြည့်သွားပါပြီ',
      'planCostCapTitle': 'ဤလအတွက် AI အသုံးပြုခွင့် ပြည့်သွားပါပြီ',
      'planLimitResetsOn': '{date} တွင် ပြန်လည်ရရှိမည်ဖြစ်သည်။',
      'planLimitLockedBody': '{feature} သည် သင့်အစီအစဉ်တွင် မပါဝင်ပါ။',
      'planLimitReachedBody': '{feature} အတွက် အသုံးပြုခွင့် ကုန်သွားပါပြီ။',
      'planCostCapBody': 'ဤလအတွက် AI အသုံးပြုခွင့် ပြည့်သွားပါပြီ။',
      'planPaidRequiredBody': 'ဤလုပ်ဆောင်ချက်ကို Plus နှင့် Pro အစီအစဉ်များတွင်သာ အသုံးပြုနိုင်ပါသည်။',
      'planSheetNotNow': 'နောက်မှ',
      'planFeature_chat': 'ကိုတိုးပွားနှင့် စကားပြောခြင်း',
      'planFeature_chat_advanced': 'Advanced စကားပြောခြင်း',
      'planFeature_insight_monthly': 'လစဉ်သုံးသပ်ချက်',
      'planFeature_insight_weekly': 'အပတ်စဉ်သုံးသပ်ချက်',
      'planFeature_insight_translation': 'သုံးသပ်ချက် ဘာသာပြန်ခြင်း',
      'planFeature_insight_custom': 'စိတ်ကြိုက် သုံးသပ်ချက်',
      'planFeature_entry': 'ပြေစာ၊ စာသားနှင့် အသံဖြင့် စာရင်းသွင်းခြင်း',
      'planFeature_budget_suggestion': 'ကိုတိုးပွား၏ ဘတ်ဂျက် အကြံပြုချက်',
      'planFeature_reports': 'PDF နှင့် Excel အစီရင်ခံစာ', // needs native review
      'planFamilyRow': 'မိသားစုစာရင်း',
      'planFamilyJoin': 'ဝင်နိုင်သည်',
      'planFamilyPeople': 'ဦး',
      'planFamilyNames': '+ အမည် {n}',
      'planCurrent': 'လက်ရှိအစီအစဉ်',
      'planTrialActive': '{plan} စမ်းသုံးကာလ',
      'planTrialEnds': 'စမ်းသုံးကာလ {date} တွင် ကုန်ဆုံးမည်',
      'planPerWeek': 'တစ်ပတ်လျှင်',
      'planPerMonth': 'တစ်လလျှင်',
      'planIncluded': 'ပါဝင်သည်',
      'planNotIncluded': 'မပါဝင်ပါ',
      'planContactTitle': 'အဆင့်မြှင့်ရန် အဆင်သင့်ပြီလား?',
      'planDetailsUnavailable': 'အစီအစဉ် အသေးစိတ်ကို ယခု မရရှိနိုင်ပါ။',
      'upgradeRequestButton': '{plan} သို့ အဆင့်မြှင့်ရန်',
      'upgradeBuyButton': '{plan} ဝယ်ယူရန်',
      'upgradeRenewButton': '{plan} သက်တမ်းတိုးရန်',
      'upgradeRequestIntro': 'သင် {plan} ကို အသုံးပြုလိုကြောင်း ကျွန်ုပ်တို့အဖွဲ့ကို အသိပေးပါမည်။ စီစဉ်ပေးရန် သင့်ထံ ဆက်သွယ်ပါမည်။',
      'upgradeRequestNoteLabel': 'မှတ်ချက် (မဖြည့်လည်းရသည်)',
      'upgradeRequestNoteHint': 'ပြောလိုသည်များရှိပါက ရေးပါ',
      'upgradeRequestSend': 'ပို့မည်',
      'upgradeRequestedOn': '{date} တွင် တောင်းဆိုထားပါသည်။ ကျွန်ုပ်တို့ ဆက်သွယ်ပါမည်။',
      'upgradeRequestFailed': 'သင့်တောင်းဆိုမှုကို မပို့နိုင်ပါ။ ထပ်ကြိုးစားကြည့်ပါ။',
      'upgradeRequestNoteTooLong': 'သင့်မှတ်ချက် ရှည်လွန်းပါသည်။ ပိုတိုအောင် ရေးပေးပါ။',
      'upgradeRequestViberLabel': 'Viber နံပါတ် (မဖြည့်လည်းရသည်)',
      'upgradeRequestViberHint': '09 123 456 789',
      'upgradeRequestViberInvalid': 'နိုင်ငံကုဒ်ပါသော Viber နံပါတ်ကို ထည့်ပါ (ဥပမာ +959123456789 သို့မဟုတ် 09 123 456 789)။',
      'upgradeRequestContactLine': 'Viber မှတစ်ဆင့် ဆက်သွယ်ပါမည်။ မဖြည့်ပါက သင့်အကောင့်အီးမေးလ် {email} သို့ အီးမေးလ်ပို့ပါမည်။',
      'upgradeRequestContactLineNoEmail': 'Viber မှတစ်ဆင့် ဆက်သွယ်ပါမည်။ မဖြည့်ပါက သင့်အကောင့်အီးမေးလ်သို့ အီးမေးလ်ပို့ပါမည်။',
      'upgradeRequestThanks': 'ကျေးဇူးတင်ပါသည်။ မကြာမီ ဆက်သွယ်ပါမည်။',
      'upgradeRequestedViber': '{date} တွင် တောင်းဆိုထားပါသည်။ Viber {number} သို့ ဆက်သွယ်ပါမည်။',
      'upgradeRequestedEmail': '{date} တွင် တောင်းဆိုထားပါသည်။ အီးမေးလ် {email} သို့ ဆက်သွယ်ပါမည်။',
      'planPriceRow': 'စျေးနှုန်း',
      'planPriceFree': 'အခမဲ့',
      'planPriceMonthly': '{price} / တစ်လ',
      'planPriceYearlyOr': 'သို့မဟုတ် {price} / တစ်နှစ်',
      'planPriceSave': '{percent}% သက်သာ',
      'upgradeBillingLabel': 'မည်သို့ ပေးချေလိုပါသလဲ?',
      'upgradeBillingMonthly': 'လစဉ် · {price}',
      'upgradeBillingYearly': 'နှစ်စဉ် · {price}',
      'upgradeRequestPriceChanged': 'စျေးနှုန်း ပြောင်းလဲသွားပါသည်။ ပြန်စစ်ဆေးပြီး ထပ်ကြိုးစားပါ။',
      'accountSuspendedTitle': 'သင့်အကောင့်ကို ရပ်ဆိုင်းထားပါသည်',
      'accountSuspendedBody': 'ဤအကောင့်ဖြင့် တိုးပွားကို ယခု အသုံးပြု၍ မရပါ။ သင့်ဒေတာများ လုံခြုံစွာ ရှိနေပြီး ဖျက်ထားခြင်း မရှိပါ။ မှားယွင်းနေသည်ဟု ထင်ပါက ကျွန်ုပ်တို့ထံ ဆက်သွယ်ပေးပါ။',
      'accountSuspendedCheckAgain': 'ပြန်စစ်ကြည့်ရန်',
      'accountSuspendedStill': 'သင့်အကောင့်ကို ရပ်ဆိုင်းထားဆဲ ဖြစ်ပါသည်။',
      'accountSuspendedBackToSignIn': 'အကောင့်ဝင်ရန် ပြန်သွားရန်',
      'ownerContactTitle': 'ကျွန်ုပ်တို့ကို တိုက်ရိုက်ဆက်သွယ်ပါ',
      'acceptedPaymentsTitle': 'လက်ခံသော ငွေပေးချေမှု',
      'acceptedPaymentsSemantics': 'KPay နှင့် WavePay ဖြင့် ငွေပေးချေနိုင်ပါသည်',
      'ownerContactEmail': 'အီးမေးလ်',
      'ownerContactViber': 'Viber',
      'ownerContactEmailFailed': 'အီးမေးလ်အက်ပ်ကို မဖွင့်နိုင်ပါ။ လိပ်စာကို ကူးယူထားပါသည်- {email}',
      'ownerContactViberFailed': 'Viber ကို မဖွင့်နိုင်ပါ။ နံပါတ်ကို ကူးယူထားပါသည်- {number}',
      'ownerContactTelegram': 'Telegram',
      'ownerContactFacebook': 'Facebook',
      'ownerContactMessenger': 'Messenger',
      'ownerContactTelegramFailed': 'Telegram ကို မဖွင့်နိုင်ပါ။ ဆက်သွယ်ရန်အချက်အလက်ကို ကူးယူထားပါသည်- {contact}',
      'ownerContactFacebookFailed': 'Facebook ကို မဖွင့်နိုင်ပါ။ လင့်ခ်ကို ကူးယူထားပါသည်- {link}',
      'ownerContactMessengerFailed': 'Messenger ကို မဖွင့်နိုင်ပါ။ လင့်ခ်ကို ကူးယူထားပါသည်- {link}',
      'voiceNothingHeard': 'ဘာမှ မကြားလိုက်ရပါ။ ထပ်ကြိုးစားကြည့်ပါ။',
      'voiceRetryHint': 'သင့်အသံသွင်းချက်ကို ဖတ်ပြီးပြီဖြစ်၍ ထပ်ကြိုးစားခြင်းသည် အသုံးပြုခွင့် ထပ်မံမကုန်ပါ။',
      'chatModeStandard': 'Standard',
      'chatModeAdvanced': 'Advanced',
      'chatAdvancedUsedUp': 'Advanced အသုံးပြုခွင့် {date} အထိ ကုန်သွားပါပြီ။ ဤအဖြေကို Standard မှ ပေးထားပါသည်။',
      'chatAdvancedUsedUpNoDate': 'Advanced အသုံးပြုခွင့် ယခုအတွက် ကုန်သွားပါပြီ။ ဤအဖြေကို Standard မှ ပေးထားပါသည်။',
      'insightLangEnglish': 'English',
      'insightLangMyanmar': 'မြန်မာ',
      'insightTabCustom': 'စိတ်ကြိုက်',
      'customInsightNew': 'စိတ်ကြိုက် သုံးသပ်ချက် အသစ်',
      'customInsightLockedTitle': 'စိတ်ကြိုက် သုံးသပ်ချက်များသည် Pro တွင် ပါဝင်ပါသည်',
      'customInsightLockedBody': 'နှစ်သက်ရာ ရက်စွဲများကို ရွေးပြီး မေးခွန်းမေးကာ သင့်ငွေကြေးအကြောင်း သိမ်းဆည်းထားသော အစီရင်ခံစာ ရယူပါ။',
      'customInsightUpgrade': 'Pro သို့ အဆင့်မြှင့်ရန်',
      'customRangeLast30Days': 'လွန်ခဲ့သော ရက် 30',
      'customRangeLast3Months': 'လွန်ခဲ့သော 3 လ',
      'customRangeThisYear': 'ဤနှစ် ယခုအထိ',
      'customRangePick': 'ရက်စွဲ ရွေးရန်',
      'customInstructionLabel': 'သင် ဘာသိချင်ပါသလဲ? (မဖြည့်လည်း ရပါသည်)',
      'customInstructionHint': 'ဥပမာ - ဘယ်နေရာမှာ ကုန်ကျစရိတ် လျှော့နိုင်မလဲ?',
      'customPresetWhereToSave': 'ဘယ်မှာ စုဆောင်းနိုင်မလဲ?',
      'customPresetComparePrevious': 'ယခင်ကာလနှင့် နှိုင်းယှဉ်ရန်',
      'customPresetBiggestChanges': 'အကြီးဆုံး ပြောင်းလဲမှုများ',
      'customPresetBudgetsGoals': 'ကျွန်ုပ်၏ ဘတ်ဂျက်နှင့် ပန်းတိုင်များ စစ်ဆေးရန်',
      'customInsightCreate': 'သုံးသပ်ချက် ဖန်တီးရန်',
      'customInsightCreating': 'သင့်သုံးသပ်ချက်ကို ဖန်တီးနေပါသည်။ အဆင်သင့်ဖြစ်သည်နှင့် အသိပေးပါမည်။',
      'customInsightReused': 'ဤသုံးသပ်ချက်ကို သင် ရှိပြီးသားဖြစ်သဖြင့် သိမ်းထားသည့်အတိုင်း ပြသပေးပါသည်။',
      'customRangeTooShort': 'အနည်းဆုံး ရက် 7 ရက် ရွေးပါ။',
      'customRangeTooLong': 'အများဆုံး 12 လ ရွေးပါ။',
      'customRangeInFuture': 'ရက်စွဲများသည် အနာဂတ်ဖြစ်၍ မရပါ။',
      'customRangeEndBeforeStart': 'ပြီးဆုံးရက်သည် စတင်ရက်ထက် စောနေပါသည်။',
      'customStatusPending': 'ဖန်တီးနေသည်…',
      'customStatusFailed': 'ဖန်တီး၍ မရခဲ့ပါ။ အသုံးပြုမှုထဲတွင် မရေတွက်ပါ။',
      'customStatusRefused': 'ဤအချက်ကို သင့်ငွေကြေးအချက်အလက်များမှ ဖြေကြားပေး၍ မရပါ',
      'customErrorPending': 'သင့်ယခင် စိတ်ကြိုက် သုံးသပ်ချက်ကို ဖန်တီးနေဆဲ ဖြစ်ပါသည်။',
      'customErrorAttempts':
          'ပြီးခဲ့သော ၂၄ နာရီအတွင်း ဖန်တီး၍ မရသော စိတ်ကြိုက် သုံးသပ်ချက် များလွန်းနေပါသည်။ နောက်မှ ထပ်ကြိုးစားပါ။',
      'customErrorAttemptsUntil':
          'ပြီးခဲ့သော ၂၄ နာရီအတွင်း ဖန်တီး၍ မရသော စိတ်ကြိုက် သုံးသပ်ချက် များလွန်းနေပါသည်။ {time} နောက်ပိုင်း ထပ်ကြိုးစားပါ။',
      'customErrorNoData': 'ဤရက်စွဲများအတွင်း ငွေသွင်းငွေထုတ် မရှိပါ။',
      'customInsightFullInsight': 'အပြည့်အစုံ သုံးသပ်ချက်',
      'customReportIncome': 'ဝင်ငွေ',
      'customReportSpending': 'ကုန်ကျစရိတ်',
      'customReportNet': 'အသားတင်',
      'customReportVsPrevious': 'ယခင်ကာလနှင့် နှိုင်းယှဉ်လျှင်',
      'customReportNoPrevious': 'နှိုင်းယှဉ်စရာ မရှိပါ',
      'customReportTopSpending': 'အများဆုံး သုံးစွဲမှုများ',
      'customReportDeleted': 'ဤစိတ်ကြိုက် သုံးသပ်ချက်ကို ဖျက်လိုက်ပါပြီ။',
      'customInsightDelete': 'ဖျက်ရန်',
      'customInsightDeleteConfirm': 'ဤစိတ်ကြိုက် သုံးသပ်ချက်ကို ဖျက်မလား?',
      'customInsightEmptyList': 'စိတ်ကြိုက် သုံးသပ်ချက် မရှိသေးပါ။',
      'customInsightLoadMore': 'ထပ်မံ တင်ရန်',
      'insightNextOn': 'နောက်သုံးသပ်ချက်: {date}',
      'weekdayMonday': 'တနင်္လာနေ့',
      'weekdayTuesday': 'အင်္ဂါနေ့',
      'weekdayWednesday': 'ဗုဒ္ဓဟူးနေ့',
      'weekdayThursday': 'ကြာသပတေးနေ့',
      'weekdayFriday': 'သောကြာနေ့',
      'weekdaySaturday': 'စနေနေ့',
      'weekdaySunday': 'တနင်္ဂနွေနေ့',

      // UI audit, batch B: text that used to be English-only
      'overShort': 'ကျော်လွန်',
      'ofAmount': '{amount} အနက်',
      'amountOfTotal': '{total} အနက် {amount}',
      'oneDay': '1 ရက်',
      'daysCount': '{n} ရက်',
      'oneDayAgo': '1 ရက်က',
      'daysAgoCount': '{n} ရက်က',
      'approachingBudgetBody': 'ဘတ်ဂျက်၏ {percent}% ကို သုံးပြီးပါပြီ။ သုံးစွဲမှုကို ဂရုတစိုက် စောင့်ကြည့်ပါ။',
      'againstCurrentCap': 'လက်ရှိ ကန့်သတ်ပမာဏနှင့် ယှဉ်လျှင် {amount}',
      'netLabel': 'အသားတင်',
      'savedLabel': 'စုမိ',
      'entriesLabel': 'စာရင်းများ',
      'perDayLabel': 'တစ်ရက်လျှင်',
      'daysCoveredLabel': 'ရက်အရေအတွက်',
      'oneEntry': 'စာရင်း 1 ခု',
      'entriesCount': 'စာရင်း {n} ခု',
      // Monday first: the last syllable of each day's name, as on Myanmar
      // calendars (the CLDR one-letter forms repeat "တ" for Sunday and Monday).
      'weekdayInitials': 'လာ,ဂါ,ဟူး,တေး,ကြာ,နေ,နွေ',
      'goalTypeSavings': 'ငွေစု',
      'goalTypeDebtReduction': 'အကြွေး လျှော့ချ',
      'goalTypeLargePurchase': 'ပစ္စည်းကြီး ဝယ်ယူ',
      'goalTypeSavingsHint': 'နောင်အတွက် ငွေဖယ်ထားရန်',
      'goalTypeDebtReductionHint': 'ပေးရန်ရှိသော အကြွေး ဆပ်ရန်',
      'goalTypeLargePurchaseHint': 'တစ်ခုခု ဝယ်ရန် ငွေစုရန်',
      'continueChatting': 'ဆက်လက် စကားပြောရန်',
      'askAboutYourFinances': 'သင့်ငွေကြေးအကြောင်း ဘာမဆို မေးပါ။',
      'heldForGoals': 'ရည်မှန်းချက်များအတွက် {amount} ထားရှိသည်',
      'nothingHeld': 'ထားရှိထားခြင်း မရှိပါ',
      'amountToGo': '{amount} ကျန်သေးသည်',
      'leftAfterThisGoal': 'ဤရည်မှန်းချက်အတွက် ဖယ်ထားပြီးနောက် {amount} ကျန်မည်',
      'familyNoLongerMember': 'ဒီမိသားစုထဲမှာ မရှိတော့သဖြင့် ကိုယ်ပိုင်စာရင်းကို ပြန်ပြောင်းထားပါတယ်။',
      'askAboutFamily': 'မိသားစုစာရင်းအကြောင်း ဖြေပေးပါတယ်',
      'familyChatGreeting': 'မိသားစုရဲ့ ငွေကြေးအကြောင်း မေးလို့ရပါတယ်။ ကိုယ်ပိုင်စာရင်းမဟုတ်ဘဲ မိသားစုစာရင်းကနေ ဖြေပေးမှာပါ။',
      'familySuggestionSpendMonth': 'ဒီလ မိသားစုအနေနဲ့ ဘယ်လောက်သုံးခဲ့လဲ?',
      'familySuggestionSpendOn': '{name} အတွက် ဘာတွေသုံးခဲ့လဲ?',
      'familySuggestionSpendKids': 'ကလေးတွေအတွက် ဘာတွေသုံးခဲ့လဲ?',
      'familyCustomInsightsShared': 'ဒီမှာ ပြုလုပ်တဲ့ အစီရင်ခံစာတွေကို မိသားစုအားလုံး ကြည့်နိုင်ပါတယ်။',
      'bookPersonal': 'ကိုယ်ပိုင်',
      'bookSheetTitle': 'ဘယ်စာရင်းကို ကြည့်မလဲ',
      'bookChipLabel': 'စာရင်း - {book}။ ပြောင်းရန် နှိပ်ပါ',
      'familyReadOnlyBanner': 'ပိုင်ရှင်၏ အစီအစဉ် ကုန်ဆုံးသွားသဖြင့် ဒီမိသားစုစာရင်းကို ကြည့်ရုံသာ ကြည့်နိုင်ပါတယ်။',
      'onlyAdminsChangeFamilyBudgets': 'မိသားစု ဘတ်ဂျက်များကို စီမံသူများသာ ပြောင်းလဲနိုင်ပါတယ်။',
      'onlyAdminsChangeFamilyGoals': 'မိသားစု ရည်မှန်းချက်များကို စီမံသူများသာ ပြောင်းလဲနိုင်ပါတယ်။',
      'addMoney': 'ငွေထည့်ရန်',
      'familyTitle': 'မိသားစု',
      'familyCreateOrJoin': 'မိသားစု ဖွဲ့ရန် သို့မဟုတ် ဝင်ရန်',
      'familyCreateTitle': 'မိသားစု ဖွဲ့ရန်',
      'familyCreateIntro': 'အိမ်ထောင်စု၏ ငွေကို မိသားစုစာရင်း တစ်ခုတည်းမှာ အတူ မှတ်ပါ။ ကိုယ်ပိုင်စာရင်းကိုတော့ ဘယ်သူမှ မမြင်ရပါ။',
      'familyNameLabel': 'မိသားစုအမည်',
      'familyCreateButton': 'မိသားစု ဖွဲ့မည်',
      'familyCreateNeedsPlan': 'မိသားစု ဖွဲ့ရန် Plus သို့မဟုတ် Pro အစီအစဉ် လိုပါတယ်။ မိသားစုထဲ ဝင်တာကတော့ အခမဲ့ပါ။',
      'familyInvitationsTitle': 'ဖိတ်ကြားချက်များ',
      'familyInvitationsPending': '{n} ခု စောင့်နေပါတယ်',
      'familyInvitationsNone': 'လောလောဆယ် ဖိတ်ကြားချက် မရှိပါ',
      'familyRoleOwner': 'ပိုင်ရှင်',
      'familyRoleAdmin': 'စီမံသူ',
      'familyRoleMember': 'အဖွဲ့ဝင်',
      'familyNameOnly': 'အမည်သာ',
      'familyFormer': 'ယခင်အဖွဲ့ဝင်',
      'familyYou': 'သင်',
      'familyMembersSection': 'အဖွဲ့ဝင်များ',
      'familyMembersCount': 'အဖွဲ့ဝင် {n}/{max}',
      'familyMembersOnly': 'အဖွဲ့ဝင် {n} ဦး', // needs native review
      'familyPlaceholdersSection': 'အမည်သာ အဖွဲ့ဝင်များ',
      'familyPlaceholdersHint': 'ကလေးငယ်များ၊ အဘိုးအဘွားများကဲ့သို့ အက်ပ်မသုံးသူများပါ။ စာရင်းများကို သူတို့အတွက်ဟု မှတ်နိုင်ပါတယ်။',
      'familyPendingInvitesSection': 'ဝင်ရန် စောင့်နေသူများ',
      'familyInviteAs': '{name} အဖြစ် ဝင်ပါမယ်',
      'familyInviteExpires': '{date} တွင် သက်တမ်းကုန်မည်',
      'familyCancelInvite': 'ဖိတ်ကြားချက် ပယ်ဖျက်ရန်',
      'familyInviteCancelled': 'ဖိတ်ကြားချက်ကို ပယ်ဖျက်လိုက်ပါပြီ။',
      'familyFormerSection': 'ယခင်အဖွဲ့ဝင်များ ({n})',
      'familyActionsSection': 'စီမံရန်',
      'familyRename': 'မိသားစုအမည် ပြောင်းရန်',
      'familyInviteAction': 'တစ်ယောက်ယောက်ကို ဖိတ်ရန်',
      'familyAddName': 'အမည် ထည့်ရန်',
      'familyAddNameHint': 'ဥပမာ မမ၊ အဘွား',
      'familyMemberNameLabel': 'အမည်',
      'familyHandOver': 'ပိုင်ရှင်အဖြစ် လွှဲပေးရန်',
      'familyHandOverNone': 'အကောင့်ရှိသော အခြားအဖွဲ့ဝင်သာ ပိုင်ရှင် ဖြစ်နိုင်ပါတယ်။ အရင်ဆုံး တစ်ယောက်ယောက်ကို ဖိတ်ပါ။',
      'familyHandOverConfirm': '{name} က ပိုင်ရှင် ဖြစ်လာပြီး သင်က စီမံသူ ဖြစ်သွားပါမယ်။',
      'familyHandOverPlanNote': 'မိသားစုစာရင်းက ပိုင်ရှင်၏ အစီအစဉ်အပေါ် မူတည်ပါတယ်။ {name} က အခမဲ့ အစီအစဉ် သုံးနေရင် Plus သို့မဟုတ် Pro မယူမချင်း မိသားစုစာရင်းကို အားလုံး ကြည့်ရုံသာ ကြည့်နိုင်ပါမယ်။', // needs native review
      'familyHandOverDone': 'ယခု {name} က ပိုင်ရှင် ဖြစ်ပါပြီ။',
      'familyLeave': 'မိသားစုမှ ထွက်ရန်',
      'familyLeaveConfirm': 'သင်ထည့်ခဲ့သော စာရင်းများနှင့် မိသားစုပိုက်ဆံအိတ်ထဲ ထည့်ခဲ့သောငွေများ ကျန်ရှိနေပါမယ်။ ကိုယ်ပိုင်စာရင်းကို မထိခိုက်ပါ။',
      'familyOwnerLeaveHint': 'သင်က ပိုင်ရှင်ဖြစ်လို့ မထွက်ခင် ပိုင်ရှင်အဖြစ် လွှဲပေးပါ။',
      'familyLeft': 'မိသားစုမှ ထွက်လိုက်ပါပြီ။',
      'familyDelete': 'မိသားစု ဖျက်ရန်',
      'familyDeleteWarning': 'မိသားစု၏ စာရင်းများ၊ ဘတ်ဂျက်များ၊ ရည်မှန်းချက်များနှင့် အဖွဲ့ဝင်များကို လူတိုင်းအတွက် ဖျက်ပါမယ်။ ကိုယ်ပိုင်စာရင်းများကို မထိပါ။ ငွေလွှဲမှုများလည်း ကိုယ်စီ မှတ်တမ်းထဲ ကျန်ပါမယ်။',
      'familyDeleteTypeName': 'အတည်ပြုရန် "{name}" ဟု ရိုက်ထည့်ပါ။',
      'familyDeleted': 'မိသားစုကို ဖျက်လိုက်ပါပြီ။',
      'familyMakeAdmin': 'စီမံသူ ခန့်ရန်',
      'familyRemoveAdmin': 'စီမံသူမှ ဖြုတ်ရန်',
      'familyRenameMember': 'အမည်ပြောင်းရန်',
      'familyRemoveMember': 'မိသားစုမှ ဖယ်ရှားရန်',
      'familyRemoveConfirmTitle': '{name} ကို ဖယ်ရှားမလား။',
      'familyRemoveConfirm': 'သူ့စာရင်းများနှင့် သူ့အတွက်ဟု မှတ်ထားသည်များ သူ့အမည်ဖြင့် မိသားစုစာရင်းထဲ ကျန်ရှိနေပါမယ်။',
      'familyInviteIntro': 'သူ တိုးပွားမှာ စာရင်းသွင်းထားတဲ့ အီးမေးလ်ကို ထည့်ပါ။ ဖိတ်ကြားချက်က {n} ရက် ခံပါတယ်။',
      'familyInviteThisIs': 'ဒီသူက…',
      'familyInviteSomeoneNew': 'လူသစ်',
      'familyInviteLinkHint': 'မိသားစုစာရင်းထဲ ရှိပြီးသားလား။ သူ့အမည်ကို ရွေးလိုက်ရင် သူ့အတွက် မှတ်ထားတဲ့ စာရင်းတွေ သူ့ဆီ ပါသွားပါမယ်။',
      'familyInviteSend': 'ပို့ရန်',
      'familyInviteSent': '{email} သို့ ဖိတ်ကြားချက် ပို့လိုက်ပါပြီ။',
      'familyInvitedBy': '{name} ထံမှ',
      'familyJoin': 'ဝင်ရန်',
      'familyDecline': 'ငြင်းရန်',
      'familyLeaveFirst': 'သင် မိသားစုတစ်ခုထဲမှာ ရှိနေပါပြီ။ နောက်တစ်ခုကို မဝင်ခင် လက်ရှိမိသားစုမှ ထွက်ပါ။',
      'familyJoined': '{name} ထဲ ဝင်လိုက်ပါပြီ။',
      'familyDeclined': 'ဖိတ်ကြားချက်ကို ငြင်းလိုက်ပါပြီ။',
      'familyDeleteAccountNote': 'သင့်မိသားစုမှ ထွက်သွားပါမယ်။ သင်ထည့်ခဲ့သော စာရင်းများ မိသားစုစာရင်းထဲ ကျန်ရှိနေပါမယ်။',
      'familyDeleteAccountNoteOwner': 'သင်ပိုင်သော မိသားစုကို အကြာဆုံး စီမံသူ (စီမံသူ မရှိလျှင် အကြာဆုံး အဖွဲ့ဝင်) ထံ လွှဲပေးပါမယ်။ ကျန်သူ မရှိလျှင် မိသားစုကို ဖျက်ပါမယ်။',
      // Family entries and transfers (Task 15)
      'addingToBook': '{book} စာရင်းထဲ ထည့်မည်',
      'forWhomLabel': 'ဘယ်သူ့အတွက်',
      'forWhomTitle': 'ဘယ်သူ့အတွက်လဲ',
      'forWhomHint': 'တစ်ယောက် သို့မဟုတ် အများကို ရွေးပါ၊ မဟုတ်ရင် မိသားစုတစ်ခုလုံးကို ရွေးပါ။',
      'wholeFamily': 'မိသားစုတစ်ခုလုံး',
      'familySpending': 'မိသားစု အသုံးစရိတ်',
      'familySpendingTotal': 'မိသားစုအတွက် သုံးစွဲငွေ',
      'familySpendingMore': '▲ {month}လထက် {percent}% ပိုများပါသည်',
      'familySpendingLess': '▼ {month}လထက် {percent}% လျော့နည်းပါသည်',
      'familySpendingSame': '{month}လနှင့် အတူတူ ဖြစ်ပါသည်',
      'familySpendingNoneBefore': '{month}လတွင် သုံးစွဲမှု မရှိခဲ့ပါ',
      'familySpendingNew': 'အသစ်',
      'familySpendingNoneThisMonth': 'ဤလတွင် မိသားစု သုံးစွဲမှု မရှိပါ။',
      'familySpendingNoneYet':
          'မိသားစု သုံးစွဲမှု မရှိသေးပါ။ မိသားစုစာအုပ်တွင် ထည့်သော သုံးစွဲမှုများကို လူအလိုက် ဤနေရာတွင် ပြပါမည်။',
      'familySpendingCurrency': 'ငွေကြေး',
      'familySpendingByCategory': 'အမျိုးအစားအလိုက်',
      'familySpendingTrend': 'ပြီးခဲ့သော ၆ လ',
      'familySpendingBiggest': 'အများဆုံး သုံးစွဲမှုများ',
      'familySpendingSharedWith': 'အခြား {count} ဦးနှင့် ခွဲဝေထားသည်',
      'familySpendingSharedWithOne': 'အခြား ၁ ဦးနှင့် ခွဲဝေထားသည်',
      'familySpendingAddedBy': 'ထည့်သူ - {names}',
      'whoWeSpentOn': 'ဘယ်သူ့အတွက် သုံးခဲ့သလဲ',
      'noFamilySpending': 'ဒီကာလမှာ မိသားစုအသုံးစရိတ် မရှိသေးပါ။',
      'addedByName': '{name} ထည့်ခဲ့သည်',
      'familyFormerName': '{name} (ယခင်အဖွဲ့ဝင်)',
      // needs native review
      'entryNotYoursReason': 'ဒီစာရင်းကို ထည့်ခဲ့သူသာ ပြင်နိုင်ပါတယ်။',
      'transferTitle': 'ငွေရွှေ့ခြင်း',
      'transferToFamily': 'မိသားစုပိုက်ဆံအိတ်သို့ ရွှေ့ထားသည်',
      'transferFromFamily': 'မိသားစုပိုက်ဆံအိတ်မှ ယူထားသည်',
      'familyDeletedItems': 'ဖျက်ထားသောအရာများ', // needs native review
      'familyDeletedRecent': 'ပြီးခဲ့သော ရက် ၃၀ အတွင်း {n} ခု', // needs native review
      'familyDeletedNone': 'မိသားစုစာရင်းမှ ဘာမှ မဖျက်ရသေးပါ။', // needs native review
      'familyDeletedBy': '{name} ဖျက်ခဲ့သည် · {date}', // needs native review
      'familyDeletedLoadMore': 'နောက်ထပ် ပြရန်', // needs native review
      'familyDeletedLoadFailed': 'ဖျက်ထားသောအရာများကို ဖွင့်၍မရပါ', // needs native review
      'familyDeletedEntry': 'ဖျက်ထားသော စာရင်း', // needs native review
      'familyDeletedGoal': 'ဖျက်ထားသော ရည်မှန်းချက်', // needs native review
      'familyDeletedBudget': 'ဖျက်ထားသော ဘတ်ဂျက်', // needs native review
      'familyDeletedMove': 'ပြန်ဖျက်ထားသော ငွေရွှေ့မှု', // needs native review
      'familyDeletedListedNote': 'မိသားစု၏ "ဖျက်ထားသောအရာများ" တွင် ပြပါမယ်။', // needs native review
      'transferMoveButton': 'ငွေရွှေ့မည်',
      'transferNotIncome': 'ငွေရွှေ့ခြင်းသည် ဝင်ငွေ သို့မဟုတ် သုံးငွေ မဟုတ်ပါ။ အကောင့်များအကြား ငွေရွှေ့ရုံသာ ဖြစ်ပါတယ်။',
      'transferDone': 'ငွေ ရွှေ့ပြီးပါပြီ။',
      'undoTransfer': 'ငွေရွှေ့ခြင်း ပြန်ရုပ်သိမ်းရန်',
      'undoTransferConfirm': 'နှစ်ဘက်လုံး ပျက်သွားပြီး ငွေက မူလအကောင့်ထဲ ပြန်ရောက်ပါမယ်။',
      'transferUndone': 'ငွေရွှေ့ခြင်းကို ပြန်ရုပ်သိမ်းပြီးပါပြီ။',
      'transferOnlyMakerUndo': 'ဤငွေရွှေ့ခြင်းကို ပြုလုပ်သူသာ ပြန်ရုပ်သိမ်းနိုင်ပါတယ်။',
      'maintenanceTitle': 'ပြုပြင်ထိန်းသိမ်းနေပါသည်',
      'maintenanceBackBy': '{time} တွင် ပြန်လည်အသုံးပြုနိုင်ပါမည်',
      'maintenanceRetry': 'ပြန်စစ်ကြည့်ရန်',
      'maintenanceSignIn': 'အကောင့်ဝင်ရန်',
      'signupsClosedTitle': 'အကောင့်သစ်ဖွင့်ခြင်းကို ယာယီရပ်ထားပါသည်',
      'accountsTitle': 'အကောင့်များ',
      'accountsEmpty': 'အကောင့် မရှိသေးပါ။ ကိုယ့်ငွေသား၊ ပိုက်ဆံအိတ်၊ ဘဏ်အကောင့်တွေကို ထည့်ပြီး တစ်ခုချင်း ဘယ်လောက်ရှိလဲ ကြည့်နိုင်ပါတယ်။',
      'accountsReloadFailed': 'အကောင့်တွေကို ပြန်လည်မရယူနိုင်ပါ။ ပြထားတဲ့ ပမာဏတွေ အဟောင်း ဖြစ်နေနိုင်ပါတယ်။',
      'accountAdd': 'အကောင့်ထည့်ရန်',
      'accountEdit': 'အကောင့်ပြင်ရန်',
      'accountName': 'အကောင့်အမည်',
      'accountKind': 'အမျိုးအစား',
      'accountKind_cash': 'ငွေသား',
      'accountKind_mobile_wallet': 'မိုဘိုင်းပိုက်ဆံအိတ်',
      'accountKind_bank': 'ဘဏ်',
      'accountKind_other': 'အခြား',
      'accountOpeningBalance': 'စတင်လက်ကျန်ငွေ',
      'accountArchivedSection': 'သိမ်းထားသော ({n})',
      'accountArchivedTag': 'သိမ်းထားသော',
      'accountArchive': 'သိမ်းထားရန်',
      'accountRestore': 'ပြန်ထုတ်ရန်',
      'accountSetBalance': 'လက်ကျန်ငွေ အမှန် သတ်မှတ်ရန်',
      'accountSetBalanceHint': 'ဤအကောင့်ထဲ အခုတကယ်ရှိတဲ့ ငွေပမာဏကို ရိုက်ထည့်ပါ။ ကွာနေတဲ့ပမာဏကို တိုးပွားက ပြင်ဆင်မှုအဖြစ် မှတ်ပေးပါမယ်။',
      'accountRealBalance': 'အမှန်လက်ကျန်ငွေ',
      'accountBalanceUpdated': 'လက်ကျန်ငွေ ပြင်ပြီးပါပြီ',
      'accountDeleteConfirm': 'ဤအကောင့်ကို ဖျက်မလား။ မှတ်တမ်း မရှိသေးသော အကောင့်ကိုသာ ဖျက်နိုင်ပါတယ်။',
      'accountDeleted': 'အကောင့်ကို ဖျက်ပြီးပါပြီ',
      'accountTotal': 'စုစုပေါင်း',
      'accountFamilyWallet': 'မိသားစု ပိုက်ဆံအိတ်',
      'accountHistoryTitle': '{name} မှတ်တမ်း',
      'accountHistoryEmpty': 'ဤအကောင့်တွင် မှတ်တမ်း မရှိသေးပါ',
      'accountBalanceAfter': 'လက်ကျန် {amount}',
      'accountLoadMore': 'ထပ်ကြည့်ရန်',
      'accountDragToReorder': 'ဆွဲ၍ အစီအစဉ်ပြောင်းရန်',
      'accountsYours': 'ကိုယ့်အကောင့်များ', // needs native review
      'accountsChangeOrder': 'အစီအစဉ်ပြောင်းရန်', // needs native review
      'accountMoneyIn': 'ဝင်ငွေ',
      'accountSpent': 'သုံးငွေ',
      'accountMovedIn': 'ရွှေ့ဝင်ငွေ',
      'accountMovedOut': 'ရွှေ့ထွက်ငွေ',
      'accountPaidForFamily': 'မိသားစုအတွက် ပေးချေငွေ',
      'accountStartBalance': 'အစ လက်ကျန်',
      'accountEndBalance': 'အဆုံး လက်ကျန်',
      'accountMostSpentOn': 'အသုံးအများဆုံး',
      'accountPreviousPeriod': 'ယခင်ကာလ',
      'accountNextPeriod': 'နောက်ကာလ',
      'accountBalanceTrend': 'လက်ကျန်ငွေ {start} မှ {end} သို့ ပြောင်းသွားသည်',
      'accountShareSpoken': '{currency} ငွေ စုစုပေါင်း၏ {percent}',
      'accountPaidFrom': 'ပေးချေသည့်အကောင့်',
      'accountReceivedInto': 'ငွေဝင်သည့်အကောင့်',
      'accountPaidBy': '{name} မှ ပေးချေထားသည်',
      'accountAll': 'အကောင့်အားလုံး',
      'accountByAccount': 'အကောင့်အလိုက်',
      'accountShareOfSpending': 'သုံးငွေ၏ {percent}',
      'accountShareOfIncome': 'ဝင်ငွေ၏ {percent}',
      'accountFilterSpoken': 'အကောင့်: {name}',
      'moveFrom': 'ငွေထုတ်မည့်အကောင့်',
      'moveTo': 'ငွေလက်ခံမည့်အကောင့်',
      'moveChooseAccount': 'အကောင့် ရွေးပါ',
      'moveMoreThanHeld': '{name} တွင် {amount} ရှိပါသည်။ ဆက်လက် ရွှေ့မလား?',
      'moveBetweenMine': 'ကိုယ်ပိုင်အကောင့်များအကြား',
      'moveMoneyHint': 'သင့်အကောင့်များအကြား၊ သို့မဟုတ် မိသားစုပိုက်ဆံအိတ်နှင့်',
      'moveIsPaymentNote': 'ဤငွေသည် မိသားစုဘေလ်တစ်ခုကို ပေးချေထားခြင်း ဖြစ်ပါတယ်။ ပြန်ရုပ်သိမ်းချင်ရင် ထိုဘေလ်ကို ဖျက်ပါ။',
      'moveNeedsAccounts': 'ငွေရွှေ့ရန် အကောင့်တစ်ခု အရင်ထည့်ပါ။',
      'voiceMoveChooseAccounts': 'ငွေရွှေ့မှုတစ်ခုချင်းစီအတွက် အကောင့်နှစ်ခုလုံးကို ရွေးပါ၊ ဒါမှမဟုတ် အမှန်ခြစ်ကို ဖြုတ်ပြီးမှ သိမ်းပါ။',
      'voiceMoveNeedsTwoAccounts': 'ငွေရွှေ့ဖို့ ငွေကြေးတူတဲ့ အကောင့်နှစ်ခု လိုပါတယ်။ ကျန်တာတွေကို သိမ်းချင်ရင် ဒီငွေရွှေ့မှုရဲ့ အမှန်ခြစ်ကို ဖြုတ်ပါ။',
      'voiceMoveAccountsLoadFailed': 'အကောင့်တွေကို မရယူနိုင်ပါ။',
      'openMenu': 'မီနူး ဖွင့်ရန်',
      'goBack': 'နောက်သို့',
      'notificationsUnread': 'အကြောင်းကြားချက်များ၊ မဖတ်ရသေးသည် {count} ခု',
      'showPassword': 'စကားဝှက်ကို ပြရန်',
      'hidePassword': 'စကားဝှက်ကို ဖျောက်ရန်',
      'deleteLastDigit': 'နောက်ဆုံးဂဏန်းကို ဖျက်ရန်',
      'sendMessage': 'ပို့ရန်',
      'starsOutOfFive': 'ကြယ် 5 ပွင့်တွင် {count} ပွင့်',
      'editNamed': '{name} ကို ပြင်ဆင်ရန်',
      'deleteNamed': '{name} ကို ဖျက်ရန်',
      'previousMonth': 'ယခင်လ',
      'nextMonth': 'နောက်လ',
      'clearDates': 'ရက်စွဲများကို ရှင်းလင်းရန်',
      'removeEndDate': 'ပြီးဆုံးမည့်ရက်ကို ဖယ်ရှားရန်',
      'saveThisOne': 'ဤတစ်ခုကို သိမ်းရန်',
      'removeNamed': '{name} ကို ဖယ်ရှားရန်', // needs native review
      // Search in the entries list
      'searchEntries': 'စာရင်းများတွင် ရှာရန်', // needs native review
      'clearSearch': 'ရှာဖွေမှုကို ရှင်းလင်းရန်', // needs native review
      'searchNoMatch': '"{text}" နှင့် ကိုက်ညီသော စာရင်း မရှိပါ', // needs native review
      'searchNoMatchFiltered': 'အပေါ်က စစ်ထုတ်မှုများလည်း ဖွင့်ထားသဖြင့် ၎င်းတို့ကြောင့် မပေါ်ခြင်း ဖြစ်နိုင်ပါသည်။', // needs native review
      'entriesLoadFailed': 'သင်၏ ငွေစာရင်းများကို တင်၍ မရပါ။',
      // Several entries at once, and splitting one
      'addAnotherEntry': 'နောက်ထပ် စာရင်းတစ်ခု ထည့်ရန်', // needs native review
      'clearEntry': 'ဤစာရင်းကို ရှင်းလင်းရန်', // needs native review
      'clearAddedAlert': 'ဤစာရင်းကို ထည့်ပြီးသား ဖြစ်ပါသည်။ ရှင်းလင်းပါက ၎င်းကို သိမ်းမည် မဟုတ်ပါ။', // needs native review
      'finishEntryFirst': 'ဖြည့်လက်စ စာရင်းကို အရင် ပြီးအောင်ဖြည့်ပါ သို့မဟုတ် ရှင်းလင်းပါ။ {problem}', // needs native review
      'startOver': 'အစမှ ပြန်စရန်', // needs native review
      'severalFull': 'တစ်ကြိမ်လျှင် စာရင်း {n} ခုအထိ ထည့်နိုင်ပါသည်။', // needs native review
      'onePhotoFull': 'ဓာတ်ပုံတစ်ပုံလျှင် ပေးချေမှု {n} ခုအထိ ဖတ်ပေးပါသည်။ ပိုရှိသေးပါက ကျန်သည်များအတွက် နောက်ထပ်ပုံတစ်ပုံ ထည့်ပါ။', // needs native review
      'severalFromWallet': '{account} ကို ရွေးထားသော်လည်း စာရင်းများစွာကို တစ်ခါတည်း ထည့်ရာတွင် မိသားစု ပိုက်ဆံအိတ်ကိုသာ သုံးနိုင်ပါသည်။ {account} ကို သုံးလိုပါက စာရင်းတစ်ခုချင်းစီ သိမ်းပါ။', // needs native review
      'notSavedYet': 'မသိမ်းရသေးပါ', // needs native review
      'oneStillUnsaved': 'အရင်တစ်ကြိမ်က သိမ်းပြီးသား ဖြစ်နေသဖြင့် ထို့နောက် ပြင်ထားသည်များကို မသိမ်းရသေးပါ။ ယခု သိမ်းပါက နောက်ထပ် စာရင်းတစ်ခုအဖြစ် ထည့်ပါမည်။ သိမ်းပြီးသား စာရင်းကို ပြင်လိုပါက ဤစာမျက်နှာကို ပိတ်ပြီး ထိုစာရင်းကို စာရင်းများထဲတွင် ဖွင့်ပါ။', // needs native review
      'severalStillUnsaved': 'အရင်တစ်ကြိမ်က သိမ်းပြီးသား ဖြစ်နေသဖြင့် ဤစာရင်းများကို မသိမ်းရသေးပါ။ သိမ်းပြီးသား ဖြစ်နိုင်သော စာရင်းများကို မှတ်သားပြထားပါသည်။ သိမ်းပြီးသားများကို ချန်ထားပြီး ကျန်သည်များကို သိမ်းပါ။', // needs native review
      'severalLookFirst': 'အရင်တစ်ကြိမ်က သိမ်းပြီးသား ဖြစ်နေသဖြင့် ဤစာရင်းများကို မသိမ်းရသေးပါ။ အချို့မှာ မှတ်သားမပြထားသော်လည်း သိမ်းပြီးသား ဖြစ်နိုင်ပါသည်။ မသေချာပါက ဤစာမျက်နှာကို ပိတ်ပြီး စာရင်းများထဲတွင် အရင်ကြည့်ပါ။', // needs native review
      'rowSentBefore': 'အရင်က ပို့ထားပြီး သိမ်းပြီးသား ဖြစ်နိုင်ပါသည်။', // needs native review
      'splitAlreadyDone': 'အရင်တစ်ကြိမ်က ဤစာရင်းကို ခွဲပြီးသား ဖြစ်နေသဖြင့် ဤအပိုင်းများကို မသိမ်းပါ။ ဤစာမျက်နှာကို ပိတ်ပြီး သိမ်းထားသော အပိုင်းများကို စာရင်းများထဲတွင် ပြင်ပါ။', // needs native review
      'splitNotYet': 'စာရင်းခွဲခြင်းကို မသုံးနိုင်သေးပါ။ မည်သည့်အရာမျှ မပြောင်းလဲပါ။ နောက်မှ ထပ်ကြိုးစားပါ။', // needs native review
      'rowsToFix': 'မပြည့်စုံသေးသော အတန်းများ ရှိပါသည်။ အနီရောင်ဖြင့် ပြထားသည်များကို ပြင်ပါ။', // needs native review
      'amountTooManyDecimals': '{currency} အတွက် ဒဿမဂဏန်း များနေသည်', // needs native review
      'split': 'ခွဲရန်', // needs native review
      'splitHint': 'အမျိုးအစားများစွာသို့ ခွဲဝေရန်', // needs native review
      'splitTitle': 'စာရင်းကို ခွဲရန်', // needs native review
      'splitExplain': 'အပိုင်းတစ်ခုချင်းစီသည် ရက်စွဲနှင့် အကောင့်တူသော သီးခြားစာရင်း ဖြစ်သွားပါမည်။', // needs native review
      'splitTotal': 'ခွဲဝေရန် ပမာဏ: {amount}', // needs native review
      'splitLeft': 'ခွဲဝေရန် ကျန်ငွေ: {amount}', // needs native review
      'splitOver': '{amount} ပိုနေသည်', // needs native review
      'splitDone': 'အားလုံး ခွဲဝေပြီးပါပြီ', // needs native review
      'splitPart': 'အပိုင်း {n}', // needs native review
      'splitTakeRest': 'ဤအပိုင်းကို {amount} ထားရန်', // needs native review
      'splitAddPart': 'အပိုင်း ထပ်ထည့်ရန်', // needs native review
      'splitNeedsTwo': 'ခွဲရန် အနည်းဆုံး အပိုင်းနှစ်ခု လိုပါသည်။', // needs native review
      'splitSaveFirst': 'ပြင်ဆင်ချက်များကို အရင်သိမ်းပြီးမှ စာရင်းကို ခွဲပါ။', // needs native review
      // Daily reminder
      'dailyReminder': 'နေ့စဉ် သတိပေးချက်', // needs native review
      'dailyReminderDesc': 'ယနေ့ ငွေသုံးခဲ့သလားဟု တစ်နေ့တစ်ကြိမ် မေးပေးမည်', // needs native review
      'dailyReminderTime': 'သတိပေးမည့် အချိန်', // needs native review
      'dailyReminderResetNote': 'သင်၏ နေ့စဉ် သတိပေးချက်ကို ပိတ်ပါမည်။', // needs native review
      'dailyReminderUnavailable': 'နေ့စဉ် သတိပေးချက်ကို ယခု အသုံးပြု၍ မရသေးပါ။', // needs native review
      'dailyReminderBlocked': 'သင့်ဖုန်းတွင် ဤအက်ပ်၏ အကြောင်းကြားချက်များကို ပိတ်ထားသဖြင့် သတိပေးချက် ရောက်လာမည် မဟုတ်ပါ။', // needs native review
      'dailyReminderOnWeb': 'ဝဘ်တွင် အကြောင်းကြားချက် စာရင်းထဲ၌သာ မြင်ရပါမည်။ ဖုန်းအက်ပ်တွင်သာ အသိပေးချက် ပေါ်လာပါမည်။', // needs native review
      // Welcome guide
      'welcomeGuide': 'ကြိုဆိုလမ်းညွှန်', // needs native review
      'welcomeGuideHint': 'ပထမအဆင့်များကို ပြန်ကြည့်ရန်', // needs native review
      'welcomePage': 'စာမျက်နှာ {total} ခုအနက် {n}', // needs native review
      'welcomeSkip': 'ကျော်ရန်', // needs native review
      'welcomeNext': 'ရှေ့သို့', // needs native review
      'welcomeGoOn': 'မသိမ်းဘဲ ရှေ့ဆက်ရန်', // needs native review
      'welcomeHelloTitle': 'တိုးပွားမှ ကြိုဆိုပါတယ်', // needs native review
      'welcomeHelloBody':
          'ကျွန်တော် ကိုတိုးပွားပါ။ ဝင်ငွေနဲ့ သုံးငွေကို မှတ်ထားပါ၊ ငွေတွေ ဘယ်ရောက်သွားလဲ ကျွန်တော် ပြပေးပါမယ်။ ဘတ်ဂျက်၊ ရည်မှန်းချက်နဲ့ မိသားစုစာအုပ်ကိုလည်း လိုတဲ့အခါ သုံးနိုင်ပါတယ်။', // needs native review
      'welcomeCurrencyTitle': 'သင် အဓိကသုံးသော ငွေကြေး', // needs native review
      'welcomeCurrencyBody': 'ဘယ်ငွေကြေးကို အများဆုံး သုံးပါသလဲ။ အခြားငွေကြေးများဖြင့်လည်း စာရင်းမှတ်နိုင်ပါတယ်။', // needs native review
      'welcomeAccountsTitle': 'သင့်အကောင့်များကို ထည့်ပါ', // needs native review
      'welcomeAccountsBody': 'လက်ကျန်ငွေ မှန်ရန် ယခု ရှိတဲ့ ငွေ ထည့်ပါ။', // needs native review
      'welcomeAccountsLater': 'နောက်မှလည်း ဆက်တင်များတွင် ထည့်နိုင်ပါတယ်။', // needs native review
      'welcomeAmountNow': 'ယခု ရှိငွေ', // needs native review
      'welcomeAddAccount': 'နောက်ထပ် အကောင့် ထည့်ရန်', // needs native review
      'welcomeAccountKind': 'ဘယ်လို အကောင့်လဲ', // needs native review
      'welcomeTakeOut': 'ဤအကောင့်ကို ဖယ်ရန်', // needs native review
      'accountNameNeeded': 'ဤအကောင့်ကို အမည်ပေးပါ။', // needs native review
      'accountNameTooLong': 'ဤအမည်သည် ရှည်လွန်းပါသည်။ ပိုတိုသော အမည် ပေးပါ။', // needs native review
      'accountNameTwice': 'အကောင့်နှစ်ခု၏ အမည်မှာ {name} ဖြစ်နေပါသည်။ အမည် မတူအောင် ပေးပါ။', // needs native review
      'welcomeReminderTitle': 'နေ့တိုင်း သတိပေးရမလား', // needs native review
      'welcomeReminderBody':
          'သုံးငွေကို သုံးတဲ့နေ့မှာပဲ မှတ်ရင် အလွယ်ဆုံးပါ။ သင်ရွေးတဲ့ အချိန်မှာ တစ်နေ့တစ်ကြိမ် ကျွန်တော် မေးပေးနိုင်ပါတယ်။', // needs native review
      'welcomeReminderNotRead': 'သင်၏ သတိပေးချက်ကို တင်၍ မရပါ။', // needs native review
      'welcomeReadyTitle': 'အားလုံး အဆင်သင့်ပါပြီ', // needs native review
      'welcomeReadyBody': 'ပထမဆုံး စာရင်းကို အခုထည့်ပါ၊ သို့မဟုတ် အရင်ဆုံး လျှောက်ကြည့်ပါ။', // needs native review
      'welcomeFirstEntry': 'ပထမဆုံး စာရင်း ထည့်ရန်', // needs native review
      'welcomeGoHome': 'ပင်မစာမျက်နှာသို့', // needs native review
      // Excel export
      'excelOneRowEach': 'စာရင်းတစ်ခုကို တစ်ကြောင်းစီ', // needs native review
      'excelSaved': 'Excel ဖိုင် ဒေါင်းလုဒ်လုပ်ပြီးပါပြီ', // needs native review
      'excelFailed': 'Excel ဖိုင် ဒေါင်းလုဒ်လုပ်၍ မရပါ:', // needs native review
      'excelNoEntries': 'ဤကာလတွင် စာရင်း မရှိပါ။', // needs native review
      'excelUnavailable': 'Excel ဖိုင်ကို ယခု အသုံးပြု၍ မရသေးပါ။', // needs native review
      'noAppToOpenFile': 'ဤဖိုင်ကို ဖွင့်နိုင်သော အက်ပ် ဤဖုန်းတွင် မရှိပါ။', // needs native review
      // Counts, and what could not be read
      'oneCategory': 'အမျိုးအစား 1 ခု', // needs native review
      'categoriesCount': 'အမျိုးအစား {n} ခု', // needs native review
      'oneSubCategory': 'အမျိုးအစားခွဲ 1 ခု', // needs native review
      'subCategoriesCount': 'အမျိုးအစားခွဲ {n} ခု', // needs native review
      'oneMonth': '1 လ', // needs native review
      'monthsCount': '{n} လ', // needs native review
      'repeatStaysAsItIs': 'ဤစာရင်းကိုသာ ဖျက်မည်။ ၎င်း၏ ထပ်တလဲလဲသည် ထပ်တလဲလဲများ တွင် ရှိမြဲရှိမည်။', // needs native review
      'goalsLoadFailed': 'သင်၏ ရည်မှန်းချက်များကို တင်၍ မရပါ။', // needs native review
    }
  };

  String translate(String key) {
    return _localizedValues[locale.languageCode]?[key] ?? key;
  }

  String get toePwar => translate('toePwar');
  String get welcomeBack => translate('welcomeBack');
  String get totalBalance => translate('totalBalance');
  String get available => translate('available');
  String get allocatedToGoals => translate('allocatedToGoals');
  String get inflow => translate('inflow');
  String get outflow => translate('outflow');
  String get aiAssistant => translate('aiAssistant');
  String get getPersonalizedInsights => translate('getPersonalizedInsights');
  String get aiInsights => translate('aiInsights');
  String get viewComprehensiveAnalysis => translate('viewComprehensiveAnalysis');
  String get recentTransactions => translate('recentTransactions');
  String get seeMore => translate('seeMore');
  String get noTransactions => translate('noTransactions');
  String get tapToAddFirst => translate('tapToAddFirst');
  String get addTransaction => translate('addTransaction');
  String get manualEntry => translate('manualEntry');
  String get typeTransactionDetails => translate('typeTransactionDetails');
  String get voiceInput => translate('voiceInput');
  String get speakYourTransaction => translate('speakYourTransaction');
  String get scanReceipt => translate('scanReceipt');
  String get takeUploadPhoto => translate('takeUploadPhoto');
  String get transactionAdded => translate('transactionAdded');
  String get transactionUpdated => translate('transactionUpdated');
  String get transactionDeleted => translate('transactionDeleted');
  String get dashboard => translate('dashboard');
  String get autoCreated => translate('autoCreated');
  String get viewAllCurrencies => translate('viewAllCurrencies');
  String get allCurrencyBalances => translate('allCurrencyBalances');
  String get defaultBalance => translate('default');



  // Drawer Navigation Getters
  String get drawerWelcome => translate('drawerWelcome');
  String get drawerLogout => translate('drawerLogout');
  String get dialogCancel => translate('dialogCancel');
  String get dialogLogoutConfirm => translate('dialogLogoutConfirm');
  String get transactions => translate('transactions');
  String get goals => translate('goals');
  String get budgets => translate('budgets');
  String get inflowAnalytics => translate('inflowAnalytics');
  String get outflowAnalytics => translate('outflowAnalytics');
  String get financialReports => translate('financialReports');
  String get settings => translate('settings');
  String get expiresOn => translate('expiresOn');

  // Add Transaction Screen Getters
  String get addTransactionTitle => translate('addTransactionTitle');
  String get amountLabel => translate('amountLabel');
  String get currency => translate('currency');
  String get convertCurrency => translate('convertCurrency');
  String get current => translate('current');
  String get selectTargetCurrency => translate('selectTargetCurrency');
  String get convertTo => translate('convertTo');
  String get exchangeRate => translate('exchangeRate');
  String get convert => translate('convert');
  String get dateLabel => translate('dateLabel');
  String get categoryLabel => translate('categoryLabel');
  String get selectMainCategoryHint => translate('selectMainCategoryHint');
  String get selectSubCategoryHint => translate('selectSubCategoryHint');
  String get descriptionLabel => translate('descriptionLabel');
  String get descriptionHint => translate('descriptionHint');
  String get addOutflowButton => translate('addOutflowButton');
  String get addInflowButton => translate('addInflowButton');
  String get validationAmountRequired => translate('validationAmountRequired');
  String get validationAmountInvalid => translate('validationAmountInvalid');
  String get validationAmountPositive => translate('validationAmountPositive');
  String get validationMainCategoryRequired => translate('validationMainCategoryRequired');
  String get validationSubCategoryRequired => translate('validationSubCategoryRequired');
  String get repeatFrequency => translate('repeatFrequency');
  String get dayOfMonth => translate('dayOfMonth');
  String get daily => translate('daily');
  String get weekly => translate('weekly');
  String get monthly => translate('monthly');
  String get annually => translate('annually');
  String get dailyDes => translate('dailyDes');
  String get weeklyDes => translate('weeklyDes');
  String get monthlyDes => translate('monthlyDes');
  String get annuallyDes => translate('annuallyDes');
  String get endDate => translate('endDate');
  String get next5Occurrences => translate('next5Occurrences');
  String get enterAmountBeforeConverting => translate('enterAmountBeforeConverting');
  String get preview => translate('preview');
  String get convertCurrencyRequired => translate('convertCurrencyRequired');
  String get convertRateRequired => translate('convertRateRequired');
  String get pleaseEnterValidExchangeRate => translate('pleaseEnterValidExchangeRate');
  String get pleaseEnterValidAmount => translate('pleaseEnterValidAmount');
  String get neverEnds => translate('neverEnds');





  // Edit Transaction Screen Getters
  String get editTransactionTitle => translate('editTransactionTitle');
  String get deleteTransactionTitle => translate('deleteTransactionTitle');
  String get deleteConfirmMessage => translate('deleteConfirmMessage');
  String get autoCreatedTransactionTitle => translate('autoCreatedTransactionTitle');
  String get autoCreatedDescriptionRecurring => translate('autoCreatedDescriptionRecurring');
  String get autoCreatedDescriptionDisabled => translate('autoCreatedDescriptionDisabled');
  String get stopFutureAutoCreation => translate('stopFutureAutoCreation');
  String get viewParentTransaction => translate('viewParentTransaction');
  String get stopRecurringDialogTitle => translate('stopRecurringDialogTitle');
  String get stopRecurringDialogContent => translate('stopRecurringDialogContent');
  String get stopRecurringDialogInfo => translate('stopRecurringDialogInfo');
  String get stopRecurringButton => translate('stopRecurringButton');
  String get stoppingRecurrence => translate('stoppingRecurrence');
  String get pleaseWait => translate('pleaseWait');
  String get successTitle => translate('successTitle');
  String get successAutoCreationStopped => translate('successAutoCreationStopped');
  String get errorTitle => translate('errorTitle');
  String get errorLoadParentFailed => translate('errorLoadParentFailed');
  String get updateTransactionButton => translate('updateTransactionButton');
  String get selectCurrencyT => translate('selectCurrencyT');
  String get recurringScheduleStopped => translate('recurringScheduleStopped');
  String get recurringSettingsStopDes => translate('recurringSettingsStopDes');
  String get dismiss => translate('dismiss');


  // Image Input Screen Getters
  String get imageInputTitle => translate('imageInputTitle');
  String get planFeatureLockedTitle => translate('planFeatureLockedTitle');
  String get planUpgradeDescImg => translate('planUpgradeDescImg');
  String get upgradeNowButton => translate('upgradeNowButton');
  String get tapToAddImagePlaceholder => translate('tapToAddImagePlaceholder');
  String get cameraOrGalleryPlaceholder => translate('cameraOrGalleryPlaceholder');
  String get chooseDifferentImageButton => translate('chooseDifferentImageButton');
  String get analyzingReceipt => translate('analyzingReceipt');
  String get extractedTransactionTitle => translate('extractedTransactionTitle');
  String get dataLabelType => translate('dataLabelType');
  String get dataLabelAmount => translate('dataLabelAmount');
  String get dataLabelCategory => translate('dataLabelCategory');
  String get dataLabelDate => translate('dataLabelDate');
  String get dataLabelDescription => translate('dataLabelDescription');
  String get aiReasoningLabel => translate('aiReasoningLabel');
  String get confidenceLabel => translate('confidenceLabel');
  String get saveTransactionButton => translate('saveTransactionButton');
  /// What Save says when [n] entries are ticked.
  String saveTickedButton(int n) =>
      n > 1 ? translate('saveEntriesButton').replaceAll('{n}', '$n') : saveTransactionButton;
  String get errorCaptureImage => translate('errorCaptureImage');
  String get errorPickImage => translate('errorPickImage');
  String get chooseImageSourceModalTitle => translate('chooseImageSourceModalTitle');
  String get cameraListTileTitle => translate('cameraListTileTitle');
  String get cameraListTileSubtitle => translate('cameraListTileSubtitle');
  String get galleryListTileTitle => translate('galleryListTileTitle');
  String get galleryListTileSubtitle => translate('galleryListTileSubtitle');

  // Voice Input Screen Getters
  String get voiceInputTitle => translate('voiceInputTitle'); // Used for the screen title
  String get planUpgradeDescVoice => translate('planUpgradeDescVoice');
  String get recordingStatus => translate('recordingStatus');
  String get tapToRecordStatus => translate('tapToRecordStatus');
  String get transcriptionTitle => translate('transcriptionTitle');
  String get errorStartRecording => translate('errorStartRecording');
  String get microphoneAccessDenied => translate('microphoneAccessDenied');
  String get errorStopRecording => translate('errorStopRecording');
  String get analyzingTransactions => translate('analyzingTransactions');


  // Transactions List Screen Getters
  String get allTransactionsTitle => translate('allTransactionsTitle');
  String get filtersSectionTitle => translate('filtersSectionTitle');
  String get transactionTypeFilterLabel => translate('transactionTypeFilterLabel');
  String get filterChipAll => translate('filterChipAll');
  String get dateRangeFilterLabel => translate('dateRangeFilterLabel');
  String get selectDateRangeButton => translate('selectDateRangeButton');
  String get loadingMoreIndicator => translate('loadingMoreIndicator');
  String get loadingFigures => translate('loadingFigures');
  String get homeLoadFailed => translate('homeLoadFailed');
  String get emptyStateTitle => translate('emptyStateTitle');
  String get emptyStateSubtitle => translate('emptyStateSubtitle');
  String get clearAllFiltersButton => translate('clearAllFiltersButton');
  String get clearDateFilterTooltip => translate('clearDateFilterTooltip');
  String get addTransactionFabTooltip => translate('addTransactionFabTooltip');
  String get currencyFilter => translate('currencyFilter');


  //Goals screen getters
  String get financialGoals => translate('financialGoals');
  String get goalsSummary => translate('goalsSummary');
  String get active => translate('active');
  String get achieved => translate('achieved');
  String get total => translate('total');
  String get byCurrency => translate('byCurrency');
  String get availableBalance => translate('availableBalance');
  String get forGoals => translate('forGoals');
  String get availableForGoals => translate('availableForGoals');
  String get selected => translate('selected');
  String get goalCreatedSuccessfully => translate('goalCreatedSuccessfully');
  String get goalDeletedSuccessfully => translate('goalDeletedSuccessfully');
  String get noGoalsYet => translate('noGoalsYet');
  String get noGoalsToShow => translate('noGoalsToShow');
  String get goalsFilterHint => translate('goalsFilterHint');
  String get createGoalGetStarted => translate('createGoalGetStarted');




  //Add goal screen getters
  String get createNewGoal => translate('createNewGoal');
  String get goalName => translate('goalName');
  String get goalType => translate('goalType');
  String get targetAmount => translate('targetAmount');
  String get initialContribution => translate('initialContribution');
  String get targetDate => translate('targetDate');
  String get createGoal => translate('createGoal');
  String get failedToCreateGoal => translate('failedToCreateGoal');
  String get pleaseEnterAGoalName => translate('pleaseEnterAGoalName');
  String get pleaseEnterTargetAmount => translate('pleaseEnterTargetAmount');
  String get pleaseEnterAValidAmount => translate('pleaseEnterAValidAmount');
  String get insufficientBalance => translate('insufficientBalance');
  String get selectTargetDate => translate('selectTargetDate');
  String get egEmergencyFund => translate('egEmergencyFund');


  //Goal detail screen getters
  String get fundsAddedSuccessfully => translate('fundsAddedSuccessfully');
  String get fundsWithdrawnSuccessfully => translate('fundsWithdrawnSuccessfully');
  String get manageFunds => translate('manageFunds');
  String get currentProgress => translate('currentProgress');
  String get currentAmount => translate('currentAmount');
  String get remaining => translate('remaining');
  String get targetDateDetail => translate('targetDateDetail');
  String get created => translate('created');
  String get withdraw => translate('withdraw');
  String get add => translate('add');
  String get editGoal => translate('editGoal');
  String get enterAGoalName => translate('enterAGoalName');
  String get goalUpdatedSuccessfully => translate('goalUpdatedSuccessfully');
  String get failedToUpdateGoal => translate('failedToUpdateGoal');
  String get save => translate('save');
  String get deleteGoal => translate('deleteGoal');
  String get deleteGoalConfirmation => translate('deleteGoalConfirmation');
  String get delete => translate('delete');
  String get failedToDeleteGoal => translate('failedToDeleteGoal');
  String get goalDetails => translate('goalDetails');
  String get goalInformation => translate('goalInformation');
  String get goalHistory => translate('goalHistory');
  String get goalHistoryTitle => translate('goalHistoryTitle');
  String get goalEntryStartedWith => translate('goalEntryStartedWith');
  String get goalEntryCarriedOver => translate('goalEntryCarriedOver');
  String get goalHistoryEmpty => translate('goalHistoryEmpty');
  String goalHistoryShowAll(int n) => translate('goalHistoryShowAll').replaceAll('{n}', '$n');
  String get goalHistoryLoadFailed => translate('goalHistoryLoadFailed');


  //budgets screen getter
  String get budgetCreatedSuccessfully => translate('budgetCreatedSuccessfully');
  String get budgetDeletedSuccessfully => translate('budgetDeletedSuccessfully');
  String get budgetSummary => translate('budgetSummary');
  String get exceeded => translate('exceeded');
  String get allCurrencies => translate('allCurrencies');
  String get createNewBudget => translate('createNewBudget');
  String get upcoming => translate('upcoming');
  String get exceededCap => translate('exceededCap');
  String get completed => translate('completed');
  String get activeCap => translate('activeCap');
  String get auto => translate('auto');
  String get noBudgetsYet => translate('noBudgetsYet');
  String get noActiveBudgets => translate('noActiveBudgets');
  String get noBudgetsInCurrency => translate('noBudgetsInCurrency');
  String get budgetsFilterHint => translate('budgetsFilterHint');
  String get createYourFirstBudget => translate('createYourFirstBudget');



  //create budget screen getters
  String get categoryAlreadyExists => translate('categoryAlreadyExists');
  String get selectEndDate => translate('selectEndDate');
  String get addOneCategoryBudget => translate('addOneCategoryBudget');
  String get failedToCreateBudget => translate('failedToCreateBudget');
  String get createBudget => translate('createBudget');
  String get selectCurrency => translate('selectCurrency');
  String get pleaseSelectCurrency => translate('pleaseSelectCurrency');
  String get aiFeatures => translate('aiFeatures');
  String get getAiPoweredBudgetSuggestions => translate('getAiPoweredBudgetSuggestions');
  String get tapToUseAiBudgetSuggestions => translate('tapToUseAiBudgetSuggestions');
  String get context => translate('context');
  String get addContext => translate('addContext');
  String get generateAiBudget => translate('generateAiBudget');
  String get aiWillAnalyzeAndSuggestBudgets => translate('aiWillAnalyzeAndSuggestBudgets');
  String get budgetName => translate('budgetName');
  String get enterBudgetName => translate('enterBudgetName');
  String get budgetPeriod => translate('budgetPeriod');
  String get week => translate('week');
  String get month => translate('month');
  String get year => translate('year');
  String get custom => translate('custom');
  String get startDate => translate('startDate');
  String get endDateNoOp => translate('endDateNoOp');
  String get autoCreateNextBudget => translate('autoCreateNextBudget');
  String get automaticallyCreateNewBudget => translate('automaticallyCreateNewBudget');
  String get enableAutoCreate => translate('enableAutoCreate');
  String get chooseHowToCreateNextBudget => translate('chooseHowToCreateNextBudget');
  String get useCurrentCategories => translate('useCurrentCategories');
  String get keepTheSameBudgetAmounts => translate('keepTheSameBudgetAmounts');
  String get aiOptimizedBudget => translate('aiOptimizedBudget');
  String get aiAnalyzesSpendingAndSuggestsAmounts => translate('aiAnalyzesSpendingAndSuggestsAmounts');
  String get categoryBudgets => translate('categoryBudgets');
  String get noCategoriesAddedYet => translate('noCategoriesAddedYet');
  String get totalBudget => translate('totalBudget');
  String get addCategoryBudget => translate('addCategoryBudget');
  String get editCategoryBudget => translate('editCategoryBudget');
  String get subCategory => translate('subCategory');
  String get allNoFilter => translate('allNoFilter');
  String get budgetAmount => translate('budgetAmount');
  String get enterAmount => translate('enterAmount');
  String get notesThisBudget => translate('notesThisBudget');
  String get egMonthlyExpenses => translate('egMonthlyExpenses');
  String get egTravelingHolidaySeason => translate('egTravelingHolidaySeason');




  //edit budget screen getters
  String get budgetUpdatedSuccessfully => translate('budgetUpdatedSuccessfully');
  String get failedToUpdateBudget => translate('failedToUpdateBudget');
  String get editBudget => translate('editBudget');
  String get budgetPeriodC => translate('budgetPeriodC');
  String get period => translate('period');
  String get duration => translate('duration');
  String get currencyC => translate('currencyC');
  String get newTotalBudget => translate('newTotalBudget');
  String get currentTotal => translate('currentTotal');
  String get saveChanges => translate('saveChanges');



  //budget detail screen getters
  String get deleteBudget => translate('deleteBudget');
  String get deleteBudgetAlert => translate('deleteBudgetAlert');
  String get deleted => translate('deleted');
  String get failedToDeleteBudget => translate('failedToDeleteBudget');
  String get startsIn => translate('startsIn');
  String get ended => translate('ended');
  String get daysRemaining => translate('daysRemaining');
  String get budgetDetails => translate('budgetDetails');
  String get budgetWasAutomaticallyCreatedAi => translate('budgetWasAutomaticallyCreatedAi');
  String get budgetWasAutomaticallyCreatedPrevious => translate('budgetWasAutomaticallyCreatedPrevious');
  String get autoCreateEnabled => translate('autoCreateEnabled');
  String get nextBudgetWillBeAiOptimized => translate('nextBudgetWillBeAiOptimized');
  String get nextBudgetWillUseSameAmounts => translate('nextBudgetWillUseSameAmounts');
  String get budgetExceeded => translate('budgetExceeded');
  String get budgetExceededAlert => translate('budgetExceededAlert');
  /// Badge for a budget whose total is within its cap but [n] categories aren't.
  String categoriesOverBadge(int n) =>
      n == 1 ? translate('oneCategoryOverBadge') : translate('categoriesOverBadge').replaceAll('{n}', '$n');
  String categoriesOverTitle(int n) =>
      n == 1 ? translate('oneCategoryOverTitle') : translate('categoriesOverTitle').replaceAll('{n}', '$n');
  /// [names] is the comma-separated list of the categories over their caps.
  String categoriesOverBody(int n, String names) =>
      (n == 1 ? translate('oneCategoryOverBody') : translate('categoriesOverBody')).replaceAll('{names}', names);
  String overByAmount(String amount) => translate('overByAmount').replaceAll('{amount}', amount);
  String get approachingBudgetLimit => translate('approachingBudgetLimit');
  String get used => translate('used');
  String get deleting => translate('deleting');
  



  //ai budget suggestion screen getters
  String get analysisSummary => translate('analysisSummary');
  String get transactionsAnalyzed => translate('transactionsAnalyzed');
  String get analysisPeriod => translate('analysisPeriod');
  String get categoriesFound => translate('categoriesFound');
  String get avgMonthlyIncome => translate('avgMonthlyIncome');
  String get avgMonthlyExpenses => translate('avgMonthlyExpenses');
  String get activeGoals => translate('activeGoals');

  /// "1 Goal", "2 Goals".
  String goalCount(int count) =>
      count == 1 ? translate('goalCountOne') : translate('goalCount').replaceAll('{count}', '$count');
  String get close => translate('close');
  String get aiBudgetSuggestion => translate('aiBudgetSuggestion');
  String get budgetIdeasFailed => translate('budgetIdeasFailed');
  String get analysisDetails => translate('analysisDetails');
  String get failedToGenerateSuggestion => translate('failedToGenerateSuggestion');
  String get tryAgain => translate('tryAgain');
  String get maintenanceTitle => translate('maintenanceTitle');
  String maintenanceBackBy(String time) => translate('maintenanceBackBy').replaceAll('{time}', time);
  String get maintenanceRetry => translate('maintenanceRetry');
  String get maintenanceSignIn => translate('maintenanceSignIn');
  String get signupsClosedTitle => translate('signupsClosedTitle');
  String get accountsTitle => translate('accountsTitle');
  String get accountsEmpty => translate('accountsEmpty');
  String get accountsReloadFailed => translate('accountsReloadFailed');
  String get accountAdd => translate('accountAdd');
  String get accountEdit => translate('accountEdit');
  String get accountName => translate('accountName');
  String get accountKind => translate('accountKind');
  String get accountOpeningBalance => translate('accountOpeningBalance');
  String get accountArchive => translate('accountArchive');
  String get accountArchivedTag => translate('accountArchivedTag');
  String get accountRestore => translate('accountRestore');
  String get accountSetBalance => translate('accountSetBalance');
  String get accountSetBalanceHint => translate('accountSetBalanceHint');
  String get accountRealBalance => translate('accountRealBalance');
  String get accountBalanceUpdated => translate('accountBalanceUpdated');
  String get accountDeleteConfirm => translate('accountDeleteConfirm');
  String get accountDeleted => translate('accountDeleted');
  String get accountTotal => translate('accountTotal');
  String get accountFamilyWallet => translate('accountFamilyWallet');
  String get accountHistoryEmpty => translate('accountHistoryEmpty');
  String get accountLoadMore => translate('accountLoadMore');
  String get accountDragToReorder => translate('accountDragToReorder');
  String get accountsYours => translate('accountsYours');
  String get accountsChangeOrder => translate('accountsChangeOrder');
  String get accountMoneyIn => translate('accountMoneyIn');
  String get accountSpent => translate('accountSpent');
  String get accountMovedIn => translate('accountMovedIn');
  String get accountMovedOut => translate('accountMovedOut');
  String get accountPaidForFamily => translate('accountPaidForFamily');
  String get accountStartBalance => translate('accountStartBalance');
  String get accountEndBalance => translate('accountEndBalance');
  String get accountMostSpentOn => translate('accountMostSpentOn');
  String get accountPreviousPeriod => translate('accountPreviousPeriod');
  String get accountNextPeriod => translate('accountNextPeriod');
  String get openMenu => translate('openMenu');
  String get goBack => translate('goBack');

  /// The bell: "Notifications", with how many are unread.
  String notificationsUnread(int count) =>
      count > 0 ? translate('notificationsUnread').replaceAll('{count}', '$count') : notifications;
  String get showPassword => translate('showPassword');
  String get hidePassword => translate('hidePassword');
  String get deleteLastDigit => translate('deleteLastDigit');
  String get sendMessage => translate('sendMessage');
  String starsOutOfFive(int count) => translate('starsOutOfFive').replaceAll('{count}', '$count');
  String editNamed(String name) => translate('editNamed').replaceAll('{name}', name);
  String deleteNamed(String name) => translate('deleteNamed').replaceAll('{name}', name);
  String get previousMonth => translate('previousMonth');
  String get nextMonth => translate('nextMonth');
  String get clearDates => translate('clearDates');
  String get removeEndDate => translate('removeEndDate');
  String get saveThisOne => translate('saveThisOne');
  String accountBalanceTrend(String start, String end) =>
      translate('accountBalanceTrend').replaceAll('{start}', start).replaceAll('{end}', end);
  String accountShareSpoken(String percent, String currency) =>
      translate('accountShareSpoken').replaceAll('{percent}', percent).replaceAll('{currency}', currency);
  String accountKindName(String kind) => translate('accountKind_$kind');
  String accountArchivedSection(int n) => translate('accountArchivedSection').replaceAll('{n}', '$n');
  String accountHistoryTitle(String name) => translate('accountHistoryTitle').replaceAll('{name}', name);
  String accountBalanceAfter(String amount) => translate('accountBalanceAfter').replaceAll('{amount}', amount);
  String get dataConfidence => translate('dataConfidence');
  String get highConfidence => translate('highConfidence');
  String get moderateConfidence => translate('moderateConfidence');
  String get lowConfidence => translate('lowConfidence');
  String get yourContext => translate('yourContext');
  String get importantNotes => translate('importantNotes');
  String get suggestedBudgetPlan => translate('suggestedBudgetPlan');
  String get name => translate('name');
  String get aiAnalysis => translate('aiAnalysis');
  String get budgetRulesAnalysis => translate('budgetRulesAnalysis');

  /// "Covers 16 – 22 Nov 2026" ([soFar]: the period was still running).
  String insightCovers(String range, {bool soFar = false}) =>
      translate(soFar ? 'insightCoversSoFar' : 'insightCovers').replaceAll('{range}', range);
  String get useThisBudget => translate('useThisBudget');



  //ai chat screen getters
  String get responseStyle => translate('responseStyle');
  String get chooseAiResponses => translate('chooseAiResponses');
  String get thinking => translate('thinking');
  String get financialAdvisor => translate('financialAdvisor');
  /// Under Ko Toe Pwar's name in the chat bar: says plainly that he is an AI.
  String get aiMoneyHelper => translate('aiMoneyHelper');
  String get stopResponse => translate('stopResponse');
  String get changeResponseStyle => translate('changeResponseStyle');
  String get clearHistory => translate('clearHistory');
  String get loadingChatHistory => translate('loadingChatHistory');
  String get upgradePlan => translate('upgradePlan');
  String get unlockFullCapabilities => translate('unlockFullCapabilities');
  String get upgrade => translate('upgrade');
  String get helloAi => translate('helloAi');
  String get mascotChecking => translate('mascotChecking');
  String get mascotFindingChat => translate('mascotFindingChat');
  String get mascotReadingPhoto => translate('mascotReadingPhoto');
  String get mascotCheckBeforeSaving => translate('mascotCheckBeforeSaving');
  String get mascotListening => translate('mascotListening');
  String get mascotWritingDown => translate('mascotWritingDown');
  String get mascotBudgetWorking => translate('mascotBudgetWorking');
  String get mascotBudgetIdea => translate('mascotBudgetIdea');
  String get mascotBudgetFailed => translate('mascotBudgetFailed');
  String get mascotWeekWorking => translate('mascotWeekWorking');
  String get mascotMonthWorking => translate('mascotMonthWorking');
  String get mascotInsightsReady => translate('mascotInsightsReady');
  String get mascotNoInsightsTitle => translate('mascotNoInsightsTitle');
  String get mascotNoInsightsBody => translate('mascotNoInsightsBody');
  String get mascotReportWriting => translate('mascotReportWriting');
  String get mascotReportLeave => translate('mascotReportLeave');
  String get mascotReportReady => translate('mascotReportReady');
  String get mascotOffline => translate('mascotOffline');
  String get mascotGoalDone => translate('mascotGoalDone');
  /// What he says once a photo or a recording gave [n] entries.
  String mascotRead(int n) => n == 1 ? translate('mascotReadOne') : translate('mascotReadMany').replaceAll('{n}', '$n');
  String mascotBudgetLooking(String currency, int months) =>
      translate(months == 1 ? 'mascotBudgetLookingOne' : 'mascotBudgetLookingMany')
          .replaceAll('{currency}', currency)
          .replaceAll('{n}', '$months');
  String get aiChatDes => translate('aiChatDes');
  String get tryAskingMeSomething => translate('tryAskingMeSomething');
  String get aiIsTyping => translate('aiIsTyping');
  String get aiIsResponding => translate('aiIsResponding');
  String get askAboutFinances => translate('askAboutFinances');
  String get clearChatHistory => translate('clearChatHistory');
  String get clearChatHistoryAlert => translate('clearChatHistoryAlert');
  String get clear => translate('clear');
  String get generatingInsights => translate('generatingInsights');
  String get insightsRegeneratedSuccessfully => translate('insightsRegeneratedSuccessfully');
  String get failedToRegenerateInsights => translate('failedToRegenerateInsights');
  String get deepSpendingAnalysis => translate('deepSpendingAnalysis');
  String get personalizedRecommendations => translate('personalizedRecommendations');
  String get financialHealthScore => translate('financialHealthScore');
  String get savingsOpportunities => translate('savingsOpportunities');
  String get budgetOptimizationTips => translate('budgetOptimizationTips');
  String get analyzingYourFinancialData => translate('analyzingYourFinancialData');
  String get thisMayTakeFewSeconds => translate('thisMayTakeFewSeconds');
  String get failedToLoadInsights => translate('failedToLoadInsights');
  String get noInsightsAvailable => translate('noInsightsAvailable');
  String get addTransactionsGoalsToGenerateInsights => translate('addTransactionsGoalsToGenerateInsights');
  String get aiGeneratedInsights => translate('aiGeneratedInsights');
  String get normal => translate('normal');
  String get concise => translate('concise');
  String get detailed => translate('detailed');
  String get balancedResponses => translate('balancedResponses');
  String get briefDirect => translate('briefDirect');
  String get thoroughExplanations => translate('thoroughExplanations');


  //notification screen getters
  String get notifications => translate('notifications');
  String get markedAsRead => translate('markedAsRead');
  String get markAllRead => translate('markAllRead');
  String get notificationDeleted => translate('notificationDeleted');
  String get undo => translate('undo');
  String get noNotificationsYet => translate('noNotificationsYet');
  String get notifyGoalsProgress => translate('notifyGoalsProgress');


  //reports screen getters
  String get selectStartEndDates => translate('selectStartEndDates');
  String get reportDownloadedSuccessfully => translate('reportDownloadedSuccessfully');
  String get open => translate('open');
  String get currencyR => translate('currencyR');
  String get generatingReport => translate('generatingReport');
  String get selectDatesToGenerateReport => translate('selectDatesToGenerateReport');
  String get select => translate('select');
  String get reportPeriod => translate('reportPeriod');
  String get netBalance => translate('netBalance');
  String get income => translate('income');
  String get expenses => translate('expenses');
  String get goalsAllocated => translate('goalsAllocated');
  String get dailyAverages => translate('dailyAverages');
  String get averageDailyIncome => translate('averageDailyIncome');
  String get averageDailyExpenses => translate('averageDailyExpenses');
  String get incomeByCategory => translate('incomeByCategory');
  String get expensesByCategory => translate('expensesByCategory');
  String get goalsProgress => translate('goalsProgress');
  String get multiCurrencyReport => translate('multiCurrencyReport');
  String get overview => translate('overview');
  String get totalTransactions => translate('totalTransactions');
  String currenciesCount(int n) =>
      n == 1 ? translate('oneCurrency') : translate('currenciesCount').replaceAll('{n}', '$n');
  String get allGoals => translate('allGoals');
  String get avgDailyIncome => translate('avgDailyIncome');
  String get avgDailyExpenses => translate('avgDailyExpenses');
  String get viewCategories => translate('viewCategories');
  String get topIncomeCategories => translate('topIncomeCategories');
  String get topExpenseCategories => translate('topExpenseCategories');
  String get account => translate('account');
  String get editProfile => translate('editProfile');
  String get updateYourName => translate('updateYourName');
  String get profileUpdatedSuccessfully => translate('profileUpdatedSuccessfully');
  String get changePassword => translate('changePassword');
  String get updateYourPassword => translate('updateYourPassword');
  String get passwordChangedSuccessfully => translate('passwordChangedSuccessfully');
  String get language => translate('language');
  String get changeAppLanguage => translate('changeAppLanguage');
  String get changeDefaultCurrency => translate('changeDefaultCurrency');
  String get appearance => translate('appearance');
  String get theme => translate('theme');
  String get themeSystem => translate('themeSystem');
  String get themeLight => translate('themeLight');
  String get themeDark => translate('themeDark');
  String get themeSystemDesc => translate('themeSystemDesc');
  String get themeLightDesc => translate('themeLightDesc');
  String get themeDarkDesc => translate('themeDarkDesc');
  String get notificationSettings => translate('notificationSettings');
  String get manageNotificationPreferences => translate('manageNotificationPreferences');
  String get subscription => translate('subscription');
  String get manageSubscription => translate('manageSubscription');
  String get viewManageSubscription => translate('viewManageSubscription');
  String get unlockMoreWithPlans => translate('unlockMoreWithPlans');
  String get about => translate('about');
  String get aboutToePwar => translate('aboutToePwar');



  //notification settings screen getters
  String get notificationsEnabled => translate('notificationsEnabled');
  String get changeNotificationSettingsDes => translate('changeNotificationSettingsDes');
  String get openSettings => translate('openSettings');
  String get testNotification => translate('testNotification');
  String get testNotificationDes => translate('testNotificationDes');
  String get testNotificationMsg => translate('testNotificationMsg');
  String get resetToDefaults => translate('resetToDefaults');
  String get enableAllNotificationTypes => translate('enableAllNotificationTypes');
  String get notificationPreferencesReset => translate('notificationPreferencesReset');
  String get failedToResetPreferences => translate('failedToResetPreferences');
  String get reset => translate('reset');
  String get resetToDefaultsWQ => translate('resetToDefaultsWQ');
  String get pushNotifications => translate('pushNotifications');
  String get receiveUpdatesAboutFinances => translate('receiveUpdatesAboutFinances');
  String get sendTestNotification => translate('sendTestNotification');
  String get customizeNotificationsReceive => translate('customizeNotificationsReceive');
  String get notificationTypes => translate('notificationTypes');
  String get progressUpdates => translate('progressUpdates');
  String get notifiedMilestones => translate('notifiedMilestones');
  String get milestoneReached => translate('milestoneReached');
  /// The server's own amounts (its notification service).
  String get milestoneAmounts => translate('milestoneAmounts');
  String get deadlineApproaching => translate('deadlineApproaching');
  String get reminders => translate('reminders');
  String get goalAchieved => translate('goalAchieved');
  String get celebrate => translate('celebrate');
  String get budgetStarted => translate('budgetStarted');
  String get whenNewBudgetBegins => translate('whenNewBudgetBegins');
  String get periodEndingSoon => translate('periodEndingSoon');
  String get reminderBudgets => translate('reminderBudgets');
  String get budgetThreshold => translate('budgetThreshold');
  String get alertBudget => translate('alertBudget');
  String get whenOverBudgetLimit => translate('whenOverBudgetLimit');
  String get autoCreatedBudget => translate('autoCreatedBudget');
  String get budgetCreatedAutomatically => translate('budgetCreatedAutomatically');
  String get budgetNowActive => translate('budgetNowActive');
  String get whenBudgetBecomesActive => translate('whenBudgetBecomesActive');
  String get largeTransaction => translate('largeTransaction');
  String get alertsLargeExpenses => translate('alertsLargeExpenses');
  String get unusualSpending => translate('unusualSpending');
  String get whenSpendingPatternsChange => translate('whenSpendingPatternsChange');
  String get paymentReminders => translate('paymentReminders');
  String get upcomingPayments => translate('upcomingPayments');
  String get recurringCreated => translate('recurringCreated');
  String get recurringEnded => translate('recurringEnded');
  String get whenRecurringEnds => translate('whenRecurringEnds');
  String get recurringDisabled => translate('recurringDisabled');
  String get whenRecurrenceDisabled => translate('whenRecurrenceDisabled');
  String get whenRecurringTransactionsCreated => translate('whenRecurringTransactionsCreated');
  String get weeklyInsights => translate('weeklyInsights');
  String get whenWeeklyInsightsReady => translate('whenWeeklyInsightsReady');
  
  



  //edit profile screen getters
  String get failedUpdateProfile => translate('failedUpdateProfile');
  String get discardChanges => translate('discardChanges');
  String get discardChangesAlert => translate('discardChangesAlert');
  String get keepEditing => translate('keepEditing');
  String get discard => translate('discard');
  String get tapIconChangeAvatar => translate('tapIconChangeAvatar');
  String get fullName => translate('fullName');
  String get enterFullName => translate('enterFullName');
  String get pleaseEnterName => translate('pleaseEnterName');
  String get nameTwoCharacters => translate('nameTwoCharacters');
  String get emailAddress => translate('emailAddress');
  String get emailCannotChanged => translate('emailCannotChanged');
  String get haveUnsavedChanges => translate('haveUnsavedChanges');
  String get dangerZone => translate('dangerZone');
  String get dangerZoneDes => translate('dangerZoneDes');
  String get deleteAccount => translate('deleteAccount');
  String get deleteAccountQ => translate('deleteAccountQ');
  String get willPermanentlyDelete => translate('willPermanentlyDelete');
  String get allYourTransactions => translate('allYourTransactions');
  String get allYourFinancialGoals => translate('allYourFinancialGoals');
  String get allYourBudgets => translate('allYourBudgets');
  String get allYourAiInsights => translate('allYourAiInsights');
  String get allYourChatHistory => translate('allYourChatHistory');
  String get yourAccountInformation => translate('yourAccountInformation');
  String get actionCannotBeUndone => translate('actionCannotBeUndone');
  



  //currency settings screen getters
  String get currencySettings => translate('currencySettings');
  String get selectDefaultCurrency => translate('selectDefaultCurrency');
  String get preferredCurrency => translate('preferredCurrency');
  String get eachCurrencyOwnBalance => translate('eachCurrencyOwnBalance');



  //change password screen getters
  String get passwordSixCharacters => translate('passwordSixCharacters');
  String get currentPassword => translate('currentPassword');
  String get enterCurrentPassword => translate('enterCurrentPassword');
  String get pleaseEnterCurrentPassword => translate('pleaseEnterCurrentPassword');
  String get newPassword => translate('newPassword');
  String get enterNewPassword => translate('enterNewPassword');
  String get pleaseEnterNewPassword => translate('pleaseEnterNewPassword');
  String get newPasswordDifferentCurrentPassword => translate('newPasswordDifferentCurrentPassword');
  String get confirmNewPassword => translate('confirmNewPassword');
  String get confirmYourNewPassword => translate('confirmYourNewPassword');
  String get pleaseConfirmNewPassword => translate('pleaseConfirmNewPassword');
  String get passwordsNotMatch => translate('passwordsNotMatch');



  //outflow analytics screen getters
  String get yearly => translate('yearly');
  String get totalSpending => translate('totalSpending');
  String get spendingByCategory => translate('spendingByCategory');
  String get noDataAvailable => translate('noDataAvailable');
  String get addTransactionsSeeSpendingAnalytics => translate('addTransactionsSeeSpendingAnalytics');
  String get byDayOfWeek => translate('byDayOfWeek');
  String get byMonth => translate('byMonth');
  String get byYear => translate('byYear');
  String get customPeriod => translate('customPeriod');
  String get spendingDayOfWeek => translate('spendingDayOfWeek');
  String get spendingMonth => translate('spendingMonth');
  String get spendingYear => translate('spendingYear');
  String get spendingOverTime => translate('spendingOverTime');



  //inflow analytics screen getters
  String get totalIncome => translate('totalIncome');
  String get addIncomeSeeAnalytics => translate('addIncomeSeeAnalytics');
  String get incomeDayOfWeek => translate('incomeDayOfWeek');
  String get incomeByMonth => translate('incomeByMonth');
  String get incomeByYear => translate('incomeByYear');
  String get incomeOverTime => translate('incomeOverTime');



  //subscription screen getters
  String get getStarted => translate('getStarted');
  String get yourPlanTitle => translate('yourPlanTitle');
  String planActive(String plan) => translate('planActive').replaceAll('{plan}', plan);
  String get comparePlans => translate('comparePlans');
  String get aiBudgetSuggestions => translate('aiBudgetSuggestions');
  String get aiBudgetSuggestionsDes => translate('aiBudgetSuggestionsDes');
  String get voiceInputDes => translate('voiceInputDes');
  String get receiptScanning => translate('receiptScanning');
  String get receiptScanningDes => translate('receiptScanningDes');
  String get aiFinancialAssistant => translate('aiFinancialAssistant');
  String get aiFinancialAssistantDes => translate('aiFinancialAssistantDes');
  String get aiInsightsDes => translate('aiInsightsDes');
  String get tryCancelAnytime => translate('tryCancelAnytime');
  String get contactAdmin => translate('contactAdmin');
  String get contactSupport => translate('contactSupport');




  // Feedback Screen Getters
  String get sendFeedback => translate('sendFeedback');
  String get weValueYourInput => translate('weValueYourInput');
  String get feedbackHeaderSubtitle => translate('feedbackHeaderSubtitle');
  String get whatIsThisRegarding => translate('whatIsThisRegarding');
  String get howRateExperience => translate('howRateExperience');
  String get tellUsMore => translate('tellUsMore');
  String get feedbackHint => translate('feedbackHint');
  String get submitFeedback => translate('submitFeedback');
  String get pleaseSelectRating => translate('pleaseSelectRating');
  String get feedbackSubmittedSuccess => translate('feedbackSubmittedSuccess');
  String get feedbackFailed => translate('feedbackFailed');
  String get pleaseEnterMessage => translate('pleaseEnterMessage');
  String get feedbackMinLength => translate('feedbackMinLength');
  String get feedbackCategoryGeneral => translate('feedbackCategoryGeneral');
  String get feedbackCategoryBug => translate('feedbackCategoryBug');
  String get feedbackCategoryFeature => translate('feedbackCategoryFeature');
  String get feedbackCategoryUsability => translate('feedbackCategoryUsability');
  String get feedbackCategoryOther => translate('feedbackCategoryOther');
  String get feedbackDesc => translate('feedbackDesc');

  // Localization sweep — widgets/providers batch
  String get badgeTryFree => translate('badgeTryFree');
  String get badgeThreeNew => translate('badgeThreeNew');
  String get badgeFreeMonth => translate('badgeFreeMonth');
  String get askAi => translate('askAi');
  String get noUpcomingOccurrences => translate('noUpcomingOccurrences');
  String get repeatOn => translate('repeatOn');
  String get dayLabel => translate('dayLabel');
  String get weekdayMon => translate('weekdayMon');
  String get weekdayTue => translate('weekdayTue');
  String get weekdayWed => translate('weekdayWed');
  String get weekdayThu => translate('weekdayThu');
  String get weekdayFri => translate('weekdayFri');
  String get weekdaySat => translate('weekdaySat');
  String get weekdaySun => translate('weekdaySun');
  String get monthJanuary => translate('monthJanuary');
  String get monthFebruary => translate('monthFebruary');
  String get monthMarch => translate('monthMarch');
  String get monthApril => translate('monthApril');
  String get monthMay => translate('monthMay');
  String get monthJune => translate('monthJune');
  String get monthJuly => translate('monthJuly');
  String get monthAugust => translate('monthAugust');
  String get monthSeptember => translate('monthSeptember');
  String get monthOctober => translate('monthOctober');
  String get monthNovember => translate('monthNovember');
  String get monthDecember => translate('monthDecember');

  // Localization sweep — transactions batch
  String get pickCategoryTitle => translate('pickCategoryTitle');
  String get thenChooseSubCategoryHint => translate('thenChooseSubCategoryHint');
  String get chooseSubCategoryTitle => translate('chooseSubCategoryTitle');
  String get noCategoriesLabel => translate('noCategoriesLabel');
  String get chooseCategoryFallback => translate('chooseCategoryFallback');
  String get categoryAndSubCategoryFallback => translate('categoryAndSubCategoryFallback');
  String get repeatLabel => translate('repeatLabel');
  String get partOfRepeat => translate('partOfRepeat');
  String get repeatKeepsGoing => translate('repeatKeepsGoing');
  String get repeatsTitle => translate('repeatsTitle');
  String get repeatsActive => translate('repeatsActive');
  String get repeatsStopped => translate('repeatsStopped');
  String get repeatsEmpty => translate('repeatsEmpty');
  String repeatNextOn(String date) => translate('repeatNextOn').replaceAll('{date}', date);
  String repeatStoppedOn(String date) => translate('repeatStoppedOn').replaceAll('{date}', date);
  String repeatEndedOn(String date) => translate('repeatEndedOn').replaceAll('{date}', date);
  String repeatSetUpBy(String name) => translate('repeatSetUpBy').replaceAll('{name}', name);
  String get repeatChangesFromNext => translate('repeatChangesFromNext');
  String get repeatStopButton => translate('repeatStopButton');
  String get repeatStopTitle => translate('repeatStopTitle');
  String get repeatStopBody => translate('repeatStopBody');
  String get repeatNowStopped => translate('repeatNowStopped');
  String get repeatDeleteButton => translate('repeatDeleteButton');
  String get repeatDeleteTitle => translate('repeatDeleteTitle');
  String get repeatDeleteBody => translate('repeatDeleteBody');
  String get repeatDeleted => translate('repeatDeleted');
  String get repeatUpdated => translate('repeatUpdated');
  String get repeatSeeEntries => translate('repeatSeeEntries');
  String repeatCopiesOf(String name) => translate('repeatCopiesOf').replaceAll('{name}', name);

  /// My account that pays a family repeat is archived; [account] is its name,
  /// null when the app doesn't have it.
  String repeatPaidFromArchived(String? account) => account == null
      ? translate('repeatPaidFromArchivedUnnamed')
      : translate('repeatPaidFromArchived').replaceAll('{account}', account);
  String get doneLabel => translate('doneLabel');
  String get offLabel => translate('offLabel');
  String get egExchangeRateHint => translate('egExchangeRateHint');
  String get speakItTooltip => translate('speakItTooltip');
  String get keepItButton => translate('keepItButton');
  String get currencyConvertedMessage => translate('currencyConvertedMessage');
  String get addAReceiptTitle => translate('addAReceiptTitle');
  String get whatWeReadLabel => translate('whatWeReadLabel');
  String get whatWeReadDescription => translate('whatWeReadDescription');
  String get useDifferentPhotoButton => translate('useDifferentPhotoButton');
  String savedTransactions(int n) =>
      n == 1 ? translate('savedOneTransaction') : translate('savedTransactions').replaceAll('{n}', '$n');
  String get whatYouSaidLabel => translate('whatYouSaidLabel');
  String get fromOneRecordingLabel => translate('fromOneRecordingLabel');
  String get foundLabel => translate('foundLabel');
  String get transactionSingularLabel => translate('transactionSingularLabel');
  String get multipleSpendsWarning => translate('multipleSpendsWarning');
  String get selectedTotalLabel => translate('selectedTotalLabel');
  String get mixedCurrenciesLabel => translate('mixedCurrenciesLabel');
  String get oneTransactionLabel => translate('oneTransactionLabel');
  String get transactionsCountSuffix => translate('transactionsCountSuffix');

  // Localization sweep — auth screens batch
  String get loginTagline => translate('loginTagline');
  String get emailLabel => translate('emailLabel');
  String get enterEmailError => translate('enterEmailError');
  String get enterValidEmailError => translate('enterValidEmailError');
  String get passwordLabel => translate('passwordLabel');
  String get enterPasswordError => translate('enterPasswordError');
  String get forgotPasswordQuestion => translate('forgotPasswordQuestion');
  String get getAndroidApp => translate('getAndroidApp');
  String get androidAppVersion => translate('androidAppVersion');
  String get signIn => translate('signIn');
  String get newHerePrefix => translate('newHerePrefix');
  String get createAnAccount => translate('createAnAccount');
  String get registerTagline => translate('registerTagline');
  String get fullNameLabel => translate('fullNameLabel');
  String get passwordMinLengthError => translate('passwordMinLengthError');
  String get confirmPasswordLabel => translate('confirmPasswordLabel');
  String get confirmPasswordError => translate('confirmPasswordError');
  String get byContinuingAcceptPrefix => translate('byContinuingAcceptPrefix');
  String get termsLinkText => translate('termsLinkText');
  String get andConnector => translate('andConnector');
  String get privacyPolicyLinkText => translate('privacyPolicyLinkText');
  String get neverSellDataSuffix => translate('neverSellDataSuffix');
  String get createAccountButton => translate('createAccountButton');
  String get alreadyHaveAccountPrefix => translate('alreadyHaveAccountPrefix');
  String get termsAndConditionsTitle => translate('termsAndConditionsTitle');
  String get welcomeToToePwarTagline => translate('welcomeToToePwarTagline');
  String get termsAndConditionsBody => translate('termsAndConditionsBody');
  String get privacyPolicyTitle => translate('privacyPolicyTitle');
  String get yourPrivacyMattersTitle => translate('yourPrivacyMattersTitle');
  String get privacyPolicyBody => translate('privacyPolicyBody');
  String get resetPasswordTitle => translate('resetPasswordTitle');
  String get resetPasswordSubtitle => translate('resetPasswordSubtitle');
  String get emailAddressLabel => translate('emailAddressLabel');
  String get sendCodeButton => translate('sendCodeButton');
  String get enterAllSixDigitsError => translate('enterAllSixDigitsError');
  String get newCodeSentMessage => translate('newCodeSentMessage');
  String get enterTheCodeTitle => translate('enterTheCodeTitle');
  String get sentCodeToPrefix => translate('sentCodeToPrefix');
  String get expiresInTenMinutes => translate('expiresInTenMinutes');
  String get emailNotVerifiedYet => translate('emailNotVerifiedYet');
  String get expiresInThirtyMinutes => translate('expiresInThirtyMinutes');
  String get wrongCodeError => translate('wrongCodeError');
  String get codeExpiredError => translate('codeExpiredError');
  String get tooManyWrongCodesError => translate('tooManyWrongCodesError');
  String get checkSpamHint => translate('checkSpamHint');
  String get useDifferentAddress => translate('useDifferentAddress');
  String get verifyCodeButton => translate('verifyCodeButton');
  String get didntGetItPrefix => translate('didntGetItPrefix');
  String get resendInPrefix => translate('resendInPrefix');
  String get sendNewCodeButton => translate('sendNewCodeButton');
  String get passwordResetTitle => translate('passwordResetTitle');
  String get passwordResetSuccessMessage => translate('passwordResetSuccessMessage');
  String get backToLogin => translate('backToLogin');
  String get chooseNewPasswordTitle => translate('chooseNewPasswordTitle');
  String get codeAcceptedSubtitle => translate('codeAcceptedSubtitle');
  String get newPasswordLabel => translate('newPasswordLabel');
  String get pleaseEnterAPasswordError => translate('pleaseEnterAPasswordError');
  String get minimumSixCharactersError => translate('minimumSixCharactersError');
  String get confirmItLabel => translate('confirmItLabel');
  String get saveAndSignInButton => translate('saveAndSignInButton');

  // Localization sweep — legal text + force update batch
  String get privacyPolicySubtitle => translate('privacyPolicySubtitle');
  String get privacyIntroTitle => translate('privacyIntroTitle');
  String get privacyIntroBody => translate('privacyIntroBody');
  String get privacyInfoCollectTitle => translate('privacyInfoCollectTitle');
  String get privacyInfoCollectBody => translate('privacyInfoCollectBody');
  String get privacyUseInfoTitle => translate('privacyUseInfoTitle');
  String get privacyUseInfoBody => translate('privacyUseInfoBody');
  String get privacyDataSecurityTitle => translate('privacyDataSecurityTitle');
  String get privacyDataSecurityBody => translate('privacyDataSecurityBody');
  String get privacyDataSharingTitle => translate('privacyDataSharingTitle');
  String get privacyDataSharingBody => translate('privacyDataSharingBody');
  String get privacyAiProcessingTitle => translate('privacyAiProcessingTitle');
  String get privacyAiProcessingBody => translate('privacyAiProcessingBody');
  String get privacyYourRightsTitle => translate('privacyYourRightsTitle');
  String get privacyYourRightsBody => translate('privacyYourRightsBody');
  String get privacyDataRetentionTitle => translate('privacyDataRetentionTitle');
  String get privacyDataRetentionBody => translate('privacyDataRetentionBody');
  String get privacyChildrensTitle => translate('privacyChildrensTitle');
  String get privacyChildrensBody => translate('privacyChildrensBody');
  String get privacyIntlTransfersTitle => translate('privacyIntlTransfersTitle');
  String get privacyIntlTransfersBody => translate('privacyIntlTransfersBody');
  String get privacyChangesTitle => translate('privacyChangesTitle');
  String get privacyChangesBody => translate('privacyChangesBody');
  String get privacyContactTitle => translate('privacyContactTitle');
  String get privacyContactBody => translate('privacyContactBody');
  String get privacySecurityNotice => translate('privacySecurityNotice');
  String get termsTitle => translate('termsTitle');
  String get termsSubtitle => translate('termsSubtitle');
  String get termsAcceptanceTitle => translate('termsAcceptanceTitle');
  String get termsAcceptanceBody => translate('termsAcceptanceBody');
  String get termsUseOfServiceTitle => translate('termsUseOfServiceTitle');
  String get termsUseOfServiceBody => translate('termsUseOfServiceBody');
  String get termsAccountRegTitle => translate('termsAccountRegTitle');
  String get termsAccountRegBody => translate('termsAccountRegBody');
  String get termsUserResponsibilitiesTitle => translate('termsUserResponsibilitiesTitle');
  String get termsUserResponsibilitiesBody => translate('termsUserResponsibilitiesBody');
  String get termsAiFeaturesTitle => translate('termsAiFeaturesTitle');
  String get termsAiFeaturesBody => translate('termsAiFeaturesBody');
  String get termsPlansSubTitle => translate('termsPlansSubTitle');
  String get termsPlansSubBody => translate('termsPlansSubBody');
  String get termsDataProcessingTitle => translate('termsDataProcessingTitle');
  String get termsDataProcessingBody => translate('termsDataProcessingBody');
  String get termsIntellectualPropertyTitle => translate('termsIntellectualPropertyTitle');
  String get termsIntellectualPropertyBody => translate('termsIntellectualPropertyBody');
  String get termsLimitationLiabilityTitle => translate('termsLimitationLiabilityTitle');
  String get termsLimitationLiabilityBody => translate('termsLimitationLiabilityBody');
  String get termsTerminationTitle => translate('termsTerminationTitle');
  String get termsTerminationBody => translate('termsTerminationBody');
  String get termsChangesTitle => translate('termsChangesTitle');
  String get termsChangesBody => translate('termsChangesBody');
  String get termsContactInfoTitle => translate('termsContactInfoTitle');
  String get termsContactInfoBody => translate('termsContactInfoBody');
  String get termsAcceptanceNotice => translate('termsAcceptanceNotice');
  String get noBrowserFoundMessage => translate('noBrowserFoundMessage');
  String get copyLabel => translate('copyLabel');
  String get forceUpdateTitle => translate('forceUpdateTitle');
  String get forceUpdateDefaultMessage => translate('forceUpdateDefaultMessage');
  String get whatsNewInVersion => translate('whatsNewInVersion');
  String get whatsNewLabel => translate('whatsNewLabel');
  String get youHaveVersion => translate('youHaveVersion');
  String get updateNowButton => translate('updateNowButton');
  String get updateSafetyNotice => translate('updateSafetyNotice');

  // Localization sweep — settings screens batch
  String get passwordStrengthWeak => translate('passwordStrengthWeak');
  String get passwordStrengthFair => translate('passwordStrengthFair');
  String get passwordStrengthGood => translate('passwordStrengthGood');
  String get passwordStrengthStrong => translate('passwordStrengthStrong');
  String get failedToChangePassword => translate('failedToChangePassword');
  String get errorOccurred => translate('errorOccurred');
  String get passwordChangeSignOutNotice => translate('passwordChangeSignOutNotice');
  String get defaultCurrencyUpdatedTo => translate('defaultCurrencyUpdatedTo');
  String get failedToUpdateCurrency => translate('failedToUpdateCurrency');
  String get howCurrenciesWorkHere => translate('howCurrenciesWorkHere');
  String get accountDeletedSuccessfully => translate('accountDeletedSuccessfully');
  String get failedToDeleteAccount => translate('failedToDeleteAccount');
  String get ratingHelper1 => translate('ratingHelper1');
  String get ratingHelper2 => translate('ratingHelper2');
  String get ratingHelper3 => translate('ratingHelper3');
  String get ratingHelper4 => translate('ratingHelper4');
  String get ratingHelper5 => translate('ratingHelper5');
  String get ratingHelperDefault => translate('ratingHelperDefault');
  String get charCountMinimumSuffix => translate('charCountMinimumSuffix');
  String get languageChangedToEnglish => translate('languageChangedToEnglish');
  String get languageChangedToBurmese => translate('languageChangedToBurmese');
  String get languageSettingsTitle => translate('languageSettingsTitle');
  String get selectLanguageLabel => translate('selectLanguageLabel');
  String get failedToUpdatePreference => translate('failedToUpdatePreference');
  String get monthlyInsightsTitle => translate('monthlyInsightsTitle');
  String get monthlyInsightsDesc => translate('monthlyInsightsDesc');
  String get defaultUserName => translate('defaultUserName');
  String get currentLanguageName => translate('currentLanguageName');
  String get appVersion => translate('appVersion');
  String get viewOurPrivacyPolicy => translate('viewOurPrivacyPolicy');
  String get viewTermsAndConditions => translate('viewTermsAndConditions');
  String get appDescription => translate('appDescription');
  String get copyrightNotice => translate('copyrightNotice');

  // Localization sweep — home/ai/insights/reports/charts/notifications/subscription batch
  String get spendingPace => translate('spendingPace');
  String get nothingSpent => translate('nothingSpent');
  String get seeTransactions => translate('seeTransactions');
  String get insight => translate('insight');
  String get eachCurrencyOwnBalanceNote => translate('eachCurrencyOwnBalanceNote');
  String get errorLoadCurrencyBalances => translate('errorLoadCurrencyBalances');
  String get suggestionCurrentBalance => translate('suggestionCurrentBalance');
  String get suggestionSpendThisMonth => translate('suggestionSpendThisMonth');
  String get suggestionTopSpendingCategories => translate('suggestionTopSpendingCategories');
  String get suggestionMoneySavingTips => translate('suggestionMoneySavingTips');
  String get suggestionIncomeVsExpenses => translate('suggestionIncomeVsExpenses');
  String get suggestionSpendOnFood => translate('suggestionSpendOnFood');
  String get answers => translate('answers');
  String get clearThisConversation => translate('clearThisConversation');
  String get chatMessageSingular => translate('chatMessageSingular');
  String get chatMessagePlural => translate('chatMessagePlural');
  String get clearChatConsequence => translate('clearChatConsequence');
  String get keepIt => translate('keepIt');
  String get fallbackQuestionTighterMonth => translate('fallbackQuestionTighterMonth');
  String get assistantAnswersFromRecords => translate('assistantAnswersFromRecords');
  String get spendingPaceCategoryComparisons => translate('spendingPaceCategoryComparisons');
  String get tryOneMonthFree => translate('tryOneMonthFree');
  String get noCardRequiredCancelAnyTime => translate('noCardRequiredCancelAnyTime');
  String get errorLoadingTransactions => translate('errorLoadingTransactions');
  String get moneyInLabel => translate('moneyInLabel');
  String get moneyOutLabel => translate('moneyOutLabel');
  String get avgPerEntry => translate('avgPerEntry');
  String get spentLabel => translate('spentLabel');
  String get biggestOutflowCategoryMiddle => translate('biggestOutflowCategoryMiddle');
  String get biggestOutflowCategorySuffix => translate('biggestOutflowCategorySuffix');
  String get biggestIncomeSourceMiddle => translate('biggestIncomeSourceMiddle');
  String get biggestIncomeSourceSuffix => translate('biggestIncomeSourceSuffix');
  String get regenerate => translate('regenerate');
  String get weeklyInsightsWithPlans => translate('weeklyInsightsWithPlans');
  String get swipeNotificationToDelete => translate('swipeNotificationToDelete');
  String get justNow => translate('justNow');
  String get minutesAgoSuffix => translate('minutesAgoSuffix');
  String get hoursAgoSuffix => translate('hoursAgoSuffix');
  String get daysAgoSuffix => translate('daysAgoSuffix');
  String get errorDownloadReport => translate('errorDownloadReport');
  String get exportThisReport => translate('exportThisReport');
  String get chartsCategoryTablesDailyAverages => translate('chartsCategoryTablesDailyAverages');
  String get sendItOn => translate('sendItOn');
  String get samePdfToViberOrEmail => translate('samePdfToViberOrEmail');
  String get ofTotal => translate('ofTotal');

  /// A category's part of a suggested budget: "75.0% of total budget".
  String shareOfTotalBudget(String percent) => translate('shareOfTotalBudget').replaceAll('{percent}', percent);
  String get welcomeToPlusCelebration => translate('welcomeToPlusCelebration');
  String get oneMonthFreePlusAccess => translate('oneMonthFreePlusAccess');
  String get letsGo => translate('letsGo');
  String get couldNotClaimFreeTrial => translate('couldNotClaimFreeTrial');
  String get oneMonthFreeCaps => translate('oneMonthFreeCaps');
  String get letAppReadYourMoney => translate('letAppReadYourMoney');
  String get weeklyInsightsReceiptScanningVoiceAiBudgets => translate('weeklyInsightsReceiptScanningVoiceAiBudgets');
  String get claiming => translate('claiming');
  String get claimOneMonthFree => translate('claimOneMonthFree');

  /// A whole number for display: Myanmar digits in Myanmar, plain otherwise.
  String _number(int n) {
    if (locale.languageCode != 'my') return '$n';
    const digits = '၀၁၂၃၄၅၆၇၈၉';
    return '$n'.split('').map((c) => c == '-' ? c : digits[int.parse(c)]).join();
  }

  /// The trial length in capitals; the month wording at 30 days.
  String trialFreeCaps(int days) =>
      days == 30 ? oneMonthFreeCaps : translate('daysFreeCaps').replaceAll('{n}', _number(days));

  String tryTrialFree(int days) =>
      days == 30 ? tryOneMonthFree : translate('tryDaysFree').replaceAll('{n}', _number(days));

  String claimTrialFree(int days) =>
      days == 30 ? claimOneMonthFree : translate('claimDaysFree').replaceAll('{n}', _number(days));

  String trialFreeAccessGranted(int days) =>
      days == 30 ? oneMonthFreePlusAccess : translate('daysFreePlusAccess').replaceAll('{n}', _number(days));
  String get noCardRequiredThenContactUs => translate('noCardRequiredThenContactUs');

  // Localization sweep — budgets/goals batch
  String get startsOnPrefix => translate('startsOnPrefix');
  String get startsInDaysPrefix => translate('startsInDaysPrefix');
  String get endedDaysAgoPrefix => translate('endedDaysAgoPrefix');
  String get budgetWillStartOnPrefix => translate('budgetWillStartOnPrefix');
  String get noSpendingTrackedYetSuffix => translate('noSpendingTrackedYetSuffix');
  String get budgetEndedOnPrefix => translate('budgetEndedOnPrefix');
  String get onlyTransactionsInPrefix => translate('onlyTransactionsInPrefix');
  String get willAffectThisBudgetSuffix => translate('willAffectThisBudgetSuffix');
  String get fixedForThisBudget => translate('fixedForThisBudget');
  String get periodCurrencyLockedNotice => translate('periodCurrencyLockedNotice');
  String get capAlreadySpentTitle => translate('capAlreadySpentTitle');
  String get alreadyHaveMoreSpent => translate('alreadyHaveMoreSpent');
  String get alreadyHasMoreSpent => translate('alreadyHasMoreSpent');
  String get totalCapLabel => translate('totalCapLabel');
  String get analyzingYourPrefix => translate('analyzingYourPrefix');
  String get spendingPatternsSuffix => translate('spendingPatternsSuffix');
  String get genericErrorOccurred => translate('genericErrorOccurred');
  String get savedTowardsGoals => translate('savedTowardsGoals');
  String get failedToLoadBalances => translate('failedToLoadBalances');
  String get dueDatePrefix => translate('dueDatePrefix');
  String get operationFailed => translate('operationFailed');
  String get moneyHeldNotSpendable => translate('moneyHeldNotSpendable');
  String get heldFundsExplanation => translate('heldFundsExplanation');

  // Insights health score
  String get healthScoreTitle => translate('healthScoreTitle');
  String get healthScoreAsOfToday => translate('healthScoreAsOfToday');
  String get healthScoreExcellent => translate('healthScoreExcellent');
  String get healthScoreGood => translate('healthScoreGood');
  String get healthScoreNeedsAttention => translate('healthScoreNeedsAttention');
  String get healthScoreAtRisk => translate('healthScoreAtRisk');

  // Locked insights preview
  String get whatYoullGetTitle => translate('whatYoullGetTitle');
  String get sectionLastWeekSummary => translate('sectionLastWeekSummary');
  String get sectionWeekComparison => translate('sectionWeekComparison');
  String get sectionSpendingAnalysis => translate('sectionSpendingAnalysis');
  String get sectionBudgetPerformance => translate('sectionBudgetPerformance');
  String get sectionGoalsProgress => translate('sectionGoalsProgress');
  String get sectionWinsAchievements => translate('sectionWinsAchievements');
  String get sectionAreasAttention => translate('sectionAreasAttention');
  String get sectionRecommendations => translate('sectionRecommendations');
  String get sectionWeeklyChallenge => translate('sectionWeeklyChallenge');
  String get previewLastWeekSummary => translate('previewLastWeekSummary');
  String get previewWeekComparison => translate('previewWeekComparison');
  String get previewSpendingAnalysis => translate('previewSpendingAnalysis');
  String get previewBudgetPerformance => translate('previewBudgetPerformance');
  String get previewGoalsProgress => translate('previewGoalsProgress');
  String get previewWinsAchievements => translate('previewWinsAchievements');
  String get previewAreasAttention => translate('previewAreasAttention');
  String get previewRecommendations => translate('previewRecommendations');
  String get previewWeeklyChallenge => translate('previewWeeklyChallenge');

  // Added: auth/session, home, insights error strings
  String get continueReading => translate('continueReading');
  String get budgetOverCapWithDays => translate('budgetOverCapWithDays');
  String get budgetOverCap => translate('budgetOverCap');
  String get tapToSeeWhatToCut => translate('tapToSeeWhatToCut');
  String get availableToSpend => translate('availableToSpend');
  String get amountSetAsideForGoals => translate('amountSetAsideForGoals');
  String get amountTotal => translate('amountTotal');
  String get todayLabel => translate('todayLabel');
  String get errorRequestTimedOut => translate('errorRequestTimedOut');
  String get errorNetworkUnreachable => translate('errorNetworkUnreachable');
  String get saveMaybeStored => translate('saveMaybeStored');
  String get saveAlreadyStored => translate('saveAlreadyStored');
  String get feedbackAlreadySent => translate('feedbackAlreadySent');
  String get errorCategoryUnavailable => translate('errorCategoryUnavailable');
  String get errorCategoryHidden => translate('errorCategoryHidden');
  String get sessionExpiredSignInAgain => translate('sessionExpiredSignInAgain');
  String get insightsServerError => translate('insightsServerError');
  String get insightsGenericError => translate('insightsGenericError');
  String get errorDetailsLabel => translate('errorDetailsLabel');
  String get confirmWithPasswordLabel => translate('confirmWithPasswordLabel');
  String get connectingToServer => translate('connectingToServer');
  String get sessionRestoreFailedTitle => translate('sessionRestoreFailedTitle');
  String get sessionRestoreFailedBody => translate('sessionRestoreFailedBody');
  String get voiceSpokenLanguageLabel => translate('voiceSpokenLanguageLabel');
  String get voiceLanguageAuto => translate('voiceLanguageAuto');
  String get voiceLanguageEnglish => translate('voiceLanguageEnglish');
  String get voiceLanguageMyanmar => translate('voiceLanguageMyanmar');
  String get amountNeededLabel => translate('amountNeededLabel');
  String get amountNeededHint => translate('amountNeededHint');
  String get amountNeededBeforeSaving => translate('amountNeededBeforeSaving');

  /// Voice list: tapping an entry opens the full form to correct it.
  String get tapEntryToCorrectHint => translate('tapEntryToCorrectHint');

  /// Receipt: opens the full form to correct what was read.
  String get editDetailsButton => translate('editDetailsButton');

  /// The entry form's button when it was opened from a page that reads entries
  /// (voice, photo): that page saves, so it doesn't say Save.
  String get updateReadEntry => translate('updateReadEntry');
  String get addToReadEntries => translate('addToReadEntries');
  String get amountAmbiguousFormat => translate('amountAmbiguousFormat');
  String get insightsTemporarilyUnavailable => translate('insightsTemporarilyUnavailable');
  String get goalOverdue => translate('goalOverdue');
  String goalOverdueWasDue(String date) => translate('goalOverdueWasDue').replaceAll('{date}', date);
  String get goalOverdueHint => translate('goalOverdueHint');
  String get goalExtendDate => translate('goalExtendDate');
  String get deleteAccountPasswordHelper => translate('deleteAccountPasswordHelper');
  String get planNameFree => translate('planNameFree');
  String get planNamePlus => translate('planNamePlus');
  String get planNamePro => translate('planNamePro');
  String planNameLabel(String plan) => translate('planNameLabel').replaceAll('{plan}', plan);
  String get planTrialBadge => translate('planTrialBadge');
  String planUsageLeftWeek(int remaining, int limit) => translate('planUsageLeftWeek')
      .replaceAll('{remaining}', '$remaining')
      .replaceAll('{limit}', '$limit');
  String planUsageLeftMonth(int remaining, int limit) => translate('planUsageLeftMonth')
      .replaceAll('{remaining}', '$remaining')
      .replaceAll('{limit}', '$limit');
  String get planLimitReachedTitle => translate('planLimitReachedTitle');
  String get planCostCapTitle => translate('planCostCapTitle');
  String planLimitResetsOn(String date) => translate('planLimitResetsOn').replaceAll('{date}', date);
  String planLimitLockedBody(String feature) => translate('planLimitLockedBody').replaceAll('{feature}', feature);
  String planLimitReachedBody(String feature) => translate('planLimitReachedBody').replaceAll('{feature}', feature);
  String get planCostCapBody => translate('planCostCapBody');
  String get planPaidRequiredBody => translate('planPaidRequiredBody');
  String get planSheetNotNow => translate('planSheetNotNow');
  String get planCurrent => translate('planCurrent');
  String planTrialActive(String plan) => translate('planTrialActive').replaceAll('{plan}', plan);
  String planTrialEnds(String date) => translate('planTrialEnds').replaceAll('{date}', date);
  String get planPerWeek => translate('planPerWeek');
  String get planPerMonth => translate('planPerMonth');
  String get planFamilyRow => translate('planFamilyRow');
  String get planFamilyJoin => translate('planFamilyJoin');
  String get planFamilyPeople => translate('planFamilyPeople');
  String planFamilyNames(int n) => translate('planFamilyNames').replaceAll('{n}', '$n');
  String get planIncluded => translate('planIncluded');
  String get planNotIncluded => translate('planNotIncluded');
  String get planContactTitle => translate('planContactTitle');
  String get planDetailsUnavailable => translate('planDetailsUnavailable');
  String upgradeRequestButton(String plan) => translate('upgradeRequestButton').replaceAll('{plan}', plan);
  String upgradeBuyButton(String plan) => translate('upgradeBuyButton').replaceAll('{plan}', plan);
  String upgradeRenewButton(String plan) => translate('upgradeRenewButton').replaceAll('{plan}', plan);
  String upgradeRequestIntro(String plan) => translate('upgradeRequestIntro').replaceAll('{plan}', plan);
  String get upgradeRequestNoteLabel => translate('upgradeRequestNoteLabel');
  String get upgradeRequestNoteHint => translate('upgradeRequestNoteHint');
  String get upgradeRequestSend => translate('upgradeRequestSend');
  String upgradeRequestedOn(String date) => translate('upgradeRequestedOn').replaceAll('{date}', date);
  String get upgradeRequestFailed => translate('upgradeRequestFailed');
  String get upgradeRequestNoteTooLong => translate('upgradeRequestNoteTooLong');
  String get upgradeRequestViberLabel => translate('upgradeRequestViberLabel');
  String get upgradeRequestViberHint => translate('upgradeRequestViberHint');
  String get upgradeRequestViberInvalid => translate('upgradeRequestViberInvalid');
  String get upgradeRequestContactLineNoEmail => translate('upgradeRequestContactLineNoEmail');
  String get upgradeRequestThanks => translate('upgradeRequestThanks');
  String get accountSuspendedTitle => translate('accountSuspendedTitle');
  String get accountSuspendedBody => translate('accountSuspendedBody');
  String get accountSuspendedCheckAgain => translate('accountSuspendedCheckAgain');
  String get accountSuspendedStill => translate('accountSuspendedStill');
  String get accountSuspendedBackToSignIn => translate('accountSuspendedBackToSignIn');
  String get ownerContactTitle => translate('ownerContactTitle');
  String get acceptedPaymentsTitle => translate('acceptedPaymentsTitle');
  String get acceptedPaymentsSemantics => translate('acceptedPaymentsSemantics');
  String get ownerContactEmail => translate('ownerContactEmail');
  String get ownerContactViber => translate('ownerContactViber');
  String get ownerContactTelegram => translate('ownerContactTelegram');
  String get ownerContactFacebook => translate('ownerContactFacebook');
  String get ownerContactMessenger => translate('ownerContactMessenger');
  String upgradeRequestContactLine(String email) => translate('upgradeRequestContactLine').replaceAll('{email}', email);
  String upgradeRequestedViber(String date, String number) =>
      translate('upgradeRequestedViber').replaceAll('{date}', date).replaceAll('{number}', number);
  String upgradeRequestedEmail(String date, String email) =>
      translate('upgradeRequestedEmail').replaceAll('{date}', date).replaceAll('{email}', email);
  String get planPriceRow => translate('planPriceRow');
  String get planPriceFree => translate('planPriceFree');
  String planPriceMonthly(String price) => translate('planPriceMonthly').replaceAll('{price}', price);
  String planPriceYearlyOr(String price) => translate('planPriceYearlyOr').replaceAll('{price}', price);
  String planPriceSave(int percent) => translate('planPriceSave').replaceAll('{percent}', '$percent');
  String get upgradeBillingLabel => translate('upgradeBillingLabel');
  String upgradeBillingMonthly(String price) => translate('upgradeBillingMonthly').replaceAll('{price}', price);
  String upgradeBillingYearly(String price) => translate('upgradeBillingYearly').replaceAll('{price}', price);
  String get upgradeRequestPriceChanged => translate('upgradeRequestPriceChanged');
  String ownerContactEmailFailed(String email) => translate('ownerContactEmailFailed').replaceAll('{email}', email);
  String ownerContactViberFailed(String number) => translate('ownerContactViberFailed').replaceAll('{number}', number);
  String ownerContactTelegramFailed(String contact) =>
      translate('ownerContactTelegramFailed').replaceAll('{contact}', contact);
  String ownerContactFacebookFailed(String link) => translate('ownerContactFacebookFailed').replaceAll('{link}', link);
  String ownerContactMessengerFailed(String link) => translate('ownerContactMessengerFailed').replaceAll('{link}', link);
  String get voiceNothingHeard => translate('voiceNothingHeard');
  String get voiceRetryHint => translate('voiceRetryHint');
  String get chatModeStandard => translate('chatModeStandard');
  String get chatModeAdvanced => translate('chatModeAdvanced');
  String chatAdvancedUsedUp(String date) => translate('chatAdvancedUsedUp').replaceAll('{date}', date);
  String get chatAdvancedUsedUpNoDate => translate('chatAdvancedUsedUpNoDate');
  String get insightLangEnglish => translate('insightLangEnglish');
  String get insightLangMyanmar => translate('insightLangMyanmar');
  String insightNextOn(String date) => translate('insightNextOn').replaceAll('{date}', date);

  // Custom insights (Pro)
  String get insightTabCustom => translate('insightTabCustom');
  String get customInsightNew => translate('customInsightNew');
  String get customInsightLockedTitle => translate('customInsightLockedTitle');
  String get customInsightLockedBody => translate('customInsightLockedBody');
  String get customInsightUpgrade => translate('customInsightUpgrade');
  String get customRangeLast30Days => translate('customRangeLast30Days');
  String get customRangeLast3Months => translate('customRangeLast3Months');
  String get customRangeThisYear => translate('customRangeThisYear');
  String get customRangePick => translate('customRangePick');
  String get customInstructionLabel => translate('customInstructionLabel');
  String get customInstructionHint => translate('customInstructionHint');
  String get customPresetWhereToSave => translate('customPresetWhereToSave');
  String get customPresetComparePrevious => translate('customPresetComparePrevious');
  String get customPresetBiggestChanges => translate('customPresetBiggestChanges');
  String get customPresetBudgetsGoals => translate('customPresetBudgetsGoals');
  String get customInsightCreate => translate('customInsightCreate');
  String get customInsightCreating => translate('customInsightCreating');
  String get customInsightReused => translate('customInsightReused');
  String get customRangeTooShort => translate('customRangeTooShort');
  String get customRangeTooLong => translate('customRangeTooLong');
  String get customRangeInFuture => translate('customRangeInFuture');
  String get customRangeEndBeforeStart => translate('customRangeEndBeforeStart');
  String get customStatusPending => translate('customStatusPending');
  String get customStatusFailed => translate('customStatusFailed');
  String get customStatusRefused => translate('customStatusRefused');
  String get customErrorPending => translate('customErrorPending');
  String get customErrorAttempts => translate('customErrorAttempts');
  String customErrorAttemptsUntil(String time) => translate('customErrorAttemptsUntil').replaceAll('{time}', time);
  String get customErrorNoData => translate('customErrorNoData');
  String get customInsightFullInsight => translate('customInsightFullInsight');
  String get customReportIncome => translate('customReportIncome');
  String get customReportSpending => translate('customReportSpending');
  String get customReportNet => translate('customReportNet');
  String get customReportVsPrevious => translate('customReportVsPrevious');
  String get customReportNoPrevious => translate('customReportNoPrevious');
  String get customReportTopSpending => translate('customReportTopSpending');
  String get customReportDeleted => translate('customReportDeleted');
  String get customInsightDelete => translate('customInsightDelete');
  String get customInsightDeleteConfirm => translate('customInsightDeleteConfirm');
  String get customInsightEmptyList => translate('customInsightEmptyList');
  String get customInsightLoadMore => translate('customInsightLoadMore');

  // UI audit, batch B
  String get overShort => translate('overShort');
  /// "of $1,500.00" after a big spent/saved figure.
  String ofAmount(String amount) => translate('ofAmount').replaceAll('{amount}', amount);
  /// "$188.50 of $1,500.00".
  String amountOfTotal(String amount, String total) =>
      translate('amountOfTotal').replaceAll('{amount}', amount).replaceAll('{total}', total);
  String daysCount(int n) => n == 1 ? translate('oneDay') : translate('daysCount').replaceAll('{n}', '$n');
  String daysAgoCount(int n) =>
      n == 1 ? translate('oneDayAgo') : translate('daysAgoCount').replaceAll('{n}', '$n');
  /// "19 days remaining", "1 day remaining".
  String daysRemainingCount(int n) =>
      n == 1 ? translate('oneDayRemaining') : '$n ${translate('daysRemainingSuffix')}';
  String approachingBudgetBody(String percent) =>
      translate('approachingBudgetBody').replaceAll('{percent}', percent);
  /// [amount] is signed, e.g. "+$50.00".
  String againstCurrentCap(String amount) => translate('againstCurrentCap').replaceAll('{amount}', amount);
  String get netLabel => translate('netLabel');
  String get savedLabel => translate('savedLabel');
  String get entriesLabel => translate('entriesLabel');
  String get perDayLabel => translate('perDayLabel');
  String get daysCoveredLabel => translate('daysCoveredLabel');
  String entriesCount(int n) => n == 1 ? translate('oneEntry') : translate('entriesCount').replaceAll('{n}', '$n');
  /// Shortest readable weekday label under a chart bar; [weekday] as in
  /// [DateTime.weekday] (1 = Monday).
  String weekdayInitial(int weekday) => translate('weekdayInitials').split(',')[weekday - 1];
  String goalTypeLabel(GoalType type) => switch (type) {
        GoalType.savings => translate('goalTypeSavings'),
        GoalType.debt_reduction => translate('goalTypeDebtReduction'),
        GoalType.large_purchase => translate('goalTypeLargePurchase'),
      };
  String goalTypeHint(GoalType type) => switch (type) {
        GoalType.savings => translate('goalTypeSavingsHint'),
        GoalType.debt_reduction => translate('goalTypeDebtReductionHint'),
        GoalType.large_purchase => translate('goalTypeLargePurchaseHint'),
      };
  String budgetPeriodLabel(BudgetPeriod period) => switch (period) {
        BudgetPeriod.weekly => translate('weekly'),
        BudgetPeriod.monthly => translate('monthly'),
        BudgetPeriod.yearly => translate('yearly'),
        BudgetPeriod.custom => translate('custom'),
      };
  /// Badge text ("ACTIVE", "EXCEEDED", ...).
  String budgetStatusBadge(BudgetStatus status) => switch (status) {
        BudgetStatus.active => translate('activeCap'),
        BudgetStatus.exceeded => translate('exceededCap'),
        BudgetStatus.completed => translate('completed'),
        BudgetStatus.upcoming => translate('upcoming'),
      };
  String get continueChatting => translate('continueChatting');
  String get askAboutYourFinances => translate('askAboutYourFinances');
  String heldForGoals(String amount) => translate('heldForGoals').replaceAll('{amount}', amount);
  String get nothingHeld => translate('nothingHeld');
  /// "$1,200.00 to go" (still to save towards a goal).
  String amountToGo(String amount) => translate('amountToGo').replaceAll('{amount}', amount);
  /// "$95.00 left after this goal" (New goal: available minus the initial amount).
  String leftAfterThisGoal(String amount) => translate('leftAfterThisGoal').replaceAll('{amount}', amount);

  /// Shown when a family request answers `no_family` and the app goes back to Personal.
  String get familyNoLongerMember => translate('familyNoLongerMember');

  // ---- Ko Toe Pwar and insights in Family mode (Task 18) ----
  /// The line under Ko Toe Pwar's name in Family mode.
  String get askAboutFamily => translate('askAboutFamily');

  /// The chat's welcome text in Family mode.
  String get familyChatGreeting => translate('familyChatGreeting');

  /// The Family mode suggested questions: this month, then [placeholderName]
  /// (the first placeholder member) or "the kids" when the family has none.
  List<String> familySuggestions(String? placeholderName) => [
        translate('familySuggestionSpendMonth'),
        placeholderName == null ? translate('familySuggestionSpendKids') : familySuggestionSpendOn(placeholderName),
      ];
  String familySuggestionSpendOn(String name) => translate('familySuggestionSpendOn').replaceAll('{name}', name);

  /// The Custom insights tab in Family mode, with no report yet.
  String get familyCustomInsightsShared => translate('familyCustomInsightsShared');

  /// The Personal segment of the Personal / Family switch.
  String get bookPersonal => translate('bookPersonal');

  /// The title of the book chip's sheet.
  String get bookSheetTitle => translate('bookSheetTitle');

  /// The book chip's screen-reader label: which book is open, and that a tap switches.
  String bookChipLabel(String book) => translate('bookChipLabel').replaceAll('{book}', book);

  /// Family mode, the owner's plan has lapsed: everyone can read, nobody can
  /// add or change. Also the reason the + button gives.
  String get familyReadOnlyBanner => translate('familyReadOnlyBanner');

  /// Shown to a family member who isn't an admin, where the create, edit and
  /// delete controls for budgets and goals are missing.
  String get onlyAdminsChangeFamilyBudgets => translate('onlyAdminsChangeFamilyBudgets');
  String get onlyAdminsChangeFamilyGoals => translate('onlyAdminsChangeFamilyGoals');

  /// A family member's goal button: they can only add money, not withdraw.
  String get addMoney => translate('addMoney');

  // ---- Family management (Task 14) ----
  String get familyTitle => translate('familyTitle');
  String get familyCreateOrJoin => translate('familyCreateOrJoin');
  String get familyCreateTitle => translate('familyCreateTitle');
  String get familyCreateIntro => translate('familyCreateIntro');
  String get familyNameLabel => translate('familyNameLabel');
  String get familyCreateButton => translate('familyCreateButton');
  String get familyCreateNeedsPlan => translate('familyCreateNeedsPlan');
  String get familyInvitationsTitle => translate('familyInvitationsTitle');
  String familyInvitationsPending(int n) => translate('familyInvitationsPending').replaceAll('{n}', '$n');
  String get familyInvitationsNone => translate('familyInvitationsNone');
  String get familyRoleOwner => translate('familyRoleOwner');
  String get familyRoleAdmin => translate('familyRoleAdmin');
  String get familyRoleMember => translate('familyRoleMember');
  String get familyNameOnly => translate('familyNameOnly');
  String get familyFormer => translate('familyFormer');
  String get familyYou => translate('familyYou');
  String get familyMembersSection => translate('familyMembersSection');
  /// "2 of 6 members"; only "2 members" when the owner's plan has no family ([max] 0).
  String familyMembersCount(int n, int max) => max > 0
      ? translate('familyMembersCount').replaceAll('{n}', '$n').replaceAll('{max}', '$max')
      : n == 1 && locale.languageCode == 'en'
          ? '1 member'
          : translate('familyMembersOnly').replaceAll('{n}', '$n');
  String get familyPlaceholdersSection => translate('familyPlaceholdersSection');
  String get familyPlaceholdersHint => translate('familyPlaceholdersHint');
  String get familyPendingInvitesSection => translate('familyPendingInvitesSection');
  String familyInviteAs(String name) => translate('familyInviteAs').replaceAll('{name}', name);
  String familyInviteExpires(String date) => translate('familyInviteExpires').replaceAll('{date}', date);
  String get familyCancelInvite => translate('familyCancelInvite');
  String get familyInviteCancelled => translate('familyInviteCancelled');
  String familyFormerSection(int n) => translate('familyFormerSection').replaceAll('{n}', '$n');
  String get familyActionsSection => translate('familyActionsSection');
  String get familyRename => translate('familyRename');
  String get familyInviteAction => translate('familyInviteAction');
  String get familyAddName => translate('familyAddName');
  String get familyAddNameHint => translate('familyAddNameHint');
  String get familyMemberNameLabel => translate('familyMemberNameLabel');
  String get familyHandOver => translate('familyHandOver');
  String get familyHandOverNone => translate('familyHandOverNone');
  String familyHandOverConfirm(String name) => translate('familyHandOverConfirm').replaceAll('{name}', name);
  String familyHandOverPlanNote(String name) => translate('familyHandOverPlanNote').replaceAll('{name}', name);
  String familyHandOverDone(String name) => translate('familyHandOverDone').replaceAll('{name}', name);
  String get familyLeave => translate('familyLeave');
  String get familyLeaveConfirm => translate('familyLeaveConfirm');
  String get familyOwnerLeaveHint => translate('familyOwnerLeaveHint');
  String get familyLeft => translate('familyLeft');
  String get familyDelete => translate('familyDelete');
  String get familyDeleteWarning => translate('familyDeleteWarning');
  String familyDeleteTypeName(String name) => translate('familyDeleteTypeName').replaceAll('{name}', name);
  String get familyDeleted => translate('familyDeleted');
  String get familyMakeAdmin => translate('familyMakeAdmin');
  String get familyRemoveAdmin => translate('familyRemoveAdmin');
  String get familyRenameMember => translate('familyRenameMember');
  String get familyRemoveMember => translate('familyRemoveMember');
  String familyRemoveConfirmTitle(String name) => translate('familyRemoveConfirmTitle').replaceAll('{name}', name);
  String get familyRemoveConfirm => translate('familyRemoveConfirm');
  String familyInviteIntroDays(int days) => translate('familyInviteIntro').replaceAll('{n}', _number(days));
  String get familyInviteThisIs => translate('familyInviteThisIs');
  String get familyInviteSomeoneNew => translate('familyInviteSomeoneNew');
  String get familyInviteLinkHint => translate('familyInviteLinkHint');
  String get familyInviteSend => translate('familyInviteSend');
  String familyInviteSent(String email) => translate('familyInviteSent').replaceAll('{email}', email);
  String familyInvitedBy(String name) => translate('familyInvitedBy').replaceAll('{name}', name);
  String get familyJoin => translate('familyJoin');
  String get familyDecline => translate('familyDecline');

  /// Join tapped while already in a family (one family per person).
  String get familyLeaveFirst => translate('familyLeaveFirst');
  String familyJoined(String name) => translate('familyJoined').replaceAll('{name}', name);
  String get familyDeclined => translate('familyDeclined');

  /// The delete-account list, for someone in a family (the owner: [familyDeleteAccountNoteOwner]).
  String get familyDeleteAccountNote => translate('familyDeleteAccountNote');

  /// The owner's family passes on as the server does: the longest-standing
  /// admin, else member; deleted when nobody else is left.
  String get familyDeleteAccountNoteOwner => translate('familyDeleteAccountNoteOwner');

  // ---- Family entries and transfers (Task 15) ----

  /// The book chip on New entry: "Adding to: Personal" / "Adding to: (family name)".
  String addingToBook(String book) => translate('addingToBook').replaceAll('{book}', book);
  String get forWhomLabel => translate('forWhomLabel');
  String get forWhomTitle => translate('forWhomTitle');
  String get forWhomHint => translate('forWhomHint');

  /// "For whom" with nobody picked (no tags).
  String get wholeFamily => translate('wholeFamily');
  String get familySpending => translate('familySpending');
  String get familySpendingTotal => translate('familySpendingTotal');

  /// This month's spending against [month]'s, [percent] more or (below 0) less;
  /// null when nothing was spent then.
  String familySpendingAgainst(int? percent, DateTime month) {
    final key = switch (percent) {
      null => 'familySpendingNoneBefore',
      0 => 'familySpendingSame',
      > 0 => 'familySpendingMore',
      _ => 'familySpendingLess',
    };
    return translate(key).replaceAll('{percent}', '${percent?.abs()}').replaceAll('{month}', formatShortMonth(month));
  }

  /// Against a month with nothing in it, beside one row's amount.
  String get familySpendingNew => translate('familySpendingNew');
  String get familySpendingNoneThisMonth => translate('familySpendingNoneThisMonth');
  String get familySpendingNoneYet => translate('familySpendingNoneYet');
  String get familySpendingCurrency => translate('familySpendingCurrency');
  String get familySpendingByCategory => translate('familySpendingByCategory');
  String get familySpendingTrend => translate('familySpendingTrend');
  String get familySpendingBiggest => translate('familySpendingBiggest');

  /// "Shared with 2 others": [count] people besides this one were on the entry.
  String familySpendingSharedWith(int count) => count == 1
      ? translate('familySpendingSharedWithOne')
      : translate('familySpendingSharedWith').replaceAll('{count}', '$count');
  String familySpendingAddedBy(String names) => translate('familySpendingAddedBy').replaceAll('{names}', names);
  String get whoWeSpentOn => translate('whoWeSpentOn');
  String get noFamilySpending => translate('noFamilySpending');
  String addedByName(String name) => translate('addedByName').replaceAll('{name}', name);

  /// A former member's name on an entry: "Uncle (former)".
  String familyFormerName(String name) => translate('familyFormerName').replaceAll('{name}', name);

  /// Why Save and Delete are off on someone else's family entry.
  String get entryNotYoursReason => translate('entryNotYoursReason');
  String get transferTitle => translate('transferTitle');

  /// A transfer leg's label: money that went into the family wallet.
  String get transferToFamily => translate('transferToFamily');

  /// A transfer leg's label: money that came out of the family wallet.
  String get transferFromFamily => translate('transferFromFamily');

  // The family book's Deleted items.
  String get familyDeletedItems => translate('familyDeletedItems');
  String familyDeletedRecent(int n) => translate('familyDeletedRecent').replaceAll('{n}', '$n');
  String get familyDeletedNone => translate('familyDeletedNone');
  String familyDeletedBy(String name, String date) =>
      translate('familyDeletedBy').replaceAll('{name}', name).replaceAll('{date}', date);
  String get familyDeletedLoadMore => translate('familyDeletedLoadMore');
  String get familyDeletedLoadFailed => translate('familyDeletedLoadFailed');
  String get familyDeletedEntry => translate('familyDeletedEntry');
  String get familyDeletedGoal => translate('familyDeletedGoal');
  String get familyDeletedBudget => translate('familyDeletedBudget');
  String get familyDeletedMove => translate('familyDeletedMove');
  String get familyDeletedListedNote => translate('familyDeletedListedNote');
  String get transferMoveButton => translate('transferMoveButton');
  String get transferNotIncome => translate('transferNotIncome');
  String get transferDone => translate('transferDone');
  String get undoTransfer => translate('undoTransfer');
  String get undoTransferConfirm => translate('undoTransferConfirm');
  String get transferUndone => translate('transferUndone');
  String get transferOnlyMakerUndo => translate('transferOnlyMakerUndo');

  // ---- Choosing an account, and moving money ----
  String get accountPaidFrom => translate('accountPaidFrom');
  String get accountReceivedInto => translate('accountReceivedInto');
  String get accountAll => translate('accountAll');
  String get accountByAccount => translate('accountByAccount');
  String accountFilterSpoken(String name) => translate('accountFilterSpoken').replaceAll('{name}', name);
  String accountShareOfSpending(String percent) => translate('accountShareOfSpending').replaceAll('{percent}', percent);
  String accountShareOfIncome(String percent) => translate('accountShareOfIncome').replaceAll('{percent}', percent);

  /// A family bill a member paid from their own account: "Paid by Aye".
  String accountPaidBy(String name) => translate('accountPaidBy').replaceAll('{name}', name);
  String get moveFrom => translate('moveFrom');
  String get moveTo => translate('moveTo');
  String get moveChooseAccount => translate('moveChooseAccount');

  /// Moving more than the account holds: [amount] is its balance, written out.
  String moveMoreThanHeld(String name, String amount) =>
      translate('moveMoreThanHeld').replaceAll('{amount}', amount).replaceAll('{name}', name);
  String get moveBetweenMine => translate('moveBetweenMine');
  String get moveMoneyHint => translate('moveMoneyHint');

  /// Shown on a family bill's payment: it is undone by deleting the bill.
  String get moveIsPaymentNote => translate('moveIsPaymentNote');
  String get moveNeedsAccounts => translate('moveNeedsAccounts');
  String get voiceMoveChooseAccounts => translate('voiceMoveChooseAccounts');
  String get voiceMoveNeedsTwoAccounts => translate('voiceMoveNeedsTwoAccounts');
  String get voiceMoveAccountsLoadFailed => translate('voiceMoveAccountsLoadFailed');

  String removeNamed(String name) => translate('removeNamed').replaceAll('{name}', name);

  // Search in the entries list
  String get searchEntries => translate('searchEntries');
  String get clearSearch => translate('clearSearch');
  String searchNoMatch(String text) => translate('searchNoMatch').replaceAll('{text}', text);
  String get searchNoMatchFiltered => translate('searchNoMatchFiltered');
  String get entriesLoadFailed => translate('entriesLoadFailed');

  // Several entries at once, and splitting one
  String get addAnotherEntry => translate('addAnotherEntry');
  String get clearEntry => translate('clearEntry');
  String get clearAddedAlert => translate('clearAddedAlert');
  String finishEntryFirst(String problem) => translate('finishEntryFirst').replaceAll('{problem}', problem);
  String get startOver => translate('startOver');
  String severalFull(int n) => translate('severalFull').replaceAll('{n}', '$n');
  String onePhotoFull(int n) => translate('onePhotoFull').replaceAll('{n}', '$n');
  String severalFromWallet(String account) => translate('severalFromWallet').replaceAll('{account}', account);
  String get notSavedYet => translate('notSavedYet');
  String get oneStillUnsaved => translate('oneStillUnsaved');
  String get severalStillUnsaved => translate('severalStillUnsaved');
  String get severalLookFirst => translate('severalLookFirst');
  String get rowSentBefore => translate('rowSentBefore');
  String get splitAlreadyDone => translate('splitAlreadyDone');
  String get splitNotYet => translate('splitNotYet');
  String get rowsToFix => translate('rowsToFix');
  String amountTooManyDecimals(String currency) =>
      translate('amountTooManyDecimals').replaceAll('{currency}', currency);
  String get split => translate('split');
  String get splitHint => translate('splitHint');
  String get splitTitle => translate('splitTitle');
  String get splitExplain => translate('splitExplain');
  String splitTotal(String amount) => translate('splitTotal').replaceAll('{amount}', amount);
  String splitLeft(String amount) => translate('splitLeft').replaceAll('{amount}', amount);
  String splitOver(String amount) => translate('splitOver').replaceAll('{amount}', amount);
  String get splitDone => translate('splitDone');
  String splitPart(int n) => translate('splitPart').replaceAll('{n}', '$n');
  String splitTakeRest(String amount) => translate('splitTakeRest').replaceAll('{amount}', amount);
  String get splitAddPart => translate('splitAddPart');
  String get splitNeedsTwo => translate('splitNeedsTwo');
  String get splitSaveFirst => translate('splitSaveFirst');

  // Daily reminder
  String get dailyReminder => translate('dailyReminder');
  String get dailyReminderDesc => translate('dailyReminderDesc');
  String get dailyReminderTime => translate('dailyReminderTime');
  String get dailyReminderResetNote => translate('dailyReminderResetNote');
  String get dailyReminderUnavailable => translate('dailyReminderUnavailable');
  String get dailyReminderBlocked => translate('dailyReminderBlocked');
  String get dailyReminderOnWeb => translate('dailyReminderOnWeb');

  // Welcome guide
  String get welcomeGuide => translate('welcomeGuide');
  String get welcomeGuideHint => translate('welcomeGuideHint');
  String welcomePage(int n, int total) =>
      translate('welcomePage').replaceAll('{n}', '$n').replaceAll('{total}', '$total');
  String get welcomeSkip => translate('welcomeSkip');
  String get welcomeNext => translate('welcomeNext');
  String get welcomeGoOn => translate('welcomeGoOn');
  String get welcomeHelloTitle => translate('welcomeHelloTitle');
  String get welcomeHelloBody => translate('welcomeHelloBody');
  String get welcomeCurrencyTitle => translate('welcomeCurrencyTitle');
  String get welcomeCurrencyBody => translate('welcomeCurrencyBody');
  String get welcomeAccountsTitle => translate('welcomeAccountsTitle');
  String get welcomeAccountsBody => translate('welcomeAccountsBody');
  String get welcomeAccountsLater => translate('welcomeAccountsLater');
  String get welcomeAmountNow => translate('welcomeAmountNow');
  String get welcomeAddAccount => translate('welcomeAddAccount');
  String get welcomeAccountKind => translate('welcomeAccountKind');
  String get welcomeTakeOut => translate('welcomeTakeOut');
  String get accountNameNeeded => translate('accountNameNeeded');
  String get accountNameTooLong => translate('accountNameTooLong');
  String accountNameTwice(String name) => translate('accountNameTwice').replaceAll('{name}', name);
  String get welcomeReminderTitle => translate('welcomeReminderTitle');
  String get welcomeReminderBody => translate('welcomeReminderBody');
  String get welcomeReminderNotRead => translate('welcomeReminderNotRead');
  String get welcomeReadyTitle => translate('welcomeReadyTitle');
  String get welcomeReadyBody => translate('welcomeReadyBody');
  String get welcomeFirstEntry => translate('welcomeFirstEntry');
  String get welcomeGoHome => translate('welcomeGoHome');

  // Excel export
  String get excelOneRowEach => translate('excelOneRowEach');
  String get excelSaved => translate('excelSaved');
  String get excelFailed => translate('excelFailed');
  String get excelNoEntries => translate('excelNoEntries');
  String get excelUnavailable => translate('excelUnavailable');
  String get noAppToOpenFile => translate('noAppToOpenFile');

  // Counts, and what could not be read
  String categoriesCount(int n) =>
      n == 1 ? translate('oneCategory') : translate('categoriesCount').replaceAll('{n}', '$n');
  String subCategoriesCount(int n) =>
      n == 1 ? translate('oneSubCategory') : translate('subCategoriesCount').replaceAll('{n}', '$n');
  String monthsCount(int n) => n == 1 ? translate('oneMonth') : translate('monthsCount').replaceAll('{n}', '$n');
  String get repeatStaysAsItIs => translate('repeatStaysAsItIs');
  String get goalsLoadFailed => translate('goalsLoadFailed');

  /// A plan date (when an allowance resets, when a request was made) in the
  /// device's local time: [AppDates.full] in this app language ("1 Dec 2026";
  /// Myanmar month names and digits in Myanmar).
  String formatPlanDate(DateTime when) => AppDates.fullIn(when.toLocal(), locale: dateLocaleFor(locale));

  /// [formatPlanDate] with the time ("21 Nov 2026, 3:45 PM"), for a limit that
  /// lifts at a moment rather than on a date.
  String formatPlanDateTime(DateTime when) => AppDates.dateTimeIn(when.toLocal(), locale: dateLocaleFor(locale));

  /// "April 2025", in this app language.
  String formatMonthYear(DateTime month) => DateFormat('MMMM y', dateLocaleFor(locale)).format(month);

  String formatYear(DateTime when) => DateFormat('y', dateLocaleFor(locale)).format(when);

  /// "Apr", in this app language ([AppDates.monthIn]).
  String formatShortMonth(DateTime month) => AppDates.monthIn(month, locale: dateLocaleFor(locale));

  /// [AppDates.range] in this app language ("1 Oct – 31 Oct 2026"), in the
  /// device's local time.
  String formatPlanRange(DateTime start, DateTime end) =>
      AppDates.rangeIn(start.toLocal(), end.toLocal(), locale: dateLocaleFor(locale));

  /// "Monday, 10 November", in this app language (Myanmar weekday and month
  /// names and digits in Myanmar), for a date within the next few weeks (the
  /// year is left out).
  String formatPlanDay(DateTime when) =>
      DateFormat('EEEE, d MMMM', dateLocaleFor(locale)).format(when.toLocal());

  /// Display name of a quota feature key (`chat`, `entry`, ...) as the server reports it.
  String planFeatureName(String feature) => translate('planFeature_$feature');

  /// Like [planFeatureName], or null for a feature key the app has no name for.
  String? knownPlanFeatureName(String feature) {
    final name = planFeatureName(feature);
    return name == 'planFeature_$feature' ? null : name;
  }
}

class _AppLocalizationsDelegate extends LocalizationsDelegate<AppLocalizations> {
  const _AppLocalizationsDelegate();

  @override
  bool isSupported(Locale locale) {
    return ['en', 'my'].contains(locale.languageCode);
  }

  @override
  Future<AppLocalizations> load(Locale locale) async {
    return AppLocalizations(locale);
  }

  @override
  bool shouldReload(_AppLocalizationsDelegate old) => false;
}