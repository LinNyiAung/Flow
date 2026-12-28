import 'dart:async';
import 'dart:math';
import 'dart:ui';

import 'package:flutter/material.dart';
import 'package:flutter_markdown/flutter_markdown.dart';
import 'package:intl/intl.dart';
import 'package:provider/provider.dart';

import 'package:frontend/models/app_config.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/plan_status.dart';
import 'package:frontend/providers/app_control_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/enter_to_send.dart';
import 'package:frontend/utils/opens_at_end_scroll.dart';
import 'package:frontend/utils/safe_markdown.dart';
import 'package:frontend/widgets/app_bottom_sheet.dart';
import 'package:frontend/widgets/paused_feature.dart';
import 'package:frontend/widgets/book_chip.dart';
import 'package:frontend/widgets/book_switch.dart';
import 'package:frontend/widgets/insight_markdown.dart';
import 'package:frontend/widgets/mascot.dart';
import 'package:frontend/widgets/plan_limit_sheet.dart';
import 'package:frontend/widgets/plan_usage_line.dart';
import '../../providers/chat_provider.dart';
import '../../models/chat.dart';
import '../../widgets/app_drawer.dart';

class AiChatScreen extends StatefulWidget {
  @override
  _AiChatScreenState createState() => _AiChatScreenState();
}

class _AiChatScreenState extends State<AiChatScreen>
    with TickerProviderStateMixin {
  final TextEditingController _messageController = TextEditingController();
  late final EnterToSend _enterToSend = EnterToSend(controller: _messageController, onSend: _sendFromInput);
  final OpensAtEndScrollController _scrollController = OpensAtEndScrollController();
  final GlobalKey<ScaffoldState> _scaffoldKey = GlobalKey<ScaffoldState>();
  late AnimationController _typingAnimationController;

  List<String> _quickSuggestions(AppLocalizations localizations) => [
    localizations.suggestionCurrentBalance,
    localizations.suggestionSpendThisMonth,
    localizations.suggestionTopSpendingCategories,
    localizations.suggestionMoneySavingTips,
    localizations.suggestionIncomeVsExpenses,
    localizations.suggestionSpendOnFood,
  ];

  /// Family mode: this month, and the first placeholder member (the kids, say).
  List<String> _familySuggestions(AppLocalizations localizations) {
    final members = Provider.of<FamilyProvider?>(context)?.members ?? const <FamilyMember>[];
    final placeholder = members.where((m) => m.isPlaceholder && m.isActive).firstOrNull;
    return localizations.familySuggestions(placeholder?.displayName);
  }

  @override
  void initState() {
    super.initState();

    _typingAnimationController = AnimationController(
      duration: Duration(milliseconds: 1500),
      vsync: this,
    )..repeat();

    WidgetsBinding.instance.addPostFrameCallback((_) {
      final chatProvider = Provider.of<ChatProvider>(context, listen: false);
      // ChatProvider lives at the app root and survives navigation, so a
      // conversation already in memory (e.g. from just before navigating
      // away and back) is the source of truth — re-fetching unconditionally
      // here would overwrite it with whatever the backend has saved, which
      // isn't guaranteed to be caught up yet.
      if (chatProvider.messages.isEmpty) {
        chatProvider.loadChatHistory();
      }
      // Pro: the remembered Standard / Advanced choice.
      chatProvider.loadMode();
      // A refusal from before this screen opened is stale: only one raised
      // while it is open gets a sheet.
      chatProvider.takePlanLimit();
      chatProvider.takeRejectedQuestion();
      chatProvider.addListener(_showPlanLimitIfAny);
      _chatProvider = chatProvider;
    });
  }

  /// The provider is app-wide and outlives this screen, so the listener is
  /// removed in [dispose] through this reference (no context lookup there).
  ChatProvider? _chatProvider;

  /// The plan refused a message (locked, used up, monthly AI limit): explain
  /// it in the limit sheet, and put the question back into the input field
  /// (cursor at the end) so it can be sent later.
  void _showPlanLimitIfAny() {
    if (!mounted) return;
    final limit = _chatProvider?.takePlanLimit();
    final question = _chatProvider?.takeRejectedQuestion();
    if (limit == null) return;
    // Text typed since is never overwritten.
    if (question != null && _messageController.text.trim().isEmpty) {
      _messageController.value = TextEditingValue(
        text: question,
        selection: TextSelection.collapsed(offset: question.length),
      );
    }
    showPlanLimitSheet(context, limit);
  }

  @override
  void dispose() {
    _chatProvider?.removeListener(_showPlanLimitIfAny);
    _enterToSend.dispose();
    _messageController.dispose();
    _scrollController.dispose();
    _typingAnimationController.dispose();
    super.dispose();
  }

  /// Enter in the input; nothing in an empty one, or while an answer is being
  /// written.
  void _sendFromInput() {
    final chat = Provider.of<ChatProvider>(context, listen: false);
    if (chat.isSendingMessage || chat.isStreaming || _messageController.text.trim().isEmpty) return;
    _sendMessage();
  }

  void _sendMessage() {
    if (showIfPaused(context, 'chat')) return;
    final message = _messageController.text.trim();
    if (message.isNotEmpty) {
      _messageController.clear();
      Provider.of<ChatProvider>(context, listen: false).sendMessage(message);
      _scrollToBottom();
    }
  }

  void _scrollToBottom() {
    _scrollController.letGo(); // the list glides to the question just sent
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scrollController.hasClients) {
        _scrollController.animateTo(
          _scrollController.position.maxScrollExtent,
          duration: Duration(milliseconds: 300),
          curve: Curves.easeOut,
        );
      }
    });
  }

  void _autoScrollDuringStreaming() {
    if (_scrollController.hasClients) {
      final maxScroll = _scrollController.position.maxScrollExtent;
      final currentScroll = _scrollController.position.pixels;
      if (maxScroll - currentScroll < 100) {
        _scrollController.animateTo(
          maxScroll,
          duration: Duration(milliseconds: 100),
          curve: Curves.easeOut,
        );
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    // Chat is open to every plan (with an allowance) unless the owner left it
    // out of this plan.
    final chatLocked = context.watch<PlanProvider>().isLocked(PlanFeature.chat);
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;

    return Scaffold(
      key: _scaffoldKey,
      drawer: AppDrawer(),
      drawerEnableOpenDragGesture: true,
      drawerEdgeDragWidth: MediaQuery.of(context).size.width * 0.15,
      appBar: AppBar(
        leading: IconButton(
          tooltip: localizations.openMenu,
          icon: const Icon(Icons.menu_rounded),
          onPressed: () => _scaffoldKey.currentState?.openDrawer(),
        ),
        // His face and name, then the book chip at the end next to the
        // actions; the name and the line under it keep room to be read.
        title: LayoutBuilder(builder: (context, constraints) => Row(
          children: [
            // Ko Toe Pwar's face; his name is the text beside it, so the
            // picture itself stays out of the screen reader.
            const Mascot.face(size: 36),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  // His whole name, smaller when the bar is crowded.
                  FittedBox(
                    fit: BoxFit.scaleDown,
                    alignment: AlignmentDirectional.centerStart,
                    child: Text(
                      localizations.aiAssistant,
                      style: Theme.of(context).textTheme.titleMedium,
                      maxLines: 1,
                    ),
                  ),
                  // In Family mode the line under his name says he answers
                  // about the family book (the book chip in the bar names
                  // it). The reply bubble shows when he is thinking.
                  Consumer<ChatProvider>(
                    builder: (context, chatProvider, child) {
                      final inFamilyBook = bookFamilyName(context) != null;
                      final color = chatProvider.isStreaming ? AppTheme.accentFor(context) : scheme.onSurfaceVariant;
                      final style = TextStyle(fontSize: 11, fontWeight: FontWeight.w600, color: color);
                      if (inFamilyBook) {
                        return Row(
                          children: [
                            Icon(Icons.family_restroom_rounded, size: 13, color: color),
                            const SizedBox(width: 4),
                            Flexible(
                              // A long line is cut at the end.
                              child: Text(
                                localizations.askAboutFamily,
                                style: style,
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                              ),
                            ),
                          ],
                        );
                      }
                      return Text(
                        chatProvider.isStreaming
                            ? localizations.thinking
                            : localizations.aiMoneyHelper,
                        style: style,
                        overflow: TextOverflow.ellipsis,
                      );
                    },
                  ),
                ],
              ),
            ),
            if (BookChip.shows(context)) ...[
              const SizedBox(width: 8),
              // lead: the face, its gap and the family icon before the line
              // under his name.
              BookChip(
                routeName: '/ai-chat',
                maxWidth: BookAppBarTitle.chipRoom(constraints.maxWidth, lead: 36 + 12 + 13 + 4),
              ),
            ],
          ],
        )),
        actions: [
          Consumer<ChatProvider>(
            builder: (context, chatProvider, child) {
              if (chatProvider.isStreaming) {
                return IconButton(
                  onPressed: () => chatProvider.stopStreaming(),
                  icon: Icon(Icons.stop_circle_rounded, color: scheme.error),
                  tooltip: localizations.stopResponse,
                );
              }
              if (chatProvider.messages.isNotEmpty) {
                return IconButton(
                  onPressed: _showClearChatSheet,
                  icon: const Icon(Icons.delete_sweep_rounded),
                  tooltip: localizations.clearHistory,
                );
              }
              return const SizedBox.shrink();
            },
          ),
        ],
      ),
      body: Consumer<ChatProvider>(
        builder: (context, chatProvider, child) => chatLocked
            ? _buildLockedBody(chatProvider)
            : _buildChatBody(chatProvider),
      ),
    );
  }

  // ── Chat ─────────────────────────────────────────────────────────

  Widget _buildChatBody(ChatProvider chatProvider) {
    final localizations = AppLocalizations.of(context);

    if (chatProvider.isStreaming) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        _autoScrollDuringStreaming();
      });
    }

    if (chatProvider.isLoading) {
      return Center(
        child: Column(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            const CircularProgressIndicator(),
            const SizedBox(height: 16),
            Text(localizations.loadingChatHistory, style: Theme.of(context).textTheme.bodyMedium),
          ],
        ),
      );
    }

    return LayoutBuilder(
      builder: (context, constraints) => Column(
      children: [
        // Capped and scrollable: with the keyboard open on a small phone the
        // style chips + error banner + input box are taller than the screen.
        ConstrainedBox(
          constraints: BoxConstraints(maxHeight: constraints.maxHeight * 0.4),
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                if (chatProvider.advancedAvailable) _modeSwitch(chatProvider),
                if (chatProvider.advancedUsedUp) _advancedUsedUpNote(chatProvider),
                _responseStyleRow(chatProvider),
                if (chatProvider.error != null) _errorBanner(chatProvider),
              ],
            ),
          ),
        ),
        Expanded(
          child: chatProvider.messages.isEmpty
              ? _buildEmptyState(chatProvider)
              : ListView.builder(
                  controller: _scrollController,
                  padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
                  itemCount: chatProvider.messages.length,
                  itemBuilder: (context, index) {
                    final message = chatProvider.messages[index];
                    final isLastMessage = index == chatProvider.messages.length - 1;
                    final isStreamingMessage =
                        isLastMessage && message.role == MessageRole.assistant && chatProvider.isStreaming;

                    return _buildMessageBubble(message, isStreamingMessage: isStreamingMessage);
                  },
                ),
        ),
        // Advanced has its own, smaller allowance: it is what is shown while
        // Advanced is selected.
        PlanUsageLine(
          feature: chatProvider.mode == ChatMode.advanced
              ? PlanFeature.chatAdvanced
              : PlanFeature.chat,
          padding: const EdgeInsets.fromLTRB(20, 4, 20, 0),
        ),
        _buildMessageInput(chatProvider),
      ],
      ),
    );
  }

  /// Pro only: Standard / Advanced.
  Widget _modeSwitch(ChatProvider chatProvider) {
    final scheme = Theme.of(context).colorScheme;
    final localizations = AppLocalizations.of(context);

    Widget seg(ChatMode mode, String label) {
      final selected = chatProvider.mode == mode;
      return Expanded(
        child: GestureDetector(
          key: ValueKey('chat-mode-${mode.name}'),
          behavior: HitTestBehavior.opaque,
          onTap: selected || chatProvider.isStreaming ? null : () => chatProvider.setMode(mode),
          child: AnimatedContainer(
            duration: const Duration(milliseconds: 150),
            padding: const EdgeInsets.symmetric(vertical: 8),
            decoration: BoxDecoration(
              color: selected ? scheme.surface : Colors.transparent,
              borderRadius: BorderRadius.circular(9),
            ),
            child: Text(
              label,
              textAlign: TextAlign.center,
              style: TextStyle(
                fontSize: 13,
                fontWeight: FontWeight.w600,
                color: selected ? scheme.onSurface : scheme.onSurfaceVariant,
              ),
            ),
          ),
        ),
      );
    }

    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
      child: Container(
        key: const Key('chat-mode-switch'),
        padding: const EdgeInsets.all(4),
        decoration: BoxDecoration(
          color: scheme.surfaceContainerHighest,
          borderRadius: BorderRadius.circular(12),
        ),
        child: Row(
          children: [
            seg(ChatMode.standard, localizations.chatModeStandard),
            const SizedBox(width: 4),
            seg(ChatMode.advanced, localizations.chatModeAdvanced),
          ],
        ),
      ),
    );
  }

  /// Advanced was asked for but is used up: the answer came from Standard.
  Widget _advancedUsedUpNote(ChatProvider chatProvider) {
    final scheme = Theme.of(context).colorScheme;
    final localizations = AppLocalizations.of(context);
    // The reset date is not in the chat stream: it comes from the plan.
    final resetsAt = context.watch<PlanProvider>().feature(PlanFeature.chatAdvanced)?.resetsAt;
    final text = resetsAt == null
        ? localizations.chatAdvancedUsedUpNoDate
        : localizations.chatAdvancedUsedUp(localizations.formatPlanDate(resetsAt));
    return Container(
      key: const Key('chat-advanced-note'),
      width: double.infinity,
      padding: const EdgeInsets.fromLTRB(12, 4, 4, 4),
      margin: const EdgeInsets.fromLTRB(16, 8, 16, 0),
      decoration: BoxDecoration(
        color: scheme.tertiaryContainer,
        borderRadius: BorderRadius.circular(12),
      ),
      child: Row(
        children: [
          Icon(Icons.info_outline_rounded, color: scheme.tertiary, size: 20),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              text,
              style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: scheme.onTertiaryContainer),
            ),
          ),
          IconButton(
            tooltip: localizations.close,
            onPressed: chatProvider.dismissAdvancedNote,
            icon: Icon(Icons.close_rounded, color: scheme.tertiary, size: 18),
          ),
        ],
      ),
    );
  }

  Widget _responseStyleRow(ChatProvider chatProvider) {
    final scheme = Theme.of(context).colorScheme;
    final localizations = AppLocalizations.of(context);

    Widget chip(ResponseStyle style) {
      final selected = chatProvider.responseStyle == style;
      return Padding(
        padding: const EdgeInsets.only(right: 8),
        child: GestureDetector(
          onTap: () => chatProvider.setResponseStyle(style),
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
            decoration: BoxDecoration(
              color: selected ? scheme.primaryContainer : Colors.transparent,
              border: Border.all(color: selected ? AppTheme.accentFor(context) : scheme.outline),
              borderRadius: BorderRadius.circular(8),
            ),
            child: Text(
              style.getDisplayName(context),
              style: TextStyle(
                fontSize: 12,
                fontWeight: FontWeight.w600,
                color: selected ? scheme.onPrimaryContainer : scheme.onSurfaceVariant,
              ),
            ),
          ),
        ),
      );
    }

    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
      child: SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: Row(
          children: [
            Text(
              localizations.answers,
              style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
            ),
            const SizedBox(width: 8),
            ...ResponseStyle.values.map(chip),
          ],
        ),
      ),
    );
  }

  Widget _errorBanner(ChatProvider chatProvider) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(12),
      margin: const EdgeInsets.fromLTRB(16, 0, 16, 12),
      decoration: BoxDecoration(
        color: scheme.errorContainer,
        borderRadius: BorderRadius.circular(12),
      ),
      child: Row(
        children: [
          Icon(Icons.error_outline_rounded, color: scheme.error, size: 20),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              chatProvider.error!,
              style: TextStyle(fontSize: 14, color: scheme.onErrorContainer),
            ),
          ),
          IconButton(
            tooltip: AppLocalizations.of(context).close,
            onPressed: chatProvider.clearError,
            icon: Icon(Icons.close_rounded, color: scheme.error, size: 18),
          ),
        ],
      ),
    );
  }

  Widget _buildEmptyState(ChatProvider chatProvider) {
    final scheme = Theme.of(context).colorScheme;
    final localizations = AppLocalizations.of(context);
    final inFamilyBook = bookFamilyName(context) != null;

    return SingleChildScrollView(
      padding: const EdgeInsets.fromLTRB(16, 24, 16, 16),
      child: Column(
        children: [
          const Mascot(MascotPose.aibuddyHappy, size: 120),
          const SizedBox(height: 10),
          Text(
            localizations.helloAi,
            style: Theme.of(context).textTheme.titleLarge,
            textAlign: TextAlign.center,
          ),
          const SizedBox(height: 6),
          Text(
            inFamilyBook ? localizations.familyChatGreeting : localizations.aiChatDes,
            style: TextStyle(fontSize: 13, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant, height: 1.55),
            textAlign: TextAlign.center,
          ),
          const SizedBox(height: 24),
          Align(
            alignment: Alignment.centerLeft,
            child: Text(
              localizations.tryAskingMeSomething,
              style: TextStyle(fontSize: 12, fontWeight: FontWeight.w700, color: scheme.onSurfaceVariant),
            ),
          ),
          const SizedBox(height: 8),
          ...(inFamilyBook ? _familySuggestions(localizations) : _quickSuggestions(localizations))
              .map((s) => _suggestionRow(s, chatProvider)),
        ],
      ),
    );
  }

  Widget _suggestionRow(String suggestion, ChatProvider chatProvider) {
    final scheme = Theme.of(context).colorScheme;
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Card(
        margin: EdgeInsets.zero,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(12),
          side: BorderSide(color: scheme.outline),
        ),
        child: InkWell(
          borderRadius: BorderRadius.circular(12),
          onTap: () {
            if (showIfPaused(context, 'chat')) return;
            chatProvider.addQuickMessage(suggestion);
          },
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
            child: Row(
              children: [
                Expanded(
                  child: Text(
                    suggestion,
                    style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
                  ),
                ),
                const SizedBox(width: 10),
                Icon(Icons.north_east_rounded, size: 18, color: AppTheme.accentFor(context)),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildMessageBubble(ChatMessage message, {bool isStreamingMessage = false}) {
    final scheme = Theme.of(context).colorScheme;
    final isUser = message.role == MessageRole.user;
    // The answer as it is drawn; while only its first sign ("•", "#") is there,
    // there is nothing to read yet.
    final text = isUser ? message.content : readableMarkdown(message.content, streaming: isStreamingMessage);
    final showBusy = isStreamingMessage && text.trim().isEmpty;

    // Ko Toe Pwar's face sits beside each of his replies, level with the
    // bubble's bottom (its small-radius corner); the user's bubbles stand
    // alone, flush right.
    const faceSize = 26.0;
    const faceGap = 8.0;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Column(
        crossAxisAlignment: isUser ? CrossAxisAlignment.end : CrossAxisAlignment.start,
        children: [
          Row(
            mainAxisAlignment: isUser ? MainAxisAlignment.end : MainAxisAlignment.start,
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              if (!isUser) ...[
                const Mascot.face(size: faceSize),
                const SizedBox(width: faceGap),
              ],
              Flexible(
                child: Container(
                  constraints: BoxConstraints(maxWidth: MediaQuery.of(context).size.width * 0.82),
                  padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
                  decoration: BoxDecoration(
                    color: isUser ? scheme.primary : scheme.surfaceContainerHighest,
                    borderRadius: BorderRadius.only(
                      topLeft: const Radius.circular(18),
                      topRight: const Radius.circular(18),
                      bottomLeft: Radius.circular(isUser ? 18 : 6),
                      bottomRight: Radius.circular(isUser ? 6 : 18),
                    ),
                  ),
                  child: showBusy
                      ? _busyDots()
                      : Row(
                          mainAxisSize: MainAxisSize.min,
                          crossAxisAlignment: CrossAxisAlignment.end,
                          children: [
                            Flexible(
                              child: _messageText(text, isUser: isUser),
                            ),
                            if (isStreamingMessage) ...[
                              const SizedBox(width: 3),
                              Container(width: 7, height: 15, color: AppTheme.accentFor(context)),
                            ],
                          ],
                        ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 4),
          Padding(
            // Under the bubble, not under his face.
            padding: EdgeInsetsDirectional.only(start: isUser ? 0 : faceSize + faceGap),
            child: Text(
              DateFormat('HH:mm').format(message.timestamp),
              style: TextStyle(fontSize: 11, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant),
            ),
          ),
        ],
      ),
    );
  }

  /// A user's message is shown exactly as typed. An assistant reply is
  /// Markdown (the chat prompt asks for bullet lists): headings, lists and
  /// bold render with the bubble's own text style, links are not tappable, and
  /// anything bigger (a table, code, HTML, an image) falls back to plain text,
  /// the same safe setup as the insight reports. Partially streamed text
  /// renders the same way; an unclosed `**` simply shows until it closes.
  /// An assistant's [content] has been through [readableMarkdown].
  Widget _messageText(String content, {required bool isUser}) {
    final scheme = Theme.of(context).colorScheme;
    final style = TextStyle(
      fontSize: 14,
      fontWeight: FontWeight.w500,
      height: 1.5,
      color: isUser ? scheme.onPrimary : scheme.onSurface,
    );
    if (isUser) return Text(content, style: style);
    if (hasDisallowedMarkdown(content)) {
      return Text(markdownToPlainText(content), style: style);
    }
    return MarkdownBody(
      data: content,
      softLineBreak: true,
      styleSheet: insightMarkdownStyle(scheme.onSurface, scheme.onSurface).copyWith(
        blockSpacing: 8,
        p: style,
        listBullet: style,
        h1: style.copyWith(fontSize: 17, fontWeight: FontWeight.w800),
        h2: style.copyWith(fontSize: 16, fontWeight: FontWeight.w800),
        h3: style.copyWith(fontSize: 15, fontWeight: FontWeight.w700),
        strong: const TextStyle(fontWeight: FontWeight.w800),
      ),
    );
  }

  Widget _busyDots() {
    return AnimatedBuilder(
      animation: _typingAnimationController,
      builder: (context, child) {
        final colors = AppTheme.chartRampFor(context);
        return Row(
          key: const Key('chat-busy-dots'),
          mainAxisSize: MainAxisSize.min,
          children: List.generate(3, (index) {
            final delay = index * 0.2;
            final animationValue = (_typingAnimationController.value - delay).clamp(0.0, 1.0);
            final scale = (sin(animationValue * 2 * pi) * 0.5 + 0.5) * 0.5 + 0.5;

            return Padding(
              padding: const EdgeInsets.symmetric(horizontal: 2),
              child: Transform.scale(
                scale: scale,
                child: Container(
                  width: 7,
                  height: 7,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    color: colors[(index + 2) % colors.length],
                  ),
                ),
              ),
            );
          }),
        );
      },
    );
  }

  Widget _buildMessageInput(ChatProvider chatProvider) {
    final scheme = Theme.of(context).colorScheme;
    final localizations = AppLocalizations.of(context);
    final busy = chatProvider.isSendingMessage || chatProvider.isStreaming;

    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 8, 16, 16),
      // Paused by the owner: greyed, still tappable (sending shows the message).
      child: PausedLook(
        featureKey: 'chat',
        child: Container(
          padding: const EdgeInsets.fromLTRB(18, 6, 6, 6),
          decoration: BoxDecoration(
            color: Theme.of(context).cardTheme.color ?? scheme.surface,
            border: Border.all(color: scheme.outline),
            borderRadius: BorderRadius.circular(28),
          ),
          child: Row(
            children: [
              Expanded(
                child: TextField(
                  controller: _messageController,
                  focusNode: _enterToSend.focusNode,
                  enabled: !chatProvider.isStreaming,
                  decoration: InputDecoration(
                    hintText: chatProvider.isStreaming
                        ? localizations.aiIsResponding
                        : localizations.askAboutFinances,
                    border: InputBorder.none,
                    enabledBorder: InputBorder.none,
                    focusedBorder: InputBorder.none,
                    filled: false,
                    isDense: true,
                    contentPadding: const EdgeInsets.symmetric(vertical: 10),
                  ),
                  maxLines: null,
                  textCapitalization: TextCapitalization.sentences,
                  onSubmitted: (_) => _sendFromInput(),
                ),
              ),
              const SizedBox(width: 8),
              GestureDetector(
                onTap: busy ? null : _sendMessage,
                child: Container(
                  width: 40,
                  height: 40,
                  decoration: BoxDecoration(color: scheme.primary, shape: BoxShape.circle),
                  child: busy
                      ? Padding(
                          padding: const EdgeInsets.all(10),
                          child: CircularProgressIndicator(
                            strokeWidth: 2,
                            valueColor: AlwaysStoppedAnimation<Color>(scheme.onPrimary),
                          ),
                        )
                      : Icon(
                          Icons.send_rounded,
                          size: 20,
                          color: scheme.onPrimary,
                          semanticLabel: localizations.sendMessage,
                        ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Future<void> _showClearChatSheet() async {
    final scheme = Theme.of(context).colorScheme;
    final localizations = AppLocalizations.of(context);
    final chatProvider = Provider.of<ChatProvider>(context, listen: false);
    final count = chatProvider.messages.length;

    await showAppBottomSheet<void>(
      context: context,
      builder: (sheetContext) {
        return Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Container(
              width: 52,
              height: 52,
              decoration: BoxDecoration(color: scheme.errorContainer, shape: BoxShape.circle),
              child: Icon(Icons.delete_sweep_rounded, color: scheme.error, size: 26),
            ),
            const SizedBox(height: 14),
            Text(localizations.clearThisConversation, style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700)),
            const SizedBox(height: 8),
            Text(
              '$count ${count == 1 ? localizations.chatMessageSingular : localizations.chatMessagePlural} ${localizations.clearChatConsequence}',
              style: TextStyle(fontSize: 13, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant, height: 1.6),
            ),
            const SizedBox(height: 18),
            FilledButton(
              style: AppTheme.errorButton(scheme),
              onPressed: () {
                Navigator.pop(sheetContext);
                chatProvider.clearChatHistory();
              },
              child: Text(localizations.clearHistory),
            ),
            const SizedBox(height: 6),
            Center(
              child: TextButton(
                onPressed: () => Navigator.pop(sheetContext),
                child: Text(localizations.keepIt),
              ),
            ),
          ],
        );
      },
    );
  }

  // ── Locked (not in the plan) ─────────────────────────────────────

  Widget _buildLockedBody(ChatProvider chatProvider) {
    final scheme = Theme.of(context).colorScheme;
    final localizations = AppLocalizations.of(context);
    final messages = chatProvider.messages;

    ChatMessage? lastUser;
    ChatMessage? lastAssistant;
    for (var i = messages.length - 1; i >= 0; i--) {
      final m = messages[i];
      if (lastAssistant == null && m.role == MessageRole.assistant && m.content.trim().isNotEmpty) {
        lastAssistant = m;
      } else if (lastUser == null && m.role == MessageRole.user) {
        lastUser = m;
      }
      if (lastAssistant != null && lastUser != null) break;
    }
    final fallbackQuestion = localizations.fallbackQuestionTighterMonth;
    const fallbackAnswerHead = 'Restaurants. Ks134,000 this month against Ks92,000 last month.';
    const fallbackAnswerRest =
        'Nine late-evening orders account for Ks42,000 of it, and two of them fall on Thursdays after 9pm — the same pattern as August.';

    final questionText = lastUser?.content ?? fallbackQuestion;
    final answerHead = lastAssistant != null ? _firstLine(lastAssistant.content) : fallbackAnswerHead;
    final answerRest = lastAssistant != null ? _restOfContent(lastAssistant.content) : fallbackAnswerRest;

    return ListView(
      padding: const EdgeInsets.fromLTRB(16, 4, 16, 130),
      children: [
        Card(
          child: Padding(
            padding: const EdgeInsets.all(18),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Align(alignment: Alignment.centerRight, child: _lockedBubble(questionText, filled: true)),
                const SizedBox(height: 10),
                Align(alignment: Alignment.centerLeft, child: _lockedBubble(answerHead, filled: false)),
                const SizedBox(height: 10),
                Align(
                  alignment: Alignment.centerLeft,
                  child: ImageFiltered(
                    imageFilter: ImageFilter.blur(sigmaX: 3.5, sigmaY: 3.5),
                    child: _lockedBubble(answerRest, filled: false),
                  ),
                ),
                const Divider(height: 34),
                Text(
                  localizations.assistantAnswersFromRecords,
                  style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700, height: 1.4),
                ),
                const SizedBox(height: 6),
                Text(
                  localizations.spendingPaceCategoryComparisons,
                  style: TextStyle(fontSize: 13, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant, height: 1.55),
                ),
                const SizedBox(height: 16),
                FilledButton.icon(
                  onPressed: () => Navigator.pushNamed(context, '/subscription'),
                  icon: const Icon(Icons.arrow_forward_rounded, size: 20),
                  label: Text(localizations.tryTrialFree(
                      (AppControlProvider.maybeOf(context)?.config ?? AppConfig.open).trialDays)),
                ),
                const SizedBox(height: 10),
                Center(
                  child: Text(
                    localizations.noCardRequiredCancelAnyTime,
                    style: TextStyle(fontSize: 12, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant),
                  ),
                ),
              ],
            ),
          ),
        ),
      ],
    );
  }

  Widget _lockedBubble(String text, {required bool filled}) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      constraints: const BoxConstraints(maxWidth: 320),
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
      decoration: BoxDecoration(
        color: filled ? scheme.primaryContainer : scheme.surfaceContainerHighest,
        borderRadius: BorderRadius.only(
          topLeft: const Radius.circular(18),
          topRight: const Radius.circular(18),
          bottomLeft: Radius.circular(filled ? 18 : 6),
          bottomRight: Radius.circular(filled ? 6 : 18),
        ),
      ),
      child: Text(
        text,
        style: TextStyle(
          fontSize: 14,
          fontWeight: FontWeight.w500,
          height: 1.5,
          color: filled ? scheme.onPrimaryContainer : scheme.onSurface,
        ),
      ),
    );
  }

  String _stripHeadings(String content) =>
      content.replaceAll(RegExp(r'^#+\s*', multiLine: true), '').trim();

  String _firstLine(String content) {
    final clean = _stripHeadings(content);
    final idx = clean.indexOf('\n');
    final firstBlock = idx == -1 ? clean : clean.substring(0, idx);
    final sentenceEnd = firstBlock.indexOf('. ');
    if (sentenceEnd != -1 && sentenceEnd < 140) {
      return firstBlock.substring(0, sentenceEnd + 1);
    }
    return firstBlock.length > 140 ? '${firstBlock.substring(0, 140)}…' : firstBlock;
  }

  String _restOfContent(String content) {
    final clean = _stripHeadings(content);
    final first = _firstLine(content);
    final rest = clean.startsWith(first) ? clean.substring(first.length).trim() : clean;
    return rest.isEmpty ? content : rest;
  }
}
